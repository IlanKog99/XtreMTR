// This file ports the probe-sweep engine from engine.py: one worker goroutine
// per TTL, a final-hop latch with unlatch, reverse-DNS resolution, and a
// deep-copied snapshot for the frontend. All shared state sits behind one mutex.
package engine

import (
	"context"
	"errors"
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
}

// Engine runs the sweep. Create with New, drive with Start/Stop/Pause/Resume,
// read with Snapshot.
type Engine struct {
	prober  probe.Prober
	resolve func(ip string) string

	mu          sync.Mutex
	hops        []HopStats
	finalTTL    int // 0 == no destination latched yet
	finalMisses int
	dnsCache    map[string]string // ip -> name; "" means a lookup is in flight
	running     bool

	paused atomic.Bool
	cancel context.CancelFunc
	wg     sync.WaitGroup
	dnsCh  chan string
}

// New wires the engine to a prober and a reverse-DNS resolver. resolve is
// injected so the engine stays network-free and testable off Windows.
func New(p probe.Prober, resolve func(ip string) string) *Engine {
	return &Engine{prober: p, resolve: resolve}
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
	e.mu.Unlock()

	for ttl := 1; ttl <= cfg.MaxHops; ttl++ {
		go e.worker(ctx, ttl, dst, cfg)
	}
	if cfg.ResolveDNS {
		go e.resolver(ctx)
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
		} else {
			hop.Record(nil, reply.Addr)
		}
		if reply.Final && (e.finalTTL == 0 || ttl < e.finalTTL) {
			e.finalTTL = ttl
		}
		if ttl == e.finalTTL {
			if reply.Final {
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

// Snapshot deep-copies the hops (including the RTT pointer values) so the
// frontend never races the workers. It returns only the rows worth showing:
// up to the latched destination, or up to the last hop that has ever answered
// while the destination is still unknown (matching engine.py:hops()).
func (e *Engine) Snapshot() []HopStats {
	e.mu.Lock()
	defer e.mu.Unlock()

	limit := e.finalTTL
	if limit == 0 {
		limit = 1
		for i := range e.hops {
			if e.hops[i].Recv > 0 && e.hops[i].TTL > limit {
				limit = e.hops[i].TTL
			}
		}
	}
	if limit > len(e.hops) {
		limit = len(e.hops)
	}

	out := make([]HopStats, limit)
	copy(out, e.hops[:limit])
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
