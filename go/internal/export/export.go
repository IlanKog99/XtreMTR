// Package export turns a slice of engine.HopStats into CSV, JSON, plain-text
// or HTML. A straight port of XtreMTR's export.py.
package export

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"html"
	"math"
	"strconv"
	"strings"

	"gotr/internal/engine"
)

// COLUMNS is the fixed header/column order shared by every renderer.
var COLUMNS = []string{"#", "Host", "Loss%", "Sent", "Recv", "Last", "Avg", "Best", "Worst"}

// Extensions maps a format key to its file extension.
var Extensions = map[string]string{"csv": "csv", "html": "html", "json": "json", "text": "txt"}

// FormatLabels maps a format key to its human-readable label.
var FormatLabels = map[string]string{"csv": "CSV", "html": "HTML", "json": "JSON", "text": "Plain text"}

// ms formats an RTT pointer to one decimal, or "" when there's no reading.
func ms(v *float64) string {
	if v == nil {
		return ""
	}
	return fmt.Sprintf("%.1f", *v)
}

// Row renders one hop as the nine COLUMNS cells. An unreachable hop's reason is
// folded into the Host cell (e.g. "10.0.0.1 (no route)") so exports carry it too.
// The appended tcp/udp destination row has TTL 0 (no hop number): its "#" is blank.
func Row(h engine.HopStats) []string {
	label := h.Label()
	if h.Note != "" {
		label += " (" + h.Note + ")"
	}
	num := ""
	if h.TTL >= 1 {
		num = strconv.Itoa(h.TTL)
	}
	return []string{
		num,
		label,
		fmt.Sprintf("%.1f", h.LossPct()),
		strconv.Itoa(h.Sent),
		strconv.Itoa(h.Recv),
		ms(h.Last),
		ms(h.Avg()),
		ms(h.Best),
		ms(h.Worst),
	}
}

// measured drops the "no response" placeholder — the only TTL-0 row, and it carries
// no probes. The tcp/udp destination row is numbered (its ICMP hop, or one past the
// last answered hop), so it is a normal row and always kept.
func measured(hops []engine.HopStats) []engine.HopStats {
	out := make([]engine.HopStats, 0, len(hops))
	for _, h := range hops {
		if h.TTL == 0 && h.Sent == 0 {
			continue
		}
		out = append(out, h)
	}
	return out
}

// ToCSV renders the hop table as CSV: header row, then one row per hop.
func ToCSV(target string, hops []engine.HopStats) string {
	var buf bytes.Buffer
	w := csv.NewWriter(&buf)
	w.Write(COLUMNS)
	for _, h := range hops {
		w.Write(Row(h))
	}
	w.Flush()
	return buf.String()
}

// ToText renders the hop table as aligned plain text with a dashed underline.
func ToText(target string, hops []engine.HopStats) string {
	rows := [][]string{COLUMNS}
	for _, h := range hops {
		rows = append(rows, Row(h))
	}

	widths := make([]int, len(COLUMNS))
	for _, row := range rows {
		for i, cell := range row {
			if len(cell) > widths[i] {
				widths[i] = len(cell)
			}
		}
	}

	lines := []string{fmt.Sprintf("XtreMTR trace to %s", target), ""}
	for i, row := range rows {
		cells := make([]string, len(row))
		for c, cell := range row {
			cells[c] = cell + strings.Repeat(" ", widths[c]-len(cell))
		}
		lines = append(lines, strings.TrimRight(strings.Join(cells, "  "), " "))
		if i == 0 {
			dashes := make([]string, len(widths))
			for c, w := range widths {
				dashes[c] = strings.Repeat("-", w)
			}
			lines = append(lines, strings.Join(dashes, "  "))
		}
	}
	return strings.Join(lines, "\n") + "\n"
}

// round4 rounds to 4 decimal places, matching Python's banker's round(v, 4).
func round4(v float64) float64 {
	return math.RoundToEven(v*1e4) / 1e4
}

