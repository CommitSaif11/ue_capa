"""Render a human-readable HTML report from a compare_devices.py output JSON.

CLI:
    python src/compare_report_html.py <comparison_json> --out <report.html>
"""
import argparse
import html
import json
import re
import sys


SECTION_TITLES = {
    "nrBands": "NR Bands",
    "lteBands": "LTE Bands",
    "nrNsaBandsEutra": "NR-NSA Bands (EUTRA)",
    "nrca": "NR Carrier Aggregation",
    "lteca": "LTE Carrier Aggregation",
    "endc": "EN-DC Combinations",
}

BAND_KEYED_SECTIONS = ["nrBands", "lteBands", "nrNsaBandsEutra"]
COMBO_SECTIONS = ["nrca", "lteca", "endc"]


def esc(value):
    return html.escape(str(value))


def format_bandwidths(value):
    if value is None:
        return "(not present)"
    if not isinstance(value, list):
        return esc(value)
    if not value:
        return "(not present)"
    parts = []
    for entry in value:
        if not isinstance(entry, dict):
            parts.append(esc(entry))
            continue
        scs = entry.get("scs")
        dl = entry.get("bandwidthsDl") or []
        ul = entry.get("bandwidthsUl") or []
        dl_str = ", ".join(str(v) for v in dl) if dl else "-"
        ul_str = ", ".join(str(v) for v in ul) if ul else "-"
        if dl == ul:
            parts.append(f"{scs}kHz: {dl_str}")
        else:
            parts.append(f"{scs}kHz DL: {dl_str} / UL: {ul_str}")
    return "; ".join(esc(p) for p in parts)


def format_modulation(value):
    if value is None:
        return "(not present)"
    s = str(value)
    m = re.search(r"(\d+)", s)
    if m:
        return esc(f"{m.group(1)} QAM")
    return esc(s)


def format_plain(value):
    if value is None:
        return "(not present)"
    if isinstance(value, (dict, list)):
        return esc(json.dumps(value))
    return esc(value)


# (field key, column label, formatter)
NR_BAND_FIELDS = [
    ("mimoDl", "MIMO DL", format_plain),
    ("mimoUl", "MIMO UL", format_plain),
    ("modulationDl", "MOD DL", format_modulation),
    ("modulationUl", "MOD UL", format_modulation),
    ("bandwidths", "Bandwidths (per SCS)", format_bandwidths),
    ("powerClass", "Power Class", format_plain),
]

LTE_BAND_FIELDS = [
    ("mimoDl", "MIMO DL", format_plain),
    ("mimoUl", "MIMO UL", format_plain),
    ("modulationDl", "MOD DL", format_modulation),
    ("modulationUl", "MOD UL", format_modulation),
    ("bandwidths", "Bandwidths (per SCS)", format_bandwidths),
    ("powerClass", "Power Class", format_plain),
    ("halfDuplex", "Half Duplex", format_plain),
]

SECTION_FIELDS = {
    "nrBands": NR_BAND_FIELDS,
    "lteBands": LTE_BAND_FIELDS,
    "nrNsaBandsEutra": LTE_BAND_FIELDS,
}


def collect_extra_keys(full_entries):
    keys = set()
    for item in full_entries:
        for entry in (item.get("ref"), item.get("dut")):
            if entry:
                keys |= set((entry.get("extras") or {}).keys())
    return sorted(keys)


def render_field_cell(ref_val, dut_val, formatter, row_missing):
    def disp(v):
        if v is None:
            return "(not present)"
        return formatter(v)

    ref_disp = disp(ref_val)
    dut_disp = disp(dut_val)
    same = (not row_missing) and (ref_val == dut_val)
    cls = "cell-same" if same else "cell-diff"
    return f'<td class="{cls}">{ref_disp}</td><td class="{cls}">{dut_disp}</td>'


