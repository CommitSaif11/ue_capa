"""Excel export for UE Capability comparison reports.

Generates a single .xlsx workbook, mirroring the HTML report produced by
compare_report_html.py, with:
  - One "Summary" sheet with the three dashboard summary tables (Bands,
    CA Combos, IE Components)
  - One sheet per section for detailed side-by-side comparison data

CLI:
    python src/export_excel.py <comparison_json> --out <report.xlsx>
"""
import argparse
import io
import json
import sys
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


# ---------------------------------------------------------------------------
# Style constants
# ---------------------------------------------------------------------------
HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
HEADER_FILL = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
SECTION_HEADER_FONT = Font(bold=True, size=12, color="1E293B")
PRESENT_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
NOT_PRESENT_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
NEW_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
THIN_BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)

REPORT_SENTINELS = {"(not present)", "(bandwidth signature not decoded)"}

MOD_LABELS = {
    "qam256": "256 QAM",
    "qam64": "64 QAM",
    "qam16": "16 QAM",
    "qpsk": "QPSK",
}


def _auto_width(ws, min_width=10, max_width=50):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            if cell.value:
                max_len = max(max_len, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max(max_len + 2, min_width), max_width)


def _write_header_row(ws, row, headers):
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col_idx, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
        cell.border = THIN_BORDER


def _status_for_item(key, section_data):
    both = set(section_data.get("both", []))
    only_ref = set(section_data.get("only_ref", []))
    only_dut = set(section_data.get("only_dut", []))
    if key in both:
        return "Present"
    if key in only_ref:
        return "NotPresent"
    if key in only_dut:
        return "New"
    return "Unknown"


def _status_fill(status):
    return {"Present": PRESENT_FILL, "NotPresent": NOT_PRESENT_FILL, "New": NEW_FILL}.get(status)


# ---------------------------------------------------------------------------
# Summary sheet
# ---------------------------------------------------------------------------
def _write_summary_sheet(ws, dashboard_summary):
    ws.title = "Summary"
    current_row = 1
    table_order = ["bands", "ca_combos", "ie_components"]

    for table_key in table_order:
        table = dashboard_summary.get(table_key, {})
        title = table.get("title", table_key)
        rows_data = table.get("rows", {})

        cell = ws.cell(row=current_row, column=1, value=title)
        cell.font = SECTION_HEADER_FONT
        current_row += 1

        _write_header_row(ws, current_row, ["Category", "Present", "NotPresent", "New"])
        current_row += 1

        for category, counts in rows_data.items():
            ws.cell(row=current_row, column=1, value=category).border = THIN_BORDER
            for col_idx, col_name in enumerate(["Present", "NotPresent", "New"], 2):
                value = counts.get(col_name, 0)
                cell = ws.cell(row=current_row, column=col_idx, value=value)
                cell.alignment = Alignment(horizontal="center")
                cell.border = THIN_BORDER
                fill = _status_fill(col_name)
                if fill and value > 0:
                    cell.fill = fill
            current_row += 1

        current_row += 2

    _auto_width(ws)


# ---------------------------------------------------------------------------
# Formatters
# ---------------------------------------------------------------------------
def _val(x):
    if x is None:
        return None
    if isinstance(x, dict) and "value" in x:
        return x["value"]
    return x


def _fmt_scalar(x):
    v = _val(x)
    if v is None or v == "":
        return "-"
    if isinstance(v, list):
        return ", ".join(map(str, v)) if v else "-"
    return str(v)


def _fmt_mod(m):
    v = _val(m)
    if v is None or v == "":
        return "-"
    return MOD_LABELS.get(str(v), str(v))


def _fmt_power_class(pc):
    if not pc:
        return "-"
    pc_str = str(pc)
    if pc_str.lower().startswith("pc"):
        return pc_str[2:]
    return pc_str


def _fmt_bandwidths_full(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list) or not value:
        return "-"
    lines = []
    for b in value:
        dl_list = b.get("bandwidthsDl")
        dl = ", ".join(map(str, dl_list)) if dl_list else "-"
        ul_list = b.get("bandwidthsUl")
        ul = ", ".join(map(str, ul_list)) if ul_list else "-"
        scs = b.get("scs", "")
        lines.append(f"{scs}kHz DL: {dl} / UL: {ul}")
    return " | ".join(lines)


