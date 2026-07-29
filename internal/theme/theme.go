// Package theme loads gotr's JSON themes and exposes a fixed semantic
// palette that colour that carries meaning (loss severity, trend) always
// uses, independent of any theme file.
package theme

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
)

// RequiredKeys are the 14 colour keys every theme must resolve after the
// fallback merge.
var RequiredKeys = []string{
	"window_bg", "view_bg", "headerbar_bg", "raised_bg", "alt_row", "border",
	"text", "text_dim", "accent", "accent_hover", "accent_text",
	"destructive", "warning", "success",
}

// DefaultKey is the theme used both as gotr's default and as the fallback
// source for colour keys missing from another theme.
const DefaultKey = "adwaita-dark"

// Theme is one loaded theme: Key is the filename stem, Colors holds all 14
// RequiredKeys after the fallback merge.
type Theme struct {
	Key, Name, Variant string
	Colors             map[string]string
}

// themeFile is the on-disk JSON shape.
type themeFile struct {
	Name    string            `json:"name"`
	Variant string            `json:"variant"`
	Colors  map[string]string `json:"colors"`
}

// Semantic returns the fixed colours for loss severity and trend, chosen by
// variant only. Themes never override these, even if their own "warning" or
// "success" colours differ.
func (t Theme) Semantic() map[string]string {
	if t.Variant == "light" {
		return map[string]string{"warn": "#8f5d00", "bad": "#c01c28", "good": "#15803d"}
	}
	return map[string]string{"warn": "#e5a50a", "bad": "#ff8a80", "good": "#4ade80"}
}

// Discover reads dir/*.json into a map keyed by filename stem. Files that
// fail to parse or lack a name/colors are skipped; Discover never panics.
// Any colour key missing from a theme is filled from DefaultKey's value.
func Discover(dir string) map[string]Theme {
	result := make(map[string]Theme)

	entries, err := os.ReadDir(dir)
	if err != nil {
		return result
	}

	raw := make(map[string]themeFile)
	for _, e := range entries {
		if e.IsDir() || !strings.HasSuffix(e.Name(), ".json") {
			continue
		}
		data, err := os.ReadFile(filepath.Join(dir, e.Name()))
		if err != nil {
			continue
		}
		var tf themeFile
		if err := json.Unmarshal(data, &tf); err != nil {
			continue
		}
		if tf.Name == "" || tf.Colors == nil {
			continue
		}
		key := strings.TrimSuffix(e.Name(), ".json")
		raw[key] = tf
	}

	defaultColors := raw[DefaultKey].Colors

	for key, tf := range raw {
		colors := make(map[string]string, len(RequiredKeys))
		for k, v := range defaultColors {
			colors[k] = v
		}
		for k, v := range tf.Colors {
			colors[k] = v
		}
		result[key] = Theme{Key: key, Name: tf.Name, Variant: tf.Variant, Colors: colors}
	}

	return result
}
