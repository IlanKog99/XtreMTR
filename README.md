# XtreMTR

A continuous traceroute tool for Windows — the live per-hop loss and latency table
WinMTR gives you, with an interface built to look current.

## Requirements

- Windows
- Python 3.10 or newer
- `pip install -r requirements.txt` (PySide6; everything else is standard library)

No administrator rights are needed. XtreMTR probes through `iphlpapi.dll`'s
`IcmpSendEcho` with a per-hop TTL rather than opening a raw socket.

## Running

Double-click **`XtreMTR.pyw`** — no console window. Or from a terminal in this folder:

```
python -m xtremtr
```

Type a hostname or IP address, press Start.

If double-clicking `XtreMTR.pyw` does nothing at all, it runs without a console and has
swallowed the error: read `XtreMTR-error.log`, written next to the launcher, or run
`python -m xtremtr` to see it directly. The usual cause is a skipped
`pip install -r requirements.txt`.

**Pause** holds the trace without resetting anything — counters keep their values and
continue from where they were. It is amber while probes are flowing and blue while held, so
the state is visible without reading the label. Stop, by contrast, ends the run: starting
again begins from zero.

## Reading the table

A small triangle beside the Loss% figure says which way that hop is heading — **red ▲** for
loss climbing, **green ▼** for loss falling, nothing at all while it is steady. It follows the
figure you are watching: every few probes the percentage is compared with what it was, and the
triangle points whichever way it moved. A hop whose loss keeps shifting keeps showing an
arrow; one whose figure has stopped moving shows none.

The colour of the *number* always means how bad the loss is (amber from 1%, red from 50%),
and the colour of the *triangle* always means which way it is moving. They are deliberately
separate: a hop at 90% loss that is recovering shows a green triangle next to a red number,
and never reads as healthy just because it is improving.

**Those four colours do not change with the theme.** Amber is the same amber in Nord as in
Dracula, and red is the same red. A theme picks the window, the table and the accent; it does
not get to repaint what the numbers mean. There are two sets, one for dark themes and one for
light, and only because a colour legible on a near-black table is not legible on a white one.

## What's in the folder

Everything XtreMTR reads or writes is here. Nothing is installed, nothing lands in
`%APPDATA%`, and nothing is left behind if you delete the folder.

```
XtreMTR.pyw          double-click launcher (no console window)
requirements.txt     PySide6
xtremtr/
  __init__.py        name and version       probe.py      iphlpapi ICMP, the only Windows code
  __main__.py        entry point
  window.py          main window, layouts   engine.py     probe threads, per-hop stats
  hoptable.py        the table and its menu prefs.py      preferences dialog
  settings.py        settings.ini reader    export.py     csv / html / json / text
  theme.py           .theme loader          style.qss     the stylesheet
  themes/            six .theme files
  settings.ini       written on exit — not shipped, created on first close
  test_*.py          the test suite; delete them and the app still runs
tools/shoot.py       renders shots/ for interface review
```

## Settings

Configuration lives in `xtremtr\settings.ini`, beside the code — XtreMTR writes nothing
outside its own folder, so the whole thing moves on a USB stick. Everything in the file is
also reachable from **☰ → Preferences**.

Three consequences of keeping it in the folder, all deliberate:

- **Replacing the source folder replaces the settings.** Copy `settings.ini` aside first if
  you want to keep them.
- **The folder has to be writable.** Unpacked under `C:\Program Files`, or run from
  read-only media, every setting and the window geometry are discarded on close and each
  restart is factory-fresh — silently, because a settings file that cannot be written is not
  worth a dialog. Keep it somewhere like `Documents`.
- **One folder, one set of settings.** Two Windows users sharing the same copy share its
  theme, layout and geometry; last close wins. Give each user their own copy.

| Setting | Range | Default |
|---|---|---|
| Ping interval | 0.1 – 2.0 s | 1.0 s |
| Max hops | 1 – 64 | 30 |
| Packet size | 32 – 1472 bytes | 64 |
| Timeout | 100 – 5000 ms | 1000 ms |
| Resolve DNS | on / off | on |

A timeout longer than the interval means a silent hop paces at the timeout, not the
interval — Preferences says so when the two conflict.

## Copying and exporting

- Select a row and press **Ctrl+C** to copy just that hop's IP address
- Right-click a row for Copy IP, Copy hostname, Copy row, Copy table, Set as destination
- **Set as destination** retargets at that hop's IP: it fills the target box, and if a trace
  is already running it restarts on the new address. **Ctrl+Z** in the box puts back what
  you typed
- **⧉ Copy table** copies the whole table as aligned text
- **Export** writes your default format; the **▾** beside it — or a right-click on Export
  itself — picks CSV, HTML, JSON or plain text for one export only

## Themes and layouts

Six themes ship with XtreMTR: Adwaita Dark (default), Adwaita Light, Nord, Dracula,
Catppuccin Mocha and Solarized Dark. Three layouts: full-bleed table (default), boxed card,
and settings sidebar. Both switch live from Preferences.

To add a theme, drop a `.theme` file into `xtremtr\themes\` and it appears in the picker.
Copy any file already in there as a starting point — the format is INI, and all fourteen
colour keys are required (missing ones fall back to Adwaita Dark).

## Development

Tests need no network and no Windows:

```
QT_QPA_PLATFORM=offscreen python -m xtremtr.test_all                 # everything
python -m xtremtr.test_engine                                        # one module, e.g. logic
QT_QPA_PLATFORM=offscreen python -m xtremtr.test_window              # one module, e.g. interface
QT_QPA_PLATFORM=offscreen python tools/shoot.py                      # render shots/ for review
```

Logic modules (`test_engine`, `test_export`, `test_probe`, `test_theme`) need no display;
interface modules (`test_hoptable`, `test_main`, `test_prefs`, `test_window`) need
`QT_QPA_PLATFORM=offscreen`. `test_ui.py` is a shared helpers module, not a test file — it
has no tests of its own.

`xtremtr/probe.py` is the only Windows-specific module. It imports on any platform and
raises only when a probe is attempted, so the interface can be developed and screenshotted
on Linux.
