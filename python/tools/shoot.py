"""Render every theme x layout combination to shots/ so the interface can be
reviewed on a machine with no display.

Run: QT_QPA_PLATFORM=offscreen python3 tools/shoot.py
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from xtremtr.engine import HopStats, TraceEngine  # noqa: E402
from xtremtr.settings import LAYOUTS, Settings  # noqa: E402
from xtremtr.theme import discover  # noqa: E402
from xtremtr.window import MainWindow  # noqa: E402


def sample_hops():
    """A representative trace: a clean first hop, a silent hop, a lossy hop,
    and the destination - so every colour rule appears in every screenshot."""
    rows = []

    a = HopStats(ttl=1)
    for _ in range(120):
        a.record(1.2, "192.168.1.1")
    a.host = "router.lan"
    rows.append(a)

    # A hop that was dropping heavily and has recovered: green falling triangle.
    b = HopStats(ttl=2)
    for i in range(120):
        b.record(8.4 + (i % 5) * 0.3 if i >= 100 else None,
                 "10.64.0.1" if i >= 100 else None)
    b.host = "core1.isp.net"
    rows.append(b)

    c = HopStats(ttl=3)
    for _ in range(120):
        c.record(None, None)
    rows.append(c)

    # A hop that has just started dropping: red rising triangle.
    d = HopStats(ttl=4)
    for i in range(120):
        d.record(31.0 + (i % 9) if i < 100 else None, "72.14.200.1" if i < 100 else None)
    d.host = "edge.transit.net"
    rows.append(d)

    e = HopStats(ttl=5)
    for i in range(120):
        e.record(14.0 + (i % 3) * 0.4, "8.8.8.8")
    e.host = "dns.google"
    rows.append(e)
    return rows


def main() -> int:
    app = QApplication([])
    out_dir = Path(__file__).resolve().parent.parent / "shots"
    out_dir.mkdir(exist_ok=True)

    engine = TraceEngine(
        probe_fn=lambda ip, ttl, t, s: None,
        resolve_fn=lambda ip: None,
        lookup_fn=lambda h: "8.8.8.8",
    )

    count = 0
    for theme_key in sorted(discover()):
        for layout in LAYOUTS:
            settings = Settings(theme=theme_key, layout=layout)
            window = MainWindow(settings, engine)
            window.settings_path = out_dir / "throwaway.ini"
            window.resize(1000, 560)
            window.target_entry.setText("8.8.8.8")
            window.table.set_hops(sample_hops(), "8.8.8.8")
            window.status_label.setText("Running · 600 sent · 02:00")
            # Pause is disabled until a trace runs, and these shots only depict one -
            # so enable it by hand, or every screenshot shows it greyed out and the
            # state colours never appear for review.
            window.pause_button.setEnabled(True)
            # The shots depict a running trace, so the dot must show the
            # running state too - status_label alone would leave it grey.
            window.status_dot.setProperty("running", True)
            window._restyle(window.status_dot)
            app.processEvents()
            path = out_dir / f"{theme_key}--{layout}.png"
            window.grab().save(str(path))
            window.close()
            count += 1
            print(f"wrote {path.relative_to(path.parent.parent)}")

    (out_dir / "throwaway.ini").unlink(missing_ok=True)
    print(f"\n{count} screenshots in {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
