"""The main window: headerbar, hop table, status bar, and the three layouts."""

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMenu, QPushButton, QSpinBox, QToolButton,
    QVBoxLayout, QWidget,
)

from . import APP_NAME, theme as theme_module
from .engine import TraceEngine
from .export import EXTENSIONS, FORMAT_LABELS, serialize
from .hoptable import HopTable
from .settings import FORMATS, LAYOUTS, Settings, settings_path

POLL_MS = 150


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, engine: TraceEngine | None = None):
        super().__init__()
        self.settings = settings
        self.settings_path = settings_path()
        self.engine = engine or TraceEngine(parent=self)
        self.engine.error.connect(self._on_error)

        self.setWindowTitle(APP_NAME)
        self.resize(980, 620)

        self.table = HopTable()
        self._build_headerbar()
        self._build_statusbar()
        self._build_sidebar()
        self.table.destination_requested.connect(self._set_destination)  # needs target_entry

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(POLL_MS)
        self.poll_timer.timeout.connect(self._refresh)

        self.apply_layout(settings.layout)
        self.apply_theme(settings.theme)
        if settings.geometry:
            try:
                from PySide6.QtCore import QByteArray
                self.restoreGeometry(QByteArray.fromBase64(settings.geometry.encode()))
            except Exception:
                pass

    # -- construction ------------------------------------------------------

    def _build_headerbar(self) -> None:
        self.headerbar = QWidget()
        self.headerbar.setObjectName("Headerbar")
        self.headerbar.setFixedHeight(56)

        # Protocol picks how the destination row is measured: icmp = the echo, tcp/udp =
        # a probe of the target port. The path is always ICMP. The port field only
        # matters for tcp/udp, so it is hidden for icmp.
        self.protocol_combo = QComboBox()
        self.protocol_combo.setAccessibleName("Protocol")
        self.protocol_combo.setToolTip("Probe settings apply at the start of a trace.")
        for text, key in (("ICMP", "icmp"), ("TCP", "tcp"), ("UDP", "udp")):
            self.protocol_combo.addItem(text, key)
        index = self.protocol_combo.findData(self.settings.protocol)
        self.protocol_combo.setCurrentIndex(index if index >= 0 else 0)
        self.protocol_combo.currentIndexChanged.connect(self._on_protocol_changed)

        self.port_entry = QSpinBox()
        self.port_entry.setRange(1, 65535)  # trust-boundary validation, native to the widget
        self.port_entry.setAccessibleName("Port")
        self.port_entry.setToolTip("Probe settings apply at the start of a trace.")
        self.port_entry.setValue(self.settings.port)
        self.port_entry.valueChanged.connect(lambda v: setattr(self.settings, "port", v))
        self.port_entry.setVisible(self.settings.protocol != "icmp")

        self.target_entry = QLineEdit()
        self.target_entry.setPlaceholderText("Hostname or IP address")
        self.target_entry.setAccessibleName("Target host")
        self.target_entry.setProperty("invalid", False)
        self.target_entry.setMinimumWidth(280)
        self.target_entry.returnPressed.connect(self.toggle_trace)

        self.primary_button = QPushButton("Start")
        self.primary_button.setObjectName("PrimaryButton")
        self.primary_button.setProperty("running", False)
        self.primary_button.clicked.connect(self.toggle_trace)

        self.pause_button = QPushButton("Pause")
        self.pause_button.setObjectName("PauseButton")   # QSS pins its width: see style.qss
        self.pause_button.setProperty("paused", False)   # drives the state colour
        # No accessibleName: it would override the label, and the label is the state.
        self.pause_button.setEnabled(False)  # nothing to pause until a trace runs
        self.pause_button.clicked.connect(self.toggle_pause)

        # A gear that opens Preferences directly - no popup menu. Quit stays on the
        # window's close button and the usual shortcuts, so it needs no entry here.
        self.settings_button = QToolButton()
        self.settings_button.setText("⚙")
        self.settings_button.setAccessibleName("Preferences")
        self.settings_button.setToolTip("Preferences")
        self.settings_button.clicked.connect(self.open_preferences)

        layout = QHBoxLayout(self.headerbar)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)
        layout.addWidget(self.protocol_combo)
        layout.addWidget(self.port_entry)
        layout.addWidget(self.target_entry, 1)
        layout.addWidget(self.primary_button)
        layout.addWidget(self.pause_button)
        layout.addWidget(self.settings_button)

    def _on_protocol_changed(self) -> None:
        proto = self.protocol_combo.currentData()
        self.settings.protocol = proto
        self.port_entry.setVisible(proto != "icmp")  # icmp has no port

    def _build_statusbar(self) -> None:
        self.statusbar = QWidget()
        self.statusbar.setObjectName("Statusbar")
        self.statusbar.setFixedHeight(42)

        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("StatusDot")
        self.status_dot.setProperty("running", False)
        self.status_label = QLabel("Idle")
        self.status_label.setObjectName("StatusText")
        self.status_label.setAccessibleName("Status")

        self.copy_button = QPushButton("Copy table")
        self.copy_button.clicked.connect(self.table.copy_table)

        self.export_button = QPushButton("Export")
        self.export_button.setObjectName("ExportButton")  # QSS squares its right edge
        self.export_button.clicked.connect(self.export_default)
        self.export_button.setContextMenuPolicy(Qt.CustomContextMenu)
        self.export_button.customContextMenuRequested.connect(self._show_export_menu)

        self.export_menu = QMenu(self)
        for fmt in FORMATS:
            action = QAction(f"Export as {FORMAT_LABELS[fmt]}", self)
            action.setData(fmt)
            action.triggered.connect(lambda _checked=False, f=fmt: self.export_as(f))
            self.export_menu.addAction(action)

        # The right-click menu was undiscoverable; this arrow opens the same one.
        # A QPushButton, deliberately, not a QToolButton: the two widget classes size
        # themselves differently at identical padding, and forcing one to the other's
        # height squashed the glyph. Same class, same metrics, no correction needed.
        self.export_arrow = QPushButton("▾")
        self.export_arrow.setObjectName("ExportArrow")
        self.export_arrow.setAccessibleName("Export format menu")
        # exec() rather than setMenu(): the built-in popup leaves the button holding
        # state that swallows the next exec() of the same menu, which broke the
        # right-click path. Both routes now open it exactly the same way.
        self.export_arrow.clicked.connect(self._show_export_menu_from_arrow)

        # Spacing 0 plus explicit gaps, so the arrow sits flush against Export
        # while everything else keeps the 8px it had.
        layout = QHBoxLayout(self.statusbar)
        layout.setContentsMargins(14, 4, 14, 4)
        layout.setSpacing(0)
        layout.addWidget(self.status_dot)
        layout.addSpacing(8)
        layout.addWidget(self.status_label)
        layout.addStretch(1)
        layout.addWidget(self.copy_button)
        layout.addSpacing(8)
        layout.addWidget(self.export_button)
        layout.addWidget(self.export_arrow)

    def _build_sidebar(self) -> None:
        """The optional settings panel used by the 'sidebar' layout."""
        self.sidebar = QWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(200)

        self.sb_interval = QDoubleSpinBox()
        self.sb_interval.setRange(0.1, 2.0)
        self.sb_interval.setSingleStep(0.1)
        self.sb_interval.setDecimals(1)
        self.sb_interval.setSuffix(" s")
        self.sb_interval.setValue(self.settings.interval)
        self.sb_interval.valueChanged.connect(
            lambda v: setattr(self.settings, "interval", v))

        self.sb_hops = QSpinBox()
        self.sb_hops.setRange(1, 64)
        self.sb_hops.setValue(self.settings.max_hops)
        self.sb_hops.valueChanged.connect(lambda v: setattr(self.settings, "max_hops", v))

        self.sb_size = QSpinBox()
        self.sb_size.setRange(32, 1472)
        self.sb_size.setSuffix(" B")
        self.sb_size.setValue(self.settings.packet_size)
        self.sb_size.valueChanged.connect(lambda v: setattr(self.settings, "packet_size", v))

        self.sb_dns = QCheckBox("Resolve DNS")
        self.sb_dns.setChecked(self.settings.resolve_dns)
        self.sb_dns.toggled.connect(lambda v: setattr(self.settings, "resolve_dns", v))

        # These widgets are snapshotted once by TraceEngine.start() and never re-read
        # mid-run (see engine.py), so changing them while running has no effect -
        # disable them then, and say why before anyone has to ask.
        for widget in (self.sb_interval, self.sb_hops, self.sb_size, self.sb_dns):
            widget.setToolTip("Probe settings apply at the start of a trace.")

        layout = QVBoxLayout(self.sidebar)
        layout.setContentsMargins(14, 16, 14, 16)
        layout.setSpacing(6)
        for label, widget in (("PING INTERVAL", self.sb_interval),
                              ("MAX HOPS", self.sb_hops),
                              ("PACKET SIZE", self.sb_size)):
            caption = QLabel(label)
            caption.setObjectName("SectionLabel")
            caption.setBuddy(widget)
            layout.addWidget(caption)
            layout.addWidget(widget)
            layout.addSpacing(6)
        layout.addWidget(self.sb_dns)
        layout.addStretch(1)

    # -- layout and theme --------------------------------------------------

    def apply_layout(self, key: str) -> None:
        if key not in LAYOUTS:
            key = "full-bleed"
        self.settings.layout = key

        # Reparent the table out of the old container before it is destroyed,
        # so the model and its rows survive the swap.
        self.table.setParent(None)
        self.sidebar.setParent(None)
        self.headerbar.setParent(None)
        self.statusbar.setParent(None)

        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.headerbar)

        if key == "full-bleed":
            outer.addWidget(self.table, 1)
            self.sidebar.hide()
        elif key == "boxed-card":
            card = QFrame()
            card.setObjectName("Card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(8, 8, 8, 8)
            card_layout.addWidget(self.table)
            body = QWidget()
            body_layout = QVBoxLayout(body)
            body_layout.setContentsMargins(18, 18, 18, 12)
            body_layout.addWidget(card)
            outer.addWidget(body, 1)
            self.sidebar.hide()
        else:  # sidebar
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(0)
            self.sidebar.show()
            row_layout.addWidget(self.sidebar)
            row_layout.addWidget(self.table, 1)
            outer.addWidget(row, 1)

        outer.addWidget(self.statusbar)
        self.setCentralWidget(central)

    def apply_theme(self, key: str) -> None:
        theme = theme_module.get(key)
        if theme.key == key:
            self.settings.theme = theme.key
        qss = theme_module.build_qss(theme)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)
        self.table.apply_theme(theme)
        self._restyle(self.status_dot)

    @staticmethod
    def _restyle(widget) -> None:
        """Force Qt to re-evaluate property-based selectors after a property changes."""
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # -- trace control -----------------------------------------------------

    def _set_destination(self, ip: str) -> None:
        # Blocked while paused (defence in depth behind the disabled action) so a paused
        # run keeps its destination, matching the Go SetTarget guard.
        if self.engine.is_paused():
            return
        # selectAll+insert rather than setText: setText wipes QLineEdit's undo stack, and
        # a mis-picked menu item would then destroy a hand-typed hostname for good.
        self.target_entry.selectAll()
        self.target_entry.insert(ip)
        self.target_entry.setProperty("invalid", False)
        self._restyle(self.target_entry)
        if self.engine.is_running():
            # Move the running trace to the new target. Leaving it on the old one would
            # put the entry and the engine out of step, and Enter - the obvious next
            # keystroke - reaches toggle_trace and would stop the trace instead.
            self.toggle_trace()
            self.toggle_trace()

    def toggle_trace(self) -> None:
        if self.engine.is_running():
            self.engine.stop()
            self.poll_timer.stop()
            self.primary_button.setText("Start")
            self.primary_button.setProperty("running", False)
            self._restyle(self.primary_button)
            self._sync_pause()
            self._set_status("Idle")
            self._set_sidebar_enabled(True)
            return

        target = self.target_entry.text().strip()
        # engine.start() resolves the target with a blocking socket.gethostbyname() on
        # this thread (see engine.py) - a slow or unreachable resolver can freeze the
        # window for seconds. Not fixing that here, just saying so before it happens.
        self._set_status(f"Resolving {target}…")
        self.primary_button.setEnabled(False)
        QApplication.processEvents()
        try:
            started = self.engine.start(target, self.settings)
        finally:
            self.primary_button.setEnabled(True)

        if started:
            self.target_entry.setProperty("invalid", False)
            self._restyle(self.target_entry)
            self.primary_button.setText("Stop")
            self.primary_button.setProperty("running", True)
            self._restyle(self.primary_button)
            self._sync_pause()
            self.poll_timer.start()
            self._set_status("Running")
            self._set_sidebar_enabled(False)

    def toggle_pause(self) -> None:
        if self.engine.is_paused():
            self.engine.resume()
        else:
            self.engine.pause()
        self._sync_pause()
        self._refresh()  # say so now, not up to POLL_MS later

    def _sync_pause(self) -> None:
        """Pause button and status dot follow the engine. The dot means 'probes are
        flowing', so a paused trace dims it - the status text says which."""
        paused = self.engine.is_paused()
        self.pause_button.setEnabled(self.engine.is_running())
        self.pause_button.setText("Continue" if paused else "Pause")
        self.pause_button.setProperty("paused", paused)
        self._restyle(self.pause_button)
        self.status_dot.setProperty("running", self.engine.is_running() and not paused)
        self._restyle(self.status_dot)
        # A paused trace keeps probing the OLD destination, so freeze the target while
        # held: changing it mid-pause would leave the entry and the engine out of step.
        self.target_entry.setEnabled(not paused)
        self.table.set_destination_action.setEnabled(not paused)

    def _set_sidebar_enabled(self, enabled: bool) -> None:
        """Every probe setting is snapshotted at Start and never re-read mid-run, so all
        of them - the sidebar's and the top bar's protocol/port - disable while a trace
        runs. The sidebar widgets exist in every layout, so disable by identity, not by
        asking whether the sidebar container is visible."""
        for widget in (self.sb_interval, self.sb_hops, self.sb_size, self.sb_dns,
                       self.protocol_combo, self.port_entry):
            widget.setEnabled(enabled)

    # Errors about what the engine could not do with the *typed target* -
    # everything else (e.g. "needs Windows to send probes") is not the
    # target entry's fault and must not flag it invalid.
    _TARGET_ERROR_PREFIXES = ("Cannot resolve host:", "Enter a hostname or IP address.")

    def _on_error(self, message: str) -> None:
        if message.startswith(self._TARGET_ERROR_PREFIXES):
            self.target_entry.setProperty("invalid", True)
            self._restyle(self.target_entry)
        self._set_status(message)

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _refresh(self) -> None:
        hops = self.engine.hops()
        self.table.set_hops(hops, self.engine.target or self.engine.target_ip)
        if self.engine.is_running() and self.engine.started_at is not None:
            import time
            elapsed = int(time.monotonic() - self.engine.started_at)
            state = "Paused" if self.engine.is_paused() else "Running"
            self._set_status(
                f"{state} · {self.engine.total_sent()} sent · "
                f"{elapsed // 60:02d}:{elapsed % 60:02d}"
            )

    # -- export ------------------------------------------------------------

    def _show_export_menu_from_arrow(self) -> None:
        corner = self.export_arrow.rect().bottomLeft()
        self.export_menu.exec(self.export_arrow.mapToGlobal(corner))

    def _show_export_menu(self, pos) -> None:
        self.export_menu.exec(self.export_button.mapToGlobal(pos))

    def export_default(self) -> None:
        self.export_as(self.settings.default_format)

    def export_as(self, fmt: str) -> None:
        if fmt not in FORMATS:
            return
        # What the table shows is what gets exported, so the target the table was
        # filled with counts too - the engine's is empty until a trace has run.
        target = (self.engine.target or self.table.model_.target
                  or self.target_entry.text().strip() or "trace")
        suggested = f"xtremtr-{target.replace(':', '_')}.{EXTENSIONS[fmt]}"
        path, _ = QFileDialog.getSaveFileName(
            self, f"Export as {FORMAT_LABELS[fmt]}", suggested,
            f"{FORMAT_LABELS[fmt]} (*.{EXTENSIONS[fmt]})",
        )
        if not path:
            return
        content = serialize(fmt, target, self.engine.hops() or self.table.model_.hops())
        try:
            Path(path).write_text(content, encoding="utf-8")
            self._set_status(f"Exported to {Path(path).name}")
        except OSError as exc:
            self._set_status(f"Export failed: {exc}")

    # -- preferences and shutdown -----------------------------------------

    def open_preferences(self) -> None:
        from .prefs import PreferencesDialog
        dialog = PreferencesDialog(self.settings, self)
        dialog.theme_changed.connect(self.apply_theme)
        dialog.layout_changed.connect(self.apply_layout)
        dialog.exec()
        dialog.deleteLater()  # dispose the dialog + its signal connections; else they pile up per open
        self.sb_interval.setValue(self.settings.interval)
        self.sb_hops.setValue(self.settings.max_hops)
        self.sb_size.setValue(self.settings.packet_size)
        self.sb_dns.setChecked(self.settings.resolve_dns)

    def closeEvent(self, event) -> None:
        self.poll_timer.stop()
        self.engine.stop()
        self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.settings.save(self.settings_path)
        super().closeEvent(event)
