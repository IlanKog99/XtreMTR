# XtreMTR

A continuous traceroute tool for Windows — the live per-hop loss and latency table
[WinMTR](http://www.winmtr.net/) gives you, rebuilt with an interface worth looking at.
It probes through `iphlpapi.dll`'s `IcmpSendEcho` with a per-hop TTL, so it needs **no
administrator rights** and opens no raw socket.

The same tool exists in **two independent editions** — pick the stack you'd rather run:

| Edition | Stack | Folder | Best if you… |
|---|---|---|---|
| **XtreMTR** | Python + PySide6 / Qt | [`python/`](python/) | have Python and want to double-click and go |
| **Go-TR** | Go + Wails + Svelte | [`go/`](go/) | have the Go toolchain and prefer a native WebView2 window |

Same features on both sides: live loss/latency table with directional trend triangles,
Pause/Stop, six themes, three layouts, right-click copy, CSV/HTML/JSON/text export, and a
settings file kept beside the code so the whole thing travels on a USB stick.

## Quick start

**Python edition** — needs Python 3.10+:

```bash
cd python
pip install -r requirements.txt
python -m xtremtr
```

**Go edition** — needs Go 1.25+ (WebView2 ships with Windows 10/11):

```bash
cd go
go run -tags desktop,production .
```

Full details, keyboard shortcuts, settings reference, and development notes live in each
edition's own README: [`python/README.md`](python/README.md) and [`go/README.md`](go/README.md).

## About the two names

Both names say the same thing twice over. **XtreMTR** — *extremely* good traceroute, and
*extra* on `mtr`: an extra layer of design on top of the plain tool. **Go-TR** — a traceroute
that *goes* somewhere, written in **Go**.

## License

[MIT](LICENSE) © 2026 Ilan Kogan
