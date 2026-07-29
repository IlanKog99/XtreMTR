//go:build !windows

package probe

// New reports that real probing needs Windows.
func New() (Prober, error) { return nil, ErrWindowsOnly }
