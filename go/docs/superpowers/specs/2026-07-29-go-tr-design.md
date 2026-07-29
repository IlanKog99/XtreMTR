# Go-TR — design spec

A continuous-traceroute desktop app for Windows: the live per-hop loss/latency table
WinMTR gives you, rebuilt in **Go + Wails v2** with a **Svelte** frontend. It is a full-parity
port of the existing PySide6 app **XtreMTR** (`../XtreMTR`), same features, same behaviour,
different stack.

- Date: 2026-07-29
- Ports: `/home/ilank/XtreMTR` (PySide6). Read that app for exact behaviour where this spec is silent.
- Reviewed feasibility artifact: Wails v2.13.0 cross-compiles to a Windows `.exe` from headless
  Linux, `CGO_ENABLED=0`, no webkit, `-tags desktop,production`. `go run` needs only the Go
  toolchain + the WebView2 runtime (default on Win10/11).

## Goals

Feature parity with XtreMTR, then stop. No new features (no sparklines, no charts, no tabs, no
telemetry). The point is: same tool, runnable with `go run` and no compiled `.exe`.

## Hard constraints

- **Runs via `go run -tags desktop,production .` only.** Never compiled to a distributable
  `.exe`, never `wails build`, never the `wails` CLI. The frontend is pre-built to
  `frontend/dist` here and embedded with `//go:embed all:frontend/dist`, so the user only ever
  runs Go.
- **Windows is the target.** Only `internal/probe/probe_windows.go` may contain
  Windows-specific code.
- **No administrator rights.** Probing goes through `iphlpapi.dll`'s `IcmpSendEcho` with a
  per-hop TTL. Never raw sockets.
- **No CGO.** The Windows target is pure Go (`go-webview2`). `CGO_ENABLED=0` for the Windows
  build. This is what lets `go run` work with no C compiler.
- **IPv4 only.**
- **Dependencies:** `github.com/wailsapp/wails/v2` and `golang.org/x/sys/windows`. Everything
  else is the Go standard library. Frontend: Svelte + Vite (dev/build only — not a runtime dep).
- **The app must build and its logic must test on Linux.** `probe_windows.go` is behind a
  `//go:build windows` tag; `probe_other.go` (`//go:build !windows`) returns an error when a
  probe is attempted. Engine logic is tested on Linux by injecting a fake `Prober`. The full
  Windows binary is verified here by cross-compiling: `GOOS=windows CGO_ENABLED=0 go build
  -tags desktop,production .`.
- **Everything lives in the project folder.** `settings.json` and `themes/*.json` sit beside
  the source. Nothing is written to `%APPDATA%`; nothing is read from outside the folder. With
  `go run` the anchor is the **project directory** (the folder you run `go run` in), resolved
  once at startup — not `os.Executable()`, which points at a temp build dir under `go run`.
- **Data lives in data files, not Go.** Settings in `settings.json`, themes in
  `themes/*.json`, both `encoding/json`. The Svelte side reads the same shapes.
- Interval range 0.1–2.0 s. Out-of-range values are **clamped, never rejected**.
- Layout keys: `full-bleed` (default), `boxed-card`, `sidebar`.
- Export format keys: `csv` (default), `html`, `json`, `text`.
- Theme colour keys: 14, all required (a missing key falls back to the default theme).
- **Colour that carries meaning is not themeable.** Loss severity and the trend triangle come
  from a fixed `SEMANTIC` palette (one set per light/dark variant), never from a theme file.
  `.json` themes own chrome; they do not own meaning.

## Architecture

