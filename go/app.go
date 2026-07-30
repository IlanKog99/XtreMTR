// app.go is thin Wails glue: it wires the tested internal packages to the
// JS-callable bindings and emits the periodic "hops" snapshot event. All real
// logic lives in internal/*; this file only marshals and dispatches.
package main

import (
	"context"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"gotr/internal/engine"
	"gotr/internal/export"
	"gotr/internal/netutil"
	"gotr/internal/probe"
	"gotr/internal/settings"
	"gotr/internal/theme"

	"github.com/wailsapp/wails/v2/pkg/runtime"
)

// snapshotInterval is how often a running trace pushes a "hops" event.
const snapshotInterval = 150 * time.Millisecond

// App is the single bound object exposed to JS as window.go.main.App.
type App struct {
	ctx      context.Context
	dir      string
	eng      *engine.Engine
	prober   probe.Prober
	probeErr error

	mu     sync.Mutex
	set    settings.Settings
	target string
	stop   chan struct{} // closes to kill the snapshot ticker; nil when idle
}

func NewApp() *App { return &App{} }

// startup stores the emit ctx, loads settings from the working dir, and builds
// the engine. probe.New fails off Windows; the error is kept and surfaced on the
// first Start rather than crashing the app.
func (a *App) startup(ctx context.Context) {
	a.ctx = ctx
	a.dir, _ = os.Getwd()
	a.set = settings.Load(a.dir)
	a.prober, a.probeErr = probe.New()
	// Resolve is always injected; the engine only calls it when cfg.ResolveDNS.
	a.eng = engine.New(a.prober, netutil.Resolve)
	if w := a.set.Window; w.Width > 0 && w.Height > 0 {
		runtime.WindowSetSize(ctx, w.Width, w.Height)
	}
	if w := a.set.Window; w.X >= 0 && w.Y >= 0 {
		runtime.WindowSetPosition(ctx, w.X, w.Y)
	}
}

// beforeClose captures the live window geometry into settings while the window
// still exists. OnShutdown fires after the HWND is destroyed (0,0,0,0), so this
// must run as OnBeforeClose. Returning false lets the close proceed.
func (a *App) beforeClose(ctx context.Context) (prevent bool) {
	w, h := runtime.WindowGetSize(ctx)
	x, y := runtime.WindowGetPosition(ctx)
	a.mu.Lock()
	a.set.Window = settings.Window{Width: w, Height: h, X: x, Y: y}
	saved, dir := a.set, a.dir
	a.mu.Unlock()
	_ = saved.Save(dir)
	return false
}

// Start resolves target to an IPv4 destination and launches the sweep plus the
// snapshot ticker. Any failure is emitted as an "error" event and returned.
func (a *App) Start(target string) error {
	if a.probeErr != nil {
		runtime.EventsEmit(a.ctx, "error", a.probeErr.Error())
		return a.probeErr
	}
	dst, err := resolve4(target)
	if err != nil {
		runtime.EventsEmit(a.ctx, "error", err.Error())
		return err
	}
	// Engine-start and ticker-start are atomic under a.mu so a concurrent Stop
	// (SetTarget does Stop->Start on its own goroutine) can't land between them
	// and leave the ticker emitting on a stopped engine.
	a.mu.Lock()
	a.target = target
	if err := a.eng.Start(dst, configFrom(a.set)); err != nil {
		a.mu.Unlock()
		runtime.EventsEmit(a.ctx, "error", err.Error())
		return err
	}
	a.startTicker() // caller already holds a.mu
	a.mu.Unlock()
	return nil
}

// Stop halts the sweep and the ticker, then emits one final snapshot so the UI
// keeps the last table.
func (a *App) Stop() {
	a.mu.Lock()
	if a.stop != nil {
		close(a.stop)
		a.stop = nil
	}
	a.eng.Stop()
	a.mu.Unlock()
	runtime.EventsEmit(a.ctx, "hops", a.snapshotPayload())
}

