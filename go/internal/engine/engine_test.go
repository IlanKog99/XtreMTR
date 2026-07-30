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

func cfgProto(maxHops int, proto string, port int) Config {
	c := cfg(maxHops, false)
	c.Protocol = proto
	c.Port = port
	return c
}

// lastRowProbed reports whether the last snapshot row (the appended tcp/udp dest
// row) has been probed at least once. The dest row is always last in tcp/udp mode.
func lastRowProbed(snap []HopStats) bool {
	return snap[len(snap)-1].Sent > 0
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

// TestTargetShownAfterSilentStart: the destination (ttl 3) is silent from the
// start, then begins answering (Final). While silent the trace stops at the last
// transit hop; once the target answers it must be listed. This is the reported
// bug end to end: with the probe fix an unreachable target answers Final, so it
// no longer stays hidden.
func TestTargetShownAfterSilentStart(t *testing.T) {
	var dhits atomic.Int32
	fn := func(ttl int) probe.Reply {
		switch {
		case ttl < 3:
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		case ttl == 3:
			if dhits.Add(1) <= 20 {
				return probe.Reply{OK: false} // silent at first
			}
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

	for i := 0; i < 400; i++ {
		time.Sleep(5 * time.Millisecond)
		if len(e.Snapshot()) >= 3 {
			return // target row appeared
		}
	}
	t.Fatalf("target (ttl 3) never listed: %d rows, finalTTL=%d", len(e.Snapshot()), readFinalTTL(e))
}

// TestUnreachableLatchesAndStops: a router answers "no route" (an ICMP unreachable,
// from its OWN address, not the target). traceroute stops there, so it must latch the
// final hop and park every worker above it — otherwise every higher TTL keeps hitting
// the same responder and the table fills with duplicate rows (the reported bug). The
// hop carries the reason; Snapshot stops at it.
func TestUnreachableLatchesAndStops(t *testing.T) {
	// dst -> "1.2.3.4". ttl 2 answers unreachable from a different address; 3+ would
	// keep answering the same way if not parked.
	fn := func(ttl int) probe.Reply {
		switch ttl {
		case 1:
			return probe.Reply{OK: true, Addr: "10.0.0.1", RTTms: 1}
		default:
			// Every ttl >= 2 hits the same last-hop router, which says "no route".
			return probe.Reply{OK: true, Addr: "10.0.0.2", RTTms: 2, Reason: "no route"}
		}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(8, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 2 {
			break
		}
	}
	if ft := readFinalTTL(e); ft != 2 {
		t.Fatalf("unreachable did not latch: finalTTL=%d want 2", ft)
	}
	// Snapshot stops at the unreachable hop — no duplicate rows for ttl 3..8.
	if snap := e.Snapshot(); len(snap) != 2 {
		t.Errorf("Snapshot len=%d want 2 (ttl 1 + the unreachable at ttl 2), got %+v", len(snap), snap)
	}
	e.mu.Lock()
	note := e.hops[1].Note
	e.mu.Unlock()
	if note != "no route" {
		t.Errorf("hop 2 Note=%q want %q", note, "no route")
	}
}

// TestUnreachableFromTargetLatches: the target's own address answers with an
// unreachable (not Final). That IS the destination, so it latches the final hop
// and the reason shows on it — no placeholder is appended.
func TestUnreachableFromTargetLatches(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		if ttl < 3 {
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		}
		if ttl == 3 {
			return probe.Reply{OK: true, Addr: "1.2.3.4", RTTms: 3, Reason: "port unreachable"} // == target
		}
		return probe.Reply{OK: false}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(6, false)); err != nil {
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
		t.Fatalf("unreachable-from-target finalTTL=%d want 3 (latched)", ft)
	}
	snap := e.Snapshot()
	if len(snap) != 3 {
		t.Fatalf("Snapshot len=%d want 3 (latched, no placeholder)", len(snap))
	}
	if snap[2].Note != "port unreachable" {
		t.Errorf("final hop Note=%q want %q", snap[2].Note, "port unreachable")
	}
}

// TestPlaceholderDestinationRow: while the target never answers, Snapshot appends
// exactly one ttl-0 "no response" row carrying the target IP; once the target
// answers (latched) the placeholder is gone.
func TestPlaceholderDestinationRow(t *testing.T) {
	var answer atomic.Bool
	fn := func(ttl int) probe.Reply {
		if ttl < 3 {
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		}
		if ttl == 3 && answer.Load() {
			return probe.Reply{OK: true, Addr: "10.0.0.3", RTTms: 3, Final: true}
		}
		return probe.Reply{OK: false}
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(6, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	var last HopStats
	ok := false
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		snap := e.Snapshot()
		last = snap[len(snap)-1]
		if last.TTL == 0 {
			ok = true
			break
		}
	}
	if !ok {
		t.Fatalf("no placeholder row while unanswered; last ttl=%d", last.TTL)
	}
	if last.IP != "1.2.3.4" || last.Note != "no response" {
		t.Errorf("placeholder = {IP:%q Note:%q} want {1.2.3.4, no response}", last.IP, last.Note)
	}

	answer.Store(true)
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 3 {
			break
		}
	}
	for _, h := range e.Snapshot() {
		if h.TTL == 0 {
			t.Errorf("placeholder still present after target answered")
		}
	}
}

// TestDestRowIsDeepCopy: mutating the tcp/udp destination row from a Snapshot
// must not touch engine state (guards the destStats clone in the tcp/udp branch).
func TestDestRowIsDeepCopy(t *testing.T) {
	fn := func(ttl int) probe.Reply { return probe.Reply{OK: false} } // no ICMP answers
	e := New(fakeProber{fn}, nilResolve)
	e.destProbe = func(target string, port int, proto string, timeout time.Duration) probe.DestReply {
		return probe.DestReply{OK: true, RTTms: 12.5, Note: "tcp :443 open"}
	}
	c := cfg(4, false)
	c.Protocol = "tcp"
	c.Port = 443
	if err := e.Start(dst, c); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	var snap []HopStats
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		snap = e.Snapshot()
		if last := snap[len(snap)-1]; last.Last != nil {
			break
		}
	}
	dest := snap[len(snap)-1] // no ICMP answers -> dest numbered maxAnswered+1 = 1
	if dest.TTL != 1 || dest.Last == nil {
		t.Fatalf("no tcp dest row with data; got ttl=%d last=%v", dest.TTL, dest.Last)
	}
	*dest.Last = 99999
	e.mu.Lock()
	got := *e.destStats.Last
	e.mu.Unlock()
	if got == 99999 {
		t.Error("snapshot aliased engine destStats.Last pointer")
	}
}

// TestStopClearsPaused: a stopped engine is never paused, so a Pause->Stop can't
// leave IsPaused() stale (which would wrongly block SetTarget while stopped).
func TestStopClearsPaused(t *testing.T) {
	fn := func(ttl int) probe.Reply { return probe.Reply{OK: true, Addr: "10.0.0.1", RTTms: 1} }
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(3, false)); err != nil {
		t.Fatal(err)
	}
	e.Pause()
	if !e.IsPaused() {
		t.Fatal("IsPaused() false after Pause()")
	}
	e.Stop()
	if e.IsPaused() {
		t.Error("IsPaused() true after Stop(): stale paused flag")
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

// TestTCPDestRecordsAndSnapshot: in tcp mode the dest worker folds the injected
// DestReply into the ttl-0 destination row (sent/recv/rtt/note), and Snapshot
// appends that row once probed (Sent>0, so not the dashed placeholder).
func TestTCPDestRecordsAndSnapshot(t *testing.T) {
	// ICMP path: ttl 1,2 are transit; ttl 3 (the target) never answers ICMP.
	fn := func(ttl int) probe.Reply {
		if ttl <= 2 {
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		}
		return probe.Reply{OK: false}
	}
	e := New(fakeProber{fn}, nilResolve)
	e.destProbe = func(target string, port int, proto string, _ time.Duration) probe.DestReply {
		if target != "1.2.3.4" || port != 443 || proto != "tcp" {
			t.Errorf("destProbe(%q,%d,%q) unexpected args", target, port, proto)
		}
		return probe.DestReply{OK: true, RTTms: 12.5, Note: "tcp :443 open"}
	}
	if err := e.Start(dst, cfgProto(6, "tcp", 443)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	var snap []HopStats
	for i := 0; i < 200; i++ {
		time.Sleep(5 * time.Millisecond)
		snap = e.Snapshot()
		if lastRowProbed(snap) {
			break
		}
	}
	last := snap[len(snap)-1]
	// ttl 1,2 answer, ttl 3 (target) never answers ICMP: dest numbered maxAnswered+1 = 3.
	if last.TTL != 3 {
		t.Fatalf("dest row ttl=%d want 3 (maxAnswered+1)", last.TTL)
	}
	if last.Sent == 0 || last.Recv == 0 {
		t.Errorf("dest row sent/recv = %d/%d, want both > 0", last.Sent, last.Recv)
	}
	if last.Note != "tcp :443 open" {
		t.Errorf("dest row note = %q want %q", last.Note, "tcp :443 open")
	}
	if last.Last == nil || *last.Last != 12.5 {
		t.Errorf("dest row last rtt = %v want 12.5", last.Last)
	}
	if last.IP != "1.2.3.4" {
		t.Errorf("dest row ip = %q want target 1.2.3.4", last.IP)
	}
}

// TestUDPDestMissRecordsLoss: a udp "no response" (OK=false) folds in as a miss —
// sent grows, recv stays 0, note carried — and the row is not dashed (Sent>0).
func TestUDPDestMissRecordsLoss(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		if ttl == 1 {
			return probe.Reply{OK: true, Addr: "10.0.0.1", RTTms: 1}
		}
		return probe.Reply{OK: false}
	}
	e := New(fakeProber{fn}, nilResolve)
	e.destProbe = func(string, int, string, time.Duration) probe.DestReply {
		return probe.DestReply{OK: false, Note: "udp :53 no response"}
	}
	if err := e.Start(dst, cfgProto(6, "udp", 53)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	var last HopStats
	for i := 0; i < 200; i++ {
		time.Sleep(5 * time.Millisecond)
		snap := e.Snapshot()
		last = snap[len(snap)-1]
		if last.Sent > 0 {
			break
		}
	}
	// ttl 1 answers, rest silent: dest numbered maxAnswered+1 = 2.
	if last.TTL != 2 || last.Sent == 0 {
		t.Fatalf("dest row = {ttl:%d sent:%d} want ttl 2 with sent>0", last.TTL, last.Sent)
	}
	if last.Recv != 0 {
		t.Errorf("miss-only dest recv=%d want 0", last.Recv)
	}
	if last.Note != "udp :53 no response" {
		t.Errorf("dest note=%q want %q", last.Note, "udp :53 no response")
	}
	if last.Last != nil {
		t.Errorf("miss-only dest last=%v want nil", last.Last)
	}
}

// TestTCPDestReplacesICMPTarget: ICMP reaches the target at ttl 3 (Final). In tcp
// mode the intermediates are ttl 1..2 and the tcp dest row (numbered at the ICMP
// target's ttl 3) replaces the ICMP target row — the ICMP target IP must not appear
// as an intermediate.
func TestTCPDestReplacesICMPTarget(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		switch {
		case ttl < 3:
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		case ttl == 3:
			return probe.Reply{OK: true, Addr: "1.2.3.4", RTTms: 3, Final: true} // target reached via ICMP
		default:
			return probe.Reply{OK: false}
		}
	}
	e := New(fakeProber{fn}, nilResolve)
	e.destProbe = func(string, int, string, time.Duration) probe.DestReply {
		return probe.DestReply{OK: true, RTTms: 9, Note: "tcp :80 open"}
	}
	if err := e.Start(dst, cfgProto(6, "tcp", 80)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	for i := 0; i < 200; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 3 && lastRowProbed(e.Snapshot()) {
			break
		}
	}
	snap := e.Snapshot()
	if len(snap) != 3 {
		t.Fatalf("snapshot len=%d want 3 (ttl1,2 + dest); rows=%+v", len(snap), snap)
	}
	if snap[0].TTL != 1 || snap[1].TTL != 2 {
		t.Errorf("intermediates = ttl %d,%d want 1,2", snap[0].TTL, snap[1].TTL)
	}
	if snap[2].TTL != 3 || snap[2].Note != "tcp :80 open" {
		t.Errorf("dest row = {ttl:%d note:%q} want {3, tcp :80 open}", snap[2].TTL, snap[2].Note)
	}
	for _, h := range snap[:2] {
		if h.IP == "1.2.3.4" {
			t.Errorf("ICMP target row leaked into intermediates: %+v", h)
		}
	}
}

// TestTCPDestKeepsMidPathUnreachable guards the tcp/udp regression: a mid-path ICMP
// unreachable (an ICMP-filtering firewall, NOT the target) latches finalTTL, but the
// tcp probe still reaches the real target. The firewall hop must stay visible and the
// dest row must be numbered one past it — not collapsed onto the firewall's ttl.
func TestTCPDestKeepsMidPathUnreachable(t *testing.T) {
	fn := func(ttl int) probe.Reply {
		if ttl == 1 {
			return probe.Reply{OK: true, Addr: "10.0.0.1", RTTms: 1}
		}
		// ttl 2+ hit an ICMP-filtering firewall (address != target 1.2.3.4).
		return probe.Reply{OK: true, Addr: "10.0.0.2", RTTms: 2, Reason: "host unreachable"}
	}
	e := New(fakeProber{fn}, nilResolve)
	e.destProbe = func(string, int, string, time.Duration) probe.DestReply {
		return probe.DestReply{OK: true, RTTms: 9, Note: "tcp :443 open"}
	}
	if err := e.Start(dst, cfgProto(8, "tcp", 443)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	for i := 0; i < 200; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 2 && lastRowProbed(e.Snapshot()) {
			break
		}
	}
	snap := e.Snapshot()
	if len(snap) != 3 {
		t.Fatalf("snapshot len=%d want 3 (ttl1, firewall@2, dest@3); rows=%+v", len(snap), snap)
	}
	if snap[1].IP != "10.0.0.2" || snap[1].Note != "host unreachable" {
		t.Errorf("firewall hop = {ip:%q note:%q} want {10.0.0.2, host unreachable} (must stay visible)", snap[1].IP, snap[1].Note)
	}
	if snap[2].TTL != 3 || snap[2].IP != "1.2.3.4" || snap[2].Note != "tcp :443 open" {
		t.Errorf("dest row = {ttl:%d ip:%q note:%q} want {3, 1.2.3.4, tcp :443 open}", snap[2].TTL, snap[2].IP, snap[2].Note)
	}
}

// TestUnlatchAfterTransientUnreachable: an unreachable latches the final hop, but if
// that hop reverts to normal transit replies, FinalMissLimit misses clear the latch so
// the parked tail resumes. Guards recovery from a one-off unreachable.
func TestUnlatchAfterTransientUnreachable(t *testing.T) {
	var n atomic.Int32
	fn := func(ttl int) probe.Reply {
		if ttl != 2 {
			return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
		}
		if n.Add(1) == 1 {
			return probe.Reply{OK: true, Addr: "10.0.0.2", RTTms: 2, Reason: "host unreachable"} // one unreachable latches
		}
		return probe.Reply{OK: true, Addr: "10.0.0.2", RTTms: 2} // then normal transit
	}
	e := New(fakeProber{fn}, nilResolve)
	if err := e.Start(dst, cfg(6, false)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	unlatched := false
	for i := 0; i < 200; i++ {
		time.Sleep(5 * time.Millisecond)
		if readFinalTTL(e) == 0 && n.Load() > FinalMissLimit {
			unlatched = true
			break
		}
	}
	if !unlatched {
		t.Fatalf("finalTTL=%d after %d ttl-2 probes, want unlatched", readFinalTTL(e), n.Load())
	}
	before := rawSent(e, 4) // ttl 4 was parked at the latch; must resume
	for i := 0; i < 100; i++ {
		time.Sleep(5 * time.Millisecond)
		if rawSent(e, 4) > before {
			return
		}
	}
	t.Errorf("ttl 4 stuck at %d after unlatch, want climbing", before)
}

// TestNoDestWorkerInICMPMode: icmp mode spawns no dest worker (destProbe never
// called) and produces no tcp/udp dest row.
func TestNoDestWorkerInICMPMode(t *testing.T) {
	var destCalls atomic.Int32
	fn := func(ttl int) probe.Reply {
		return probe.Reply{OK: true, Addr: fmt.Sprintf("10.0.0.%d", ttl), RTTms: float64(ttl)}
	}
	e := New(fakeProber{fn}, nilResolve)
	e.destProbe = func(string, int, string, time.Duration) probe.DestReply {
		destCalls.Add(1)
		return probe.DestReply{}
	}
	if err := e.Start(dst, cfgProto(3, "icmp", 443)); err != nil {
		t.Fatal(err)
	}
	defer e.Stop()

	time.Sleep(60 * time.Millisecond)
	if n := destCalls.Load(); n != 0 {
		t.Errorf("destProbe called %d times in icmp mode, want 0", n)
	}
	for _, h := range e.Snapshot() {
		if h.TTL == 0 && h.Note != "no response" {
			t.Errorf("icmp mode produced a non-placeholder ttl-0 row: %+v", h)
		}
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
