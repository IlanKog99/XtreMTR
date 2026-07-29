// Package netutil holds the tiny network side-effects the engine keeps out of
// itself so it stays pure and testable off Windows.
package netutil

import (
	"net"
	"strings"
)

// Resolve reverse-DNSes ip to its first hostname without the trailing dot, or
// "" on any error. Injected as the engine's resolver so the engine never
// touches the network directly.
func Resolve(ip string) string {
	names, err := net.LookupAddr(ip)
	if err != nil || len(names) == 0 {
		return ""
	}
	return strings.TrimSuffix(names[0], ".")
}
