package probe

import "testing"

// classify is the reach/transit/loss decision, factored out of the Windows
// syscall so it runs on Linux. These cases pin the fix: an ICMP Destination
// Unreachable from the target must count as reaching the final hop, so a
// firewalled target is listed instead of the trace stopping at the last router.
func TestClassify(t *testing.T) {
	const dest = "8.8.8.8"
	cases := []struct {
		name       string
		status     uint32
		addr       string
		rtt        float64
		wantOK     bool
		wantFin    bool
		wantIP     string
		wantReason string
	}{
		{"echo reply reaches destination", IP_SUCCESS, "8.8.8.8", 12, true, true, "8.8.8.8", ""},
		{"echo reply with no address falls back to dest", IP_SUCCESS, "", 12, true, true, dest, ""},
		{"ttl expired is a transit hop", IP_TTL_EXPIRED_TRANSIT, "10.0.0.1", 7, true, false, "10.0.0.1", ""},
		{"ttl expired without an address is loss", IP_TTL_EXPIRED_TRANSIT, "", 7, false, false, "", ""},
		// Unreachable is a response with a reason but NEVER Final: the engine, not
		// the probe, decides if the responder is the target.
		{"net unreachable is a no-route response", IP_DEST_NET_UNREACHABLE, "1.2.3.4", 9, true, false, "1.2.3.4", "no route"},
		{"host unreachable response", IP_DEST_HOST_UNREACHABLE, "1.2.3.4", 9, true, false, "1.2.3.4", "host unreachable"},
		{"protocol unreachable response", IP_DEST_PROT_UNREACHABLE, "1.2.3.4", 9, true, false, "1.2.3.4", "protocol unreachable"},
		{"port unreachable response", IP_DEST_PORT_UNREACHABLE, "1.2.3.4", 9, true, false, "1.2.3.4", "port unreachable"},
		{"unreachable without an address is loss", IP_DEST_HOST_UNREACHABLE, "", 9, false, false, "", ""},
		{"timeout is loss", IP_REQ_TIMED_OUT, "", 0, false, false, "", ""},
		{"other error is loss", 11050 /* IP_GENERAL_FAILURE */, "5.6.7.8", 3, false, false, "", ""},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := classify(c.status, c.addr, dest, c.rtt)
			if got.OK != c.wantOK || got.Final != c.wantFin || got.Addr != c.wantIP || got.Reason != c.wantReason {
				t.Errorf("classify(%d,%q,%v) = %+v; want OK=%v Final=%v Addr=%q Reason=%q",
					c.status, c.addr, c.rtt, got, c.wantOK, c.wantFin, c.wantIP, c.wantReason)
			}
			if c.wantOK && got.RTTms != c.rtt {
				t.Errorf("classify RTTms=%v want %v", got.RTTms, c.rtt)
			}
		})
	}
}
