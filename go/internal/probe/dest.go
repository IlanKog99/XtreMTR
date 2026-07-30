// dest.go probes the TRACE TARGET itself on a chosen TCP/UDP port with a plain
// no-admin socket (no raw socket, no IcmpSendEcho). Per-hop discovery still runs
// over ICMP; this only reclassifies the DESTINATION row's reachability/latency
// for tcp/udp mode. `net` is cross-platform and CGO-free, so this file carries no
// build tag and its classifier is unit-tested off the network on Linux.
package probe

import (
	"errors"
	"fmt"
	"net"
	"strconv"
	"syscall"
	"time"
)

// DestReply is the outcome of one destination probe. OK == "reached": we got a
// definitive answer from the host (open OR closed), which counts as a received
// reply with a real RTT. "filtered"/"no response" are misses (loss), no RTT.
type DestReply struct {
	OK    bool
	RTTms float64
	Note  string // "tcp :443 open", "udp :53 no response", ...
}

// classifyDest maps the socket outcome to (OK, Note). Pure and network-free so
// the tcp/udp open/closed/filtered decision is unit-tested without sockets;
// ProbeDest fills RTTms afterwards on the OK (reached) cases.
//
//   - tcp: refused → closed(reached); any other error (timedOut) → filtered(miss);
//     no error → open(reached).
//   - udp: data read → open(reached); ICMP port-unreachable (refused) →
//     closed(reached); silence (timedOut) → no response(miss).
func classifyDest(proto string, port int, refused, timedOut, gotData bool) DestReply {
	switch proto {
	case "tcp":
		switch {
		case refused:
			return DestReply{OK: true, Note: note(proto, port, "closed")}
		case timedOut:
			return DestReply{OK: false, Note: note(proto, port, "filtered")}
		default:
			return DestReply{OK: true, Note: note(proto, port, "open")}
		}
	case "udp":
		switch {
		case gotData:
			return DestReply{OK: true, Note: note(proto, port, "open")}
		case refused:
			return DestReply{OK: true, Note: note(proto, port, "closed")}
		default:
			return DestReply{OK: false, Note: note(proto, port, "no response")}
		}
	default:
		return DestReply{OK: false}
	}
}

// note builds the exact user-visible label, e.g. "tcp :443 open".
func note(proto string, port int, state string) string {
	return fmt.Sprintf("%s :%d %s", proto, port, state)
}

// ProbeDest probes target:port once via proto ("tcp"|"udp"). No admin, no raw
// socket. On the reached (OK) cases RTTms is the socket round-trip in ms.
func ProbeDest(target string, port int, proto string, timeout time.Duration) DestReply {
	addr := net.JoinHostPort(target, strconv.Itoa(port))

	if proto == "tcp" {
		start := time.Now()
		conn, err := net.DialTimeout("tcp", addr, timeout)
		elapsed := msSince(start)
		if err == nil {
			conn.Close()
		}
		r := classifyDest("tcp", port, isRefused(err), err != nil, false)
		if r.OK {
			r.RTTms = elapsed
		}
		return r
	}

	// udp: dial (cheap, no handshake), write one byte, wait for a reply. A read
	// error that is connection-refused is the router's ICMP port-unreachable
	// surfaced by the kernel; a deadline is silence.
	conn, err := net.DialTimeout("udp", addr, timeout)
	if err != nil {
		return classifyDest("udp", port, false, true, false)
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(timeout))
	start := time.Now()
	conn.Write([]byte{0})
	_, rerr := conn.Read(make([]byte, 1))
	elapsed := msSince(start)
	r := classifyDest("udp", port, udpRefused(rerr), rerr != nil, rerr == nil)
	if r.OK {
		r.RTTms = elapsed
	}
	return r
}

func msSince(t time.Time) float64 { return float64(time.Since(t).Microseconds()) / 1000.0 }

// isRefused reports whether err is ECONNREFUSED (a TCP RST on connect).
// syscall.ECONNREFUSED is defined on Windows too, so this stays cross-platform.
func isRefused(err error) bool {
	return err != nil && errors.Is(err, syscall.ECONNREFUSED)
}

// udpRefused reports whether a UDP read error means the port is closed. A closed
// port's ICMP port-unreachable surfaces as ECONNREFUSED on Linux but as
// ECONNRESET on Windows (the default SIO_UDP_CONNRESET behaviour) — Windows is
// the deploy target, so both must count as "closed".
func udpRefused(err error) bool {
	return err != nil && (errors.Is(err, syscall.ECONNREFUSED) || errors.Is(err, syscall.ECONNRESET))
}
