"""Main window tests. Run: QT_QPA_PLATFORM=offscreen python3 -m xtremtr.test_window [filter]"""

import sys
import tempfile
from pathlib import Path

from .test_engine import run_tests
from .test_ui import _app, _hops

# closeEvent saves settings; keep the tests out of the real user config file.
_CONFIG = tempfile.TemporaryDirectory()


def _window(**kw):
    from .engine import TraceEngine
    from .probe import DestResult
    from .settings import Settings
    from .window import MainWindow
    _app()
    settings = Settings(**kw) if kw else Settings()
    engine = TraceEngine(
        probe_fn=lambda ip, ttl, t, s: None,
        resolve_fn=lambda ip: None,
        lookup_fn=lambda h: "9.9.9.9",
        preflight_fn=lambda: None,  # real preflight() requires Windows
        # A canned dest probe so a tcp/udp trace never opens a real socket in tests.
        dest_probe_fn=lambda target, port, proto, t: DestResult(True, 1.0,
                                                                f"{proto} :{port} open"),
    )
    window = MainWindow(settings, engine)
    window.settings_path = Path(_CONFIG.name) / "settings.ini"
    return window


def test_window_builds_in_every_layout():
    from .settings import LAYOUTS
    for layout in LAYOUTS:
        w = _window(layout=layout)
        w.resize(980, 620)
        pixmap = w.grab()
        assert pixmap.width() == 980 and pixmap.height() == 620, layout
        assert w.table is not None, layout
        w.close()


def test_window_switches_layout_without_losing_the_table():
    w = _window(layout="full-bleed")
    w.table.set_hops(_hops(), "8.8.8.8")
    w.apply_layout("boxed-card")
    assert w.table.model_.rowCount() == 3
    w.apply_layout("sidebar")
    assert w.table.model_.rowCount() == 3
    assert w.settings.layout == "sidebar"
    w.close()


def test_window_rejects_an_unknown_layout_key():
    w = _window()
    w.apply_layout("spiral")
    assert w.settings.layout == "full-bleed"
    w.close()


def test_window_applies_theme_colours_to_the_stylesheet():
    from PySide6.QtWidgets import QApplication
    from .theme import get
    w = _window()
    w.apply_theme("nord")
    qss = QApplication.instance().styleSheet()
    assert get("nord").colors["accent"] in qss, "nord accent missing from stylesheet"
    assert "$" not in qss
    assert w.settings.theme == "nord"
    w.close()


def test_window_apply_theme_does_not_overwrite_settings_theme_on_fallback():
    w = _window(theme="dracula")
    assert w.settings.theme == "dracula"
    w.apply_theme("does-not-exist")
    assert w.settings.theme == "dracula"
    w.close()


def test_window_theme_change_repaints_the_table():
    """Loss colour is semantic, so it does not follow the palette - but it does have
    to follow the light/dark split, which is what proves the repaint reached it."""
    from PySide6.QtCore import Qt
    from .theme import SEMANTIC
    w = _window()
    w.table.set_hops(_hops(), "8.8.8.8")

    def loss_colour():
        return w.table.model_.data(w.table.model_.index(1, 2), Qt.ForegroundRole).color().name()

    w.apply_theme("dracula")
    assert loss_colour() == SEMANTIC["dark"]["bad"], loss_colour()
    w.apply_theme("nord")          # another dark theme: meaning must not move
    assert loss_colour() == SEMANTIC["dark"]["bad"], loss_colour()
    w.apply_theme("adwaita-light")
    assert loss_colour() == SEMANTIC["light"]["bad"], loss_colour()
    w.close()


def test_window_shows_an_error_and_stays_idle_on_a_bad_target():
    w = _window()
    w.target_entry.setText("")
    w.toggle_trace()
    assert w.engine.is_running() is False
    assert w.target_entry.property("invalid") is True
    assert "hostname" in w.status_label.text().lower(), w.status_label.text()
    w.close()


def test_window_clears_the_error_state_on_a_good_target():
    w = _window()
    w.target_entry.setText("")
    w.toggle_trace()
    w.target_entry.setText("9.9.9.9")
    w.toggle_trace()
    assert w.engine.is_running() is True
    assert w.target_entry.property("invalid") is False
    assert w.primary_button.text() == "Stop"
    w.toggle_trace()
    assert w.engine.is_running() is False
    assert w.primary_button.text() == "Start"
    w.close()


