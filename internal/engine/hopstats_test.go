package engine

import "testing"

func f(x float64) *float64 { return &x }

func TestLossPct(t *testing.T) {
	cases := []struct {
		name string
		h    HopStats
		want float64
	}{
		{"10sent7recv", HopStats{Sent: 10, Recv: 7}, 30.0},
		{"zeroSent", HopStats{}, 0.0},
		{"noLoss", HopStats{Sent: 4, Recv: 4}, 0.0},
	}
	for _, c := range cases {
		if got := c.h.LossPct(); got != c.want {
			t.Errorf("%s: LossPct()=%v want %v", c.name, got, c.want)
		}
	}
}

func TestAvgRunningMean(t *testing.T) {
	h := &HopStats{}
	for _, v := range []float64{10, 20, 30} {
		h.Record(f(v), "")
	}
	if got := h.Avg(); got == nil || *got != 20.0 {
		t.Errorf("Avg()=%v want 20.0", got)
	}

	empty := &HopStats{}
	empty.Record(nil, "")
	if got := empty.Avg(); got != nil {
		t.Errorf("Avg() with no replies = %v want nil", got)
	}
}

func TestBestWorstLast(t *testing.T) {
	h := &HopStats{}
	for _, v := range []float64{30, 10, 20} {
		h.Record(f(v), "")
	}
	if h.Best == nil || *h.Best != 10 {
		t.Errorf("Best=%v want 10", h.Best)
	}
	if h.Worst == nil || *h.Worst != 30 {
		t.Errorf("Worst=%v want 30", h.Worst)
	}
	if h.Last == nil || *h.Last != 20 {
		t.Errorf("Last=%v want 20", h.Last)
	}
}

func TestTrendClimbing(t *testing.T) {
	// Rising loss crossing the floor -> +1.
	h := &HopStats{}
	for i := 0; i < 5; i++ { // Sent=5: clean, loss 0, trend 0
		h.Record(f(10), "")
	}
	if h.Trend() != 0 {
		t.Fatalf("after clean window Trend()=%d want 0", h.Trend())
	}
	for i := 0; i < 5; i++ { // Sent=10: 5 misses, loss 50, delta 50 > floor 10 -> +1
		h.Record(nil, "")
	}
	if h.Trend() != 1 {
		t.Errorf("rising loss Trend()=%d want +1", h.Trend())
	}
	for i := 0; i < 5; i++ { // Sent=15: loss 33.3, delta -16.7, floor 6.67 -> -1
		h.Record(f(10), "")
	}
	if h.Trend() != -1 {
		t.Errorf("falling loss Trend()=%d want -1", h.Trend())
	}
}

func TestTrendCleanNeverTrends(t *testing.T) {
	// A clean hop (all replies) must never leave Trend()==0.
	h := &HopStats{}
	for i := 0; i < 25; i++ {
		h.Record(f(12.5), "")
		if h.Trend() != 0 {
			t.Fatalf("clean hop trended to %d at Sent=%d", h.Trend(), h.Sent)
		}
	}
}

func TestTrendFloor(t *testing.T) {
	// At low Sent, floor == 100/Sent dominates TrendMin. A single new miss
	// whose loss delta lands below that floor must stay 0.
	h := &HopStats{}
	// Probes 1-9 reply, probe 10 miss -> at Sent=10: 1 miss, loss 10.
	for i := 0; i < 9; i++ {
		h.Record(f(10), "")
	}
	h.Record(nil, "") // Sent=10, refLoss becomes 10
	// Probes 11-14 reply, probe 15 miss -> Sent=15: 2 misses, loss 13.33.
	// delta = 3.33; floor = max(0.2, 100/15=6.67) = 6.67 -> |3.33| < 6.67 -> 0.
	for i := 0; i < 4; i++ {
		h.Record(f(10), "")
	}
	h.Record(nil, "")
	if h.Trend() != 0 {
		t.Errorf("single miss below floor Trend()=%d want 0", h.Trend())
	}
	// Sanity: the delta (3.33) exceeds TrendMin (0.2), so 0 only holds because
	// floor==100/Sent dominated. If floor were TrendMin this would be +1.
}

func TestRecordSetsIPClearsHost(t *testing.T) {
	h := &HopStats{IP: "1.1.1.1", Host: "old.example"}

	h.Record(nil, "1.1.1.1") // same IP -> host preserved
	if h.Host != "old.example" {
		t.Errorf("same IP cleared Host to %q", h.Host)
	}

	h.Record(nil, "2.2.2.2") // new IP -> host cleared, IP updated
	if h.IP != "2.2.2.2" || h.Host != "" {
		t.Errorf("new IP: IP=%q Host=%q want 2.2.2.2 and empty", h.IP, h.Host)
	}

	h.Record(nil, "") // empty fromIP -> no change
	if h.IP != "2.2.2.2" {
		t.Errorf("empty fromIP changed IP to %q", h.IP)
	}
}

func TestLabel(t *testing.T) {
	cases := []struct {
		h    HopStats
		want string
	}{
		{HopStats{Host: "h.example", IP: "1.1.1.1"}, "h.example"},
		{HopStats{IP: "1.1.1.1"}, "1.1.1.1"},
		{HopStats{}, "???"},
	}
	for _, c := range cases {
		if got := c.h.Label(); got != c.want {
			t.Errorf("Label()=%q want %q", got, c.want)
		}
	}
}
