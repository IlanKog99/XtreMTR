"""Hop table tests. Run: QT_QPA_PLATFORM=offscreen python3 -m xtremtr.test_hoptable [filter]"""

import sys

from PySide6.QtCore import Qt  # noqa: E402

from .test_engine import run_tests
from .test_ui import _app, _hops
from .theme import SEMANTIC

DARK = SEMANTIC["dark"]
# The decorative half of a palette: enough for the model, no meaning colours in it.
_CHROME = {"text": "#ffffff", "text_dim": "#b0b0b0", "accent_text": "#ffffff"}


def test_model_reports_shape_and_headers():
    from .export import COLUMNS
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops(_hops())
    assert m.rowCount() == 3
    assert m.columnCount() == len(COLUMNS)
    for col, name in enumerate(COLUMNS):
        assert m.headerData(col, Qt.Horizontal, Qt.DisplayRole) == name


def test_model_header_alignment_matches_the_cells_below_it():
    from .export import COLUMNS
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops(_hops())
    right = int(Qt.AlignRight | Qt.AlignVCenter)
    left = int(Qt.AlignLeft | Qt.AlignVCenter)
    for col in range(len(COLUMNS)):
        header = m.headerData(col, Qt.Horizontal, Qt.TextAlignmentRole)
        # data() returns None for a text column: the view's own left default.
        cell = m.data(m.index(0, col), Qt.TextAlignmentRole) or left
        # Only column 1 (Host) is text; the other eight are numbers, right-aligned.
        assert header == (left if col == 1 else right), (COLUMNS[col], header)
        assert cell == header, (COLUMNS[col], header, cell)


def test_model_renders_cells_the_way_the_table_shows_them():
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops(_hops())

    def cell(row, col):
        return m.data(m.index(row, col), Qt.DisplayRole)

    assert cell(0, 0) == "1"
    assert cell(0, 1) == "router.lan"
    assert cell(0, 2) == "0.0"
    assert cell(0, 6) == "2.0"          # avg of 1.0 and 3.0
    assert cell(1, 1) == "???"          # silent hop
    assert cell(1, 2) == "100.0"
    assert cell(1, 5) == "—"       # em dash for an absent value
    assert cell(2, 1) == "dns.google"
    assert cell(2, 2) == "25.0"


def test_model_colours_loss_by_severity():
    from .hoptable import BAD_LOSS, WARN_LOSS, HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops(_hops())
    m.apply_theme_colors(_CHROME, DARK)
    ok = m.data(m.index(0, 2), Qt.ForegroundRole)
    warn = m.data(m.index(2, 2), Qt.ForegroundRole)
    bad = m.data(m.index(1, 2), Qt.ForegroundRole)
    assert ok is None or ok.color().name() == "#ffffff"
    assert warn.color().name() == DARK["warn"], (WARN_LOSS, warn.color().name())
    assert bad.color().name() == DARK["bad"], (BAD_LOSS, bad.color().name())


def test_model_row_count_follows_the_hop_list_growing_and_shrinking():
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops(_hops()[:1])
    assert m.rowCount() == 1
    m.set_hops(_hops())                  # hops discovered: the growth path
    assert m.rowCount() == 3
    assert m.data(m.index(2, 1), Qt.DisplayRole) == "dns.google"
    m.set_hops(_hops()[:1])
    assert m.rowCount() == 1
    m.set_hops([])
    assert m.rowCount() == 0
    assert m.data(m.index(0, 0), Qt.DisplayRole) is None


def test_table_copy_ip_puts_only_the_address_on_the_clipboard():
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    t.set_hops(_hops(), "8.8.8.8")
    t.selectRow(0)
    t.copy_ip()
    assert app.clipboard().text() == "192.168.1.1", app.clipboard().text()


def test_table_copy_ip_on_a_silent_hop_copies_nothing():
    from .hoptable import HopTable
    app = _app()
    app.clipboard().setText("sentinel")
    t = HopTable()
    t.set_hops(_hops(), "8.8.8.8")
    t.selectRow(1)
    t.copy_ip()
    assert app.clipboard().text() == "sentinel"


def test_table_copy_host_falls_back_to_the_address():
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    hops = _hops()
    hops[0].host = None
    t.set_hops(hops, "8.8.8.8")
    t.selectRow(0)
    t.copy_host()
    assert app.clipboard().text() == "192.168.1.1"


