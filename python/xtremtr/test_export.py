"""Export tests. Run: python3 -m xtremtr.test_export [name-filter]"""

import sys

from .test_engine import run_tests


def _sample_hops():
    from .engine import HopStats
    a = HopStats(ttl=1)
    a.record(1.0, "192.168.1.1")
    a.record(3.0, "192.168.1.1")
    a.host = "router.lan"
    b = HopStats(ttl=2)
    b.record(None, None)
    c = HopStats(ttl=3)
    c.record(14.0, "8.8.8.8")
    c.host = "dns.google"
    return [a, b, c]


def test_export_columns_are_the_nine_expected():
    from .export import COLUMNS
    assert COLUMNS == ("#", "Host", "Loss%", "Sent", "Recv", "Last", "Avg", "Best", "Worst"), \
        COLUMNS


def test_export_text_is_aligned_and_complete():
    from .export import to_text
    out = to_text("8.8.8.8", _sample_hops())
    lines = out.splitlines()
    assert "8.8.8.8" in lines[0], lines[0]
    assert "router.lan" in out and "dns.google" in out
    assert "???" in out                       # the silent hop
    assert "100.0" in out                     # its loss percentage

    header = next(ln for ln in lines if ln.lstrip().startswith("#"))
    body = [ln for ln in lines if ln[:1].isdigit()]
    assert len(body) == 3, body
    # Every column starts at a fixed offset, so the first character of a column
    # is never a space on any row. Scrambled per-column padding breaks this.
    for name in ("Host", "Loss%", "Sent"):
        col = header.index(name)
        for ln in body:
            assert ln[col] != " ", f"{name} misaligned in {ln!r}"


def test_export_csv_has_header_and_one_row_per_hop():
    import csv
    import io
    from .export import COLUMNS, to_csv
    rows = list(csv.reader(io.StringIO(to_csv("8.8.8.8", _sample_hops()))))
    assert rows[0] == list(COLUMNS), rows[0]
    assert len(rows) == 4, rows
    assert rows[1][1] == "router.lan", rows[1]
    assert rows[2][1] == "???", rows[2]
    assert rows[2][2] == "100.0", rows[2]
    # Last, Avg, Best and Worst are all absent for a hop that never replied
    assert rows[2][5:9] == ["", "", "", ""], rows[2]


def test_export_json_roundtrips_to_typed_values():
    import json
    from .export import to_json
    doc = json.loads(to_json("8.8.8.8", _sample_hops()))
    assert doc["target"] == "8.8.8.8"
    assert len(doc["hops"]) == 3
    first = doc["hops"][0]
    assert first["ttl"] == 1
    assert first["host"] == "router.lan"
    assert first["sent"] == 2 and first["recv"] == 2
    assert first["avg"] == 2.0
    silent = doc["hops"][1]
    assert silent["loss_pct"] == 100.0
    # null, not the string "-" or "", for every absent timing
    for key in ("last", "avg", "best", "worst"):
        assert silent[key] is None, (key, silent[key])


def test_export_html_escapes_and_contains_every_hop():
    from .engine import HopStats
    from .export import to_html
    evil = HopStats(ttl=1)
    evil.record(1.0, "10.0.0.1")
    evil.host = "<script>alert(1)</script>"
    out = to_html("a<b", [evil])
    assert "<table" in out and "</table>" in out
    assert "<script>" not in out, "hostname was not escaped"
    assert "&lt;script&gt;" in out
    assert "a&lt;b" in out


def test_export_serialize_dispatches_every_format():
    from .export import EXTENSIONS, FORMATS_ORDER, serialize
    hops = _sample_hops()
    for fmt in FORMATS_ORDER:
        out = serialize(fmt, "8.8.8.8", hops)
        assert isinstance(out, str) and out.strip(), fmt
        assert fmt in EXTENSIONS, fmt


def test_export_folds_a_note_into_the_host_cell():
    from .engine import HopStats
    from .export import _row
    h = HopStats(ttl=2)
    h.record(4.0, "10.0.0.1", "host unreachable")
    assert h.note == "host unreachable"
    row = _row(h)
    assert row[1] == "10.0.0.1 (host unreachable)", row[1]
    # The reason travels only in the Host cell; ip/host themselves stay clean.
    assert h.ip == "10.0.0.1" and h.host is None


def test_export_json_carries_the_note_field():
    import json
    from .engine import HopStats
    from .export import to_json
    a = HopStats(ttl=1)
    a.record(1.0, "10.0.0.1")                 # clean hop: note is empty
    b = HopStats(ttl=2)
    b.record(4.0, "10.0.0.2", "no route")     # a responding unreachable
    doc = json.loads(to_json("9.9.9.9", [a, b]))
    assert doc["hops"][0]["note"] == "", doc["hops"][0]
    assert doc["hops"][1]["note"] == "no route", doc["hops"][1]


def test_export_excludes_the_destination_placeholder_from_every_format():
    import csv
    import io
    import json
    from .engine import HopStats
    from .export import serialize
    real = HopStats(ttl=1)
    real.record(1.0, "10.0.0.1")
    placeholder = HopStats(ttl=0, ip="9.9.9.9", note="no response")
    hops = [real, placeholder]

    csv_rows = list(csv.reader(io.StringIO(serialize("csv", "9.9.9.9", hops))))
    assert len(csv_rows) == 2, csv_rows                      # header + one real hop
    doc = json.loads(serialize("json", "9.9.9.9", hops))
    assert [h["ttl"] for h in doc["hops"]] == [1], doc["hops"]
    for fmt in ("text", "html"):
        out = serialize(fmt, "9.9.9.9", hops)
        assert "no response" not in out, fmt


def test_export_handles_no_hops():
    import csv
    import io
    import json
    from .export import COLUMNS, serialize
    assert "8.8.8.8" in serialize("text", "8.8.8.8", [])
    csv_rows = list(csv.reader(io.StringIO(serialize("csv", "8.8.8.8", []))))
    assert csv_rows == [list(COLUMNS)], csv_rows      # header only, no data rows
    assert json.loads(serialize("json", "8.8.8.8", []))["hops"] == []
    html = serialize("html", "8.8.8.8", [])
    assert "<table" in html and "</table>" in html


def test_export_keeps_dest_row_drops_placeholder():
    # The empty "no response" placeholder (ttl 0, sent 0) is excluded; the tcp/udp
    # destination row (ttl 0 with real data) is kept and its "#" is blank.
    from .export import _measured, _row
    from .engine import HopStats
    real = HopStats(ttl=1)
    real.record(1.0, "10.0.0.1")
    placeholder = HopStats(ttl=0, ip="8.8.8.8", note="no response")
    dest = HopStats(ttl=0)
    for _ in range(5):
        dest.record(21.3, "8.8.8.8", "tcp :443 open")

    assert _measured([real, placeholder]) == [real]
    assert _measured([real, dest]) == [real, dest]
    row = _row(dest)
    assert row[0] == "", row
    assert row[1] == "8.8.8.8 (tcp :443 open)", row


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
