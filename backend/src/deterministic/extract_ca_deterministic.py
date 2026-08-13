"""
Step 5 — Deterministic CA extractor.
Parses supportedBandCombinationList (base + v1540/v1560/v1610),
merges positionally, outputs 1 record per combo (step-5 scope only).
"""

import json
import re
import sys
from glob import glob
from pathlib import Path


# ---------------------------------------------------------------------------
# Recursive brace parser for decoded ASN.1 text
# ---------------------------------------------------------------------------

def tokenize(text):
    """Yield (type, value) tokens: LBRACE, RBRACE, COMMA, COLON, STRING."""
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in ' \t\r\n':
            i += 1
            continue
        if c == '{':
            yield ('LBRACE', '{')
            i += 1
        elif c == '}':
            yield ('RBRACE', '}')
            i += 1
        elif c == ',':
            yield ('COMMA', ',')
            i += 1
        elif c == ':':
            yield ('COLON', ':')
            i += 1
        elif c == "'":
            j = text.index("'", i + 1)
            k = j + 1
            if k < n and text[k] in 'BbHh':
                k += 1
            yield ('STRING', text[i:k])
            i = k
        elif c == '-' and i + 1 < n and text[i + 1] == '-':
            # ASN.1 comment: skip to end of line
            j = text.find('\n', i)
            i = j + 1 if j != -1 else n
        else:
            j = i
            while j < n and text[j] not in ' \t\r\n{},:\'"':
                j += 1
            yield ('STRING', text[i:j])
            i = j


class Parser:
    def __init__(self, text):
        self.tokens = list(tokenize(text))
        self.pos = 0

    def peek(self, offset=0):
        p = self.pos + offset
        return self.tokens[p] if p < len(self.tokens) else ('EOF', '')

    def consume(self, expected_type=None):
        t = self.tokens[self.pos]
        if expected_type and t[0] != expected_type:
            raise ValueError(f"Expected {expected_type}, got {t} at pos {self.pos}")
        self.pos += 1
        return t

    def parse_block_contents(self):
        """Parse contents inside { ... } into a list of items.
        Each item is either:
          - ("field", name, value)   where value is str or parsed sub-block
          - ("anon_block", <parsed>)  for anonymous { } entries (list elements)
          - ("bare", value_str)       for bare scalars (like integers in a list)
        """
        items = []
        while self.peek()[0] not in ('RBRACE', 'EOF'):
            if self.peek()[0] == 'LBRACE':
                # anonymous block
                self.consume('LBRACE')
                inner = self.parse_block_contents()
                self.consume('RBRACE')
                items.append(('anon_block', inner))
                if self.peek()[0] == 'COMMA':
                    self.consume()
                continue

            name_tok = self.consume('STRING')
            name = name_tok[1]

            # Check what follows
            nxt = self.peek()
            if nxt[0] == 'COLON':
                # CHOICE tag: name : { ... }
                self.consume('COLON')
                self.consume('LBRACE')
                inner = self.parse_block_contents()
                self.consume('RBRACE')
                items.append(('field', name, ('block', inner)))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            elif nxt[0] == 'LBRACE':
                # named block: name { ... }
                self.consume('LBRACE')
                inner = self.parse_block_contents()
                self.consume('RBRACE')
                items.append(('field', name, ('block', inner)))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            elif nxt[0] in ('STRING',):
                # scalar: name value — BUT check for CHOICE: name tag : value/block
                val = self.consume('STRING')[1]
                if self.peek()[0] == 'COLON':
                    # CHOICE with explicit tag: name tag : value_or_block
                    # e.g. supportedBandwidthDL fr1 : mhz20
                    self.consume('COLON')
                    if self.peek()[0] == 'LBRACE':
                        self.consume('LBRACE')
                        inner = self.parse_block_contents()
                        self.consume('RBRACE')
                        items.append(('field', name, ('block', inner)))
                    else:
                        chosen_val = self.consume('STRING')[1]
                        items.append(('field', name, ('scalar', chosen_val)))
                else:
                    items.append(('field', name, ('scalar', val)))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            elif nxt[0] in ('COMMA', 'RBRACE', 'EOF'):
                # bare name used as a value (e.g. "supported" alone? or bare int in list)
                # Treat as bare scalar
                items.append(('bare', name))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            else:
                raise ValueError(f"Unexpected after name '{name}': {nxt} at pos {self.pos}")

        return items


