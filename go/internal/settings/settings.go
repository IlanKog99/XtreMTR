// Package settings loads and saves gotr's JSON settings file, clamping
// numeric fields to sane ranges.
package settings

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// Window holds the main window geometry. X, Y of -1 means "let the OS/Wails
// center the window" (see T8).
type Window struct {
	Width, Height, X, Y int
}

// Settings is the full set of user-configurable app settings.
type Settings struct {
	Interval      float64
	MaxHops       int
	PacketSize    int
	TimeoutMs     int
	ResolveDNS    bool
	Protocol      string // "icmp" (default), "tcp", or "udp" for the destination probe
	Port          int    // destination port, only used for tcp/udp
	Theme         string
	Layout        string
	DefaultFormat string
	Window        Window
}

var validLayouts = map[string]bool{
	"full-bleed": true,
	"boxed-card": true,
	"sidebar":    true,
}

var validProtocols = map[string]bool{
	"icmp": true,
	"tcp":  true,
	"udp":  true,
}

var validFormats = map[string]bool{
	"csv":  true,
	"html": true,
	"json": true,
	"text": true,
}

const fileName = "settings.json"

// Defaults returns the built-in default settings.
func Defaults() Settings {
	return Settings{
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
}

func clamp[T int | float64](v, lo, hi T) T { return max(lo, min(v, hi)) }

// Clamped returns s with all numeric/enum fields clamped or coerced to
// valid ranges.
func (s Settings) Clamped() Settings {
	s.Interval = clamp(s.Interval, 0.1, 2.0)
	s.MaxHops = clamp(s.MaxHops, 1, 64)
	s.PacketSize = clamp(s.PacketSize, 32, 1472)
	s.TimeoutMs = clamp(s.TimeoutMs, 100, 5000)
	if !validProtocols[s.Protocol] {
		s.Protocol = "icmp"
	}
	if s.Port == 0 { // unset (missing from an old settings file) → default
		s.Port = 443
	}
	s.Port = clamp(s.Port, 1, 65535)
	if !validLayouts[s.Layout] {
		s.Layout = "full-bleed"
	}
	if !validFormats[s.DefaultFormat] {
		s.DefaultFormat = "csv"
	}
	return s
}

// Load reads dir/settings.json and returns the clamped settings. It never
// errors: a missing or corrupt file yields Defaults() instead.
func Load(dir string) Settings {
	data, err := os.ReadFile(filepath.Join(dir, fileName))
	if err != nil {
		return Defaults()
	}
	s := Defaults()
	if err := json.Unmarshal(data, &s); err != nil {
		return Defaults()
	}
	return s.Clamped()
}

// Save writes s to dir/settings.json. Any error (e.g. an unwritable dir) is
// swallowed and nil is returned, matching XtreMTR's behavior.
func (s Settings) Save(dir string) error {
	data, err := json.MarshalIndent(s, "", "  ")
	if err != nil {
		return nil
	}
	_ = os.WriteFile(filepath.Join(dir, fileName), data, 0o644)
	return nil
}
