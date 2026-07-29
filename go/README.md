# Go-TR

A continuous traceroute tool for Windows — the live per-hop loss and latency table
WinMTR gives you — built with **Go + Wails** and a **Svelte** UI. It is a full port of
[XtreMTR](../python) (PySide6): same features, different stack.

## Requirements

- Windows 10 or 11 (the **WebView2 runtime** ships with both by default)
- **Go 1.25 or newer** ([go.dev/dl](https://go.dev/dl/))

That is all. No Node, no C compiler, no `wails` CLI, and you never build a `.exe`. The Svelte
UI is pre-built and embedded, so the whole app runs straight from source.

No administrator rights are needed: Go-TR probes through `iphlpapi.dll`'s `IcmpSendEcho` with a
per-hop TTL rather than opening a raw socket.

## Running

Unzip the folder, then from a terminal **inside** it:

```
cd Go-TR
go run -tags desktop,production .
```

`-tags desktop,production` is required — it tells Wails to serve the **embedded** UI instead of
looking for a live dev server. Run it from inside `Go-TR` (that is where `go.mod` lives);
`go run ./Go-TR` from the parent folder will not work.

To launch with **no console window**, double-click **`Go-TR.vbs`** (or point a shortcut at it via
`wscript.exe`) — it runs the `go run` above hidden. `go run` itself is a console program, so
starting it any other way flashes a shell window even though the app is GUI-only.

Type a hostname or IP address and press **Start**.

**Pause** holds the trace without resetting anything — counters keep their values and continue
from where they were. It is amber while probes are flowing and blue while held, so the state is
visible without reading the label. **Stop** ends the run: starting again begins from zero.

## Reading the table

A small triangle beside the Loss% figure says which way that hop is heading — **red ▲** for
loss climbing, **green ▼** for loss falling, nothing at all while it is steady. Every few probes
the percentage is compared with what it was, and the triangle points whichever way it moved.

The colour of the *number* always means how bad the loss is (amber from 1%, red from 50%); the
colour of the *triangle* always means which way it is moving. They are deliberately separate: a
hop at 90% loss that is recovering shows a green triangle next to a red number, and never reads
as healthy just because it is improving.

**Those colours do not change with the theme.** A theme picks the window, the table and the
accent; it does not get to repaint what the numbers mean. There are two fixed sets — one for
dark themes, one for light — and only because a colour legible on a near-black table is not
legible on a white one.

## Copying and exporting

- Select a row and press **Ctrl+C** to copy just that hop's IP address
- Right-click a row for Copy IP, Copy hostname, Copy row, Copy table, Set as destination
- **Set as destination** retargets at that hop's IP; if a trace is already running it restarts
  on the new address
- Click empty space or press **Escape** to clear the selection
- **Export** writes your default format; the **▾** beside it — or a right-click on Export — picks
  CSV, HTML, JSON or plain text for one export only

## Themes and layouts

Six themes ship: Adwaita Dark (default), Adwaita Light, Nord, Dracula, Catppuccin Mocha and
Solarized Dark. Three layouts: full-bleed table (default), boxed card, and settings sidebar.
Both switch live from Preferences (the ⚙ button).

To add a theme, drop a `.json` file into `themes\` and it appears in the picker. Copy any file
already there as a starting point — all fourteen colour keys are required (missing ones fall
back to Adwaita Dark).

## Settings

Configuration lives in `settings.json`, written beside the code in the folder you run from —
Go-TR writes nothing outside its own folder, so the whole thing moves on a USB stick.
Everything in the file is also reachable from **⚙ Preferences**.

| Setting | Range | Default |
|---|---|---|
| Ping interval | 0.1 – 2.0 s | 1.0 s |
| Max hops | 1 – 64 | 30 |
| Packet size | 32 – 1472 bytes | 64 |
| Timeout | 100 – 5000 ms | 1000 ms |
| Resolve DNS | on / off | on |

Out-of-range values are clamped, never rejected. A timeout longer than the interval means a
silent hop paces at the timeout, not the interval — Preferences says so when the two conflict.
If the folder is read-only, settings and window geometry are simply not saved (no error).

## What's in the folder

```
Go-TR/
  main.go            wails.Run + //go:embed of the built UI
  app.go             the bound methods JS calls + the live "hops" event
  go.mod  go.sum     wails/v2 + golang.org/x/sys, everything else stdlib
  internal/
    probe/           iphlpapi IcmpSendEcho — the only Windows-specific code
    engine/          probe-sweep workers, per-hop stats, the trend detector
    export/          csv / html / json / text renderers
    settings/        settings.json reader + clamping
    theme/           theme loader + the fixed semantic palette
    netutil/         reverse-DNS helper
  themes/            six .json themes
  frontend/          the Svelte UI (dist/ is the embedded, pre-built bundle)
  settings.json      written on close — not shipped, created on first run
```

## Development

The backend logic tests need no network and no Windows:

```
go test ./...                                                   # everything
go test -race ./internal/engine/                                # the concurrency core
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -tags desktop,production .   # the Windows binary compiles
```

`internal/probe/probe_windows.go` is the only Windows-specific file — it is behind a build tag
and returns an error off Windows, so the rest builds and tests anywhere.

The UI is Svelte. If you change anything under `frontend/src/`, rebuild the embedded bundle:

```
cd frontend && npm install && npm run build
```

`frontend/dist/` is committed on purpose — it is what `//go:embed` bakes in, so `go run` works
with no npm step on the target machine.