def parse_asn1(text):
    """Parse ASN.1 text block into structured items list."""
    p = Parser(text)
    return p.parse_block_contents()


# ---------------------------------------------------------------------------
# Extract a named list from the full file text by anchor
# ---------------------------------------------------------------------------

def find_list_text(full_text, anchor):
    """Find 'anchor {' and return the brace-delimited content including outer braces."""
    # The anchor appears with possible whitespace before '{'
    pattern = re.escape(anchor) + r'\s*\{'
    m = re.search(pattern, full_text)
    if not m:
        return None
    start = m.end() - 1  # points to the '{'
    depth = 0
    i = start
    while i < len(full_text):
        if full_text[i] == '{':
            depth += 1
        elif full_text[i] == '}':
            depth -= 1
            if depth == 0:
                return full_text[start:i + 1]
        i += 1
    return None


def parse_list_entries(full_text, anchor):
    """Parse a named list and return list of parsed entry items."""
    block_text = find_list_text(full_text, anchor)
    if block_text is None:
        return None
    # Parse the outer { entry, entry, ... }
    inner_text = block_text[1:-1]  # strip outer braces
    items = parse_asn1(inner_text)
    # Each entry is an anon_block
    entries = []
    for item in items:
        if item[0] == 'anon_block':
            entries.append(item[1])
    return entries


# ---------------------------------------------------------------------------
# Helpers to navigate parsed items
# ---------------------------------------------------------------------------

def get_field(items, name):
    """Return the first field with given name, or None."""
    for item in items:
        if item[0] == 'field' and item[1] == name:
            return item[2]
    return None


def get_all_fields(items, name):
    """Return all fields with given name (for repeated fields like nr : {...})."""
    results = []
    for item in items:
        if item[0] == 'field' and item[1] == name:
            results.append(item[2])
    return results


def get_scalar(items, name, default=None):
    """Get a scalar field value as string, or default."""
    f = get_field(items, name)
    if f is None:
        return default
    if f[0] == 'scalar':
        return f[1]
    return default


def get_block(items, name):
    """Get a block field's inner items, or None."""
    f = get_field(items, name)
    if f is None:
        return None
    if f[0] == 'block':
        return f[1]
    return None


def get_bare_values(items):
    """Get bare scalar values from items (e.g. integers in a list block)."""
    results = []
    for item in items:
        if item[0] == 'bare':
            results.append(item[1])
    return results


# ---------------------------------------------------------------------------
# Decode supportedBandwidthCombinationSet
# ---------------------------------------------------------------------------

def decode_bcs(raw):
    """'11001'B -> {"type":"multi","value":[0,1,4]}"""
    if raw is None:
        return {"type": "multi", "value": []}
    bits = raw.strip("'B")
    positions = [i for i, ch in enumerate(bits) if ch == '1']
    return {"type": "multi", "value": positions}


# ---------------------------------------------------------------------------
# Extract base combo
# ---------------------------------------------------------------------------

