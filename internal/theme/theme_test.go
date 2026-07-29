package theme

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDiscoverFindsSix(t *testing.T) {
	got := Discover("../../themes")
	if len(got) != 6 {
		t.Fatalf("Discover() found %d themes, want 6: %+v", len(got), got)
	}
}

func TestRequiredKeysPresent(t *testing.T) {
	themes := Discover("../../themes")
	for key, th := range themes {
		for _, rk := range RequiredKeys {
			if _, ok := th.Colors[rk]; !ok {
				t.Errorf("theme %q missing required key %q after fallback merge", key, rk)
			}
		}
	}
}

func TestSemanticFixedByVariant(t *testing.T) {
	themes := Discover("../../themes")

	dark, ok := themes["dracula"]
	if !ok {
		t.Fatalf("expected theme %q to be discovered", "dracula")
	}
	if dark.Variant != "dark" {
		t.Fatalf("dracula variant = %q, want %q", dark.Variant, "dark")
	}
	wantDark := map[string]string{"warn": "#e5a50a", "bad": "#ff8a80", "good": "#4ade80"}
	if got := dark.Semantic(); !mapsEqual(got, wantDark) {
		t.Errorf("dark Semantic() = %+v, want %+v", got, wantDark)
	}
	// Semantic must ignore the theme's own warning/success colours.
	if dark.Semantic()["warn"] == dark.Colors["warning"] {
		t.Errorf("dark Semantic()[warn] should not equal theme's own warning colour %q", dark.Colors["warning"])
	}

	light, ok := themes["adwaita-light"]
	if !ok {
		t.Fatalf("expected theme %q to be discovered", "adwaita-light")
	}
	if light.Variant != "light" {
		t.Fatalf("adwaita-light variant = %q, want %q", light.Variant, "light")
	}
	wantLight := map[string]string{"warn": "#8f5d00", "bad": "#c01c28", "good": "#15803d"}
	if got := light.Semantic(); !mapsEqual(got, wantLight) {
		t.Errorf("light Semantic() = %+v, want %+v", got, wantLight)
	}
}

func TestMissingKeyFallsBack(t *testing.T) {
	dir := t.TempDir()

	// The default theme, used as the fallback source.
	defaultJSON := `{"name":"Adwaita Dark","variant":"dark","colors":{
		"window_bg":"#242424","view_bg":"#1e1e1e","headerbar_bg":"#303030","raised_bg":"#2a2a2a",
		"alt_row":"#262626","border":"#3d3d3d","text":"#ffffff","text_dim":"#b0b0b0",
		"accent":"#1c71d8","accent_hover":"#3584e4","accent_text":"#ffffff",
		"destructive":"#e8626b","warning":"#d5b209","success":"#33d17a"}}`
	if err := os.WriteFile(filepath.Join(dir, DefaultKey+".json"), []byte(defaultJSON), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}

	// A theme missing "border" entirely.
	partialJSON := `{"name":"Partial","variant":"dark","colors":{
		"window_bg":"#000000","view_bg":"#000000","headerbar_bg":"#000000","raised_bg":"#000000",
		"alt_row":"#000000","text":"#ffffff","text_dim":"#b0b0b0",
		"accent":"#1c71d8","accent_hover":"#3584e4","accent_text":"#ffffff",
		"destructive":"#e8626b","warning":"#d5b209","success":"#33d17a"}}`
	if err := os.WriteFile(filepath.Join(dir, "partial.json"), []byte(partialJSON), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}

	themes := Discover(dir)
	partial, ok := themes["partial"]
	if !ok {
		t.Fatalf("expected theme %q to be discovered", "partial")
	}
	if got := partial.Colors["border"]; got != "#3d3d3d" {
		t.Errorf("partial theme border = %q, want fallback %q", got, "#3d3d3d")
	}
}

func TestMalformedSkipped(t *testing.T) {
	dir := t.TempDir()

	if err := os.WriteFile(filepath.Join(dir, "bad.json"), []byte("{"), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}
	goodJSON := `{"name":"Good","variant":"dark","colors":{
		"window_bg":"#000000","view_bg":"#000000","headerbar_bg":"#000000","raised_bg":"#000000",
		"alt_row":"#000000","border":"#111111","text":"#ffffff","text_dim":"#b0b0b0",
		"accent":"#1c71d8","accent_hover":"#3584e4","accent_text":"#ffffff",
		"destructive":"#e8626b","warning":"#d5b209","success":"#33d17a"}}`
	if err := os.WriteFile(filepath.Join(dir, "good.json"), []byte(goodJSON), 0o644); err != nil {
		t.Fatalf("setup WriteFile error = %v", err)
	}

	themes := Discover(dir)
	if _, ok := themes["bad"]; ok {
		t.Errorf("Discover() should skip malformed bad.json")
	}
	if _, ok := themes["good"]; !ok {
		t.Errorf("Discover() should still load good.json alongside a malformed file")
	}
	if len(themes) != 1 {
		t.Errorf("Discover() len = %d, want 1", len(themes))
	}
}

func mapsEqual(a, b map[string]string) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}