def fmt_field_value(field, value):
    if isinstance(value, str) and value in REPORT_SENTINELS:
        return value
    if field == "bandwidths":
        return _fmt_bandwidths_full(value)
    if field in ("mimoDl", "mimoUl"):
        return _fmt_scalar(value)
    if field in ("modulationDl", "modulationUl"):
        return _fmt_mod(value)
    if field == "powerClass":
        return _fmt_power_class(value)
    if value is None:
        return "-"
    if value == "":
        return "(empty)"
    if isinstance(value, dict):
        return str(value)
    return str(value)


def is_noise(rv, dv):
    rp = rv != "(not present)"
    dp = dv != "(not present)"
    if not rp and dp and dv == "":
        return True
    if not dp and rp and rv == "":
        return True
    return False


# ---------------------------------------------------------------------------
# Detail sheets
# ---------------------------------------------------------------------------
def _write_bands_sheet(ws, title, section_data):
    ws.title = title
    if not section_data:
        ws.cell(row=1, column=1, value="No data")
        return

    full = section_data.get("full", [])
    if not full:
        ws.cell(row=1, column=1, value="No entries")
        return

    base_fields = ["mimoDl", "mimoUl", "modulationDl", "modulationUl", "powerClass", "maxUplinkDutyCycle"]
    has_bandwidths = False
    extras_keys = set()
    for item in full:
        for side in ("ref", "dut"):
            entry = item.get(side)
            if entry:
                if "bandwidths" in entry:
                    has_bandwidths = True
                extras_keys.update((entry.get("extras") or {}).keys())

    sorted_extras = sorted(extras_keys)
    fields_to_render = base_fields.copy()
    if has_bandwidths:
        fields_to_render.append("bandwidths")
    fields_to_render.extend(f"extras.{k}" for k in sorted_extras)

    headers = ["Band", "Status"]
    for f in fields_to_render:
        headers += [f"{f} (REF)", f"{f} (DUT)", f"{f} (Match)"]
    _write_header_row(ws, 1, headers)

    row_num = 2
    for item in full:
        key = item.get("key", "")
        status = _status_for_item(key, section_data)

        ws.cell(row=row_num, column=1, value=str(key)).border = THIN_BORDER
        status_cell = ws.cell(row=row_num, column=2, value=status)
        status_cell.border = THIN_BORDER
        status_cell.alignment = Alignment(horizontal="center")
        fill = _status_fill(status)
        if fill:
            status_cell.fill = fill

        col_idx = 3
        ref_entry = item.get("ref") or {}
        dut_entry = item.get("dut") or {}

        for f in fields_to_render:
            if f.startswith("extras."):
                ekey = f[len("extras."):]
                ref_val_raw = (ref_entry.get("extras") or {}).get(ekey, "(not present)") if ref_entry else "(not present)"
                dut_val_raw = (dut_entry.get("extras") or {}).get(ekey, "(not present)") if dut_entry else "(not present)"
            else:
                ref_val_raw = ref_entry.get(f, "(not present)") if ref_entry else "(not present)"
                dut_val_raw = dut_entry.get(f, "(not present)") if dut_entry else "(not present)"

            ref_formatted = fmt_field_value(f, ref_val_raw)
            dut_formatted = fmt_field_value(f, dut_val_raw)

            match_status = "Yes" if ref_val_raw == dut_val_raw else "No"
            if match_status == "No" and is_noise(ref_val_raw, dut_val_raw):
                match_status = "Yes"

            c_ref = ws.cell(row=row_num, column=col_idx, value=ref_formatted)
            c_dut = ws.cell(row=row_num, column=col_idx + 1, value=dut_formatted)
            c_match = ws.cell(row=row_num, column=col_idx + 2, value=match_status)
            c_ref.border = THIN_BORDER
            c_dut.border = THIN_BORDER
            c_match.border = THIN_BORDER
            c_match.alignment = Alignment(horizontal="center")
            c_match.fill = NOT_PRESENT_FILL if match_status == "No" else PRESENT_FILL

            col_idx += 3

        row_num += 1

    ws.freeze_panes = "C2"
    _auto_width(ws)