def extract_base_combo(entry_items):
    band_list_block = get_block(entry_items, 'bandList')
    if band_list_block is None:
        return None

    nr_fields = get_all_fields(band_list_block, 'nr')
    bands = []
    for nr in nr_fields:
        if nr[0] != 'block':
            continue
        nr_items = nr[1]
        band_nr = get_scalar(nr_items, 'bandNR')
        bw_dl = get_scalar(nr_items, 'ca-BandwidthClassDL-NR')
        bw_ul = get_scalar(nr_items, 'ca-BandwidthClassUL-NR')
        comp = {"band": int(band_nr)}
        if bw_dl:
            comp["bwClassDl"] = bw_dl.upper()
        if bw_ul:
            comp["bwClassUl"] = bw_ul.upper()
        bands.append(comp)

    fsc = get_scalar(entry_items, 'featureSetCombination')
    fsc = int(fsc) if fsc is not None else None

    bcs_raw = get_scalar(entry_items, 'supportedBandwidthCombinationSet')
    bcs = decode_bcs(bcs_raw)

    ca_params = get_block(entry_items, 'ca-ParametersNR') or []
    sim_rx_tx = get_scalar(ca_params, 'simultaneousRxTxInterBandCA', '')
    diff_num_smaller = get_scalar(ca_params, 'diffNumerologyWithinPUCCH-GroupSmallerSCS', '')
    srs_tx = get_scalar(ca_params, 'supportedSRS-TxPortSwitch', '-')
    parallel_tx_srs = get_scalar(ca_params, 'parallelTxSRS-PUCCH-PUSCH', '')
    parallel_tx_prach = get_scalar(ca_params, 'parallelTxPRACH-SRS-PUCCH-PUSCH', '')
    supported_num_tag = get_scalar(ca_params, 'supportedNumberTAG', '')

    # powerClass-v1530 is at combo level, not inside ca-ParametersNR
    power_class = get_scalar(entry_items, 'powerClass-v1530', '')

    band_list_csv = ",".join(str(b["band"]) for b in bands)

    # Check ascending order
    band_nums = [b["band"] for b in bands]
    if band_nums != sorted(band_nums):
        print(f"WARNING: non-ascending bandList order in combo: {band_nums}", file=sys.stderr)

    return {
        "bands": bands,
        "band_list_csv": band_list_csv,
        "fsc": fsc,
        "bcs": bcs,
        "bcs_raw": bcs_raw.strip("'B") if bcs_raw else "",
        "simultaneousRxTxInterBandCA": sim_rx_tx,
        "diffNumerologyWithinPUCCH-GroupSmallerSCS": diff_num_smaller,
        "supportedSRS-TxPortSwitch": srs_tx,
        "powerClass-v1530": power_class,
        "parallelTxSRS-PUCCH-PUSCH": parallel_tx_srs,
        "parallelTxPRACH-SRS-PUCCH-PUSCH": parallel_tx_prach,
        "supportedNumberTAG": supported_num_tag,
    }


# ---------------------------------------------------------------------------
# Format supportedSRS-TxPortSwitch as 'tXrY(band-band-...)' or '-'
# (same rule as extract_endc.py's _format_srs — per-component srs-TxSwitch
# sub-blocks inside bandList-v1540, zipped positionally against the combo's
# own bandList order).
# ---------------------------------------------------------------------------

def _format_srs(bandlist_srs_values, band_nums):
    srs_type = None
    parts = []
    for srs_val, bn in zip(bandlist_srs_values, band_nums):
        if srs_val and srs_val != 'notSupported':
            srs_type = srs_val
            parts.append(str(bn))
        else:
            parts.append('0')
    if srs_type is None:
        return '-'
    return f"{srs_type}({'-'.join(parts)})"


# ---------------------------------------------------------------------------
# Extract v1540 entry
# ---------------------------------------------------------------------------

