// Package probe is the Windows-only ICMP echo primitive: one probe at a fixed
// TTL via iphlpapi's IcmpSendEcho (no raw socket, no admin). The engine sits on
// top of the Prober interface; non-Windows builds get a no-op so tests can run.
package probe

import (
	"errors"
	"time"
)

// ICMP echo reply status codes (iphlpapi IP_STATUS).
const (
	IP_SUCCESS             = 0
	IP_REQ_TIMED_OUT       = 11010
	IP_TTL_EXPIRED_TRANSIT = 11013
)

// Reply is the outcome of a single TTL-limited probe.
type Reply struct {
	Addr  string  // responder IPv4 "a.b.c.d", "" on timeout
	RTTms float64 // round-trip time in milliseconds
	OK    bool    // a router or destination answered
	Final bool    // Status == IP_SUCCESS: reached destination
}

// Prober sends probes at a chosen TTL and owns the underlying ICMP handle.
type Prober interface {
	Probe(dst [4]byte, ttl, payloadSize int, timeout time.Duration) Reply
	Close() error
}

// ErrWindowsOnly is returned by New on any non-Windows platform.
var ErrWindowsOnly = errors.New("probe requires Windows")
