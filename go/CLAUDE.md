# Go-TR

A continuous-traceroute desktop app for Windows — a WinMTR replacement — built with **Go +
Wails v2** and a **Svelte** frontend. It is a full-parity port of [XtreMTR](../XtreMTR) (PySide6).

Global working style, the agent pipeline and parallelism rules live in `../CLAUDE.md`; this file
holds what is specific to Go-TR, and where the two disagree this one wins.

## Skills & review pipeline (both ports)

All of these are active by default — invoke the relevant ones at the start of a task:
`/ponytail:ponytail`, `/caveman:caveman`, `/caveman:cavecrew`, `/i-have-adhd:i-have-adhd`,
`/superpowers:test-driven-development`, `/superpowers:subagent-driven-development`,
`/superpowers:dispatching-parallel-agents`, `/superpowers:verification-before-completion`,
`/frontend-design:frontend-design`, `/impeccable`, `/ui-ux-pro-max`, `/design`.

The review pipeline (in `../CLAUDE.md`) runs **every** review and audit pass over the diff, as
parallel subagents: `/caveman:caveman-review`, `/ponytail:ponytail-review`,
`/ponytail:ponytail-audit`, `/code-review`. **A change that touches both the Go and the Python
port gets a full review set per port** — one set over the Go diff, another over the Python diff —
never review one and assume parity. Fix Critical/Important + accepted ponytail cuts, re-review,
then close out with `/superpowers:verification-before-completion` (Go: `go test ./...`, `-race`,
`go vet`, the Windows cross-build, and a read-back screenshot; Python: `test_all` + an offscreen
`QWidget.grab()`).

Parity-critical core logic (engine latch, snapshot math, probe classification) is fixed inline in
BOTH ports by the controller, not fanned out, so a subagent can't let the two drift; the
independent UI work is what gets dispatched to parallel per-port agents.

- Spec: `docs/superpowers/specs/2026-07-29-go-tr-design.md`
- Plan: `docs/superpowers/plans/2026-07-29-go-tr.md`
- Progress ledger: `.superpowers/sdd/2026-07-29-go-tr/progress.md` (git-ignored; **read this first
  after any compaction or resume** — tasks marked complete there are done, do not redo them)

## Hard constraints

- **Runs via `go run -tags desktop,production .` only.** Never `wails build`, never the `wails`
  CLI, never a shipped `.exe`. The Svelte UI is pre-built to `frontend/dist` and embedded with
  `//go:embed all:frontend/dist`. The `-tags desktop,production` is mandatory — without it Wails
  looks for a live vite dev server instead of the embedded assets.
- **Windows is the target.** Only `internal/probe/probe_windows.go` holds Windows-specific code;
  it is behind `//go:build windows` and `probe_other.go` returns `ErrWindowsOnly` off Windows, so
  everything builds and its logic tests on Linux.
- **No CGO.** The Windows target is pure Go (`go-webview2`); build with `CGO_ENABLED=0`. This is
  what lets `go run` work with no C compiler. Verify on the Linux box with:
  `GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -tags desktop,production .`
- **No administrator rights.** Probing is `iphlpapi.dll` `IcmpSendEcho` with a per-hop TTL. Never
  raw sockets. **IPv4 only.**
- **Dependencies:** `github.com/wailsapp/wails/v2` + `golang.org/x/sys` + the Go standard library.
  Nothing else. (go.mod's `go` directive is 1.25 — a wails dependency's floor.)
- **Everything in the folder.** `settings.json` and `themes/*.json` sit beside the code; the
  anchor is `os.Getwd()` (run from the `Go-TR` folder), **not** `os.Executable()` — that is a temp
  path under `go run`. Nothing is written outside the folder.
- **Data in data files.** Settings and themes are JSON (`encoding/json`).
- Interval range 0.1–2.0 s; all numeric settings **clamped, never rejected** (interval
  `[0.1,2.0]`, max_hops `[1,64]`, packet_size `[32,1472]`, timeout_ms `[100,5000]`).
- Layout keys: `full-bleed` (default), `boxed-card`, `sidebar`. Export keys: `csv` (default),
  `html`, `json`, `text`.
- 14 theme colour keys, all required (`internal/theme/theme.go:RequiredKeys`); a missing key falls
  back to the default theme.
- **Colour that carries meaning is not themeable.** Loss severity and the trend triangle come from
  `theme.Theme.Semantic()` — one fixed set per light/dark variant — never from a theme file. A
  `.json` theme owns chrome; it does not own meaning.

## Geometry lifecycle gotcha

Window geometry is saved in **`OnBeforeClose`**, not `OnShutdown`. Wails v2 runs `OnShutdown`
*after* the window handle is destroyed, so `WindowGetSize/Position` return `0,0,0,0` there. On
startup `WindowSetSize` + `WindowSetPosition` restore it (position guarded by `X>=0 && Y>=0`,
so the `-1` default centres).

## Development

Backend logic needs no network and no Windows:

```
go test ./...                                                  # everything
go test -race ./internal/engine/                               # the concurrency core
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -tags desktop,production .   # the Windows binary compiles
```

Tests are Go's own `testing`, table-driven — the idiomatic equivalent of the repo-wide
"assert + `__main__`" rule; this is the one deliberate deviation from `../CLAUDE.md`.

The UI is Svelte. After any change under `frontend/src/`, rebuild the embedded bundle
(`cd frontend && npm install && npm run build`). `frontend/dist/` is committed on purpose — it is
what `go:embed` bakes in, so `go run` needs no npm on the target.

**Seeing the UI headless.** The Wails runtime only exists in the running Windows binary, so the
GUI cannot render on the Linux dev box directly. To screenshot it: serve `frontend/dist` over
HTTP (`python3 -m http.server -d frontend/dist`; `file://` fails — Chrome blocks ES-module CORS),
open a copy of `index.html` with a `<script>` that stubs `window.go.main.App.*` and
`window.runtime.EventsOn` (fire a sample `hops` payload), then
`google-chrome --headless=new --screenshot=out.png --window-size=1000,700 <url>` and read the PNG.

## Shipping

`settings.json` must never ship (it carries this machine's window geometry and theme). The dev
transfer zip is built and validated like this:

```
cd /home/ilank
( cd Go-TR/frontend && npm ci && npm run build )     # ensure dist is fresh
rm -f Go-TR.zip
zip -r Go-TR.zip Go-TR \
  -x 'Go-TR/frontend/node_modules/*' -x 'Go-TR/settings.json' -x '*.exe'
sha256sum Go-TR.zip
```

`frontend/dist` **is** included (it is required for `go run`); `node_modules` is not (npm is never
run on the target). `.git` is kept so development can continue from the unzipped copy.
