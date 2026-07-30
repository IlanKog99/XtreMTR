// This file ports the probe-sweep engine from engine.py: one worker goroutine
// per TTL, a final-hop latch with unlatch, reverse-DNS resolution, and a
// deep-copied snapshot for the frontend. All shared state sits behind one mutex.
package engine

import (
	"context"
	"errors"
	"net"
	"sync"
	"sync/atomic"
	"time"

	"gotr/internal/probe"
)

// FinalMissLimit is the number of consecutive misses at the latched final hop
// before the latch clears and the parked workers above it resume probing. High
// enough that ordinary loss at a lossy destination does not flap the table.
const FinalMissLimit = 10

// Config carries one run's tunables.
type Config struct {
	Interval   time.Duration
	MaxHops    int
	PacketSize int
	Timeout    time.Duration
	ResolveDNS bool
	Protocol   string // "icmp" (default), "tcp", or "udp" for the destination row
	Port       int    // destination port for tcp/udp
}

// Engine runs the sweep. Create with New, drive with Start/Stop/Pause/Resume,
// read with Snapshot.
type Engine struct {
	prober    probe.Prober
	resolve   func(ip string) string
	destProbe func(target string, port int, proto string, timeout time.Duration) probe.DestReply

	mu          sync.Mutex
	hops        []HopStats
	target      string // destination IPv4 "a.b.c.d"; set once per run in Start
	protocol    string // "icmp"|"tcp"|"udp"; set per run in Start (read by Snapshot; the port lives on cfg)
	destStats   HopStats // tcp/udp destination row (TTL 0); unused in icmp mode
	finalTTL    int      // 0 == no destination latched yet
	finalMisses int
	dnsCache    map[string]string // ip -> name; "" means a lookup is in flight
	running     bool

	paused atomic.Bool
	cancel context.CancelFunc
	wg     sync.WaitGroup
	dnsCh  chan string
}

// New wires the engine to a prober and a reverse-DNS resolver. resolve is
// injected so the engine stays network-free and testable off Windows; destProbe
// defaults to probe.ProbeDest and is overridden in-package by tests.
func New(p probe.Prober, resolve func(ip string) string) *Engine {
	return &Engine{prober: p, resolve: resolve, destProbe: probe.ProbeDest}
}

// Start resets state and spawns one worker per TTL (plus a resolver when
// ResolveDNS is set). It errors if a run is already in progress.
func (e *Engine) Start(dst [4]byte, cfg Config) error {
	e.mu.Lock()
	if e.running {
		e.mu.Unlock()
		return errors.New("engine: already running")
	}
	e.hops = make([]HopStats, cfg.MaxHops)
	for i := range e.hops {
		e.hops[i].TTL = i + 1
	}
	e.target = net.IP{dst[0], dst[1], dst[2], dst[3]}.String()
	e.protocol = cfg.Protocol
	// Fresh; seed the target IP so the tcp/udp destination row shows the host from
	// the first frame instead of "???" until the first probe lands.
	e.destStats = HopStats{TTL: 0, IP: e.target}
	e.finalTTL = 0
	e.finalMisses = 0
	e.dnsCache = make(map[string]string)
	ctx, cancel := context.WithCancel(context.Background())
	e.cancel = cancel
	if cfg.ResolveDNS {
		e.dnsCh = make(chan string, cfg.MaxHops)
	} else {
		e.dnsCh = nil
	}
	e.running = true
	e.paused.Store(false)
	e.wg.Add(cfg.MaxHops)
	if cfg.ResolveDNS {
		e.wg.Add(1)
	}
	// Only tcp/udp add the destination worker; anything else (incl. "" and
	// "icmp") is ICMP-only, matching Snapshot's branch.
	destMode := cfg.Protocol == "tcp" || cfg.Protocol == "udp"
	if destMode {
		e.wg.Add(1)
	}
	e.mu.Unlock()

	for ttl := 1; ttl <= cfg.MaxHops; ttl++ {
		go e.worker(ctx, ttl, dst, cfg)
	}
	if cfg.ResolveDNS {
		go e.resolver(ctx)
	}
	if destMode {
		go e.destWorker(ctx, cfg)
	}
	return nil
}

