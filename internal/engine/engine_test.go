package engine

import (
	"fmt"
	"sync/atomic"
	"testing"
	"time"

	"gotr/internal/probe"
)

// dst is arbitrary; the fake prober ignores it.
var dst = [4]byte{1, 2, 3, 4}

// fakeProber scripts a reply per TTL. Concurrency-safe as long as the injected
// fn is (each test's fn uses only channels/atomics for shared state).
type fakeProber struct{ fn func(ttl int) probe.Reply }

func (f fakeProber) Probe(_ [4]byte, ttl, _ int, _ time.Duration) probe.Reply { return f.fn(ttl) }
func (f fakeProber) Close() error                                             { return nil }

func nilResolve(string) string { return "" }

// finalTTL reads the private latch under the lock (in-package test).
func readFinalTTL(e *Engine) int {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.finalTTL
}

func totalSent(hops []HopStats) int {
	n := 0
	for _, h := range hops {
		n += h.Sent
	}
	return n
}

func cfg(maxHops int, resolveDNS bool) Config {
	return Config{
		Interval:   5 * time.Millisecond,
		MaxHops:    maxHops,
		PacketSize: 32,
		Timeout:    50 * time.Millisecond,
		ResolveDNS: resolveDNS,
	}
}

// TestReachesFinalHop: ttl 3 answers Final; hops above it park with Sent==0.
// Probes for ttl>3 block on `release` so they never record before we assert.
func TestReachesFinalHop(t *testing.T) {
	release := make(chan struct{})
	fn := func(ttl int) probe.Reply {
		switch {
		case ttl < 3:
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		case ttl == 3:
			return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3, Final: true}
		default:
			<-release // park here so ttl 4+ never records during the assert window
			return probe.Reply{OK: false}
		}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(5, false)); err != nil {
		t.Fatal(err)
	}

	time.Sleep(60 * time.Millisecond) // let the sweep latch ttl 3
	if ft := readFinalTTL(e); ft != 3 {
		t.Errorf("finalTTL=%d want 3", ft)
	}
	snap := e.Snapshot()
	if snap[2].Sent == 0 {
		t.Errorf("ttl 3 never probed")
	}
	for _, ttl := range []int{4, 5} {
		if s := snap[ttl-1].Sent; s != 0 {
			t.Errorf("parked ttl %d Sent=%d want 0", ttl, s)
		}
	}

	close(release) // let the blocked probes return so Stop can drain
	e.Stop()
}

// TestPauseFreezesCounters: while paused, Sent must not move; Resume grows it.
func TestPauseFreezesCounters(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(3, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	time.Sleep(30 * time.Millisecond) // counters grow
	e.Pause()
	if !e.IsPaused() {
		t.Error("IsPaused() false after Pause()")
	}
	time.Sleep(20 * time.Millisecond) // let any in-flight probe land + pause settle
	s1 := e.Snapshot()[0].Sent
	time.Sleep(30 * time.Millisecond) // ~6 intervals with no probing
	s2 := e.Snapshot()[0].Sent
	if s1 != s2 {
		t.Errorf("paused Sent moved %d -> %d", s1, s2)
	}

	e.Resume()
	if e.IsPaused() {
		t.Error("IsPaused() true after Resume()")
	}
	time.Sleep(40 * time.Millisecond)
	if s3 := e.Snapshot()[0].Sent; s3 <= s2 {
		t.Errorf("resume did not grow Sent %d -> %d", s2, s3)
	}
}

// TestStopResets: a fresh Start reallocates hops, so counters begin at zero.
// The second run's probes block so Sent==0 is deterministic.
func TestStopResets(t *testing.T) {
	var block atomic.Bool
	release := make(chan struct{})
	fn := func(ttl int) probe.Reply {
		if block.Load() {
			<-release
		}
		return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
	}
	e := New(fakeProber{fn}, nilResolve)

	if err := e.Start(dst, cfg(3, false)); err != nil {
		t.Fatal(err)
	}
	time.Sleep(40 * time.Millisecond)
	if totalSent(e.Snapshot()) == 0 {
		t.Fatal("first run recorded nothing")
	}
	e.Stop()

	block.Store(true) // second run: probes park so counters stay at zero
	if err := e.Start(dst, cfg(3, false)); err != nil {
		t.Fatal(err)
	}
	time.Sleep(30 * time.Millisecond) // workers spawn and block in Probe
	for _, h := range e.Snapshot() {
		if h.Sent != 0 {
			t.Errorf("ttl %d Sent=%d after restart, want 0", h.TTL, h.Sent)
		}
	}
	close(release)
	e.Stop()
}

// TestUnlatchOnFinalMisses: ttl 3 latches Final once, then times out; after
// FinalMissLimit misses the latch clears.
func TestUnlatchOnFinalMisses(t *testing.T) {
	var n atomic.Int32
	fn := func(ttl int) probe.Reply {
		if ttl != 3 {
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		}
		if n.Add(1) == 1 {
			return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3, Final: true}
		}
		return probe.Reply{OK: false} // subsequent misses at the (former) final hop
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(5, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	// 1 Final + FinalMissLimit misses at ~5ms each; poll up to ~500ms.
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 0 && n.Load() > FinalMissLimit {
			return // unlatched
		}
	}
	t.Errorf("finalTTL=%d after %d probes, want 0 (unlatched)", readFinalTTL(e), n.Load())
}

// TestSnapshotIsDeepCopy: mutating a snapshot must not touch engine state.
func TestSnapshotIsDeepCopy(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: 42}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(3, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	// wait for hop 0 to gather a reply
	var snap []HopStats
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		snap = e.Snapshot()
		if snap[0].Last != nil {
			break
		}
	}
	if snap[0].Last == nil {
		t.Fatal("hop 0 never recorded an RTT")
	}

	*snap[0].Last = 99999 // mutate the copied pointer value
	snap[0].Sent = 123456 // mutate a value field
	e.mu.Lock()
	gotLast := *e.hops[0].Last
	gotSent := e.hops[0].Sent
	e.mu.Unlock()
	if gotLast == 99999 {
		t.Error("snapshot aliased internal Last pointer")
	}
	if gotSent == 123456 {
		t.Error("snapshot aliased internal Sent")
	}
}

// TestResolverSetsHost: with ResolveDNS, the resolver goroutine fills Host for
// known IPs and leaves unknown ones empty.
func TestResolverSetsHost(t *testing.T) {
	resolve := func(ip string) string {
		if ip == "10.0.0.1" {
			return "host1.example"
		}
		return ""
	}
	fn := func(ttl int) probe.Reply {
		return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
	}
	e := New(fakeProber{fn}, resolve)
	if err := e.Start(dst, cfg(3, true)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	var got string
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if s := e.Snapshot(); s[0].Host != "" {
			got = s[0].Host
			break
		}
	}
	if got != "host1.example" {
		t.Errorf("ttl 1 Host=%q want host1.example", got)
	}
	if h := e.Snapshot()[1].Host; h != "" {
		t.Errorf("ttl 2 Host=%q want empty (resolver returns \"\")", h)
	}
}