def test_window_status_dot_reflects_running_state():
    w = _window()
    assert w.status_dot.property("running") is False
    w.target_entry.setText("9.9.9.9")
    w.toggle_trace()
    assert w.engine.is_running() is True
    assert w.status_dot.property("running") is True
    w.toggle_trace()
    assert w.engine.is_running() is False
    assert w.status_dot.property("running") is False
    w.close()


def _start(window, target="9.9.9.9"):
    """Start through the button, not toggle_trace(), so a mis-wired connect fails."""
    window.target_entry.setText(target)
    window.primary_button.click()


def test_window_pause_button_is_disabled_until_a_trace_runs():
    w = _window()
    assert w.pause_button.isEnabled() is False
    assert w.pause_button.text() == "Pause"
    _start(w)
    assert w.engine.is_running() is True
    assert w.pause_button.isEnabled() is True
    assert w.pause_button.text() == "Pause"
    w.primary_button.click()
    assert w.engine.is_running() is False
    assert w.pause_button.isEnabled() is False
    w.close()


def test_window_pause_button_pauses_and_continues_the_same_run():
    w = _window()
    _start(w)
    w.pause_button.click()
    assert w.engine.is_paused() is True
    assert w.engine.is_running() is True, "pausing must not stop the trace"
    assert w.pause_button.text() == "Continue"
    w.pause_button.click()
    assert w.engine.is_paused() is False
    assert w.engine.is_running() is True
    assert w.pause_button.text() == "Pause"
    w.close()


def test_window_stop_resets_a_paused_button_to_disabled_pause():
    w = _window()
    _start(w)
    w.pause_button.click()
    assert w.pause_button.text() == "Continue"
    w.primary_button.click()  # stop while paused
    assert w.engine.is_running() is False
    assert w.pause_button.isEnabled() is False
    assert w.pause_button.text() == "Pause"
    w.close()


def test_window_status_line_stops_claiming_running_while_paused():
    w = _window()
    _start(w)
    w.poll_timer.timeout.emit()  # what the 150 ms poll does
    assert w.status_label.text().lower().startswith("running"), w.status_label.text()
    w.pause_button.click()
    assert "paused" in w.status_label.text().lower(), w.status_label.text()
    w.poll_timer.timeout.emit()  # the poll must not paint "Running" back over it
    assert "running" not in w.status_label.text().lower(), w.status_label.text()
    assert "paused" in w.status_label.text().lower(), w.status_label.text()
    w.close()


def test_window_status_dot_dims_while_paused_and_lights_again_on_continue():
    w = _window()
    _start(w)
    assert w.status_dot.property("running") is True
    w.pause_button.click()
    assert w.status_dot.property("running") is False, "a paused trace is not probing"
    w.pause_button.click()
    assert w.status_dot.property("running") is True
    w.close()


def test_window_on_error_ignores_errors_unrelated_to_the_typed_target():
    w = _window()
    w.target_entry.setProperty("invalid", False)
    w._on_error("XtreMTR needs Windows to send probes - it uses iphlpapi.dll.")
    assert w.target_entry.property("invalid") is False
    assert "windows" in w.status_label.text().lower()
    w.close()


def test_window_on_error_flags_the_target_entry_for_target_errors():
    w = _window()
    w._on_error("Cannot resolve host: nope.invalid")
    assert w.target_entry.property("invalid") is True
    w.target_entry.setProperty("invalid", False)
    w._on_error("Enter a hostname or IP address.")
    assert w.target_entry.property("invalid") is True
    w.close()


def test_window_export_menu_offers_every_format():
    from .settings import FORMATS
    w = _window()
    labels = [a.data() for a in w.export_menu.actions() if a.data()]
    assert sorted(labels) == sorted(FORMATS), labels
    w.close()


def test_window_export_arrow_opens_the_same_menu_as_the_right_click():
    # QMenu.exec() spins its own event loop, so peek from inside it and close.
    from PySide6.QtCore import QPoint, QTimer
    w = _window()
    seen = {}

    def peek(tag):
        seen[tag] = w.export_menu.isVisible()
        w.export_menu.close()

    QTimer.singleShot(0, lambda: peek("arrow"))
    w.export_arrow.click()
    QTimer.singleShot(0, lambda: peek("right-click"))
    w.export_button.customContextMenuRequested.emit(QPoint(4, 4))
    # Both peeks watched w.export_menu itself, so both routes open that one object.
    assert seen == {"arrow": True, "right-click": True}, seen
    from PySide6.QtWidgets import QMenu
    formats = [m for m in w.findChildren(QMenu) if any(a.data() for a in m.actions())]
    assert len(formats) == 1, "a second export menu would drift out of sync"
    w.close()


