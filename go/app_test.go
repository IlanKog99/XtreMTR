package main

import (
	"encoding/json"
	"testing"

	"gotr/internal/engine"
)

// TestBuildPayloadJSON checks the frontend contract: exact keys, null for
// missing times, and a computed trend.
func TestBuildPayloadJSON(t *testing.T) {
	// hop 3: 5 replies then 5 misses -> loss rises -> trend +1, times non-null.
	rising := engine.HopStats{TTL: 3}
	for i := 0; i < 5; i++ {
		rtt := 10.0
		rising.Record(&rtt, "1.2.3.4")
	}
	for i := 0; i < 5; i++ {
		rising.Record(nil, "1.2.3.4")
	}
	if rising.Trend() != 1 {
		t.Fatalf("setup: want rising trend +1, got %d", rising.Trend())
	}

	fresh := engine.HopStats{TTL: 1} // no replies -> null times, trend 0

	b, err := json.Marshal(buildPayload("example.com", []engine.HopStats{fresh, rising}))
	if err != nil {
		t.Fatal(err)
	}

	var got struct {
		Target string           `json:"target"`
		Hops   []map[string]any `json:"hops"`
	}
	if err := json.Unmarshal(b, &got); err != nil {
		t.Fatal(err)
	}
	if got.Target != "example.com" {
		t.Errorf("target = %q", got.Target)
	}
	if len(got.Hops) != 2 {
		t.Fatalf("hops len = %d", len(got.Hops))
	}

	wantKeys := []string{"ttl", "ip", "host", "label", "loss_pct", "sent", "recv", "last", "avg", "best", "worst", "trend"}
	for _, k := range wantKeys {
		if _, ok := got.Hops[0][k]; !ok {
			t.Errorf("missing key %q", k)
		}
	}

	// Fresh hop: times are JSON null.
	for _, k := range []string{"last", "avg", "best", "worst"} {
		if got.Hops[0][k] != nil {
			t.Errorf("fresh hop %q = %v, want null", k, got.Hops[0][k])
		}
	}

	// Rising hop: trend +1 (JSON numbers decode as float64) and non-null avg.
	if got.Hops[1]["trend"] != float64(1) {
		t.Errorf("trend = %v, want 1", got.Hops[1]["trend"])
	}
	if got.Hops[1]["avg"] == nil {
		t.Errorf("rising hop avg is null, want a value")
	}
}

// TestPendingDistinguishesPlaceholderFromDest: both rows are ttl 0, but only the
// never-probed placeholder (Sent==0) is pending/dashed. A tcp/udp dest row with
// Sent>0 carries real numbers and its note.
func TestPendingDistinguishesPlaceholderFromDest(t *testing.T) {
	placeholder := engine.HopStats{TTL: 0, IP: "203.0.113.9", Note: "no response"}

	rtt := 12.5
	destRow := engine.HopStats{TTL: 0, IP: "203.0.113.9", Note: "tcp :443 open"}
	destRow.Record(&rtt, "203.0.113.9") // Sent=1, Recv=1

	p := buildPayload("203.0.113.9", []engine.HopStats{placeholder, destRow})
	if !p.Hops[0].Pending {
		t.Errorf("placeholder (ttl0, sent0) Pending=false, want true")
	}
	if p.Hops[1].Pending {
		t.Errorf("dest row (ttl0, sent1) Pending=true, want false")
	}
	if p.Hops[1].Note != "tcp :443 open" || p.Hops[1].Sent != 1 || p.Hops[1].Recv != 1 {
		t.Errorf("dest row = {note:%q sent:%d recv:%d} want {tcp :443 open,1,1}",
			p.Hops[1].Note, p.Hops[1].Sent, p.Hops[1].Recv)
	}
}

func TestSafe(t *testing.T) {
	cases := map[string]string{
		"example.com": "example.com",
		"2001:db8::1": "2001_db8__1",
		"1.2.3.4":     "1.2.3.4",
	}
	for in, want := range cases {
		if got := safe(in); got != want {
			t.Errorf("safe(%q) = %q, want %q", in, got, want)
		}
	}
}