def render_comprehensive_band_table(section, full_entries):
    if not full_entries:
        return "<p class=\"empty-note\">(no bands on either device)</p>"

    field_defs = SECTION_FIELDS[section]
    extra_keys = collect_extra_keys(full_entries)

    header_top = ['<th rowspan="2">Band</th>']
    header_bottom = []
    for _field, label, _fmt in field_defs:
        header_top.append(f'<th colspan="2">{esc(label)}</th>')
        header_bottom.append("<th>REF</th><th>DUT</th>")
    for key in extra_keys:
        header_top.append(f'<th colspan="2">{esc(key)}</th>')
        header_bottom.append("<th>REF</th><th>DUT</th>")

    rows = []
    for item in full_entries:
        band = item["key"]
        ref_entry = item.get("ref")
        dut_entry = item.get("dut")
        row_missing = not item.get("in_both")

        band_note = ""
        if ref_entry is None:
            band_note = " (DUT only)"
        elif dut_entry is None:
            band_note = " (REF only)"

        cells = []
        for field, _label, fmt in field_defs:
            ref_val = ref_entry.get(field) if ref_entry else None
            dut_val = dut_entry.get(field) if dut_entry else None
            cells.append(render_field_cell(ref_val, dut_val, fmt, row_missing))
        for key in extra_keys:
            ref_val = (ref_entry.get("extras") or {}).get(key) if ref_entry else None
            dut_val = (dut_entry.get("extras") or {}).get(key) if dut_entry else None
            cells.append(render_field_cell(ref_val, dut_val, format_plain, row_missing))

        row_class = "row-missing" if row_missing else ""
        rows.append(
            f'<tr class="{row_class}"><td class="band-cell">{esc(band)}{esc(band_note)}</td>'
            f'{"".join(cells)}</tr>'
        )

    return f"""
    <div class="table-scroll">
    <table class="detail-table comprehensive-table">
      <thead>
        <tr>{''.join(header_top)}</tr>
        <tr><th></th>{''.join(header_bottom)}</tr>
      </thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
    </div>"""


def render_combo_table(data):
    both = data.get("both", [])
    only_ref = data.get("only_ref", [])
    only_dut = data.get("only_dut", [])

    rows = []
    for k in both:
        rows.append((k, "Both", "cell-same"))
    for k in only_ref:
        rows.append((k, "REF only", "cell-diff"))
    for k in only_dut:
        rows.append((k, "DUT only", "cell-diff"))
    rows.sort(key=lambda r: str(r[0]))

    if not rows:
        return "<p class=\"empty-note\">(no combinations on either device)</p>"

    trs = "".join(
        f'<tr><td class="combo-key">{esc(k)}</td><td class="{cls}">{esc(label)}</td></tr>'
        for k, label, cls in rows
    )
    return f"""
    <div class="table-scroll">
    <table class="detail-table">
      <thead><tr><th>Combination</th><th>Presence</th></tr></thead>
      <tbody>{trs}</tbody>
    </table>
    </div>"""


def render_summary_table(summary):
    rows = []
    for section in SECTION_TITLES:
        s = summary.get(section, {})
        rows.append(f"""
        <tr>
          <td>{esc(SECTION_TITLES[section])}</td>
          <td>{esc(s.get('both', 0))}</td>
          <td class="lost">{esc(s.get('only_ref', 0))}</td>
          <td class="gained">{esc(s.get('only_dut', 0))}</td>
          <td class="changed">{esc(s.get('changed', 0))}</td>
        </tr>""")
    return f"""
    <table class="summary-table">
      <thead>
        <tr>
          <th>Section</th>
          <th>Both</th>
          <th>Only in Reference (lost)</th>
          <th>Only in DUT (gained)</th>
          <th>Changed fields</th>
        </tr>
      </thead>
      <tbody>{''.join(rows)}</tbody>
    </table>"""


def render_legend():
    return """
    <div class="legend">
      <span class="legend-item"><span class="swatch swatch-same"></span> Same on both devices</span>
      <span class="legend-item"><span class="swatch swatch-diff"></span> Differs, or present on one side only</span>
    </div>"""


def render_section(section, data):
    title = SECTION_TITLES.get(section, section)

    if section in BAND_KEYED_SECTIONS:
        full_entries = data.get("full", [])
        body = render_comprehensive_band_table(section, full_entries)
        return f'<section class="report-section"><h2>{esc(title)}</h2>{body}</section>'

    # combo sections: nrca, lteca, endc
    body = render_combo_table(data)
    return f'<section class="report-section"><h2>{esc(title)}</h2>{body}</section>'


def render_unresolved_box(unresolved_bandwidths, notes):
    bands_html = ", ".join(esc(b) for b in unresolved_bandwidths) if unresolved_bandwidths else "(none)"
    notes_html = "".join(f"<p>{esc(n)}</p>" for n in notes) if notes else ""
    return f"""
    <section class="report-section">
      <h2>Unresolved Bandwidths</h2>
      <p><strong>Bands:</strong> {bands_html}</p>
      {notes_html}
    </section>"""


