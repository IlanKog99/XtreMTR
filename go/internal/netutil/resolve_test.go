package netutil

import (
	"strings"
	"testing"
)

// Resolve must never panic and never return a trailing dot. 127.0.0.1 may or
// may not have a PTR record depending on the host, so accept either a name or "".
func TestResolveLocalhost(t *testing.T) {
	got := Resolve("127.0.0.1")
	if strings.HasSuffix(got, ".") {
		t.Errorf("Resolve kept trailing dot: %q", got)
	}
}

func TestResolveGarbage(t *testing.T) {
	if got := Resolve("not-an-ip"); got != "" {
		t.Errorf("Resolve(garbage) = %q, want \"\"", got)
	}
}