```
Go-TR/
  go.mod
  main.go                     wails.Run(), //go:embed all:frontend/dist, wires App
  app.go                      App struct: bound methods JS calls + `hops` event emitter
  internal/
    probe/
      probe.go                Prober interface, Reply type, status constants
      probe_windows.go        //go:build windows  — IcmpSendEcho via x/sys/windows
      probe_other.go          //go:build !windows — returns ErrWindowsOnly
    engine/
      engine.go               probe sweep goroutines, snapshot, pause/resume/stop
      hopstats.go             HopStats: sent/recv/loss/last/avg/best/worst + trend
    export/
      export.go               COLUMNS, row(), csv/html/json/text renderers
    settings/
      settings.go             load/save settings.json, ranges, clamping
    theme/
      theme.go                load themes/*.json, REQUIRED_KEYS, fixed SEMANTIC
  themes/                     adwaita-dark.json (default), adwaita-light, nord, dracula,
                              catppuccin-mocha, solarized-dark
  settings.json               written on exit — NOT shipped, created on first close
  frontend/
    package.json, vite.config.js, svelte.config.js
    src/                      Svelte components + stores
    dist/                     PRE-BUILT static bundle, embedded (shipped in the zip)
  README.md
  CLAUDE.md
```

**Two processes of thought, one binary:** Go owns probing, stats, export rendering, settings and
theme files. Svelte owns the entire visual surface. They talk over Wails: JS calls bound Go
methods; Go pushes a `hops` snapshot event on a timer.

## Backend

### internal/probe

Traceroute primitive. One probe = one `IcmpSendEcho` to the destination with a chosen TTL; the
router that replies (or the destination) is the hop.

```go
type Reply struct {
    Addr   string   // responder IPv4, "" on timeout
    RTTms  float64  // round-trip ms
    Status uint32   // IP_SUCCESS / IP_TTL_EXPIRED_TRANSIT / IP_REQ_TIMED_OUT / ...
    OK     bool     // a router or the destination answered
    Final  bool     // Status == IP_SUCCESS: this TTL reached the destination
}

type Prober interface {
    Probe(dst [4]byte, ttl int, payload []byte, timeout time.Duration) Reply
    Close() error
}
```

`probe_windows.go`: `IcmpCreateFile` → handle; `IcmpSendEcho(handle, dst, payload, options{Ttl},
replyBuf, timeout)`; parse `ICMP_ECHO_REPLY` (`Address`, `Status`, `RoundTripTime`). Status codes:
`IP_SUCCESS=0` (Final), `IP_TTL_EXPIRED_TRANSIT=11013` (intermediate hop — normal for a good
traceroute), `IP_REQ_TIMED_OUT=11010` (loss). All via `golang.org/x/sys/windows` + `syscall`;
no cgo. `probe_other.go`: `Probe` returns a `Reply` marked as an error/`ErrWindowsOnly` so the
app imports and runs on Linux and only fails when a real probe is attempted.

The engine depends on the **interface**, so Linux tests inject a scripted fake.

### internal/engine

Ports `XtreMTR/xtremtr/engine.py`. Owns the sweep.

- **HopStats** (`hopstats.go`): `TTL`, `IP`, `Label` (host or IP), `Sent`, `Recv`, `Last`, `Avg`,
  `Best`, `Worst`, `LossPct` (derived), and the trend fields `trend`, `refLoss`, `refAt`.
  `record(reply)` updates counters and RTT aggregates, then samples the trend **last**.
- **Trend detector** — ported exactly, do not redesign:
  ```
  TREND_EVERY = 5           // sample every 5 probes
  TREND_MIN   = 0.2         // percentage points
  sampleTrend():
      delta = lossPct - refLoss
      floor = max(TREND_MIN, 100.0/sent)
      trend = 0 if abs(delta) < floor else (1 if delta>0 else -1)
      refLoss = lossPct; refAt = sent
  ```
  Called at the **end** of `record()` (after the recv increment) so a clean hop never grows an
  arrow. `trend` is `+1` loss rising (red ▲), `-1` falling (green ▼), `0` steady (nothing).
- **Sweep model:** on `Start(target)`, resolve `target` to an IPv4 (DNS if the setting is on),
  allocate hops for `ttl = 1..maxHops`. A ticker paced to the interval fires a sweep; each sweep
  fans out one goroutine per **active** TTL (1..finalTTL), each doing one `Probe` with its TTL
  and per-hop timeout, then `record`s into its own `HopStats`. `finalTTL` is the smallest TTL
  whose reply is `Final`; TTLs beyond it are inactive. A `sync.Mutex` on the engine guards the
  hop slice: probes lock to update their hop, the snapshotter locks to deep-copy.
