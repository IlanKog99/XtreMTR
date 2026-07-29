"""Shared helpers for Qt tests. Not a test module itself."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from .engine import HopStats  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def _hops():
    a = HopStats(ttl=1)
    a.record(1.0, "192.168.1.1")
    a.record(3.0, "192.168.1.1")
    a.host = "router.lan"
    b = HopStats(ttl=2)          # silent hop, 100% loss
    b.record(None, None)
    c = HopStats(ttl=3)          # partial loss, 25%
    for rtt in (10.0, 20.0, 30.0, None):
        c.record(rtt, "8.8.8.8" if rtt else None)
    c.host = "dns.google"
    return [a, b, c]