def extract_v1540(entry_items, band_nums=None):
    ca_params = get_block(entry_items, 'ca-ParametersNR-v1540') or []
    csi_block = get_block(ca_params, 'csi-RS-IM-ReceptionForFeedbackPerBandComb') or []

    max_nzp = get_scalar(csi_block, 'maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC', '')
    total_ports = get_scalar(csi_block, 'totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC', '')
    sim_csi = get_scalar(ca_params, 'simultaneousCSI-ReportsAllCC', '')

    srs_str = '-'
    bl_v1540 = get_block(entry_items, 'bandList-v1540')
    if bl_v1540 is not None and band_nums:
        srs_vals = []
        for item in bl_v1540:
            if item[0] == 'anon_block':
                srs_block = get_block(item[1], 'srs-TxSwitch')
                srs = get_scalar(srs_block, 'supportedSRS-TxPortSwitch', '') if srs_block else ''
                srs_vals.append(srs)
        srs_str = _format_srs(srs_vals, band_nums)

    return {
        "maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC": int(max_nzp) if max_nzp else "",
        "totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC": int(total_ports) if total_ports else "",
        "simultaneousCSI-ReportsAllCC": int(sim_csi) if sim_csi else "",
        "supportedSRS-TxPortSwitch": srs_str,
    }


# ---------------------------------------------------------------------------
# Extract v1560 entry
# ---------------------------------------------------------------------------

def extract_v1560(entry_items):
    ca_params = get_block(entry_items, 'ca-ParametersNR-v1560') or []
    diff_larger = get_scalar(ca_params, 'diffNumerologyWithinPUCCH-GroupLargerSCS', '')
    return {
        "diffNumerologyWithinPUCCH-GroupLargerSCS": diff_larger,
    }


# ---------------------------------------------------------------------------
# Extract v1610 entry
# ---------------------------------------------------------------------------

def extract_v1610(entry_items):
    ca_params = get_block(entry_items, 'ca-ParametersNR-v1610') or []
    cb_block = get_block(ca_params, 'codebookParametersPerBC-r16') or []
    res_list = get_block(cb_block, 'supportedCSI-RS-ResourceListAlt-r16') or []
    panel_block = get_block(res_list, 'type1-SinglePanel-r16') or []

    # Bare integer values inside the block
    vals = get_bare_values(panel_block)
    int_vals = [int(v) for v in vals]

    # powerClass-v1610 is a sibling of ca-ParametersNR-v1610 within the same
    # v1610 list entry (base-list positional layer only; UTS bandCombination
    # -v1610 sub-blocks do not carry it).
    power_class_v1610 = get_scalar(entry_items, 'powerClass-v1610', '')

    return {
        "type1-SinglePanel-r16": int_vals,
        "powerClass-v1610": power_class_v1610,
    }


def _default_v1630():
    return {"supportSRS-AntennaSwitching-r16": ""}


# ---------------------------------------------------------------------------
# Extract v1630 entry
# ---------------------------------------------------------------------------

def extract_v1630(entry_items):
    """Parse supportedBandCombinationList-v1630 entry (base-list positional
    layer only; not present per-entry in the UplinkTxSwitch-r16 list)."""
    ca_params = get_block(entry_items, 'ca-ParametersNR-v1630') or []
    sw_block = get_block(ca_params, 'simulTX-SRS-AntSwitchingInterBandUL-CA-r16') or []
    supported = get_scalar(sw_block, 'supportSRS-AntennaSwitching-r16', '')
    return {
        "supportSRS-AntennaSwitching-r16": supported,
    }


# ---------------------------------------------------------------------------
# Merge and produce output record
# ---------------------------------------------------------------------------