def _comp_strs(comps):
    if not comps:
        return ["-"] * 7
    bands, dl_bw, ul_bw, dl_mimo, ul_mimo, dl_qam, ul_qam = [], [], [], [], [], [], []
    for c in comps:
        bands.append(str(c.get("band", "-")))
        dl_bw.append(str(c.get("bwClassDl", "-")))
        ul_bw.append(str(c.get("bwClassUl", "-")))
        dl_mimo.append(_fmt_scalar(c.get("mimoDl")))
        ul_mimo.append(_fmt_scalar(c.get("mimoUl")))
        dl_qam.append(_fmt_mod(c.get("modulationDl")))
        ul_qam.append(_fmt_mod(c.get("modulationUl")))
    return [
        ", ".join(bands), " + ".join(dl_bw), " + ".join(ul_bw),
        " + ".join(dl_mimo), " + ".join(ul_mimo), " + ".join(dl_qam), " + ".join(ul_qam),
    ]


def _write_ca_detail_sheet(ws, title, section_data):
    ws.title = title
    if not section_data:
        ws.cell(row=1, column=1, value="No data")
        return
    full = section_data.get("full", [])
    if not full:
        ws.cell(row=1, column=1, value="No entries")
        return

    headers = [
        "Combo", "Status", "Component Bands", "DL Bandwidth Class", "UL Bandwidth Class",
        "DL MIMO", "UL MIMO", "DL QAM", "UL QAM",
    ]
    _write_header_row(ws, 1, headers)

    row_num = 2
    for item in full:
        key = item.get("key", "")
        status = _status_for_item(key, section_data)
        ws.cell(row=row_num, column=1, value=str(key)).border = THIN_BORDER
        status_cell = ws.cell(row=row_num, column=2, value=status)
        status_cell.border = THIN_BORDER
        status_cell.alignment = Alignment(horizontal="center")
        fill = _status_fill(status)
        if fill:
            status_cell.fill = fill

        entry = item.get("dut") or item.get("ref")
        if entry and "components" in entry:
            vals = _comp_strs(entry["components"])
            for i, v in enumerate(vals):
                ws.cell(row=row_num, column=3 + i, value=v).border = THIN_BORDER
        else:
            for col in range(3, 10):
                ws.cell(row=row_num, column=col, value="-").border = THIN_BORDER
        row_num += 1

    ws.freeze_panes = "C2"
    _auto_width(ws)


def _write_endc_detail_sheet(ws, title, section_data):
    ws.title = title
    if not section_data:
        ws.cell(row=1, column=1, value="No data")
        return
    full = section_data.get("full", [])
    if not full:
        ws.cell(row=1, column=1, value="No entries")
        return

    headers = [
        "Combo", "Status",
        "LTE Bands", "LTE DL BW Class", "LTE UL BW Class", "LTE DL MIMO", "LTE UL MIMO", "LTE DL QAM", "LTE UL QAM",
        "NR Bands", "NR DL BW Class", "NR UL BW Class", "NR DL MIMO", "NR UL MIMO", "NR DL QAM", "NR UL QAM",
    ]
    _write_header_row(ws, 1, headers)

    row_num = 2
    for item in full:
        key = item.get("key", "")
        status = _status_for_item(key, section_data)
        ws.cell(row=row_num, column=1, value=str(key)).border = THIN_BORDER
        status_cell = ws.cell(row=row_num, column=2, value=status)
        status_cell.border = THIN_BORDER
        status_cell.alignment = Alignment(horizontal="center")
        fill = _status_fill(status)
        if fill:
            status_cell.fill = fill

        entry = item.get("dut") or item.get("ref")
        if entry:
            lte_strs = _comp_strs(entry.get("componentsLte", []))
            nr_strs = _comp_strs(entry.get("componentsNr", []))
            for i, v in enumerate(lte_strs):
                ws.cell(row=row_num, column=3 + i, value=v).border = THIN_BORDER
            for i, v in enumerate(nr_strs):
                ws.cell(row=row_num, column=10 + i, value=v).border = THIN_BORDER
        else:
            for col in range(3, 17):
                ws.cell(row=row_num, column=col, value="-").border = THIN_BORDER
        row_num += 1

    ws.freeze_panes = "C2"
    _auto_width(ws)