// Stop cancels the run and waits for every worker to exit. Structural state is
// left intact; the next Start reallocates it. Safe to call when not running.
func (e *Engine) Stop() {
	e.mu.Lock()
	if !e.running {
		e.mu.Unlock()
		return
	}
	cancel := e.cancel
	e.mu.Unlock()

	cancel()
	e.wg.Wait()

	e.mu.Lock()
	e.running = false
	e.mu.Unlock()
	// A stopped engine is not paused. Clearing here keeps IsPaused() false once
	// stopped (Start also clears it), matching Python's running-gated is_paused so a
	// Pause->Stop can't leave SetTarget wrongly blocked on a stale flag.
	e.paused.Store(false)
}

func (e *Engine) Pause()         { e.paused.Store(true) }
func (e *Engine) Resume()        { e.paused.Store(false) }
func (e *Engine) IsPaused() bool { return e.paused.Load() }

func (e *Engine) IsRunning() bool {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.running
}

// worker probes one TTL every Interval until the run is cancelled. It parks
// (no probing, counters frozen) while paused or while its TTL is past the
// latched final hop.
func (e *Engine) worker(ctx context.Context, ttl int, dst [4]byte, cfg Config) {
	defer e.wg.Done()
	for {
		select {
		case <-ctx.Done():
			return
		default:
		}

		if e.paused.Load() {
			if !sleep(ctx, cfg.Interval) {
				return
			}
			continue
		}

		e.mu.Lock()
		final := e.finalTTL
		e.mu.Unlock()
		if final != 0 && ttl > final {
			if !sleep(ctx, cfg.Interval) {
				return
			}
			continue
		}

		started := time.Now()
		reply := e.prober.Probe(dst, ttl, cfg.PacketSize, cfg.Timeout)
		// A probe can outlive the run that started it; drop a late reply.
		select {
		case <-ctx.Done():
			return
		default:
		}

		var newIP string
		e.mu.Lock()
		hop := &e.hops[ttl-1]
		if reply.OK {
			rtt := reply.RTTms // fresh local per probe; Record copies it
			hop.Record(&rtt, reply.Addr)
			hop.Note = reply.Reason // reason on an unreachable; "" clears it on a clean reply
		} else {
			hop.Record(nil, reply.Addr)
		}
		// The path ends here — latch the final hop — on the target's echo (Final), on
		// ANY ICMP Destination Unreachable (reply.Reason != "": a router/host saying it
		// cannot forward — traceroute stops there, so we must not keep probing higher
		// TTLs and pile up the same responder row after row), or on any reply straight
		// from the target. FinalMissLimit still unlatches a transient one.
		answered := reply.Final || (reply.OK && (reply.Reason != "" || reply.Addr == e.target))
		if answered && (e.finalTTL == 0 || ttl < e.finalTTL) {
			e.finalTTL = ttl
		}
		if ttl == e.finalTTL {
			if answered {
				e.finalMisses = 0
			} else {
				e.finalMisses++
				if e.finalMisses >= FinalMissLimit {
					// Destination stopped answering here (timeout, or the hop became a
					// transit node): unlatch so parked workers find the new tail.
					e.finalTTL = 0
					e.finalMisses = 0
				}
			}
		}
		if cfg.ResolveDNS && reply.OK && reply.Addr != "" {
			if name, seen := e.dnsCache[reply.Addr]; seen {
				if name != "" {
					hop.Host = name // Record cleared it with the old address
				}
			} else {
				e.dnsCache[reply.Addr] = "" // mark in flight
				newIP = reply.Addr
			}
		}
		e.mu.Unlock()

		if newIP != "" {
			select {
			case e.dnsCh <- newIP:
			case <-ctx.Done():
				return
			}
		}

		// Pace the cadence at Interval including probe time, matching engine.py.
		if !sleep(ctx, cfg.Interval-time.Since(started)) {
			return
		}
	}
}

// resolver reverse-DNSes new hop IPs and back-fills Host on every hop that
// shares that IP.
func (e *Engine) resolver(ctx context.Context) {
	defer e.wg.Done()
	for {
		select {
		case <-ctx.Done():
			return
		case ip := <-e.dnsCh:
			name := e.resolve(ip)
			if name == "" {
				continue
			}
			e.mu.Lock()
			e.dnsCache[ip] = name
			for i := range e.hops {
				if e.hops[i].IP == ip {
					e.hops[i].Host = name
				}
			}
			e.mu.Unlock()
		}
	}
}

