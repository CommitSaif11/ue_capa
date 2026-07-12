"""Render a human-readable HTML report from a compare_devices.py output JSON.

CLI:
    python src/compare_report_html.py <comparison_json> --out <report.html>
"""
import argparse
import html
import json
import sys


SECTION_TITLES = {
    "nrBands": "NR Bands",
    "lteBands": "LTE Bands",
    "nrNsaBandsEutra": "NR-NSA Bands (EUTRA)",
    "nrca": "NR Carrier Aggregation",
    "lteca": "LTE Carrier Aggregation",
    "endc": "EN-DC Combinations",
}

THREE_COLUMN_SECTIONS = ["nrca", "endc", "lteca", "lteBands", "nrNsaBandsEutra"]


def esc(value):
    return html.escape(str(value))


def format_bandwidths(value):
    if not isinstance(value, list):
        return esc(value)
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


def format_value(field, value):
    if isinstance(value, str):
        return esc(value)
    if value is None:
        return esc("(not present)")
    if field == "bandwidths":
        return format_bandwidths(value)
    if isinstance(value, dict) and "value" in value:
        return esc(value["value"])
    if isinstance(value, (dict, list)):
        return esc(json.dumps(value))
    return esc(value)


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
          <th>Changed</th>
        </tr>
      </thead>
      <tbody>{''.join(rows)}</tbody>
    </table>"""


def render_nr_bands_changed_table(changed):
    if not changed:
        return "<p class=\"empty-note\">No field-level changes.</p>"
    rows = []
    for c in changed:
        rows.append(f"""
        <tr>
          <td>{esc(c.get('band'))}</td>
          <td>{esc(c.get('field'))}</td>
          <td>{format_value(c.get('field'), c.get('ref'))}</td>
          <td>{format_value(c.get('field'), c.get('dut'))}</td>
        </tr>""")
    return f"""
    <table class="detail-table">
      <thead>
        <tr><th>Band</th><th>Field</th><th>Reference</th><th>DUT</th></tr>
      </thead>
      <tbody>{''.join(rows)}</tbody>
    </table>"""


def render_list_box(items, css_class):
    if not items:
        return "<p class=\"empty-note\">(none)</p>"
    lis = "".join(f"<li>{esc(item)}</li>" for item in items)
    return f'<ul class="signature-list {css_class}">{lis}</ul>'


def render_three_column(section_data):
    both = section_data.get("both", [])
    only_ref = section_data.get("only_ref", [])
    only_dut = section_data.get("only_dut", [])
    return f"""
    <div class="three-col">
      <div class="col">
        <h4>Supported by both ({len(both)})</h4>
        {render_list_box(both, "both")}
      </div>
      <div class="col">
        <h4 class="lost-heading">Only in Reference ({len(only_ref)})</h4>
        {render_list_box(only_ref, "lost")}
      </div>
      <div class="col">
        <h4 class="gained-heading">Only in DUT ({len(only_dut)})</h4>
        {render_list_box(only_dut, "gained")}
      </div>
    </div>"""


def render_changed_table_generic(changed):
    if not changed:
        return ""
    rows = []
    for c in changed:
        rows.append(f"""
        <tr>
          <td>{esc(c.get('band'))}</td>
          <td>{esc(c.get('field'))}</td>
          <td>{format_value(c.get('field'), c.get('ref'))}</td>
          <td>{format_value(c.get('field'), c.get('dut'))}</td>
        </tr>""")
    return f"""
    <table class="detail-table">
      <thead>
        <tr><th>Key</th><th>Field</th><th>Reference</th><th>DUT</th></tr>
      </thead>
      <tbody>{''.join(rows)}</tbody>
    </table>"""


def render_section(section, data):
    title = SECTION_TITLES.get(section, section)
    only_ref = data.get("only_ref", [])
    only_dut = data.get("only_dut", [])
    changed = data.get("changed", [])
    both = data.get("both", [])

    if section == "nrBands":
        body = render_three_column(data) + render_nr_bands_changed_table(changed)
        return f'<section class="report-section"><h2>{esc(title)}</h2>{body}</section>'

    if section in ("nrca", "endc"):
        body = render_three_column(data)
        changed_html = render_changed_table_generic(changed)
        return f'<section class="report-section"><h2>{esc(title)}</h2>{body}{changed_html}</section>'

    # lteca / lteBands / nrNsaBandsEutra
    if not only_ref and not only_dut and not changed:
        return f"""
        <section class="report-section">
          <h2>{esc(title)}</h2>
          <p class="identical-note">Identical &mdash; {len(both)} entries in both.</p>
        </section>"""

    body = render_three_column(data)
    changed_html = render_changed_table_generic(changed)
    return f'<section class="report-section"><h2>{esc(title)}</h2>{body}{changed_html}</section>'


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
  margin: 0 0 20px 0;
}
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
.detail-table {
  margin-top: 14px;
}
.detail-table td:nth-child(1),
.detail-table td:nth-child(2) {
  white-space: nowrap;
}
td.gained, td.lost, td.changed {
  font-weight: 600;
  text-align: right;
}
td.gained { background: var(--gained-bg); color: var(--gained-text); }
td.lost { background: var(--lost-bg); color: var(--lost-text); }
td.changed { background: var(--changed-bg); color: var(--changed-text); }
.three-col {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}
.col {
  flex: 1 1 220px;
  min-width: 220px;
}
.lost-heading { color: var(--lost-text); }
.gained-heading { color: var(--gained-text); }
.signature-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 320px;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 4px;
}
.signature-list li {
  padding: 4px 8px;
  border-bottom: 1px solid var(--border);
  font-family: Consolas, Menlo, monospace;
  font-size: 12.5px;
  word-break: break-all;
}
.signature-list li:last-child { border-bottom: none; }
.signature-list.gained li { background: var(--gained-bg); }
.signature-list.lost li { background: var(--lost-bg); }
.signature-list.both li { background: transparent; }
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
    <p class="subtitle">Reference device vs DUT (device under test)</p>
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