func (a *App) Pause()         { a.eng.Pause() }
func (a *App) Resume()        { a.eng.Resume() }
func (a *App) IsPaused() bool { return a.eng.IsPaused() }

// SetTarget mirrors XtreMTR's _set_destination: adopt ip as the destination,
// restarting the sweep in place when one is already running. Blocked while paused
// (defence in depth behind the disabled UI) so a paused run keeps its destination.
func (a *App) SetTarget(ip string) error {
	if a.eng.IsPaused() {
		return nil
	}
	if a.eng.IsRunning() {
		a.Stop()
		return a.Start(ip)
	}
	a.mu.Lock()
	a.target = ip
	a.mu.Unlock()
	return nil
}

// ExportDialog serializes the current table, prompts for a path, writes it, and
// returns the saved path ("" if the user cancelled).
func (a *App) ExportDialog(format string) (string, error) {
	ext, ok := export.Extensions[format]
	if !ok {
		return "", fmt.Errorf("unknown export format: %q", format)
	}
	a.mu.Lock()
	target := a.target
	a.mu.Unlock()
	data, err := export.Serialize(format, target, a.eng.Snapshot())
	if err != nil {
		return "", err
	}
	path, err := runtime.SaveFileDialog(a.ctx, runtime.SaveDialogOptions{
		DefaultFilename: "gotr-" + safe(target) + "." + ext,
		Filters: []runtime.FileFilter{{
			DisplayName: export.FormatLabels[format],
			Pattern:     "*." + ext,
		}},
	})
	if err != nil || path == "" {
		return "", err
	}
	if err := os.WriteFile(path, []byte(data), 0o644); err != nil {
		return "", err
	}
	return path, nil
}

// RenderTable returns the current table serialized in format, for the clipboard.
func (a *App) RenderTable(format string) (string, error) {
	a.mu.Lock()
	target := a.target
	a.mu.Unlock()
	return export.Serialize(format, target, a.eng.Snapshot())
}

// CopyToClipboard puts text on the system clipboard.
func (a *App) CopyToClipboard(text string) error {
	return runtime.ClipboardSetText(a.ctx, text)
}

// GetSettings returns the live settings.
func (a *App) GetSettings() settings.Settings {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.set
}

// SaveSettings clamps, stores live, and persists s. The engine reads the new
// probe values on its next Start.
func (a *App) SaveSettings(s settings.Settings) error {
	a.mu.Lock()
	a.set = s.Clamped()
	saved, dir := a.set, a.dir
	a.mu.Unlock()
	return saved.Save(dir)
}

// ThemeMeta is the summary the theme picker lists.
type ThemeMeta struct {
	Key     string `json:"key"`
	Name    string `json:"name"`
	Variant string `json:"variant"`
}

// ListThemes returns every discovered theme's metadata, sorted by key.
func (a *App) ListThemes() []ThemeMeta {
	found := theme.Discover(a.themesDir())
	metas := make([]ThemeMeta, 0, len(found))
	for _, t := range found {
		metas = append(metas, ThemeMeta{Key: t.Key, Name: t.Name, Variant: t.Variant})
	}
	sort.Slice(metas, func(i, j int) bool { return metas[i].Key < metas[j].Key })
	return metas
}

// GetTheme returns key's colours, semantic palette and variant, falling back to
// the default theme when key is unknown.
func (a *App) GetTheme(key string) map[string]any {
	found := theme.Discover(a.themesDir())
	t, ok := found[key]
	if !ok {
		if t, ok = found[theme.DefaultKey]; !ok {
			return nil
		}
	}
	return map[string]any{
		"colors":   t.Colors,
		"semantic": t.Semantic(),
		"variant":  t.Variant,
	}
}

func (a *App) themesDir() string { return filepath.Join(a.dir, "themes") }