def _write_ie_sheet(ws, title, section_data):
    ws.title = title
    if not section_data:
        ws.cell(row=1, column=1, value="No data")
        return
    full = section_data.get("full", [])
    if not full:
        ws.cell(row=1, column=1, value="No entries")
        return

    _write_header_row(ws, 1, ["Key", "Status", "Reference Value", "DUT Value"])

    row_num = 2
    for item in full:
        key = item.get("key", "")
        status = _status_for_item(key, section_data)

        ws.cell(row=row_num, column=1, value=str(key)).border = THIN_BORDER
        status_cell = ws.cell(row=row_num, column=2, value=status)
        status_cell.border = THIN_BORDER
        status_cell.alignment = Alignment(horizontal="center")
        fill = _status_fill(status)
        if fill:
            status_cell.fill = fill

        ref_obj = item.get("ref")
        ref_val = ref_obj[key] if isinstance(ref_obj, dict) and key in ref_obj else "(not present)"
        dut_obj = item.get("dut")
        dut_val = dut_obj[key] if isinstance(dut_obj, dict) and key in dut_obj else "(not present)"

        ws.cell(row=row_num, column=3, value=fmt_field_value("ie", ref_val)).border = THIN_BORDER
        ws.cell(row=row_num, column=4, value=fmt_field_value("ie", dut_val)).border = THIN_BORDER
        row_num += 1

    ws.freeze_panes = "A2"
    _auto_width(ws)


# ---------------------------------------------------------------------------
# Main export function
# ---------------------------------------------------------------------------
def generate_excel_report(comparison_data):
    """Build an .xlsx workbook (as bytes) from a compare_devices.py report dict."""
    wb = Workbook()

    ws_summary = wb.active
    _write_summary_sheet(ws_summary, comparison_data.get("dashboard_summary", {}))

    sheet_configs = [
        ("LTE Bands", "lteBands", "bands"),
        ("NR Bands", "nrBands", "bands"),
        ("NR NSA Bands", "nrNsaBandsEutra", "bands"),
        ("LTE CA", "lteca", "ca"),
        ("NR CA", "nrca", "ca"),
        ("EN-DC", "endc", "endc"),
        ("IE Components NR", "NR_IEComponents", "ie"),
        ("IE Components EUTRANR", "EUTRA_NR_IEComponents", "ie"),
        ("IE Components EUTRA", "EUTRA_IEComponents", "ie"),
    ]

    for sheet_title, section_key, sheet_type in sheet_configs:
        section_data = comparison_data.get(section_key)
        if not section_data:
            continue
        ws = wb.create_sheet()
        if sheet_type == "bands":
            _write_bands_sheet(ws, sheet_title, section_data)
        elif sheet_type == "ca":
            _write_ca_detail_sheet(ws, sheet_title, section_data)
        elif sheet_type == "endc":
            _write_endc_detail_sheet(ws, sheet_title, section_data)
        elif sheet_type == "ie":
            _write_ie_sheet(ws, sheet_title, section_data)

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def make_export_filename():
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"capability_comparison_{ts}.xlsx"


def main():
    parser = argparse.ArgumentParser(description="Render an .xlsx report from a compare_devices.py JSON output")
    parser.add_argument("comparison_json", help="Path to comparison JSON produced by compare_devices.py")
    parser.add_argument("--out", required=True, help="Path to write the .xlsx report")
    args = parser.parse_args()

    with open(args.comparison_json, "r", encoding="utf-8") as f:
        report = json.load(f)

    excel_bytes = generate_excel_report(report)
    with open(args.out, "wb") as f:
        f.write(excel_bytes)

    print(f"Excel report written to {args.out}")


if __name__ == "__main__":
    sys.exit(main())
