"""The hop table: a read-only model over HopStats plus the view and its copy actions."""

import functools

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import (
    QAction, QBrush, QColor, QGuiApplication, QIcon, QKeySequence, QPainter, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QStyledItemDelegate,
    QStyleOptionViewItem, QTableView,
)

from .export import COLUMNS, _row, to_text

WARN_LOSS = 1.0   # at or above this, the loss cell turns warning-coloured
BAD_LOSS = 50.0   # at or above this, destructive-coloured
DASH = "—"
TREND_PX = 9      # side of the square the trend triangle is drawn in


@functools.cache
def _trend_icon(trend: int, colour: str, ratio: float) -> QPixmap | None:
    """A triangle pointing the way loss is moving. An icon rather than a character in
    the cell text, so it can carry the trend colour while the number keeps the colour
    that says how bad the loss is. Drawn at the display's pixel ratio, because Windows
    laptops default to 125-150% and an upscaled 9px bitmap looks blocky beside crisp
    text. Cached on all three arguments; the theme files bound it to a dozen entries."""
    if QGuiApplication.instance() is None:
        return None    # constructing a QPixmap without one aborts the process
    edge = TREND_PX - 1                     # vertices are coordinates, not a width
    pixmap = QPixmap(round(TREND_PX * ratio), round(TREND_PX * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(colour))
    painter.setPen(Qt.NoPen)
    top, bottom = (0, edge) if trend > 0 else (edge, 0)
    painter.drawPolygon([QPoint(edge // 2, top), QPoint(0, bottom), QPoint(edge, bottom)])
    painter.end()
    return pixmap

_NUMERIC_COLUMNS = (0, 2, 3, 4, 5, 6, 7, 8)


class HopTableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._hops: list = []
        self._colors: dict = {}
        self._semantic: dict = {}
        self.target = ""

    def set_hops(self, hops: list) -> None:
        # Reset only when the row count changes, because a reset clears the view's
        # selection and the poll runs every 150 ms. Between polls the rows are the
        # same objects with new totals, so repainting them all is enough - a 30-row
        # table redraws far faster than the poll interval.
        hops = list(hops)
        if len(hops) != len(self._hops):
            self.beginResetModel()
            self._hops = hops
            self.endResetModel()
        elif hops:
            self._hops = hops
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(hops) - 1, self.columnCount() - 1))
        else:
            self._hops = hops

    def apply_theme_colors(self, colors: dict, semantic: dict | None = None) -> None:
        self._colors = dict(colors)
        self._semantic = dict(semantic or {})
        if self._hops:
            top = self.index(0, 0)
            bottom = self.index(self.rowCount() - 1, self.columnCount() - 1)
            self.dataChanged.emit(top, bottom, [Qt.ForegroundRole])

    def hop_at(self, row: int):
        if 0 <= row < len(self._hops):
            return self._hops[row]
        return None

    def hops(self) -> list:
        return list(self._hops)

    # -- QAbstractTableModel ----------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._hops)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole:
            if section in _NUMERIC_COLUMNS:
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def data(self, index, role=Qt.DisplayRole):
        hop = self.hop_at(index.row()) if index.isValid() else None
        if hop is None:
            return None
        col = index.column()

        if role == Qt.DisplayRole:
            return self._display(hop, col)
        if role == Qt.TextAlignmentRole and col in _NUMERIC_COLUMNS:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            return self._foreground(hop, col)
        if role == Qt.DecorationRole and col == 2 and hop.loss_trend and self._semantic:
            return _trend_icon(hop.loss_trend, self._trend_colour(index, hop),
                               QGuiApplication.instance().devicePixelRatio())
        return None

    def _trend_colour(self, index, hop) -> str:
        # On a selected row the stylesheet repaints everything $accent, and the raw
        # success/destructive colours drop to as little as 1.02:1 against it (nord) -
        # the triangle disappears. Selected rows take $accent_text like the text does,
        # and the shape still says which way the loss is going.
        view = self.parent()
        if view is not None and view.selectionModel() is not None \
                and view.selectionModel().isSelected(index):
            return self._colors["accent_text"]
        return self._semantic["bad" if hop.loss_trend > 0 else "good"]

    def _display(self, hop, col: int):
        if col == 0:
            # Any ttl-0 row is the destination: the "no response" placeholder or the
            # tcp/udp dest probe. Both show an arrow rather than a hop number.
            return "→" if hop.ttl == 0 else str(hop.ttl)
        if col == 1:
            # A note (an unreachable reason, the placeholder's "no response", or a
            # tcp/udp result) rides in the Host cell only; hop.label/hop.ip stay clean
            # for the copy actions.
            return f"{hop.label} · {hop.note}" if hop.note else hop.label
        if hop.ttl == 0 and hop.sent == 0:
            return DASH  # destination placeholder: nothing measured yet. A tcp/udp
                         # dest row has sent>0 and renders its real numbers below.
        if col == 2:
            return f"{hop.loss_pct:.1f}"
        if col == 3:
            return str(hop.sent)
        if col == 4:
            return str(hop.recv)
        value = (hop.last, hop.avg, hop.best, hop.worst)[col - 5]
        return DASH if value is None else f"{value:.1f}"

    def _foreground(self, hop, col: int):
        if not self._colors or not self._semantic:
            return None
        if col == 2:
            # Severity only. The direction lives in the decoration icon, which carries
            # its own colour - so 88.9% stays red while it recovers instead of going
            # green and reading as healthy.
            if hop.loss_pct >= BAD_LOSS:
                return QBrush(QColor(self._semantic["bad"]))
            if hop.loss_pct >= WARN_LOSS:
                return QBrush(QColor(self._semantic["warn"]))
        if col == 1 and (hop.ip is None or hop.ttl == 0):
            # No address (silent hop) or the destination placeholder: dim the host cell.
            return QBrush(QColor(self._colors["text_dim"]))
        return None      # plain text is style.qss's job: $text, or $accent_text selected


class TrendDelegate(QStyledItemDelegate):
    """Draws the Loss% cell's trend triangle in a gutter at the right of the cell.

    Qt's own decoration handling pins a DecorationRole pixmap to the LEFT edge of the
    item while the number stays right-aligned, so the two drift apart as the column
    widens and the triangle ends up under the neighbouring heading. Reserving a fixed
    gutter instead of measuring the text keeps the triangle beside its number at any
    column width, and keeps every number in the column aligned with every other -
    the gutter is reserved whether or not this particular row has a triangle."""

    GAP = 6      # px between the number and the triangle

    def _gutter(self) -> int:
        return TREND_PX + self.GAP

    def initStyleOption(self, option, index) -> None:
        # paint() re-runs this internally, so stripping the decoration anywhere else
        # is overwritten and the triangle is drawn twice - once by Qt at the cell's
        # left edge, once by us.
        super().initStyleOption(option, index)
        option.icon = QIcon()
        option.features &= ~QStyleOptionViewItem.HasDecoration

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + self._gutter())
        return size

    def paint(self, painter, option, index) -> None:
        option = QStyleOptionViewItem(option)
        cell = option.rect
        option.rect = cell.adjusted(0, 0, -self._gutter(), 0)
        super().paint(painter, option, index)
        icon = index.data(Qt.DecorationRole)
        if icon is None:
            return
        ratio = icon.devicePixelRatio()
        x = option.rect.right() + self.GAP
        y = cell.center().y() - icon.height() / ratio / 2 + 1
        painter.drawPixmap(QPoint(round(x), round(y)), icon)


class HopTable(QTableView):
    destination_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model_ = HopTableModel(self)
        self.setModel(self.model_)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setShowGrid(False)
        self.setSortingEnabled(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(30)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)  # Host
        self.setContextMenuPolicy(Qt.ActionsContextMenu)
        self.trend_delegate = TrendDelegate(self)
        self.setItemDelegateForColumn(2, self.trend_delegate)

        for label, slot, shortcut in (
            ("Copy IP", self.copy_ip, QKeySequence.Copy),
            ("Copy hostname", self.copy_host, None),
            ("Copy row", self.copy_row, None),
            ("Copy table", self.copy_table, None),
            ("Set as destination", self.set_as_destination, None),
        ):
            action = QAction(label, self)
            action.triggered.connect(slot)
            if shortcut is not None:
                action.setShortcut(shortcut)
                action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.addAction(action)
            if label == "Set as destination":
                # The window greys this out while a trace is paused - a paused run
                # keeps probing the old destination, so retargeting it is blocked.
                self.set_destination_action = action

    def mousePressEvent(self, event) -> None:
        # Clicking the empty viewport below the last row otherwise leaves the old row
        # selected, and every context action then acts on a row the user is not
        # pointing at. Covers the right button too, which is what the context menu
        # rides on - Qt.ActionsContextMenu means contextMenuEvent is never called.
        if not self.indexAt(event.pos()).isValid():
            self.clearSelection()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        # A table taller than its viewport has no blank space to click, so Escape is
        # the only way left to drop the highlight.
        if event.key() == Qt.Key_Escape:
            self.clearSelection()
            return
        super().keyPressEvent(event)

    def set_hops(self, hops: list, target: str = "") -> None:
        self.model_.target = target
        self.model_.set_hops(hops)

    def apply_theme(self, theme) -> None:
        self.model_.apply_theme_colors(theme.colors, theme.semantic)

    def selected_hop(self):
        rows = self.selectionModel().selectedRows()
        return self.model_.hop_at(rows[0].row()) if rows else None

    # -- copy actions ------------------------------------------------------

    @staticmethod
    def _to_clipboard(text: str) -> None:
        if text:
            QApplication.clipboard().setText(text)

    def copy_ip(self) -> None:
        hop = self.selected_hop()
        self._to_clipboard(hop.ip if hop and hop.ip else "")

    def copy_host(self) -> None:
        hop = self.selected_hop()
        self._to_clipboard(hop.label if hop and hop.ip else "")

    def copy_row(self) -> None:
        hop = self.selected_hop()
        if hop is None:
            return
        # The export renderer, not the display one: what leaves the app as data
        # must match Copy table / CSV / JSON. DASH stays a display artifact.
        self._to_clipboard("\t".join(_row(hop)))

    def copy_table(self) -> None:
        self._to_clipboard(to_text(self.model_.target, self.model_.hops()))

    def set_as_destination(self) -> None:
        """A hop that never replied has no address to aim at, so it sends nothing."""
        hop = self.selected_hop()
        if hop is not None and hop.ip:
            self.destination_requested.emit(hop.ip)
