"""Turn a list of HopStats into text, CSV, HTML or JSON."""

import csv
import io
import json
from html import escape

from .settings import FORMATS

COLUMNS = ("#", "Host", "Loss%", "Sent", "Recv", "Last", "Avg", "Best", "Worst")
FORMATS_ORDER = FORMATS
EXTENSIONS = {"csv": "csv", "html": "html", "json": "json", "text": "txt"}
FORMAT_LABELS = {"csv": "CSV", "html": "HTML", "json": "JSON", "text": "Plain text"}


def _ms(value: float | None) -> str:
    return "" if value is None else f"{value:.1f}"


def _measured(hops):
    """Drop the "no response" placeholder - the only ttl==0 row, and it carries no
    probes. The tcp/udp destination row is numbered (its ICMP hop, or one past the
    last answered hop), so it is a normal row and always kept."""
    return [h for h in hops if not (h.ttl == 0 and h.sent == 0)]


def _row(hop) -> list[str]:
    # The appended tcp/udp destination row has ttl 0 (no hop number): its "#" is blank.
    return [
        "" if hop.ttl == 0 else str(hop.ttl),
        hop.label + (f" ({hop.note})" if hop.note else ""),
        f"{hop.loss_pct:.1f}",
        str(hop.sent),
        str(hop.recv),
        _ms(hop.last),
        _ms(hop.avg),
        _ms(hop.best),
        _ms(hop.worst),
    ]


def to_text(target: str, hops) -> str:
    rows = [list(COLUMNS)] + [_row(h) for h in _measured(hops)]
    widths = [max(len(r[i]) for r in rows) for i in range(len(COLUMNS))]
    lines = [f"XtreMTR trace to {target}", ""]
    for index, row in enumerate(rows):
        lines.append("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
        if index == 0:
            lines.append("  ".join("-" * w for w in widths))
    return "\n".join(lines) + "\n"


def to_csv(target: str, hops) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(COLUMNS)
    for hop in _measured(hops):
        writer.writerow(_row(hop))
    return buf.getvalue()


def to_json(target: str, hops) -> str:
    doc = {
        "target": target,
        "hops": [
            {
                "ttl": h.ttl,
                "ip": h.ip,
                "host": h.host,
                "note": h.note,
                "sent": h.sent,
                "recv": h.recv,
                "loss_pct": round(h.loss_pct, 4),
                "last": None if h.last is None else round(h.last, 4),
                "avg": None if h.avg is None else round(h.avg, 4),
                "best": None if h.best is None else round(h.best, 4),
                "worst": None if h.worst is None else round(h.worst, 4),
            }
            for h in _measured(hops)
        ],
    }
    return json.dumps(doc, indent=2) + "\n"


def to_html(target: str, hops) -> str:
    head = "".join(f"<th>{escape(c)}</th>" for c in COLUMNS)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in _row(h)) + "</tr>"
        for h in _measured(hops)
    )
    return (
        "<!doctype html>\n<html><head><meta charset='utf-8'>"
        f"<title>XtreMTR - {escape(target)}</title><style>"
        "body{background:#242424;color:#fff;font-family:Segoe UI,sans-serif;padding:24px}"
        "table{border-collapse:collapse;width:100%}"
        "th{text-align:left;color:#b0b0b0;border-bottom:1px solid #3d3d3d;padding:8px}"
        "td{padding:6px 8px;border-bottom:1px solid #2a2a2a}"
        "tr:nth-child(even) td{background:#262626}"
        "</style></head><body>"
        f"<h2>XtreMTR trace to {escape(target)}</h2>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        "</body></html>\n"
    )


SERIALIZERS = {"text": to_text, "csv": to_csv, "html": to_html, "json": to_json}


def serialize(fmt: str, target: str, hops) -> str:
    return SERIALIZERS[fmt](target, hops)
