"""Preferences dialog tests. Run: QT_QPA_PLATFORM=offscreen python3 -m xtremtr.test_prefs [filter]"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from .test_engine import run_tests  # noqa: E402


def _app():
    return QApplication.instance() or QApplication([])


def _prefs(**kw):
    from .prefs import PreferencesDialog
    from .settings import Settings
    _app()
    return PreferencesDialog(Settings(**kw) if kw else Settings())


def test_prefs_shows_the_current_settings():
    d = _prefs(interval=0.5, max_hops=20, packet_size=128, timeout_ms=800,
               resolve_dns=False, theme="nord", layout="sidebar", default_format="html")
    assert d.interval.value() == 0.5
    assert d.max_hops.value() == 20
    assert d.packet_size.value() == 128
    assert d.timeout.value() == 800
    assert d.resolve_dns.isChecked() is False
    assert d.theme_combo.currentData() == "nord"
    assert d.layout_combo.currentData() == "sidebar"
    assert d.format_combo.currentData() == "html"
    d.close()


def test_prefs_interval_honours_the_clamp_range():
    from .settings import CLAMPS
    d = _prefs()
    lo, hi = CLAMPS["interval"]
    assert d.interval.minimum() == lo
    assert d.interval.maximum() == hi
    d.interval.setValue(5.0)          # above the maximum
    assert d.interval.value() == hi
    d.close()


def test_prefs_writes_through_every_probe_field():
    d = _prefs()
    d.interval.setValue(0.3)
    d.max_hops.setValue(12)
    d.packet_size.setValue(256)
    d.timeout.setValue(1800)
    d.resolve_dns.setChecked(False)
    assert d.settings.interval == 0.3
    assert d.settings.max_hops == 12
    assert d.settings.packet_size == 256
    assert d.settings.timeout_ms == 1800
    assert d.settings.resolve_dns is False
    d.close()


def test_prefs_emits_theme_and_layout_changes():
    d = _prefs()
    themes, layouts = [], []
    d.theme_changed.connect(themes.append)
    d.layout_changed.connect(layouts.append)
    d.theme_combo.setCurrentIndex(d.theme_combo.findData("dracula"))
    d.layout_combo.setCurrentIndex(d.layout_combo.findData("boxed-card"))
    assert themes == ["dracula"], themes
    assert layouts == ["boxed-card"], layouts
    assert d.settings.theme == "dracula"
    assert d.settings.layout == "boxed-card"
    d.close()


def test_prefs_lists_every_theme_and_layout_and_format():
    from .settings import FORMATS, LAYOUTS
    from .theme import discover
    d = _prefs()
    themes = {d.theme_combo.itemData(i) for i in range(d.theme_combo.count())}
    assert themes == set(discover()), themes
    layouts = [d.layout_combo.itemData(i) for i in range(d.layout_combo.count())]
    assert layouts == list(LAYOUTS), layouts
    formats = [d.format_combo.itemData(i) for i in range(d.format_combo.count())]
    assert formats == list(FORMATS), formats
    d.close()


def test_prefs_warns_when_timeout_exceeds_the_interval():
    d = _prefs(interval=0.1, timeout_ms=1000)
    assert d.timeout_hint.isVisible() or d.timeout_hint.text(), "no hint shown"
    assert "interval" in d.timeout_hint.text().lower(), d.timeout_hint.text()
    d.interval.setValue(2.0)
    assert d.timeout_hint.text() == "", d.timeout_hint.text()
    d.close()


def test_prefs_renders_in_every_theme():
    from .theme import build_qss, discover
    for key, theme in discover().items():
        d = _prefs(theme=key)
        d.setStyleSheet(build_qss(theme))
        d.resize(460, 380)
        pixmap = d.grab()
        assert pixmap.width() == 460, key
        d.close()


def test_prefs_writes_through_the_default_export_format():
    d = _prefs(default_format="csv")
    d.format_combo.setCurrentIndex(d.format_combo.findData("json"))
    assert d.settings.default_format == "json"
    d.format_combo.setCurrentIndex(d.format_combo.findData("html"))
    assert d.settings.default_format == "html"
    d.close()


def test_prefs_resolve_dns_label_reads_resolve_dns():
    d = _prefs()
    assert d.resolve_dns.text() == "Resolve DNS", d.resolve_dns.text()
    d.close()


def test_prefs_offers_save_and_cancel_not_close():
    from PySide6.QtWidgets import QDialogButtonBox
    d = _prefs()
    box = d.findChild(QDialogButtonBox)
    assert box.button(QDialogButtonBox.Save) is not None, "Save button missing"
    assert box.button(QDialogButtonBox.Cancel) is not None, "Cancel button missing"
    assert box.button(QDialogButtonBox.Close) is None, "Close button should be gone"
    d.close()


def test_prefs_save_keeps_the_edits():
    d = _prefs(interval=1.0, theme="adwaita-dark")
    d.interval.setValue(0.4)
    d.theme_combo.setCurrentIndex(d.theme_combo.findData("nord"))
    d.accept()   # Save
    assert d.settings.interval == 0.4, d.settings.interval
    assert d.settings.theme == "nord", d.settings.theme


def test_prefs_cancel_reverts_edits_and_the_live_preview():
    d = _prefs(interval=1.0, theme="adwaita-dark", layout="full-bleed")
    themes, layouts = [], []
    d.theme_changed.connect(themes.append)
    d.layout_changed.connect(layouts.append)

    d.interval.setValue(0.4)
    d.theme_combo.setCurrentIndex(d.theme_combo.findData("nord"))
    d.layout_combo.setCurrentIndex(d.layout_combo.findData("sidebar"))
    # Edits are live until Cancel - that is what has to be rolled back.
    assert d.settings.interval == 0.4
    assert d.settings.theme == "nord"
    assert d.settings.layout == "sidebar"

    d.reject()   # Cancel

    assert d.settings.interval == 1.0, d.settings.interval
    assert d.settings.theme == "adwaita-dark", d.settings.theme
    assert d.settings.layout == "full-bleed", d.settings.layout
    # The window is told to re-apply the originals, undoing the live preview.
    assert themes[-1] == "adwaita-dark", themes
    assert layouts[-1] == "full-bleed", layouts


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