// destWorker probes the target itself on the chosen tcp/udp port every Interval
// (honouring pause/stop like the ICMP workers) and folds the result into
// destStats. Runs only in tcp/udp mode; the ICMP workers still discover the path.
func (e *Engine) destWorker(ctx context.Context, cfg Config) {
	defer e.wg.Done()
	e.mu.Lock()
	target := e.target
	e.mu.Unlock()

	for {
		select {
		case <-ctx.Done():
			return
		default:
		}
		if e.paused.Load() {
			if !sleep(ctx, cfg.Interval) {
				return
			}
			continue
		}

		started := time.Now()
		reply := e.destProbe(target, cfg.Port, cfg.Protocol, cfg.Timeout)
		select {
		case <-ctx.Done():
			return
		default:
		}

		e.mu.Lock()
		if reply.OK {
			rtt := reply.RTTms
			e.destStats.Record(&rtt, target)
		} else {
			e.destStats.Record(nil, target)
		}
		e.destStats.Note = reply.Note // "tcp :443 open", ...
		e.mu.Unlock()

		if !sleep(ctx, cfg.Interval-time.Since(started)) {
			return
		}
	}
}

// Snapshot deep-copies the hops (including the RTT pointer values) so the
// frontend never races the workers. It returns only the rows worth showing:
// up to the latched destination, or up to the last hop that has ever answered
// while the destination is still unknown (matching engine.py:hops()).
func (e *Engine) Snapshot() []HopStats {
	e.mu.Lock()
	defer e.mu.Unlock()

	// Highest ttl that has ever answered, 0 if none. Used to bound the ICMP rows.
	maxAnswered := 0
	for i := range e.hops {
		if e.hops[i].Recv > 0 && e.hops[i].TTL > maxAnswered {
			maxAnswered = e.hops[i].TTL
		}
	}

	if e.protocol != "tcp" && e.protocol != "udp" {
		// ICMP mode (default): the destination row IS the ICMP latch.
		limit := e.finalTTL
		if limit == 0 {
			limit = max(1, maxAnswered)
		}
		if limit > len(e.hops) {
			limit = len(e.hops)
		}
		out := cloneHops(e.hops[:limit])
		// When the target has never answered, append one placeholder destination row
		// so the table always shows the target rather than stopping at the last hop
		// that happened to reply. TTL 0 marks it as the "no response" line; it carries
		// no measurements (the renderers show dashes and export skips it).
		if e.finalTTL == 0 && e.target != "" {
			out = append(out, HopStats{TTL: 0, IP: e.target, Note: "no response"})
		}
		return out
	}

	// tcp/udp mode: intermediates come from ICMP, but the destination row is the
	// tcp/udp probe (destStats). Drop the ICMP target row and number the dest at its
	// ttl ONLY when ICMP actually reached the target. A mid-path ICMP unreachable
	// (an ICMP-filtering firewall — the very case tcp/udp mode is for) also latches
	// finalTTL, but it is NOT the target: the tcp/udp probe still reaches the real
	// target, so keep that firewall hop and number the dest one past the last
	// answered hop (a best-effort position — an ICMP-invisible target has no
	// discoverable TTL). This is why the dest shows a hop number instead of "→".
	icmpLimit := maxAnswered // no latch: show every intermediate discovered so far
	if e.finalTTL != 0 {
		if e.hops[e.finalTTL-1].IP == e.target {
			icmpLimit = e.finalTTL - 1 // ICMP reached the target: drop its row; the dest replaces it
		} else {
			icmpLimit = e.finalTTL // mid-path unreachable: keep that firewall hop; the dest sits after it
		}
	}
	if icmpLimit < 0 {
		icmpLimit = 0
	}
	if icmpLimit > len(e.hops) {
		icmpLimit = len(e.hops)
	}
	out := cloneHops(e.hops[:icmpLimit])
	dest := cloneHops([]HopStats{e.destStats})
	dest[0].TTL = icmpLimit + 1 // the dest row sits right after the last shown intermediate
	return append(out, dest...)
}

// cloneHops deep-copies a slice of hops, duplicating the RTT pointer values so a
// snapshot never aliases live engine state.
func cloneHops(src []HopStats) []HopStats {
	out := make([]HopStats, len(src))
	copy(out, src)
	for i := range out {
		out[i].Last = clonef(out[i].Last)
		out[i].Best = clonef(out[i].Best)
		out[i].Worst = clonef(out[i].Worst)
	}
	return out
}

func clonef(p *float64) *float64 {
	if p == nil {
		return nil
	}
	v := *p
	return &v
}

// sleep waits d or until ctx is cancelled; it returns false when cancelled.
func sleep(ctx context.Context, d time.Duration) bool {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return false
	case <-t.C:
		return true
	}
}