// startTicker spawns the snapshot loop. The caller must hold a.mu; it is a
// no-op if a ticker is already running.
func (a *App) startTicker() {
	if a.stop != nil {
		return
	}
	stop := make(chan struct{})
	a.stop = stop

	go func() {
		t := time.NewTicker(snapshotInterval)
		defer t.Stop()
		for {
			select {
			case <-stop:
				return
			case <-t.C:
				// Re-check so a just-closed stop wins the race and we never
				// emit after Stop.
				select {
				case <-stop:
					return
				default:
					runtime.EventsEmit(a.ctx, "hops", a.snapshotPayload())
				}
			}
		}
	}()
}

// hopView is one hop in the "hops" event, shaped for the frontend. *float64
// times marshal to null when nil; trend is -1/0/+1.
type hopView struct {
	TTL     int      `json:"ttl"`
	IP      string   `json:"ip"`
	Host    string   `json:"host"`
	Label   string   `json:"label"`
	Note    string   `json:"note"`    // unreachable reason, or "no response" on the placeholder
	Pending bool     `json:"pending"` // the destination placeholder row (ttl 0): render dashes, no stats
	LossPct float64  `json:"loss_pct"`
	Sent    int      `json:"sent"`
	Recv    int      `json:"recv"`
	Last    *float64 `json:"last"`
	Avg     *float64 `json:"avg"`
	Best    *float64 `json:"best"`
	Worst   *float64 `json:"worst"`
	Trend   int      `json:"trend"`
}

// hopsPayload is the full "hops" event: the destination plus every hop.
type hopsPayload struct {
	Target string    `json:"target"`
	Hops   []hopView `json:"hops"`
}

func (a *App) snapshotPayload() hopsPayload {
	a.mu.Lock()
	target := a.target
	a.mu.Unlock()
	return buildPayload(target, a.eng.Snapshot())
}

// buildPayload is the pure transform from engine stats to the event shape.
func buildPayload(target string, hops []engine.HopStats) hopsPayload {
	views := make([]hopView, len(hops))
	for i, h := range hops {
		views[i] = hopView{
			TTL:     h.TTL,
			IP:      h.IP,
			Host:    h.Host,
			Label:   h.Label(),
			Note:    h.Note,
			// Only the no-data placeholder (ttl 0, never probed) renders dashes; a
			// tcp/udp destination row is ttl 0 too but carries real Sent/rtt.
			Pending: h.TTL == 0 && h.Sent == 0,
			LossPct: h.LossPct(),
			Sent:    h.Sent,
			Recv:    h.Recv,
			Last:    h.Last,
			Avg:     h.Avg(),
			Best:    h.Best,
			Worst:   h.Worst,
			Trend:   h.Trend(),
		}
	}
	return hopsPayload{Target: target, Hops: views}
}

// configFrom converts stored settings (seconds, milliseconds) to an engine.Config.
func configFrom(s settings.Settings) engine.Config {
	return engine.Config{
		Interval:   time.Duration(s.Interval * float64(time.Second)),
		MaxHops:    s.MaxHops,
		PacketSize: s.PacketSize,
		Timeout:    time.Duration(s.TimeoutMs) * time.Millisecond,
		ResolveDNS: s.ResolveDNS,
		Protocol:   s.Protocol,
		Port:       s.Port,
	}
}

// resolve4 resolves target to its first IPv4 address as a 4-byte destination.
func resolve4(target string) ([4]byte, error) {
	addr, err := net.ResolveIPAddr("ip4", target)
	if err != nil {
		return [4]byte{}, err
	}
	ip4 := addr.IP.To4()
	if ip4 == nil {
		return [4]byte{}, fmt.Errorf("no IPv4 address for %q", target)
	}
	return [4]byte{ip4[0], ip4[1], ip4[2], ip4[3]}, nil
}

// safe makes target usable in a filename by replacing ":" (IPv6/port).
func safe(target string) string { return strings.ReplaceAll(target, ":", "_") }