def test_window_export_button_left_click_still_writes_the_default_format():
    from PySide6.QtWidgets import QFileDialog
    w = _window(default_format="json")
    w.table.set_hops(_hops(), "8.8.8.8")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "trace.json"
        original = QFileDialog.getSaveFileName
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out), ""))
        try:
            w.export_button.click()
        finally:
            QFileDialog.getSaveFileName = original
        import json
        doc = json.loads(out.read_text())
        assert doc["target"] == "8.8.8.8"
        assert len(doc["hops"]) == 3
    w.close()


def test_window_export_and_its_arrow_are_one_split_control():
    """One outline, two segments: same height, same baseline, no gap, and a single
    divider - the seam corners square, only the outer corners rounded."""
    from .theme import get
    _app().setStyleSheet("")   # a cold start has none yet, and that is when they diverged
    w = _window()
    w.resize(1000, 560)
    img = w.statusbar.grab().toImage()   # children's geometry() indexes straight in
    colours = get(w.settings.theme).colors
    bg, border = colours["headerbar_bg"], colours["border"]
    b, a = w.export_button.geometry(), w.export_arrow.geometry()

    assert (a.top(), a.height()) == (b.top(), b.height()), (b, a)
    assert a.left() == b.right() + 1, (b, a)
    assert b.width() > a.width(), "Export is the wide segment, the arrow the small one"

    mid = b.top() + b.height() // 2
    seam = [x for x in range(b.right() - 2, a.left() + 3)
            if img.pixelColor(x, mid).name() == border]
    assert seam == [b.right()], f"want one divider at {b.right()}, got {seam}"
    assert img.pixelColor(b.left(), b.top()).name() == bg, "outer left corner not rounded"
    assert img.pixelColor(a.right(), a.top()).name() == bg, "outer right corner not rounded"
    assert img.pixelColor(b.right(), b.top()).name() != bg, "Export's seam corner is rounded"
    assert img.pixelColor(a.left(), a.top()).name() != bg, "the arrow's seam corner is rounded"
    w.close()