def merge_combo(base, v1540, v1560, v1610, v1630=None, extended_schema=False,
                 uts_extra=None):
    # Components in REVERSE order of base bandList, then within same-band
    # groups, UL-bearing component comes first.
    raw_reversed = list(reversed([
        {k: v for k, v in b.items()}
        for b in base["bands"]
    ]))
    components = []
    i = 0
    while i < len(raw_reversed):
        j = i + 1
        while j < len(raw_reversed) and raw_reversed[j]["band"] == raw_reversed[i]["band"]:
            j += 1
        group = raw_reversed[i:j]
        group.sort(key=lambda c: (0 if "bwClassUl" in c else 1))
        components.extend(group)
        i = j

    custom_data = {
        "bandList": base["band_list_csv"],
        "featureSetCombination": base["fsc"],
        "simultaneousRxTxInterBandCA": base["simultaneousRxTxInterBandCA"],
        "diffNumerologyWithinPUCCH-GroupSmallerSCS": base["diffNumerologyWithinPUCCH-GroupSmallerSCS"],
        "supportedBandwidthCombinationSet": base["bcs_raw"],
        "maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC": v1540["maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC"],
        "totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC": v1540["totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC"],
        "simultaneousCSI-ReportsAllCC": v1540["simultaneousCSI-ReportsAllCC"],
        "type1-SinglePanel-r16": v1610["type1-SinglePanel-r16"],
        "supportedSRS-TxPortSwitch": v1540.get("supportedSRS-TxPortSwitch", base["supportedSRS-TxPortSwitch"]),
        "powerClass-v1530": base["powerClass-v1530"],
        "diffNumerologyWithinPUCCH-GroupLargerSCS": v1560["diffNumerologyWithinPUCCH-GroupLargerSCS"],
    }

    if extended_schema:
        v1630 = v1630 or _default_v1630()
        uts_extra = uts_extra or {}
        custom_data["parallelTxSRS-PUCCH-PUSCH"] = base.get("parallelTxSRS-PUCCH-PUSCH", "")
        custom_data["parallelTxPRACH-SRS-PUCCH-PUSCH"] = base.get("parallelTxPRACH-SRS-PUCCH-PUSCH", "")
        custom_data["supportedNumberTAG"] = base.get("supportedNumberTAG", "")
        custom_data["powerClass-v1610"] = v1610.get("powerClass-v1610", "")
        custom_data["supportSRS-AntennaSwitching-r16"] = v1630.get("supportSRS-AntennaSwitching-r16", "")
        custom_data["supportedBandPairListNR-r16"] = uts_extra.get("supportedBandPairListNR-r16", "")
        custom_data["uplinkTxSwitching-OptionSupport-r16"] = uts_extra.get("uplinkTxSwitching-OptionSupport-r16", "")
        # Default row-role marker: "Mismatch" on every base/table row; the
        # mapper (step6) overrides this to "" on UTS UL-switch-variant rows.
        custom_data["UplinkTxSwitch-r16"] = "Mismatch"

    return {
        "bandList": base["band_list_csv"],
        "featureSetCombination": base["fsc"],
        "components": components,
        "bcs": base["bcs"],
        "customData": custom_data,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _extract_nr_capability_text(full_text):
    """Return only the UE-NR-Capability block text (excludes MRDC)."""
    anchor = 'value UE-NR-Capability'
    idx = full_text.find(anchor)
    if idx < 0:
        return full_text
    brace = full_text.find('{', idx)
    if brace < 0:
        return full_text
    depth = 0
    i = brace
    while i < len(full_text):
        if full_text[i] == '{':
            depth += 1
        elif full_text[i] == '}':
            depth -= 1
            if depth == 0:
                return full_text[idx:i + 1]
        i += 1
    return full_text


def _default_v1540():
    return {
        "maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC": "",
        "totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC": "",
        "simultaneousCSI-ReportsAllCC": "",
        "supportedSRS-TxPortSwitch": "-",
    }


def _default_v1560():
    return {"diffNumerologyWithinPUCCH-GroupLargerSCS": ""}


def _default_v1610():
    return {"type1-SinglePanel-r16": [], "powerClass-v1610": ""}


def extract_uts_records(text, extended_schema=False):
    """Parse supportedBandCombinationList-UplinkTxSwitch-r16 (r16 uplink Tx
    switch combos). Unlike the base list, each entry is self-contained:
    bandCombination-r16 / -v1540 / -v1560 / -v1610 nested directly inside the
    same entry (not parallel lists). Returns None if the list is absent
    (gate: only active for logs that actually contain this list, e.g. Sample3).
    """
    entries = parse_list_entries(text, 'supportedBandCombinationList-UplinkTxSwitch-r16')
    if entries is None:
        return None

    records = []
    for entry in entries:
        bc16 = get_block(entry, 'bandCombination-r16')
        if bc16 is None:
            continue
        base = extract_base_combo(bc16)
        if base is None:
            continue

        v1540_items = get_block(entry, 'bandCombination-v1540')
        v1540 = extract_v1540(v1540_items, [b["band"] for b in base["bands"]]) if v1540_items is not None else _default_v1540()

        v1560_items = get_block(entry, 'bandCombination-v1560')
        v1560 = extract_v1560(v1560_items) if v1560_items is not None else _default_v1560()

        v1610_items = get_block(entry, 'bandCombination-v1610')
        v1610 = extract_v1610(v1610_items) if v1610_items is not None else _default_v1610()

        # UTS-only fields (not present on base combos): the UL-switch option
        # and the list of band-index pairs eligible for UL-Tx switching.
        opt = get_scalar(entry, 'uplinkTxSwitching-OptionSupport-r16', '')
        pairs_block = get_block(entry, 'supportedBandPairListNR-r16')
        pairs = []
        if pairs_block:
            for item in pairs_block:
                if item[0] == 'anon_block':
                    pi = item[1]
                    u1 = get_scalar(pi, 'bandIndexUL1-r16', None)
                    u2 = get_scalar(pi, 'bandIndexUL2-r16', None)
                    period = get_scalar(pi, 'uplinkTxSwitchingPeriod-r16', None)
                    if u1 is not None and u2 is not None:
                        pairs.append({
                            'bandIndexUL1-r16': int(u1),
                            'bandIndexUL2-r16': int(u2),
                            'uplinkTxSwitchingPeriod-r16': period,
                        })

        uts_extra = {
            'supportedBandPairListNR-r16': pairs,
            'uplinkTxSwitching-OptionSupport-r16': opt,
        }
        # UTS entries have no bandCombination-v1630 sub-block (verified: the
        # field is absent from every UTS entry in Sample3's raw log), so
        # supportSRS-AntennaSwitching-r16 defaults to "" for these records.
        rec = merge_combo(base, v1540, v1560, v1610, v1630=None,
                           extended_schema=extended_schema, uts_extra=uts_extra)
        rec['is_uts'] = True
        rec['uts_band_pairs'] = pairs

        records.append(rec)

    return records


def extract_ca(log_path):
    with open(log_path) as f:
        full_text = f.read()

    text = _extract_nr_capability_text(full_text)

    base_entries = parse_list_entries(text, 'supportedBandCombinationList')
    v1540_entries = parse_list_entries(text, 'supportedBandCombinationList-v1540')
    v1560_entries = parse_list_entries(text, 'supportedBandCombinationList-v1560')
    v1610_entries = parse_list_entries(text, 'supportedBandCombinationList-v1610')
    v1630_entries = parse_list_entries(text, 'supportedBandCombinationList-v1630')

    # extended_schema: gate for the richer customData shape seen on Sample3
    # (extra ca-ParametersNR fields + v1630 SRS-antenna-switching layer +
    # UTS-only fields). Sample1/2/4/5 have no v1630 list, so they keep the
    # original customData shape unchanged (verified 0 diff regression).
    extended_schema = v1630_entries is not None

    for name, entries in [('base', base_entries), ('v1540', v1540_entries),
                          ('v1560', v1560_entries), ('v1610', v1610_entries),
                          ('v1630', v1630_entries)]:
        if entries is None:
            print(f"WARNING: {name} list not found", file=sys.stderr)
        else:
            print(f"{name}: {len(entries)} entries")

    if base_entries is None:
        return []
    n = len(base_entries)
    if v1540_entries and len(v1540_entries) != n:
        print(f"WARNING: v1540 has {len(v1540_entries)} entries vs base {n}", file=sys.stderr)
    if v1560_entries and len(v1560_entries) != n:
        print(f"WARNING: v1560 has {len(v1560_entries)} entries vs base {n}", file=sys.stderr)
    if v1610_entries and len(v1610_entries) != n:
        print(f"WARNING: v1610 has {len(v1610_entries)} entries vs base {n}", file=sys.stderr)
    if v1630_entries and len(v1630_entries) != n:
        print(f"WARNING: v1630 has {len(v1630_entries)} entries vs base {n}", file=sys.stderr)

    records = []
    for i in range(n):
        base = extract_base_combo(base_entries[i])
        v1540 = extract_v1540(v1540_entries[i], [b["band"] for b in base["bands"]]) if v1540_entries and i < len(v1540_entries) else _default_v1540()
        v1560 = extract_v1560(v1560_entries[i]) if v1560_entries and i < len(v1560_entries) else _default_v1560()
        v1610 = extract_v1610(v1610_entries[i]) if v1610_entries and i < len(v1610_entries) else _default_v1610()
        v1630 = extract_v1630(v1630_entries[i]) if v1630_entries and i < len(v1630_entries) else _default_v1630()
        records.append(merge_combo(base, v1540, v1560, v1610, v1630=v1630,
                                    extended_schema=extended_schema))

    uts_records = extract_uts_records(text, extended_schema=extended_schema)
    if uts_records is not None:
        print(f"uts (UplinkTxSwitch-r16): {len(uts_records)} entries")
        # Positional precedence rule (verified 100% against golden for Sample3):
        # when a UplinkTxSwitch-r16 list is present, the first N base-list
        # combos (N = len(uts_records)) are superseded/duplicated by the UTS
        # list and must be dropped; base combos from index N onward are kept
        # as-is (original fsc unchanged), and all UTS combos are appended.
        n_uts = len(uts_records)

        # For EVERY UTS combo, the mapper's "default"/table rows (the ones
        # golden marks with UplinkTxSwitch-r16 == "Mismatch") are NOT derived
        # from the UTS combo's own featureSetCombination — they are derived
        # from the DROPPED base-list combo at the same positional index
        # (base_entries[i]'s own fsc/bandList/component order). Verified by
        # hand against golden row dumps for all 6 previously-unexplained UTS
        # keys (fsc 1, 3, 5, 9, 20, 46) plus re-verified against the
        # already-correct fsc=27 (5+5 case) with zero regression: resolving
        # base_entries[i]'s own fsc through the normal combinations table
        # reproduces golden's default-row band order and values exactly,
        # including cases where the dropped base's band count/order differs
        # from the UTS combo's own bandList (e.g. UTS fsc=46 bandList
        # "25,25,41" vs its dropped base fsc=19 bandList "25,25,41,41").
        # Only the UL-switch-variant rows use the UTS combo's own fsc.
        for i in range(min(n_uts, len(base_entries))):
            dropped_base = extract_base_combo(base_entries[i])
            if dropped_base is None:
                continue
            if extended_schema:
                # Two fields (supportedNumberTAG, powerClass-v1530) are
                # absent from the UTS entries' own ca-ParametersNR block, but
                # golden carries them over from the DROPPED base-list combo
                # at the same positional index (verified against golden for
                # all 20 Sample3 UTS keys).
                uts_records[i]['customData']['supportedNumberTAG'] = dropped_base.get('supportedNumberTAG', '')
                uts_records[i]['customData']['powerClass-v1530'] = dropped_base.get('powerClass-v1530', '')

            default_rec = merge_combo(dropped_base, _default_v1540(), _default_v1560(), _default_v1610())
            uts_records[i]['uts_default_bandList'] = default_rec['bandList']
            uts_records[i]['uts_default_fsc'] = default_rec['featureSetCombination']
            uts_records[i]['uts_default_components'] = default_rec['components']

        records = records[n_uts:] + uts_records

    return records


def verify(extracted, golden_path):
    with open(golden_path) as f:
        golden_data = json.load(f)

    nrca = golden_data['capabilitiesList'][0]['nrca']
    print(f"\nVERIFIER")
    print(f"Extracted count: {len(extracted)}")
    print(f"Golden nrca total: {len(nrca)}")

    # Group golden by (bandList, fsc), take first representative
    golden_groups = {}
    for entry in nrca:
        cd = entry.get('customData', [{}])[0]
        key = (cd.get('bandList', ''), cd.get('featureSetCombination'))
        if key not in golden_groups:
            golden_groups[key] = entry

    print(f"Golden distinct (bandList, fsc) groups: {len(golden_groups)}")

    extracted_keys = {(r['bandList'], r['featureSetCombination']) for r in extracted}
    golden_keys = set(golden_groups.keys())

    unmatched_ext = extracted_keys - golden_keys
    unmatched_gold = golden_keys - extracted_keys
    if unmatched_ext:
        print(f"Unmatched in extracted (no golden): {unmatched_ext}")
    if unmatched_gold:
        print(f"Unmatched in golden (no extracted): {unmatched_gold}")

    mismatches = 0

    for rec in extracted:
        key = (rec['bandList'], rec['featureSetCombination'])
        if key not in golden_groups:
            continue
        golden = golden_groups[key]
        g_cd = golden['customData'][0]

        # Compare customData fields
        cd_fields = [
            "bandList", "featureSetCombination",
            "simultaneousRxTxInterBandCA", "diffNumerologyWithinPUCCH-GroupSmallerSCS",
            "supportedBandwidthCombinationSet",
            "maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC",
            "totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC",
            "simultaneousCSI-ReportsAllCC",
            "type1-SinglePanel-r16",
            "supportedSRS-TxPortSwitch",
            "powerClass-v1530",
            "diffNumerologyWithinPUCCH-GroupLargerSCS",
        ]

        for field in cd_fields:
            ext_val = rec['customData'].get(field)
            gold_val = g_cd.get(field)
            if ext_val != gold_val:
                print(f"  MISMATCH [{key}] customData.{field}: extracted={ext_val!r} golden={gold_val!r}")
                mismatches += 1

        # Compare bcs
        if rec['bcs'] != golden.get('bcs'):
            print(f"  MISMATCH [{key}] bcs: extracted={rec['bcs']!r} golden={golden['bcs']!r}")
            mismatches += 1

        # Compare components (step-5 fields only: band, bwClassDl, bwClassUl)
        ext_comps = rec['components']
        gold_comps = golden['components']
        if len(ext_comps) != len(gold_comps):
            print(f"  MISMATCH [{key}] component count: extracted={len(ext_comps)} golden={len(gold_comps)}")
            mismatches += 1
        else:
            for ci in range(len(ext_comps)):
                for cf in ['band', 'bwClassDl', 'bwClassUl']:
                    ev = ext_comps[ci].get(cf)
                    gv = gold_comps[ci].get(cf)
                    if ev != gv:
                        print(f"  MISMATCH [{key}] components[{ci}].{cf}: extracted={ev!r} golden={gv!r}")
                        mismatches += 1

    print(f"\nTotal mismatches: {mismatches}")


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    project_root = Path(__file__).resolve().parent.parent.parent
    log_files = glob(str(project_root / 'data' / 'inputs' / f'{sample}*.txt'))
    if not log_files:
        print(f"ERROR: {sample} log not found")
        sys.exit(1)
    log_path = log_files[0]
    golden_path = project_root / 'data' / 'expected' / f'{sample}_output.json'
    out_path = project_root / 'data' / 'work' / f'ca_step5_{sample}.json'

    print(f"Log: {log_path}")
    print(f"Golden: {golden_path}")
    print()

    records = extract_ca(log_path)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(records, f, indent=2)
    print(f"\nWrote {len(records)} records to {out_path}")

    print("\n=== FIRST 2 EXTRACTED RECORDS ===")
    for i in range(min(2, len(records))):
        print(f"\n--- record[{i}] ---")
        print(json.dumps(records[i], indent=2))

    if golden_path.exists():
        verify(records, golden_path)