def test_table_copy_table_matches_the_text_export():
    from .export import to_text
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    hops = _hops()
    t.set_hops(hops, "8.8.8.8")
    t.copy_table()
    assert app.clipboard().text() == to_text("8.8.8.8", hops)


def test_table_selection_and_copy_survive_a_poll_refresh():
    """The poll calls set_hops every 150 ms; a model reset there would clear the
    selection and silently break every copy action mid-trace."""
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    hops = _hops()
    t.set_hops(hops, "8.8.8.8")
    t.selectRow(0)
    app.clipboard().setText("sentinel")
    hops[0].record(5.0, "192.168.1.1")   # what one poll tick actually changes
    t.set_hops(hops, "8.8.8.8")          # same row count
    assert t.selectionModel().selectedRows(), "the poll cleared the selection"
    assert t.selected_hop() is hops[0]
    t.copy_ip()
    assert app.clipboard().text() == "192.168.1.1", app.clipboard().text()
    assert t.model_.data(t.model_.index(0, 5), Qt.DisplayRole) == "5.0"  # refreshed


def test_table_copy_row_agrees_with_the_csv_row():
    import csv
    import io
    from .export import to_csv
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    hops = _hops()
    t.set_hops(hops, "8.8.8.8")
    t.selectRow(1)                       # the silent hop: every timing absent
    t.copy_row()
    copied = app.clipboard().text().split("\t")
    csv_row = list(csv.reader(io.StringIO(to_csv("8.8.8.8", hops))))[2]
    assert copied == csv_row, (copied, csv_row)


def test_table_copy_row_is_tab_separated():
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    t.set_hops(_hops(), "8.8.8.8")
    t.selectRow(0)
    t.copy_row()
    parts = app.clipboard().text().split("\t")
    assert parts[0] == "1" and parts[1] == "router.lan", parts


def test_table_has_exactly_the_expected_context_actions():
    from .hoptable import HopTable
    _app()
    t = HopTable()
    assert [a.text() for a in t.actions()] == [
        "Copy IP", "Copy hostname", "Copy row", "Copy table", "Set as destination"]


def test_table_set_as_destination_reports_only_hops_that_replied():
    from .hoptable import HopTable
    _app()
    t = HopTable()
    t.set_hops(_hops(), "8.8.8.8")
    seen = []
    t.destination_requested.connect(seen.append)
    action = next(a for a in t.actions() if a.text() == "Set as destination")

    t.selectRow(1)          # the ??? hop: no address to trace to, so nothing is sent
    action.trigger()
    assert seen == [], seen

    t.selectRow(0)          # and the positive control, so a do-nothing slot fails here
    action.trigger()
    assert seen == ["192.168.1.1"], seen


def test_table_right_click_on_blank_space_drops_the_stale_selection():
    # Every context action reads the selection, so a right-click on empty viewport
    # must not leave the previous row selected - Set as destination would retarget
    # the trace at a row the user never pointed at. Driven as a real click: under
    # Qt.ActionsContextMenu, contextMenuEvent is never called, so calling it
    # directly would test a path the application does not have.
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from .hoptable import HopTable
    _app()
    t = HopTable()
    t.resize(600, 400)
    t.set_hops(_hops(), "8.8.8.8")
    t.selectRow(0)
    blank = QPoint(5, 380)
    assert not t.indexAt(blank).isValid(), "picked a point that is still on a row"
    QTest.mouseClick(t.viewport(), Qt.RightButton, Qt.NoModifier, blank)
    assert t.selected_hop() is None, t.selected_hop()


def test_table_left_click_on_blank_space_drops_the_selection():
    # Clicking another row moves the selection, but clicking the empty viewport below
    # the last row left it stuck: Qt keeps the old row highlighted and the user has no
    # way to get rid of it. Same reason the context menu clears it.
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from .hoptable import HopTable
    _app()
    t = HopTable()
    t.resize(600, 400)
    t.set_hops(_hops(), "8.8.8.8")
    t.selectRow(0)
    assert t.selected_hop() is not None, "nothing selected, so nothing to clear"
    blank = QPoint(5, 380)
    assert not t.indexAt(blank).isValid(), "picked a point that is still on a row"
    QTest.mouseClick(t.viewport(), Qt.LeftButton, Qt.NoModifier, blank)
    assert t.selected_hop() is None, t.selected_hop()


