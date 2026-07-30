package export

import (
	"encoding/csv"
	"encoding/json"
	"reflect"
	"strings"
	"testing"

	"gotr/internal/engine"
)

// f64 hands back a fresh pointer per call so hops never alias each other's
// Last/Best/Worst.
func f64(v float64) *float64 { return &v }

// sampleHops mirrors XtreMTR's export fixture: one resolved hop with rtts,
// one unresolved hop with nil times and 100% loss.
func sampleHops() []engine.HopStats {
	return []engine.HopStats{
		{TTL: 1, IP: "192.168.1.1", Host: "router.lan", Sent: 2, Recv: 2,
			Last: f64(3.14159), Best: f64(1.0), Worst: f64(3.14159)},
		{TTL: 2, Sent: 4, Recv: 0},
	}
}

func TestRowFormat(t *testing.T) {
	hops := sampleHops()

	got := Row(hops[0])
	want := []string{"1", "router.lan", "0.0", "2", "2", "3.1", "0.0", "1.0", "3.1"}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("resolved hop Row()=%v want %v", got, want)
	}

	got = Row(hops[1])
	want = []string{"2", "???", "100.0", "4", "0", "", "", "", ""}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("unresolved hop Row()=%v want %v", got, want)
	}

	// The appended tcp/udp destination row (TTL 0) renders a blank "#" and folds
	// its note into the Host cell.
	dest := engine.HopStats{TTL: 0, IP: "8.8.8.8", Note: "tcp :443 open", Sent: 5, Recv: 5,
		Last: f64(21.3), Best: f64(20.1), Worst: f64(55.7)}
	got = Row(dest)
	if got[0] != "" || got[1] != "8.8.8.8 (tcp :443 open)" {
		t.Errorf("dest Row() #=%q host=%q want blank # and folded note", got[0], got[1])
	}
}

// TestExportKeepsDestRowDropsPlaceholder: the empty "no response" placeholder
// (TTL 0, Sent 0) is excluded from exports; the tcp/udp destination row (TTL 0
// with real Sent/RTT) is kept so an exported tcp/udp trace shows the result.
func TestExportKeepsDestRowDropsPlaceholder(t *testing.T) {
	placeholder := engine.HopStats{TTL: 0, IP: "8.8.8.8", Note: "no response"}
	destRow := engine.HopStats{TTL: 0, IP: "8.8.8.8", Note: "tcp :443 open", Sent: 5, Recv: 5,
		Last: f64(21.3), Best: f64(20.1), Worst: f64(55.7)}
	hops := []engine.HopStats{{TTL: 1, IP: "10.0.0.1", Sent: 5, Recv: 5, Last: f64(1)}, placeholder}

	// Placeholder dropped: CSV has header + 1 real hop = 2 rows.
	rows, _ := csv.NewReader(strings.NewReader(ToCSV("8.8.8.8", measured(hops)))).ReadAll()
	if len(rows) != 2 {
		t.Errorf("with placeholder: %d csv rows, want 2 (header + 1 hop)", len(rows))
	}

	// Dest row kept: header + real hop + dest = 3 rows, last carries the note.
	hops[1] = destRow
	rows, _ = csv.NewReader(strings.NewReader(ToCSV("8.8.8.8", measured(hops)))).ReadAll()
	if len(rows) != 3 {
		t.Fatalf("with dest row: %d csv rows, want 3", len(rows))
	}
	if rows[2][0] != "" || !strings.Contains(rows[2][1], "tcp :443 open") {
		t.Errorf("dest csv row=%v want blank # and the tcp note", rows[2])
	}
}

func TestCSVHeaderAndRows(t *testing.T) {
	hops := sampleHops()
	out := ToCSV("8.8.8.8", hops)

	rows, err := csv.NewReader(strings.NewReader(out)).ReadAll()
	if err != nil {
		t.Fatalf("csv parse failed: %v", err)
	}
	if !reflect.DeepEqual(rows[0], COLUMNS) {
		t.Errorf("header=%v want %v", rows[0], COLUMNS)
	}
	if len(rows) != len(hops)+1 {
		t.Errorf("row count=%d want %d", len(rows), len(hops)+1)
	}
	if rows[1][1] != "router.lan" {
		t.Errorf("row1 host=%q want router.lan", rows[1][1])
	}
	if rows[2][1] != "???" || rows[2][2] != "100.0" {
		t.Errorf("row2=%v want label=??? loss=100.0", rows[2])
	}
}