CSS = """
:root {
  --bg: #f5f6f8;
  --panel-bg: #ffffff;
  --border: #d0d5dd;
  --text: #1f2430;
  --muted: #6b7280;
  --gained-bg: #e6f4ea;
  --gained-text: #1e7a34;
  --lost-bg: #fbe9e9;
  --lost-text: #b3261e;
  --changed-bg: #fff4dc;
  --changed-text: #8a5b00;
  --header-bg: #eef1f5;
  --same-bg: #e6f4ea;
  --same-text: #1e7a34;
  --diff-bg: #fbe9e9;
  --diff-text: #b3261e;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
  font-size: 14px;
  line-height: 1.5;
}
h1 {
  font-size: 22px;
  margin: 0 0 4px 0;
}
h2 {
  font-size: 17px;
  margin: 0 0 12px 0;
  border-bottom: 2px solid var(--border);
  padding-bottom: 6px;
}
h4 {
  margin: 0 0 6px 0;
  font-size: 13px;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.02em;
}
.subtitle {
  color: var(--muted);
  margin: 0 0 12px 0;
}
.legend {
  margin: 0 0 20px 0;
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--muted);
}
.swatch {
  display: inline-block;
  width: 14px;
  height: 14px;
  border-radius: 3px;
  border: 1px solid var(--border);
}
.swatch-same { background: var(--same-bg); }
.swatch-diff { background: var(--diff-bg); }
.report-section {
  background: var(--panel-bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 18px 20px;
  margin-bottom: 20px;
}
table {
  border-collapse: collapse;
  width: 100%;
}
th, td {
  border: 1px solid var(--border);
  padding: 6px 10px;
  text-align: left;
  vertical-align: top;
}
thead th {
  background: var(--header-bg);
  position: sticky;
  top: 0;
  z-index: 1;
}
.summary-table {
  margin-bottom: 8px;
}
.table-scroll {
  overflow-x: auto;
  max-width: 100%;
}
.detail-table {
  margin-top: 14px;
}
.comprehensive-table {
  white-space: nowrap;
}
.band-cell {
  font-weight: 600;
  white-space: nowrap;
}
.combo-key {
  font-family: Consolas, Menlo, monospace;
  font-size: 12.5px;
  word-break: break-all;
  white-space: normal;
}
td.gained, td.lost, td.changed {
  font-weight: 600;
  text-align: right;
}
td.gained { background: var(--gained-bg); color: var(--gained-text); }
td.lost { background: var(--lost-bg); color: var(--lost-text); }
td.changed { background: var(--changed-bg); color: var(--changed-text); }
td.cell-same { background: var(--same-bg); color: var(--same-text); }
td.cell-diff { background: var(--diff-bg); color: var(--diff-text); font-weight: 600; }
tr.row-missing td.band-cell { color: var(--diff-text); }
.identical-note {
  color: var(--muted);
  margin: 0;
}
.empty-note {
  color: var(--muted);
  margin: 0;
}
"""


def build_html(report):
    summary = report.get("summary", {})
    meta = report.get("meta", {})
    notes = meta.get("notes", [])
    unresolved_bandwidths = report.get("unresolved_bandwidths", [])

    sections_html = []
    for section in SECTION_TITLES:
        data = report.get(section, {})
        sections_html.append(render_section(section, data))

    body = f"""
    <h1>Device Capability Comparison</h1>
    <p class="subtitle">Reference device vs DUT (device under test) &mdash; comprehensive field-by-field view</p>
    {render_legend()}
    <section class="report-section">
      <h2>Summary</h2>
      {render_summary_table(summary)}
    </section>
    {''.join(sections_html)}
    {render_unresolved_box(unresolved_bandwidths, notes)}
    """

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Device Capability Comparison Report</title>
<style>{CSS}</style>
</head>
<body>
{body}
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Render an HTML report from a compare_devices.py JSON output")
    parser.add_argument("comparison_json", help="Path to comparison JSON produced by compare_devices.py")
    parser.add_argument("--out", required=True, help="Path to write the HTML report")
    args = parser.parse_args()

    with open(args.comparison_json, "r", encoding="utf-8") as f:
        report = json.load(f)

    html_doc = build_html(report)

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(html_doc)

    print(f"HTML report written to {args.out}")


if __name__ == "__main__":
    sys.exit(main())