def test_table_ctrl_c_is_scoped_to_the_table_not_the_window():
    from PySide6.QtGui import QKeySequence
    from .hoptable import HopTable
    _app()
    t = HopTable()
    copy_ip = next(a for a in t.actions() if a.text() == "Copy IP")
    assert QKeySequence(QKeySequence.Copy) in copy_ip.shortcuts(), copy_ip.shortcuts()
    # WidgetWithChildrenShortcut is what stops Ctrl+C becoming window-wide
    assert copy_ip.shortcutContext() == Qt.WidgetWithChildrenShortcut, \
        copy_ip.shortcutContext()


def test_table_actions_are_wired_to_the_right_slots():
    from .export import to_text
    from .hoptable import HopTable
    app = _app()
    t = HopTable()
    hops = _hops()
    t.set_hops(hops, "8.8.8.8")
    t.selectRow(0)
    actions = {a.text(): a for a in t.actions()}
    # Trigger through the action, not the method, so a mis-wired connect fails here
    for label, expected in (("Copy IP", "192.168.1.1"),
                            ("Copy hostname", "router.lan"),
                            ("Copy table", to_text("8.8.8.8", hops))):
        app.clipboard().setText("sentinel")
        actions[label].trigger()
        assert app.clipboard().text() == expected, label
    app.clipboard().setText("sentinel")
    actions["Copy row"].trigger()
    assert app.clipboard().text().split("\t")[:2] == ["1", "router.lan"]


def test_model_renders_the_destination_placeholder():
    from .engine import HopStats
    from .hoptable import DASH, HopTableModel
    _app()
    m = HopTableModel()
    placeholder = HopStats(ttl=0, ip="9.9.9.9", note="no response")
    m.set_hops(_hops() + [placeholder])
    m.apply_theme_colors(_CHROME, DARK)
    row = len(_hops())

    def cell(col):
        return m.data(m.index(row, col), Qt.DisplayRole)

    assert cell(0) == "→", cell(0)                         # destination arrow, not a number
    assert cell(1) == "9.9.9.9 · no response", cell(1)     # target + the note
    for col in (2, 3, 4, 5, 6, 7, 8):                      # every numeric cell is a dash
        assert cell(col) == DASH, (col, cell(col))
    # The placeholder host cell reads dim even though it carries a (target) address.
    dim = m.data(m.index(row, 1), Qt.ForegroundRole)
    assert dim.color().name() == "#b0b0b0", dim.color().name()


def test_model_renders_a_tcp_dest_row_with_real_numbers_not_dashes():
    # A tcp/udp destination row is also ttl==0 but, once probed, has sent>0: it must
    # show its real loss/rtt and its note, and only the arrow in the # column - the
    # dashes are for the never-probed placeholder alone.
    from .engine import HopStats
    from .hoptable import DASH, HopTableModel
    _app()
    m = HopTableModel()
    dest = HopStats(ttl=0)
    dest.record(3.0, "9.9.9.9", "tcp :443 open")
    dest.record(5.0, "9.9.9.9", "tcp :443 open")
    m.set_hops(_hops() + [dest])
    m.apply_theme_colors(_CHROME, DARK)
    row = len(_hops())

    def cell(col):
        return m.data(m.index(row, col), Qt.DisplayRole)

    assert cell(0) == "→", cell(0)                          # destination arrow
    assert cell(1) == "9.9.9.9 · tcp :443 open", cell(1)    # target + tcp note
    assert cell(2) == "0.0", cell(2)                        # loss%, a real number
    assert cell(3) == "2", cell(3)                          # sent
    assert cell(4) == "2", cell(4)                          # recv
    assert cell(5) == "5.0", cell(5)                        # last
    assert cell(5) != DASH


def test_model_appends_a_reason_to_a_real_hop_with_a_note():
    from .engine import HopStats
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    hop = HopStats(ttl=2)
    hop.record(4.0, "10.0.0.1", "host unreachable")
    m.set_hops([hop])
    assert m.data(m.index(0, 1), Qt.DisplayRole) == "10.0.0.1 · host unreachable"
    # The address itself is untouched, so Copy IP / Set-as-destination stay clean.
    assert hop.ip == "10.0.0.1"


def test_model_dims_the_hostname_of_a_silent_hop():
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops(_hops())
    m.apply_theme_colors(_CHROME, DARK)
    silent = m.data(m.index(1, 1), Qt.ForegroundRole)   # the ??? cell
    assert silent.color().name() == "#b0b0b0", silent.color().name()
    # An ordinary cell carries no brush at all: style.qss already paints plain text
    # ($text on QWidget) and selected text ($accent_text), and a model brush would
    # override both - which is what made a selected row unreadable.
    assert m.data(m.index(0, 1), Qt.ForegroundRole) is None
    assert m.data(m.index(0, 2), Qt.ForegroundRole) is None      # 0% loss
    assert m.data(m.index(0, 6), Qt.ForegroundRole) is None      # a timing cell


