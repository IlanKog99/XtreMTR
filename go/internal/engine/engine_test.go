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

// rawSent reads e.hops[ttl-1].Sent under the lock, bypassing Snapshot's row cap
// so a parked worker past the latch is still observable.
func rawSent(e *Engine, ttl int) int {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.hops[ttl-1].Sent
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

// TestParkedWorkersFreeze: ttl 3 answers Final; workers above it must park -
// stop calling Probe entirely. The fake returns IMMEDIATELY, so a frozen Sent
// while the lower TTLs keep climbing can only be parking, not a blocked probe.
// (A parked worker may catch a single startup probe before the latch lands, so
// this asserts "frozen after the latch", not a literal Sent==0.)
func TestParkedWorkersFreeze(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		switch {
		case ttl < 3:
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		case ttl == 3:
			return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3, Final: true}
		default:
			return probe.Reply{OK: false} // returns at once; only parking can stop it
		}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(5, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 3 {
			break
		}
	}
	if ft := readFinalTTL(e); ft != 3 {
		t.Fatalf("finalTTL=%d want 3 (never latched)", ft)
	}

	time.Sleep(20 * time.Millisecond) // let any startup probe land and the tail park
	a1, a4, a5 := rawSent(e, 1), rawSent(e, 4), rawSent(e, 5)
	if a4 > 1 || a5 > 1 {
		t.Errorf("parked ttl 4/5 Sent=%d/%d: probed past the one startup sweep", a4, a5)
	}

	time.Sleep(40 * time.Millisecond) // ~8 intervals: a free worker would climb here
	b1, b4, b5 := rawSent(e, 1), rawSent(e, 4), rawSent(e, 5)
	if b1 <= a1 {
		t.Errorf("ttl 1 Sent %d -> %d: active worker did not advance", a1, b1)
	}
	if b4 != a4 {
		t.Errorf("ttl 4 Sent %d -> %d: parked worker kept probing", a4, b4)
	}
	if b5 != a5 {
		t.Errorf("ttl 5 Sent %d -> %d: parked worker kept probing", a5, b5)
	}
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

// TestUnlatchOnTransitReplies: the former destination keeps answering but is no
// longer Final (it became a transit hop). A non-Final reply at the latched TTL
// counts as a miss, so after FinalMissLimit of them the latch clears and the
// parked tail resumes. Guards FIX 1: the old code only counted timeouts.
func TestUnlatchOnTransitReplies(t *testing.T) {
	var n atomic.Int32
	fn := func(ttl int) probe.Reply {
		if ttl != 3 {
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		}
		if n.Add(1) == 1 {
			return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3, Final: true}
		}
		// Answers, but no longer the destination: OK yet not Final.
		return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(5, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	// 1 Final + FinalMissLimit transit replies at ~5ms each; poll up to ~1s.
	unlatched := false
	for i := 0; i < 200; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 0 && n.Load() > FinalMissLimit {
			unlatched = true
			break
		}
	}
	if !unlatched {
		t.Fatalf("finalTTL=%d after %d ttl-3 replies, want 0 (transit replies never unlatched)",
			readFinalTTL(e), n.Load())
	}

	// Unlatched: ttl 4 was parked at the latch and must start probing again.
	before := rawSent(e, 4)
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if rawSent(e, 4) > before {
			return
		}
	}
	t.Errorf("ttl 4 Sent stuck at %d after unlatch, want it climbing", before)
}

// TestSnapshotTruncatesAtFinal: once latched at ttl 3, Snapshot returns exactly
// 3 rows even though 8 workers were spawned (covers FIX 5's row cap).
func TestSnapshotTruncatesAtFinal(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		switch {
		case ttl < 3:
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		case ttl == 3:
			return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3, Final: true}
		default:
			return probe.Reply{OK: false}
		}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(8, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 3 {
			break
		}
	}
	if ft := readFinalTTL(e); ft != 3 {
		t.Fatalf("finalTTL=%d want 3 (never latched)", ft)
	}
	if n := len(e.Snapshot()); n != 3 {
		t.Errorf("Snapshot returned %d rows, want 3 (capped at finalTTL)", n)
	}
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