def _top_colour(button):
    """Background of a rendered button, sampled above the label."""
    return button.grab().toImage().pixelColor(button.width() // 2, 3).name()


def _border_colour(button):
    """The 1px outline itself - where a border-only hover shows up."""
    return button.grab().toImage().pixelColor(button.width() // 2, 0).name()


def test_window_export_split_control_still_lights_one_segment_at_a_time():
    """The #ExportButton/#ExportArrow rules outrank the plain :hover/:pressed ones on
    specificity, so check the halves still answer the mouse - and only for themselves."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    w = _window()
    w.resize(1000, 560)
    w.show()   # a hover needs a mapped window for the enter event to land
    QApplication.processEvents()
    idle = _top_colour(w.export_button)
    assert _top_colour(w.export_arrow) == idle
    for target, other in ((w.export_button, w.export_arrow),
                          (w.export_arrow, w.export_button)):
        QTest.mouseMove(target, QPoint(target.width() // 2, target.height() // 2))
        QApplication.processEvents()
        assert _top_colour(target) != idle, "no hover feedback"
        assert _top_colour(other) == idle, "hover spilled across the seam"
        target.setDown(True)
        pressed = _top_colour(target)
        target.setDown(False)
        assert pressed != idle, "no pressed feedback"
        assert _top_colour(other) == idle, "pressed spilled across the seam"

    # Pause is the button this trap actually caught: #PauseButton sets a background
    # at ID specificity, which silently outranks QPushButton:hover.
    _start(w)
    for _ in range(2):        # running, then paused
        QApplication.processEvents()
        # Amber has no hover variant among the fourteen theme keys, so that state
        # answers on its border; the paused state repaints its background. Sample
        # both, so either mechanism counts but silence does not.
        resting = (_top_colour(w.pause_button), _border_colour(w.pause_button))
        QTest.mouseMove(w.pause_button, QPoint(w.pause_button.width() // 2,
                                               w.pause_button.height() // 2))
        QApplication.processEvents()
        hovered = (_top_colour(w.pause_button), _border_colour(w.pause_button))
        assert hovered != resting, "Pause ignores the mouse"
        QTest.mouseMove(w.table, QPoint(5, 5))
        QApplication.processEvents()
        w.pause_button.click()
    w.close()


def test_window_pause_button_is_coloured_only_while_the_trace_is_held():
    """One coloured state, not two: an ordinary button while probes are flowing, and
    the accent fill only while the trace is paused."""
    w = _window()
    plain = _top_colour(w.copy_button)
    assert _top_colour(w.pause_button) == plain, "disabled Pause must not be coloured"
    _start(w)
    assert _top_colour(w.pause_button) == plain, "running Pause must not be coloured"
    w.pause_button.click()
    held = _top_colour(w.pause_button)
    assert held != plain, "a held trace must be visible without reading the label"
    w.pause_button.click()
    assert _top_colour(w.pause_button) == plain
    w.primary_button.click()   # stop
    assert _top_colour(w.pause_button) == plain
    w.close()


# The pairs #PauseButton and #PauseButton[paused="true"] put on screen in style.qss.
# A user .theme dropped into themes/ is held to the same bar as the bundled six.
def _pause_colours(qss, selector):
    """The background/color actually declared for one #PauseButton rule."""
    import re
    body = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", qss).group(1)
    found = dict(re.findall(r"(background|color)\s*:\s*(#[0-9a-fA-F]{6})", body))
    return found["color"], found["background"]


def test_window_pause_state_colours_are_legible_in_every_theme():
    """Read the pair out of the built stylesheet rather than restating it here: a
    hand-copied list would keep passing after someone edited the rule it claims to
    check, and would be testing the theme files instead of style.qss."""
    from .test_theme import _contrast
    from .theme import build_qss, discover
    failures = []
    for key, theme in sorted(discover().items()):
        qss = build_qss(theme)
        # Only the held state declares its own pair; the other inherits QPushButton.
        fg, bg = _pause_colours(qss, '#PauseButton[paused="true"]')
        ratio = _contrast(fg, bg)
        if ratio < 4.5:        # WCAG AA for normal-size text
            failures.append(f"{key}: {fg} on {bg} = {ratio:.2f}:1")
    assert not failures, "Pause button unreadable: " + ", ".join(failures)


def test_window_copy_table_button_fills_the_clipboard():
    from .export import to_text
    app = _app()
    w = _window()
    hops = _hops()
    w.table.set_hops(hops, "8.8.8.8")
    w.copy_button.click()
    assert app.clipboard().text() == to_text("8.8.8.8", hops)
    w.close()


def test_window_shows_resolving_status_and_reenables_the_button_on_success():
    from .engine import TraceEngine
    from .settings import Settings
    from .window import MainWindow
    _app()
    seen = {}

    def lookup(host):
        seen["status"] = window.status_label.text()
        seen["button_enabled"] = window.primary_button.isEnabled()
        return "9.9.9.9"

    engine = TraceEngine(
        probe_fn=lambda ip, ttl, t, s: None,
        resolve_fn=lambda ip: None,
        lookup_fn=lookup,
        preflight_fn=lambda: None,
    )
    window = MainWindow(Settings(), engine)
    # close() saves; settings_path() is now inside the package, so without this the
    # suite overwrites the shipped xtremtr/settings.ini with test state.
    window.settings_path = Path(_CONFIG.name) / "settings.ini"
    window.target_entry.setText("9.9.9.9")
    window.toggle_trace()
    assert "resolv" in seen["status"].lower(), seen["status"]
    assert seen["button_enabled"] is False
    assert window.primary_button.isEnabled() is True
    assert window.status_label.text().lower() == "running"
    window.close()


def test_window_shows_resolving_status_and_reenables_the_button_on_failure():
    from .engine import TraceEngine
    from .settings import Settings
    from .window import MainWindow
    _app()
    seen = {}

    def lookup(host):
        seen["status"] = window.status_label.text()
        seen["button_enabled"] = window.primary_button.isEnabled()
        raise OSError("boom")

    engine = TraceEngine(
        probe_fn=lambda ip, ttl, t, s: None,
        resolve_fn=lambda ip: None,
        lookup_fn=lookup,
        preflight_fn=lambda: None,
    )
    window = MainWindow(Settings(), engine)
    # close() saves; settings_path() is now inside the package, so without this the
    # suite overwrites the shipped xtremtr/settings.ini with test state.
    window.settings_path = Path(_CONFIG.name) / "settings.ini"
    window.target_entry.setText("nope.invalid")
    window.toggle_trace()
    assert "resolv" in seen["status"].lower(), seen["status"]
    assert seen["button_enabled"] is False
    assert window.primary_button.isEnabled() is True
    assert "cannot resolve" in window.status_label.text().lower()
    window.close()


def test_window_disables_sidebar_widgets_while_running_and_reenables_on_stop():
    w = _window(layout="sidebar")
    widgets = (w.sb_interval, w.sb_hops, w.sb_size, w.sb_dns)
    assert all(widget.isEnabled() for widget in widgets)

    w.target_entry.setText("9.9.9.9")
    w.toggle_trace()
    assert w.engine.is_running() is True
    assert all(not widget.isEnabled() for widget in widgets)

    w.toggle_trace()
    assert w.engine.is_running() is False
    assert all(widget.isEnabled() for widget in widgets)
    w.close()


def test_window_disables_sidebar_widgets_even_when_the_sidebar_layout_is_not_active():
    # The widgets are built once and only shown in the 'sidebar' layout, but they
    # still exist and must still be disabled - the disable logic must not rely on
    # the sidebar container being visible.
    w = _window(layout="full-bleed")
    widgets = (w.sb_interval, w.sb_hops, w.sb_size, w.sb_dns)

    w.target_entry.setText("9.9.9.9")
    w.toggle_trace()
    assert all(not widget.isEnabled() for widget in widgets)

    w.toggle_trace()
    assert all(widget.isEnabled() for widget in widgets)
    w.close()


def _set_as_destination(window):
    """Trigger through the action, not the signal, so a mis-wired connect fails."""
    next(a for a in window.table.actions() if a.text() == "Set as destination").trigger()


def test_window_set_as_destination_retargets_the_entry():
    w = _window()
    w.target_entry.setText("8.8.8.8")
    w.table.set_hops(_hops(), "8.8.8.8")
    w.table.selectRow(0)
    _set_as_destination(w)
    assert w.target_entry.text() == "192.168.1.1", w.target_entry.text()
    w.close()


def test_window_set_as_destination_leaves_the_typed_target_recoverable():
    # setText() wipes QLineEdit's undo stack; a mis-picked menu item would destroy a
    # hand-typed hostname with no way back.
    w = _window()
    w.target_entry.insert("google.com")
    w.table.set_hops(_hops(), "8.8.8.8")
    w.table.selectRow(0)
    _set_as_destination(w)
    w.target_entry.undo()
    assert w.target_entry.text() == "google.com", w.target_entry.text()
    w.close()


def test_window_set_as_destination_retraces_when_a_trace_is_running():
    # Otherwise the entry says one host and the engine probes another, and Enter -
    # the obvious next keystroke - reaches toggle_trace and stops the trace instead.
    w = _window()
    w.target_entry.setText("9.9.9.9")
    w.toggle_trace()
    assert w.engine.is_running()
    w.table.set_hops(_hops(), "9.9.9.9")
    w.table.selectRow(0)
    _set_as_destination(w)
    assert w.target_entry.text() == "192.168.1.1", w.target_entry.text()
    assert w.engine.is_running(), "trace stopped instead of moving to the new target"
    assert w.engine.target == "192.168.1.1", w.engine.target
    w.close()


def test_window_saves_settings_on_close():
    from .settings import Settings
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "settings.ini"
        w = _window()
        w.settings_path = path
        w.apply_theme("nord")
        w.close()
        assert Settings.load(path).theme == "nord"


def test_window_protocol_combo_lists_icmp_tcp_udp():
    w = _window()
    combo = w.protocol_combo
    data = [combo.itemData(i) for i in range(combo.count())]
    assert data == ["icmp", "tcp", "udp"], data
    w.close()


def test_window_shows_the_stored_protocol_and_port():
    w = _window(protocol="udp", port=8443)
    assert w.protocol_combo.currentData() == "udp", w.protocol_combo.currentData()
    assert w.port_entry.value() == 8443, w.port_entry.value()
    # udp/tcp reveal the port field; isVisibleTo ignores whether the window is shown.
    assert w.port_entry.isVisibleTo(w.headerbar) is True
    w.close()


def test_window_port_field_follows_the_protocol():
    w = _window(protocol="icmp")
    assert w.port_entry.isVisibleTo(w.headerbar) is False, "hidden for icmp"
    w.protocol_combo.setCurrentIndex(w.protocol_combo.findData("tcp"))
    assert w.settings.protocol == "tcp", w.settings.protocol
    assert w.port_entry.isVisibleTo(w.headerbar) is True, "shown for tcp"
    w.protocol_combo.setCurrentIndex(w.protocol_combo.findData("icmp"))
    assert w.settings.protocol == "icmp", w.settings.protocol
    assert w.port_entry.isVisibleTo(w.headerbar) is False, "hidden again for icmp"
    w.close()


def test_window_port_field_writes_through_to_settings():
    w = _window(protocol="tcp", port=443)
    w.port_entry.setValue(8080)
    assert w.settings.port == 8080, w.settings.port
    w.port_entry.setValue(99999)   # out of range: the spin box clamps to 65535
    assert w.settings.port == 65535, w.settings.port
    w.close()


def test_window_saves_protocol_and_port_on_close():
    from .settings import Settings
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "settings.ini"
        w = _window()
        w.settings_path = path
        w.protocol_combo.setCurrentIndex(w.protocol_combo.findData("udp"))
        w.port_entry.setValue(53)
        w.close()
        again = Settings.load(path)
    assert again.protocol == "udp", again.protocol
    assert again.port == 53, again.port


def test_window_disables_protocol_and_port_while_running():
    w = _window(protocol="tcp")
    w.target_entry.setText("9.9.9.9")
    w.primary_button.click()   # start
    try:
        assert w.protocol_combo.isEnabled() is False
        assert w.port_entry.isEnabled() is False
    finally:
        w.primary_button.click()   # stop
    assert w.protocol_combo.isEnabled() is True
    assert w.port_entry.isEnabled() is True
    w.close()


def test_window_headerbar_renders_with_the_protocol_controls():
    w = _window(protocol="tcp", port=443)
    w.resize(980, 620)
    pixmap = w.grab()
    assert pixmap.width() == 980 and pixmap.height() == 620
    # both controls live in the top bar, beside the target field
    assert w.protocol_combo.parent() is w.headerbar
    assert w.port_entry.parent() is w.headerbar
    w.close()


def test_window_settings_button_shows_a_gear_and_has_no_menu():
    # A gear, not a hamburger, and no popup menu - it opens Preferences directly.
    w = _window()
    assert w.settings_button.text() == "⚙", w.settings_button.text()
    assert w.settings_button.menu() is None, "settings must open the dialog, not a menu"
    w.close()


def test_window_settings_button_opens_preferences_directly():
    # exec() spins its own event loop, so peek from inside it and close. Click the
    # button (not open_preferences()) so a mis-wired connect fails.
    from PySide6.QtCore import QTimer
    from .prefs import PreferencesDialog
    w = _window()
    seen = {}

    def peek():
        dlg = next(iter(w.findChildren(PreferencesDialog)), None)
        seen["opened"] = dlg is not None
        if dlg is not None:
            dlg.reject()

    QTimer.singleShot(0, peek)
    w.settings_button.click()
    assert seen.get("opened") is True, "clicking settings did not open Preferences"
    w.close()


def test_window_target_and_dest_action_freeze_while_paused():
    # A paused trace keeps probing the OLD destination, so the target field and the
    # 'Set as destination' hop action must both grey out while held, and come back
    # on resume or stop.
    w = _window()
    dest_action = w.table.set_destination_action
    assert w.target_entry.isEnabled() is True
    assert dest_action.isEnabled() is True

    _start(w)
    assert w.engine.is_running() is True
    assert w.target_entry.isEnabled() is True, "running but not paused: still editable"
    assert dest_action.isEnabled() is True

    w.pause_button.click()
    assert w.engine.is_paused() is True
    assert w.target_entry.isEnabled() is False, "a paused trace must not be retargeted"
    assert dest_action.isEnabled() is False

    w.pause_button.click()  # resume
    assert w.engine.is_paused() is False
    assert w.target_entry.isEnabled() is True
    assert dest_action.isEnabled() is True

    w.pause_button.click()     # pause again
    assert w.target_entry.isEnabled() is False
    w.primary_button.click()   # stop while paused
    assert w.engine.is_running() is False
    assert w.target_entry.isEnabled() is True, "stop must re-enable the target"
    assert dest_action.isEnabled() is True
    w.close()


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