def test_stylesheet_states_the_selected_row_colours_outright():
    """Windows paints item backgrounds itself and ignores selection-background-color
    while still honouring selection-color, which left the selected row's text
    $accent_text on an unchanged row background - invisible in every theme whose
    $accent_text does not happen to match. An explicit ::item:selected rule wins over
    both the platform style and any model brush. Cannot be caught by rendering here:
    the Fusion style on Linux gets it right either way."""
    from .theme import build_qss, discover
    for key, theme in sorted(discover().items()):
        qss = build_qss(theme)
        rule = [line for line in qss.splitlines()
                if line.startswith("QTableView::item:selected")]
        assert rule, f"{key}: no QTableView::item:selected rule"
        assert theme.colors["accent"] in rule[0], (key, rule[0])
        assert theme.colors["accent_text"] in rule[0], (key, rule[0])


def _trending(direction):
    """A hop whose recent loss rate has just jumped (+1) or just cleared (-1)."""
    from .engine import HopStats
    h = HopStats(ttl=7)
    early, late = ([False] * 40, [True] * 5) if direction > 0 else ([True] * 40, [False] * 5)
    for lost in early + late:
        h.record(None if lost else 5.0, "10.0.0.7")
    return h


def test_model_shows_the_trend_triangle_as_its_own_icon():
    # The triangle is a decoration, not part of the text, so it can carry the trend
    # colour while the number keeps the colour that says how bad the loss is.
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops([_trending(1), _trending(-1)] + _hops())
    m.apply_theme_colors(_CHROME, DARK)

    def cell(row):
        return m.data(m.index(row, 2), Qt.DisplayRole)

    def icon(row):
        return m.data(m.index(row, 2), Qt.DecorationRole)

    assert cell(0) == "11.1", cell(0)          # the number alone, no glyph
    assert cell(1) == "88.9", cell(1)
    assert icon(0) is not None and not icon(0).isNull(), "no rising icon"
    assert icon(1) is not None and not icon(1).isNull(), "no falling icon"
    for row in (2, 3, 4):                      # steady hops carry neither
        assert cell(row) in ("0.0", "100.0", "25.0"), cell(row)
        assert icon(row) is None, (row, icon(row))


def test_model_trend_icon_is_coloured_by_direction():
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops([_trending(1), _trending(-1)])
    m.apply_theme_colors(_CHROME, DARK)
    for row, expected in ((0, DARK["bad"]), (1, DARK["good"])):
        image = m.data(m.index(row, 2), Qt.DecorationRole).toImage()
        counts = {}
        for y in range(image.height()):
            for x in range(image.width()):
                pixel = image.pixelColor(x, y)
                if pixel.alpha() > 200:        # antialiased edges land a shade off
                    counts[pixel.name()] = counts.get(pixel.name(), 0) + 1
        assert counts, (row, "nothing drawn")
        dominant = max(counts, key=counts.get)
        assert dominant == expected, (row, dominant, sorted(counts))


def test_model_number_keeps_its_severity_colour_while_trending():
    """The whole point of the split: 88.9% loss stays red even while recovering, so a
    dying hop never reads as healthy just because it is improving."""
    from .hoptable import HopTableModel
    _app()
    m = HopTableModel()
    m.set_hops([_trending(1), _trending(-1)])
    m.apply_theme_colors(_CHROME, DARK)
    # Positive control: without it this passes with the whole decoration deleted,
    # since it would then be asserting nothing but the pre-existing severity rule.
    for row in (0, 1):
        assert m.data(m.index(row, 2), Qt.DecorationRole) is not None, row
    rising = m.data(m.index(0, 2), Qt.ForegroundRole)     # 11.1% loss, climbing
    falling = m.data(m.index(1, 2), Qt.ForegroundRole)    # 88.9% loss, recovering
    assert rising.color().name() == DARK["warn"], rising.color().name()
    assert falling.color().name() == DARK["bad"], falling.color().name()


