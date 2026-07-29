//go:build !windows

package probe

import (
	"errors"
	"runtime"
	"testing"
)

func TestNewErrsOnNonWindows(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("windows has a real prober")
	}
	p, err := New()
	if !errors.Is(err, ErrWindowsOnly) {
		t.Fatalf("New() err = %v, want ErrWindowsOnly", err)
	}
	if p != nil {
		t.Fatalf("New() prober = %v, want nil", p)
	}
}
