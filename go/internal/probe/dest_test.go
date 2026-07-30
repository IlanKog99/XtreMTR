package probe

import (
	"syscall"
	"testing"
)

// A closed UDP port surfaces as ECONNREFUSED on Linux but ECONNRESET on Windows
// (the deploy target). udpRefused must treat both as "closed"; isRefused (TCP)
// stays ECONNREFUSED-only so a mid-stream reset isn't misread.
func TestRefusedErrors(t *testing.T) {
	if !udpRefused(syscall.ECONNREFUSED) || !udpRefused(syscall.ECONNRESET) {
		t.Error("udpRefused must accept both ECONNREFUSED and ECONNRESET")
	}
	if udpRefused(nil) {
		t.Error("udpRefused(nil) must be false")
	}
	if !isRefused(syscall.ECONNREFUSED) {
		t.Error("isRefused must accept ECONNREFUSED")
	}
	if isRefused(syscall.ECONNRESET) {
		t.Error("isRefused must NOT accept ECONNRESET (TCP path)")
	}
}

// classifyDest is the tcp/udp reachability decision, factored out of the socket
// I/O so it runs off-network. "reached" (OK) means a definitive answer from the
// host (open OR closed) and counts as a received reply; filtered/no-response are
// misses. The Note strings are the exact user-visible labels.
func TestClassifyDest(t *testing.T) {
	cases := []struct {
		name                     string
		proto                    string
		port                     int
		refused, timedOut, gotDt bool
		wantOK                   bool
		wantNote                 string
	}{
		{"tcp open", "tcp", 443, false, false, false, true, "tcp :443 open"},
		{"tcp closed (refused)", "tcp", 443, true, false, false, true, "tcp :443 closed"},
		{"tcp filtered (timeout)", "tcp", 443, false, true, false, false, "tcp :443 filtered"},
		{"udp open (data)", "udp", 53, false, false, true, true, "udp :53 open"},
		{"udp closed (refused)", "udp", 53, true, false, false, true, "udp :53 closed"},
		{"udp no response (silence)", "udp", 53, false, true, false, false, "udp :53 no response"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := classifyDest(c.proto, c.port, c.refused, c.timedOut, c.gotDt)
			if got.OK != c.wantOK || got.Note != c.wantNote {
				t.Errorf("classifyDest(%q,%d,ref=%v,to=%v,data=%v) = {OK:%v Note:%q}; want {OK:%v Note:%q}",
					c.proto, c.port, c.refused, c.timedOut, c.gotDt, got.OK, got.Note, c.wantOK, c.wantNote)
			}
		})
	}
}