// strOrNull returns nil for "" so it marshals to JSON null instead of "".
func strOrNull(s string) any {
	if s == "" {
		return nil
	}
	return s
}

// roundOrNull rounds a *float64 to 4dp, or nil when the pointer is nil.
func roundOrNull(v *float64) any {
	if v == nil {
		return nil
	}
	return round4(*v)
}

type jsonHop struct {
	TTL     int     `json:"ttl"`
	IP      any     `json:"ip"`
	Host    any     `json:"host"`
	Note    string  `json:"note"`
	Sent    int     `json:"sent"`
	Recv    int     `json:"recv"`
	LossPct float64 `json:"loss_pct"`
	Last    any     `json:"last"`
	Avg     any     `json:"avg"`
	Best    any     `json:"best"`
	Worst   any     `json:"worst"`
}

// ToJSON renders the hop table as the {target, hops:[...]} document.
func ToJSON(target string, hops []engine.HopStats) string {
	jsonHops := make([]jsonHop, len(hops))
	for i, h := range hops {
		jsonHops[i] = jsonHop{
			TTL:     h.TTL,
			IP:      strOrNull(h.IP),
			Host:    strOrNull(h.Host),
			Note:    h.Note,
			Sent:    h.Sent,
			Recv:    h.Recv,
			LossPct: round4(h.LossPct()),
			Last:    roundOrNull(h.Last),
			Avg:     roundOrNull(h.Avg()),
			Best:    roundOrNull(h.Best),
			Worst:   roundOrNull(h.Worst),
		}
	}
	doc := struct {
		Target string    `json:"target"`
		Hops   []jsonHop `json:"hops"`
	}{Target: target, Hops: jsonHops}

	b, err := json.MarshalIndent(doc, "", "  ")
	if err != nil {
		panic(err) // doc is all plain data; MarshalIndent cannot fail here
	}
	return string(b) + "\n"
}

// ToHTML renders the hop table as a standalone dark-themed HTML5 document.
func ToHTML(target string, hops []engine.HopStats) string {
	var head strings.Builder
	for _, c := range COLUMNS {
		head.WriteString("<th>" + html.EscapeString(c) + "</th>")
	}

	var body strings.Builder
	for _, h := range hops {
		body.WriteString("<tr>")
		for _, cell := range Row(h) {
			body.WriteString("<td>" + html.EscapeString(cell) + "</td>")
		}
		body.WriteString("</tr>")
	}

	escTarget := html.EscapeString(target)
	return "<!doctype html>\n<html><head><meta charset='utf-8'>" +
		"<title>XtreMTR - " + escTarget + "</title><style>" +
		"body{background:#242424;color:#fff;font-family:Segoe UI,sans-serif;padding:24px}" +
		"table{border-collapse:collapse;width:100%}" +
		"th{text-align:left;color:#b0b0b0;border-bottom:1px solid #3d3d3d;padding:8px}" +
		"td{padding:6px 8px;border-bottom:1px solid #2a2a2a}" +
		"tr:nth-child(even) td{background:#262626}" +
		"</style></head><body>" +
		"<h2>XtreMTR trace to " + escTarget + "</h2>" +
		"<table><thead><tr>" + head.String() + "</tr></thead><tbody>" + body.String() + "</tbody></table>" +
		"</body></html>\n"
}

// Serialize dispatches to the renderer named by format, or errors if unknown.
func Serialize(format, target string, hops []engine.HopStats) (string, error) {
	hops = measured(hops) // drop the live-only "no response" placeholder
	switch format {
	case "csv":
		return ToCSV(target, hops), nil
	case "json":
		return ToJSON(target, hops), nil
	case "text":
		return ToText(target, hops), nil
	case "html":
		return ToHTML(target, hops), nil
	default:
		return "", fmt.Errorf("unknown export format: %q", format)
	}
}
