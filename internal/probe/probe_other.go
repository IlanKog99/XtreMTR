//go:build !windows

package probe

import "time"

// noopProber lets tests inject a fake Prober on non-Windows dev machines; the
// real New always errors here.
type noopProber struct{}

func (noopProber) Probe(dst [4]byte, ttl, payloadSize int, timeout time.Duration) Reply {
	return Reply{}
}

func (noopProber) Close() error { return nil }

// New reports that real probing needs Windows.
func New() (Prober, error) { return nil, ErrWindowsOnly }
