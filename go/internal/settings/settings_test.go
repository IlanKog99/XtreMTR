package settings

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDefaults(t *testing.T) {
	d := Defaults()
	want := Settings{
		Interval:      1.0,
		MaxHops:       30,
		PacketSize:    64,
		TimeoutMs:     1000,
		ResolveDNS:    true,
		Protocol:      "icmp",
		Port:          443,
		Theme:         "adwaita-dark",
		Layout:        "full-bleed",
		DefaultFormat: "csv",
		Window:        Window{Width: 900, Height: 600, X: -1, Y: -1},
	}
	if d != want {
		t.Fatalf("Defaults() = %+v, want %+v", d, want)
	}
}

func TestClampEachBound(t *testing.T) {
	cases := []struct {
		name string
		in   Settings
		want Settings
	}{
		{
			name: "interval too high",
			in:   withInterval(5.0),
			want: withInterval(2.0),
		},
		{
			name: "interval too low",
			in:   withInterval(0),
			want: withInterval(0.1),
		},
		{
			name: "max hops too high",
			in:   withMaxHops(999),
			want: withMaxHops(64),
		},
		{
			name: "max hops too low",
			in:   withMaxHops(0),
			want: withMaxHops(1),
		},
		{
			name: "packet size too high",
			in:   withPacketSize(9999),
			want: withPacketSize(1472),
		},
		{
			name: "packet size too low",
			in:   withPacketSize(1),
			want: withPacketSize(32),
		},
		{
			name: "timeout too high",
			in:   withTimeoutMs(99999),
			want: withTimeoutMs(5000),
		},
		{
			name: "timeout too low",
			in:   withTimeoutMs(0),
			want: withTimeoutMs(100),
		},
		{
			name: "port too high",
			in:   withPort(99999),
			want: withPort(65535),
		},
		{
			name: "port unset defaults to 443",
			in:   withPort(0),
			want: withPort(443),
		},
		{
			name: "port too low (but nonzero) clamps to 1",
			in:   withPort(-5),
			want: withPort(1),
		},
		{
			name: "junk protocol falls back to icmp",
			in:   withProtocol("garbage"),
			want: withProtocol("icmp"),
		},
		{
			name: "tcp protocol kept",
			in:   withProtocol("tcp"),
			want: withProtocol("tcp"),
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := c.in.Clamped()
			if got != c.want {
				t.Errorf("Clamped() = %+v, want %+v", got, c.want)
			}
		})
	}
}

func withInterval(v float64) Settings {
	s := Defaults()
	s.Interval = v
	return s
}

func withMaxHops(v int) Settings {
	s := Defaults()
	s.MaxHops = v
	return s
}

func withPacketSize(v int) Settings {
	s := Defaults()
	s.PacketSize = v
	return s
}

func withTimeoutMs(v int) Settings {
	s := Defaults()
	s.TimeoutMs = v
	return s
}

func withPort(v int) Settings {
	s := Defaults()
	s.Port = v
	return s
}

func withProtocol(v string) Settings {
	s := Defaults()
	s.Protocol = v
	return s
}

func TestRoundTrip(t *testing.T) {
	dir := t.TempDir()
	s := Defaults()
	s.Theme = "adwaita-light"
	s.Layout = "sidebar"
	s.DefaultFormat = "json"
	s.Window = Window{Width: 1024, Height: 768, X: 10, Y: 20}

	if err := s.Save(dir); err != nil {
		t.Fatalf("Save() error = %v", err)
	}

	got := Load(dir)
	if got != s {
		t.Fatalf("Load() = %+v, want %+v", got, s)
	}
}

func TestLoadMissingReturnsDefaults(t *testing.T) {
	dir := t.TempDir()
	got := Load(dir)
	if got != Defaults() {
		t.Fatalf("Load() = %+v, want Defaults()", got)
	}
}

func TestLoadCorruptReturnsDefaults(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "settings.json"), []byte("{"), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}
	got := Load(dir)
	if got != Defaults() {
		t.Fatalf("Load() = %+v, want Defaults()", got)
	}
}

func TestInvalidLayoutFormatCoerced(t *testing.T) {
	dir := t.TempDir()
	raw := `{
		"Interval": 1.0,
		"MaxHops": 30,
		"PacketSize": 64,
		"TimeoutMs": 1000,
		"ResolveDNS": true,
		"Theme": "adwaita-dark",
		"Layout": "not-a-real-layout",
		"DefaultFormat": "yaml",
		"Window": {"Width": 900, "Height": 600, "X": -1, "Y": -1}
	}`
	if err := os.WriteFile(filepath.Join(dir, "settings.json"), []byte(raw), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}
	got := Load(dir)
	if got.Layout != "full-bleed" {
		t.Errorf("Layout = %q, want %q", got.Layout, "full-bleed")
	}
	if got.DefaultFormat != "csv" {
		t.Errorf("DefaultFormat = %q, want %q", got.DefaultFormat, "csv")
	}
}

func TestSaveUnwritableIsSilent(t *testing.T) {
	dir := t.TempDir()
	blocked := filepath.Join(dir, "blocked")
	if err := os.WriteFile(blocked, []byte("not a directory"), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}
	// blocked is a file, not a directory, so writing blocked/settings.json must fail.
	s := Defaults()
	if err := s.Save(blocked); err != nil {
		t.Fatalf("Save() error = %v, want nil (silent)", err)
	}
}
