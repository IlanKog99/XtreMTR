"""Preferences dialog. Every change writes through to the Settings object at once,
so the window can apply themes and layouts live. Cancel rolls those live edits back
to the snapshot taken when the dialog opened; Save keeps them."""

from dataclasses import fields

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QLabel, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .export import FORMAT_LABELS
from .settings import CLAMPS, FORMATS, LAYOUTS, Settings
from .theme import discover

LAYOUT_LABELS = {
    "full-bleed": "Full-bleed table",
    "boxed-card": "Boxed card",
    "sidebar": "Settings sidebar",
}


class PreferencesDialog(QDialog):
    theme_changed = Signal(str)
    layout_changed = Signal(str)

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._original = settings.copy()   # revert target for Cancel
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(420)

        tabs = QTabWidget()
        tabs.addTab(self._probe_page(), "Probe")
        tabs.addTab(self._appearance_page(), "Appearance")
        tabs.addTab(self._export_page(), "Export")

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)   # Save: keep the live edits
        buttons.rejected.connect(self.reject)   # Cancel: reject() rolls them back

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(12)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

        self._update_timeout_hint()

    def reject(self) -> None:
        """Cancel (and Escape / close): discard the live edits by restoring the
        snapshot, and undo the theme/layout preview by telling the window to
        re-apply the originals."""
        theme_moved = self.settings.theme != self._original.theme
        layout_moved = self.settings.layout != self._original.layout
        for f in fields(self._original):
            setattr(self.settings, f.name, getattr(self._original, f.name))
        if theme_moved:
            self.theme_changed.emit(self.settings.theme)
        if layout_moved:
            self.layout_changed.emit(self.settings.layout)
        super().reject()

    # -- pages -------------------------------------------------------------

    def _probe_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(14, 16, 14, 16)
        form.setSpacing(10)

        lo, hi = CLAMPS["interval"]
        self.interval = QDoubleSpinBox()
        self.interval.setRange(lo, hi)
        self.interval.setSingleStep(0.1)
        self.interval.setDecimals(1)
        self.interval.setSuffix(" s")
        self.interval.setValue(self.settings.interval)
        self.interval.valueChanged.connect(self._on_interval)

        self.max_hops = QSpinBox()
        self.max_hops.setRange(*[int(v) for v in CLAMPS["max_hops"]])
        self.max_hops.setValue(self.settings.max_hops)
        self.max_hops.valueChanged.connect(
            lambda v: setattr(self.settings, "max_hops", v))

        self.packet_size = QSpinBox()
        self.packet_size.setRange(*[int(v) for v in CLAMPS["packet_size"]])
        self.packet_size.setSuffix(" bytes")
        self.packet_size.setValue(self.settings.packet_size)
        self.packet_size.valueChanged.connect(
            lambda v: setattr(self.settings, "packet_size", v))

        self.timeout = QSpinBox()
        self.timeout.setRange(*[int(v) for v in CLAMPS["timeout_ms"]])
        self.timeout.setSingleStep(100)
        self.timeout.setSuffix(" ms")
        self.timeout.setValue(self.settings.timeout_ms)
        self.timeout.valueChanged.connect(self._on_timeout)

        self.resolve_dns = QCheckBox("Resolve DNS")
        self.resolve_dns.setChecked(self.settings.resolve_dns)
        self.resolve_dns.toggled.connect(
            lambda v: setattr(self.settings, "resolve_dns", v))

        self.timeout_hint = QLabel("")
        self.timeout_hint.setObjectName("SectionLabel")
        self.timeout_hint.setWordWrap(True)

        form.addRow("Ping interval", self.interval)
        form.addRow("Max hops", self.max_hops)
        form.addRow("Packet size", self.packet_size)
        form.addRow("Timeout", self.timeout)
        form.addRow("", self.timeout_hint)
        form.addRow("", self.resolve_dns)
        return page

    def _appearance_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(14, 16, 14, 16)
        form.setSpacing(10)

        self.theme_combo = QComboBox()
        for key, theme in sorted(discover().items(), key=lambda kv: kv[1].name):
            self.theme_combo.addItem(theme.name, key)
        index = self.theme_combo.findData(self.settings.theme)
        if index >= 0:
            self.theme_combo.setCurrentIndex(index)
        self.theme_combo.currentIndexChanged.connect(self._on_theme)

        self.layout_combo = QComboBox()
        for key in LAYOUTS:
            self.layout_combo.addItem(LAYOUT_LABELS[key], key)
        index = self.layout_combo.findData(self.settings.layout)
        if index >= 0:
            self.layout_combo.setCurrentIndex(index)
        self.layout_combo.currentIndexChanged.connect(self._on_layout)

        form.addRow("Theme", self.theme_combo)
        form.addRow("Layout", self.layout_combo)
        hint = QLabel("Drop your own .theme files into the app's themes folder to add themes.")
        hint.setObjectName("SectionLabel")
        hint.setWordWrap(True)
        form.addRow("", hint)
        return page

    def _export_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(14, 16, 14, 16)
        form.setSpacing(10)

        self.format_combo = QComboBox()
        for fmt in FORMATS:
            self.format_combo.addItem(FORMAT_LABELS[fmt], fmt)
        index = self.format_combo.findData(self.settings.default_format)
        if index >= 0:
            self.format_combo.setCurrentIndex(index)
        self.format_combo.currentIndexChanged.connect(
            lambda: setattr(self.settings, "default_format", self.format_combo.currentData()))

        form.addRow("Default format", self.format_combo)
        hint = QLabel("Clicking Export uses this format. "
                      "Right-click Export to choose a different one just once.")
        hint.setObjectName("SectionLabel")
        hint.setWordWrap(True)
        form.addRow("", hint)
        return page

    # -- handlers ----------------------------------------------------------

    def _on_interval(self, value: float) -> None:
        self.settings.interval = value
        self._update_timeout_hint()

    def _on_timeout(self, value: int) -> None:
        self.settings.timeout_ms = value
        self._update_timeout_hint()

    def _on_theme(self) -> None:
        key = self.theme_combo.currentData()
        if key:
            self.settings.theme = key
            self.theme_changed.emit(key)

    def _on_layout(self) -> None:
        key = self.layout_combo.currentData()
        if key:
            self.settings.layout = key
            self.layout_changed.emit(key)

    def _update_timeout_hint(self) -> None:
        if self.settings.timeout_ms > self.settings.interval * 1000:
            self.timeout_hint.setText(
                f"A hop that times out blocks for {self.settings.timeout_ms} ms, "
                f"so it cannot keep to a {self.settings.interval:g} s interval. "
                "Lower the timeout to probe that fast."
            )
        else:
            self.timeout_hint.setText("")
