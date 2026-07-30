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
	IP_SUCCESS               = 0
	IP_DEST_NET_UNREACHABLE  = 11002
	IP_DEST_HOST_UNREACHABLE = 11003
	IP_DEST_PROT_UNREACHABLE = 11004
	IP_DEST_PORT_UNREACHABLE = 11005
	IP_REQ_TIMED_OUT         = 11010
	IP_TTL_EXPIRED_TRANSIT   = 11013
)

// isDestUnreachable reports whether an IP_STATUS is an ICMP Destination
// Unreachable: the packet arrived at the target — or the last-hop device that
// owns it — and came back with an error. traceroute and mtr both treat this
// family as the final hop and stop there, so the target is listed instead of the
// trace halting at the last transit router that happened to answer.
func isDestUnreachable(status uint32) bool {
	switch status {
	case IP_DEST_NET_UNREACHABLE, IP_DEST_HOST_UNREACHABLE,
		IP_DEST_PROT_UNREACHABLE, IP_DEST_PORT_UNREACHABLE:
		return true
	}
	return false
}

// unreachableReason is the short label shown for an ICMP Destination Unreachable,
// so the user sees WHY a hop is a dead end (a router with no route vs the target's
// own firewall). Matches the Python port's strings verbatim.
func unreachableReason(status uint32) string {
	switch status {
	case IP_DEST_NET_UNREACHABLE:
		return "no route"
	case IP_DEST_HOST_UNREACHABLE:
		return "host unreachable"
	case IP_DEST_PROT_UNREACHABLE:
		return "protocol unreachable"
	case IP_DEST_PORT_UNREACHABLE:
		return "port unreachable"
	}
	return ""
}

// classify maps a raw IP_STATUS (with the responder address and RTT already read
// out of the reply buffer) to a Reply. addr is "" when the buffer carried no
// address; dest is the probed target, used only as the success fallback so a
// zero-address echo reply still reports an IP (parity with probe.py's
// `from_ip or dest_ip`). Pure and platform-independent, so the
// reach/transit/loss decision is unit-tested off Windows.
//
// An unreachable is a *response* (OK, with an address and reason) but never Final:
// the engine ends the trace at any unreachable (like traceroute stops on !H), and
// separately checks the responder's address to decide whether that final hop is the
// real target (echo/unreachable from the target) or a mid-path dead-end.
func classify(status uint32, addr, dest string, rtt float64) Reply {
	switch {
	case status == IP_SUCCESS:
		if addr == "" {
			addr = dest
		}
		return Reply{Addr: addr, RTTms: rtt, OK: true, Final: true}
	case isDestUnreachable(status) && addr != "":
		return Reply{Addr: addr, RTTms: rtt, OK: true, Reason: unreachableReason(status)}
	case status == IP_TTL_EXPIRED_TRANSIT && addr != "":
		return Reply{Addr: addr, RTTms: rtt, OK: true, Final: false}
	default:
		return Reply{OK: false}
	}
}

// Reply is the outcome of a single TTL-limited probe.
type Reply struct {
	Addr   string  // responder IPv4 "a.b.c.d", "" on timeout
	RTTms  float64 // round-trip time in milliseconds
	OK     bool    // a router or destination answered
	Final  bool    // Status == IP_SUCCESS: a clean echo reply from the destination
	Reason string  // ICMP unreachable reason ("no route", ...); "" otherwise
}

// Prober sends probes at a chosen TTL and owns the underlying ICMP handle.
type Prober interface {
	Probe(dst [4]byte, ttl, payloadSize int, timeout time.Duration) Reply
	Close() error
}

// ErrWindowsOnly is returned by New on any non-Windows platform.
var ErrWindowsOnly = errors.New("probe requires Windows")