def test_trend_triangle_never_leaves_the_app_as_data():
    import csv
    import io
    from .export import to_csv, to_html, to_json, to_text
    from .hoptable import HopTable
    from .theme import get
    app = _app()
    t = HopTable()
    hops = [_trending(1), _trending(-1)]
    t.set_hops(hops, "8.8.8.8")
    t.apply_theme(get("adwaita-dark"))     # the icon needs theme colours to exist
    # Positive control first: without it every assertion below passes vacuously.
    for row in (0, 1):
        assert t.model_.data(t.model_.index(row, 2), Qt.DecorationRole) is not None, \
            f"positive control: row {row} is not showing a trend triangle at all"

    for fmt in (to_csv, to_html, to_json, to_text):
        rendered = fmt("8.8.8.8", hops)
        assert "▲" not in rendered and "▼" not in rendered, fmt.__name__

    t.selectRow(0)
    t.copy_row()
    copied = app.clipboard().text().split("\t")
    csv_row = list(csv.reader(io.StringIO(to_csv("8.8.8.8", hops))))[1]
    assert copied == csv_row, (copied, csv_row)
    t.copy_table()
    assert app.clipboard().text() == to_text("8.8.8.8", hops)


def test_table_escape_drops_the_selection_when_there_is_no_blank_space():
    # A trace longer than the viewport leaves no empty pixel to click, so without
    # this the highlight cannot be dismissed at all.
    from PySide6.QtCore import Qt as QtC
    from PySide6.QtTest import QTest
    from .hoptable import HopTable
    _app()
    t = HopTable()
    t.resize(600, 120)                       # 4 rows tall at most
    t.set_hops(_hops(), "8.8.8.8")
    t.selectRow(0)
    assert t.selected_hop() is not None
    QTest.keyClick(t, QtC.Key_Escape)
    assert t.selected_hop() is None, t.selected_hop()


def test_model_trend_icon_takes_the_selection_colour_on_a_selected_row():
    # The stylesheet repaints a selected row $accent, but a decoration pixmap gets no
    # such override - success against accent is 1.02:1 in nord, an invisible triangle.
    from .hoptable import HopTable
    from .theme import get
    _app()
    theme = get("nord")
    t = HopTable()
    t.set_hops([_trending(-1)] + _hops(), "8.8.8.8")
    t.apply_theme(theme)
    unselected = t.model_.data(t.model_.index(0, 2), Qt.DecorationRole).toImage()
    t.selectRow(0)
    selected = t.model_.data(t.model_.index(0, 2), Qt.DecorationRole).toImage()
    assert unselected.pixelColor(4, 3).name() == theme.semantic["good"]
    assert selected.pixelColor(4, 3).name() == theme.colors["accent_text"], \
        selected.pixelColor(4, 3).name()


def test_model_trend_icon_does_not_abort_without_a_gui_application():
    # QPixmap without a QGuiApplication is a SIGABRT, not an exception, so this has
    # to run out of process to prove anything.
    import subprocess
    import sys as _sys
    from pathlib import Path
    root = Path(__file__).parent.parent
    code = ("import sys; sys.path.insert(0, %r);"
            "from xtremtr.hoptable import _trend_icon;"
            "print('returned', _trend_icon(1, '#ff0000', 1.0))" % str(root))
    done = subprocess.run([_sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, (done.returncode, done.stderr[-400:])
    assert "returned None" in done.stdout, done.stdout


def test_table_paints_the_trend_triangle_beside_the_number_not_at_the_cell_edge():
    """Reported from Windows: the triangle "doesn't appear at all or just is not
    visible inline". Qt pins a DecorationRole pixmap to the left edge of the item
    while the number stays right-aligned, so the two drift apart as the column grows
    and the triangle lands under the neighbouring heading. Every triangle pixel must
    sit in the right-hand half of the cell - which also fails if it is drawn twice."""
    from .hoptable import HopTable
    from .theme import get
    _app()
    theme = get("adwaita-dark")
    t = HopTable()
    t.resize(900, 200)
    t.apply_theme(theme)
    t.set_hops([_trending(1)] + _hops(), "8.8.8.8")
    # the viewport, not the widget: visualRect is in viewport coordinates and a
    # whole-widget grab includes the header, which shifts every row down
    image = t.viewport().grab().toImage()
    cell = t.visualRect(t.model_.index(0, 2))
    wanted = theme.semantic["bad"]
    xs = [x for x in range(cell.left(), cell.right() + 1)
          for y in range(cell.top(), cell.bottom() + 1)
          if image.pixelColor(x, y).name() == wanted]
    assert xs, "no triangle painted in the Loss% cell at all"
    assert min(xs) > cell.center().x(), \
        f"triangle at x={min(xs)} but the cell spans {cell.left()}-{cell.right()}"


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