func TestJSONShape(t *testing.T) {
	hops := sampleHops()
	out := ToJSON("8.8.8.8", hops)

	var doc map[string]any
	if err := json.Unmarshal([]byte(out), &doc); err != nil {
		t.Fatalf("json parse failed: %v", err)
	}
	if doc["target"] != "8.8.8.8" {
		t.Errorf("target=%v want 8.8.8.8", doc["target"])
	}
	hopList, ok := doc["hops"].([]any)
	if !ok || len(hopList) != 2 {
		t.Fatalf("hops=%v want a 2-element list", doc["hops"])
	}

	first := hopList[0].(map[string]any)
	if first["ip"] != "192.168.1.1" || first["host"] != "router.lan" {
		t.Errorf("first hop ip/host=%v/%v", first["ip"], first["host"])
	}
	if first["sent"] != 2.0 || first["recv"] != 2.0 {
		t.Errorf("first hop sent/recv=%v/%v", first["sent"], first["recv"])
	}
	// 3.14159 rounded to 4 dp is 3.1416 -- proves real rounding, not truncation.
	if first["last"] != 3.1416 || first["worst"] != 3.1416 {
		t.Errorf("first hop last/worst=%v/%v want 3.1416", first["last"], first["worst"])
	}

	second := hopList[1].(map[string]any)
	if second["ip"] != nil || second["host"] != nil {
		t.Errorf("second hop ip/host=%v/%v want null", second["ip"], second["host"])
	}
	if second["loss_pct"] != 100.0 {
		t.Errorf("second hop loss_pct=%v want 100.0", second["loss_pct"])
	}
	for _, key := range []string{"last", "avg", "best", "worst"} {
		if second[key] != nil {
			t.Errorf("second hop %s=%v want null", key, second[key])
		}
	}
}

func TestTextAligned(t *testing.T) {
	hops := sampleHops()
	out := ToText("8.8.8.8", hops)
	if !strings.HasSuffix(out, "\n") {
		t.Fatalf("output does not end with newline")
	}
	lines := strings.Split(strings.TrimSuffix(out, "\n"), "\n")

	if !strings.Contains(lines[0], "8.8.8.8") {
		t.Errorf("first line=%q missing target", lines[0])
	}
	if lines[1] != "" {
		t.Errorf("second line=%q want blank", lines[1])
	}

	header := lines[2]
	underline := lines[3]
	if !strings.HasPrefix(header, "#") {
		t.Errorf("header=%q does not start with #", header)
	}
	if len(underline) != len(header) {
		t.Errorf("underline width=%d want %d (header width)", len(underline), len(header))
	}
	for _, r := range underline {
		if r != '-' && r != ' ' {
			t.Fatalf("underline=%q has non-dash/space rune %q", underline, r)
		}
	}

	body := lines[4:]
	if len(body) != len(hops) {
		t.Fatalf("body has %d lines want %d", len(body), len(hops))
	}
	for _, name := range []string{"Host", "Loss%", "Sent"} {
		col := strings.Index(header, name)
		for _, ln := range body {
			if col >= len(ln) || ln[col] == ' ' {
				t.Errorf("%s misaligned in %q (col %d)", name, ln, col)
			}
		}
	}
}

func TestHTMLEscapes(t *testing.T) {
	evil := engine.HopStats{TTL: 1, Host: "<script>alert(1)</script>", Sent: 1, Recv: 1,
		Last: f64(1.0), Best: f64(1.0), Worst: f64(1.0)}
	out := ToHTML("a<b", []engine.HopStats{evil})

	if strings.Contains(out, "<script>") {
		t.Errorf("hostname was not escaped: %s", out)
	}
	if !strings.Contains(out, "&lt;script&gt;") {
		t.Errorf("expected escaped script tag in %s", out)
	}
	if !strings.Contains(out, "a&lt;b") {
		t.Errorf("target was not escaped in %s", out)
	}
	if !strings.Contains(out, "<table") || !strings.Contains(out, "</table>") {
		t.Errorf("missing table structure in %s", out)
	}
}

func TestSerializeUnknown(t *testing.T) {
	_, err := Serialize("yaml", "8.8.8.8", sampleHops())
	if err == nil {
		t.Fatal("Serialize with unknown format returned nil error")
	}
}

func TestSerializeDispatchesEveryFormat(t *testing.T) {
	hops := sampleHops()
	for format := range Extensions {
		out, err := Serialize(format, "8.8.8.8", hops)
		if err != nil {
			t.Errorf("Serialize(%q, ...) error: %v", format, err)
		}
		if strings.TrimSpace(out) == "" {
			t.Errorf("Serialize(%q, ...) returned empty output", format)
		}
	}
}