- **Snapshot / events:** a second ticker (~150 ms, matching XtreMTR's poll) deep-copies the hop
  slice and the app emits it as the `hops` event. Frontend re-renders from the snapshot.
- **Pause / resume / stop:** `Pause` sets an atomic flag; the sweep ticker skips sending while
  paused but keeps all stats (counters continue from where they were). `Resume` clears it.
  `Stop` cancels the engine `context`, goroutines exit, and the next `Start` begins from zero.
- **DNS:** when `resolveDNS` is on, `net.LookupAddr` each new hop IP in the background; `Label`
  is the hostname once resolved, the IP until then, `IP` unresolved hops show a dimmed label.
- Timeout longer than interval: a silent hop paces at the timeout, not the interval (same as
  XtreMTR; Preferences warns when the two conflict).

### internal/export

Ports `export.py`. `COLUMNS` (TTL, Host, Loss%, Sent, Recv, Last, Avg, Best, Worst), `row(hop)`
producing the canonical string cells (shared by Copy row / Copy table / every format), and
`ToCSV / ToHTML / ToJSON / ToText(target, hops)`. `ToText` is aligned columns (Copy table). The
display dash `—` is a display artifact only; exported data uses the raw values.

### internal/settings

`settings.json` beside the project, `encoding/json`. Fields + ranges (clamped, never rejected):

| Setting | Range | Default |
|---|---|---|
| interval_s | 0.1 – 2.0 | 1.0 |
| max_hops | 1 – 64 | 30 |
| packet_size | 32 – 1472 | 64 |
| timeout_ms | 100 – 5000 | 1000 |
| resolve_dns | bool | true |
| theme | key | adwaita-dark |
| layout | key | full-bleed |
| export_format | key | csv |
| window geometry | — | remembered |

A settings file that cannot be written (read-only folder) is silently ignored — every setting
and the geometry reset to default next launch, no dialog. Never ships in the zip.

### internal/theme

`themes/*.json`: 14 required colour keys (the XtreMTR set: `window`, `text`, `text_dim`,
`accent`, `accent_text`, `surface`, `border`, `header`, `row`, `row_alt`, `selection`, plus the
rest — mirror `XtreMTR/xtremtr/theme.py:REQUIRED_KEYS` exactly). Missing key → fall back to the
default theme's value. **SEMANTIC** is a fixed Go constant, two sets:

```
dark:  warn #e5a50a  bad #ff8a80  good #4ade80
light: warn #8f5d00  bad #c01c28  good #15803d
```

`warn`/`bad` colour the loss number by severity (warn ≥1%, bad ≥50%); `bad`/`good` colour the
trend triangle by direction. A theme declares whether it is light or dark so the right SEMANTIC
set is chosen. These never come from a theme file.

## Frontend (Svelte)

Single-window app. A Svelte store holds `{hops, settings, theme, running, paused, selection}`.
`runtime.EventsOn("hops", ...)` updates `hops`; the table is reactive off the store. Bound Go
methods are called through the Wails-generated JS bindings.

Components:
- **App** — layout shell; applies theme as CSS custom properties on `:root`, switches layout
  class (`full-bleed` / `boxed-card` / `sidebar`).
- **Toolbar** — target input (Enter starts), Start/Stop, **Pause/Continue** (amber while
  probing, blue while held — colour by state, no label-reading needed), and the **split Export
  control**: a wide Export segment + a small arrow rectangle at its right edge; the arrow opens
  the format menu; a right-click on Export opens the same menu.
- **HopTable** — the grid. Loss% cell shows the severity-coloured number and, beside it, the
  **trend triangle** — a CSS/SVG glyph (red ▲ rising, green ▼ falling, nothing steady), coloured
  from SEMANTIC, independent of the number's colour so a recovering 90%-loss hop shows a green
  triangle next to a red number. Row selection highlights with `accent`; on a selected row the
  triangle and text take `accent_text` so they stay legible. Click empty space or press Escape
  to deselect. Ctrl+C copies the selected hop's IP.
- **ContextMenu** — custom HTML menu on right-click (the webview's native menu is off): Copy IP,
  Copy hostname, Copy row, Copy table, **Set as destination** (retargets at that hop's IP; if a
  trace is running it restarts on the new address). Clipboard via
  `runtime.ClipboardSetText`.
- **Preferences** — the settings above; live-applies theme and layout; warns when timeout >
  interval.

Trend rendering is the one place this port is *simpler* than XtreMTR: an inline SVG/Unicode
triangle in the DOM replaces the whole Qt `QPixmap` + delegate + device-pixel-ratio gutter saga.

## Wails wiring

`App` struct (`app.go`) holds the engine and the Wails `context.Context` (from `OnStartup`).
Bound methods (all callable from JS):

```
Start(target string) error
Stop()
Pause() / Resume() / IsPaused() bool
SetTarget(ip string) error          // Set-as-destination; restarts if running
Export(format string) (string, error)   // returns rendered text; JS saves via a dialog
CopyTable() string
GetSettings() Settings / SaveSettings(Settings) error
ListThemes() []ThemeMeta / GetTheme(key) Theme
```

Events: Go emits `hops` (snapshot) on the ~150 ms ticker; may emit `error` for probe failures
(e.g. probing on non-Windows, unresolvable target). Export uses the Wails save-file dialog.

## Data flow

JS `Start(target)` → engine resolves + allocates hops + starts sweep and snapshot tickers →
every ~150 ms Go emits `hops` → store updates → table re-renders. Selection, context menu and
clipboard are JS-side; export/copy rendering is Go-side for byte-identical output across CSV /
JSON / Copy row / Copy table.

## Error handling

- Non-Windows probe → `ErrWindowsOnly`, surfaced once as an `error` event, app stays up.
- Unresolvable target → `error` event, no sweep starts.
- Unwritable `settings.json` → silently skipped (documented, not a dialog).
- Missing theme key → default-theme fallback (no crash).

## Testing

Go's own `go test ./...`, table-driven — the idiomatic equivalent of XtreMTR's "plain assert +
`__main__` runner" rule. **Deviation noted:** we use `testing`, not a hand-rolled assert
runner, because that is the native Go idiom and the reviewers expect it.

- `internal/engine` — HopStats aggregates, loss%, and the **trend detector** (drive real
  `record()` calls with a scripted fake `Prober`; assert arrow direction and the clean-hop /
  steady / floor cases). Pause keeps counters; Stop resets.
- `internal/export` — every format against a fixed hop fixture; `row()` shared-cell identity.
- `internal/settings` — clamping at each bound, JSON round-trip, unwritable path is a no-op.
- `internal/theme` — load, 14-key requirement, missing-key fallback, SEMANTIC is fixed.
- `internal/probe` — `probe_other.go` returns `ErrWindowsOnly`; the Windows path is verified by
  cross-compilation, not executed on Linux.
- **Build gate:** `GOOS=windows CGO_ENABLED=0 go build -tags desktop,production .` must succeed
  on the Linux dev box (this is the "does the real Windows binary compile" check).
- Frontend: keep component logic thin; visual correctness is verified with the
  perception-first-design / frontend-design skills, not unit tests.

## Deliverable & running

A **zip** the user SFTPs to Windows. Contains the Go module, the pre-built `frontend/dist`, the
themes, and the README — but **not** `settings.json`, `node_modules`, or `frontend/dist` staleness.

Prereqs on the Windows box: **Go 1.21+** and the **WebView2 runtime** (already on every
Win10/11). No Node, no gcc, no wails CLI, no `.exe`.

Run:
```
cd Go-TR
go run -tags desktop,production .
```

## Non-goals

Nothing beyond XtreMTR parity. No IPv6, no packet-loss graphs, no export scheduling, no
auto-update, no installer, no `.exe` target, no macOS/Linux GUI (the app cross-compiles for
Windows and its logic tests on Linux, but the GUI ships for Windows only).
