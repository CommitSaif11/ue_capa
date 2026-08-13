"""
EUTRA LTE CA extractor.
Parses supportedBandCombination-r10 (base) + supportedBandCombinationAdd-r11,
applies v1090 band overrides and ext-r10 BCS, outputs lteca combos.
"""

import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_ca_deterministic import parse_asn1, get_field, get_scalar, get_block, get_all_fields

PROJECT = Path(__file__).resolve().parent.parent.parent

MIMO_MAP = {
    'oneLayer': 1, 'twoLayers': 2, 'fourLayers': 4, 'eightLayers': 8,
}


def _find_block(text, anchor):
    m = re.search(re.escape(anchor) + r'\s*\{', text)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    i = start
    while i < len(text):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    return None


def _parse_entries(text, anchor):
    block = _find_block(text, anchor)
    if not block:
        return []
    items = parse_asn1(block[1:-1])
    return [it[1] for it in items if it[0] == 'anon_block']


def _parse_base_combos(eutra):
    entries = _parse_entries(eutra, 'supportedBandCombination-r10')
    combos = []
    for entry in entries:
        components = []
        for item in entry:
            if item[0] != 'anon_block':
                continue
            comp_items = item[1]
            band = get_scalar(comp_items, 'bandEUTRA-r10')
            if band is None:
                continue
            comp = OrderedDict()
            comp['band'] = int(band)

            dl_block = get_block(comp_items, 'bandParametersDL-r10')
            ul_block = get_block(comp_items, 'bandParametersUL-r10')

            if dl_block:
                inner = dl_block[0][1] if dl_block and dl_block[0][0] == 'anon_block' else dl_block
                bw_dl = get_scalar(inner, 'ca-BandwidthClassDL-r10')
                mimo_dl_str = get_scalar(inner, 'supportedMIMO-CapabilityDL-r10')
                if bw_dl:
                    comp['bwClassDl'] = bw_dl.upper()
                if mimo_dl_str:
                    comp['mimoDl'] = MIMO_MAP.get(mimo_dl_str, 1)

            if ul_block:
                inner = ul_block[0][1] if ul_block and ul_block[0][0] == 'anon_block' else ul_block
                bw_ul = get_scalar(inner, 'ca-BandwidthClassUL-r10')
                if bw_ul:
                    comp['bwClassUl'] = bw_ul.upper()

            components.append(comp)
        combos.append(components)
    return combos


def _parse_add_combos(eutra):
    entries = _parse_entries(eutra, 'supportedBandCombinationAdd-r11')
    combos = []
    for entry in entries:
        bp_list = get_block(entry, 'bandParameterList-r11')
        if not bp_list:
            continue
        components = []
        for item in bp_list:
            if item[0] != 'anon_block':
                continue
            comp_items = item[1]
            band = get_scalar(comp_items, 'bandEUTRA-r11')
            if band is None:
                continue
            comp = OrderedDict()
            comp['band'] = int(band)

            dl_block = get_block(comp_items, 'bandParametersDL-r11')
            ul_block = get_block(comp_items, 'bandParametersUL-r11')

            if dl_block:
                inner = dl_block[0][1] if dl_block and dl_block[0][0] == 'anon_block' else dl_block
                bw_dl = get_scalar(inner, 'ca-BandwidthClassDL-r10')
                mimo_dl_str = get_scalar(inner, 'supportedMIMO-CapabilityDL-r10')
                if bw_dl:
                    comp['bwClassDl'] = bw_dl.upper()
                if mimo_dl_str:
                    comp['mimoDl'] = MIMO_MAP.get(mimo_dl_str, 1)

            if ul_block:
                inner = ul_block[0][1] if ul_block and ul_block[0][0] == 'anon_block' else ul_block
                bw_ul = get_scalar(inner, 'ca-BandwidthClassUL-r10')
                if bw_ul:
                    comp['bwClassUl'] = bw_ul.upper()

            components.append(comp)
        combos.append(components)
    return combos


def _parse_v1090_overrides(eutra):
    entries = _parse_entries(eutra, 'supportedBandCombination-v1090')
    result = []
    for entry in entries:
        bands = []
        for item in entry:
            if item[0] != 'anon_block':
                b = get_scalar(entry, 'bandEUTRA-v1090')
                if b:
                    bands.append(int(b))
                break
            comp_items = item[1]
            b = get_scalar(comp_items, 'bandEUTRA-v1090')
            if b:
                bands.append(int(b))
        result.append(bands)
    return result


def _parse_ext_bcs(eutra):
    entries = _parse_entries(eutra, 'supportedBandCombinationExt-r10')
    result = {}
    for i, entry in enumerate(entries):
        bcs = get_scalar(entry, 'supportedBandwidthCombinationSet-r10')
        if bcs:
            result[i] = bcs
    return result


def _decode_bcs(raw):
    if raw is None:
        return {"type": "single", "value": 0}
    bits = raw.strip("'Bb")
    positions = [i for i, ch in enumerate(bits) if ch == '1']
    if len(positions) == 1 and positions[0] == 0:
        return {"type": "single", "value": 0}
    return {"type": "multi", "value": positions}


def _build_band_modulation(eutra):
    """Build per-band modulation from v1250 extension."""
    band_mod = {}

    base_block = _find_block(eutra, 'supportedBandListEUTRA')
    if not base_block:
        return band_mod
    base_items = parse_asn1(base_block[1:-1])
    base_bands = []
    for item in base_items:
        if item[0] == 'anon_block':
            b = get_scalar(item[1], 'bandEUTRA')
            base_bands.append(int(b) if b else 0)

    v9e0_block = _find_block(eutra, 'supportedBandListEUTRA-v9e0')
    if v9e0_block:
        v9e0_items = parse_asn1(v9e0_block[1:-1])
        for idx, item in enumerate(v9e0_items):
            if item[0] == 'anon_block':
                b = get_scalar(item[1], 'bandEUTRA-v9e0')
                if b and idx < len(base_bands):
                    base_bands[idx] = int(b)

    v1250_block = _find_block(eutra, 'supportedBandListEUTRA-v1250')
    v1250_entries = []
    if v1250_block:
        v1250_items = parse_asn1(v1250_block[1:-1])
        for item in v1250_items:
            if item[0] == 'anon_block':
                dl256 = get_scalar(item[1], 'dl-256QAM-r12', '')
                ul64 = get_scalar(item[1], 'ul-64QAM-r12', '')
                v1250_entries.append((dl256, ul64))

    has_ul256 = bool(re.search(r'ul-256QAM-r14\s+supported', eutra))

    for idx, band_num in enumerate(base_bands):
        dl256, ul64 = v1250_entries[idx] if idx < len(v1250_entries) else ('', '')
        mod_dl = "qam256" if dl256 == 'supported' else "qam64"
        if has_ul256:
            mod_ul = "qam256"
        elif ul64 == 'supported':
            mod_ul = "qam64"
        else:
            mod_ul = "qam16"
        band_mod[band_num] = (mod_dl, mod_ul)

    return band_mod


def _format_component(comp, band_mod):
    out = OrderedDict()
    out['band'] = comp['band']
    if 'bwClassDl' in comp:
        out['bwClassDl'] = comp['bwClassDl']
    if 'bwClassUl' in comp:
        out['bwClassUl'] = comp['bwClassUl']

    mimo_dl = comp.get('mimoDl')
    if mimo_dl:
        out['mimoDl'] = {"type": "single", "value": mimo_dl}

    has_ul = 'bwClassUl' in comp
    if has_ul:
        out['mimoUl'] = {"type": "single", "value": 1}

    mod_dl, mod_ul = band_mod.get(comp['band'], ("qam64", "qam16"))
    out['modulationDl'] = {"type": "single", "value": mod_dl}
    if has_ul:
        out['modulationUl'] = {"type": "single", "value": mod_ul}

    return out


def extract_lteca(log_text):
    eutra_anchor = 'value UE-EUTRA-Capability'
    idx = log_text.find(eutra_anchor)
    if idx < 0:
        return []

    nr_idx = log_text.find('value UE-NR-Capability')
    eutra = log_text[idx:nr_idx] if nr_idx > idx else log_text[idx:]

    base_combos = _parse_base_combos(eutra)
    add_combos = _parse_add_combos(eutra)
    v1090 = _parse_v1090_overrides(eutra)
    ext_bcs = _parse_ext_bcs(eutra)
    band_mod = _build_band_modulation(eutra)

    for ci, combo in enumerate(base_combos):
        overrides = v1090[ci] if ci < len(v1090) else []
        oi = 0
        for comp in combo:
            if comp['band'] > 63 and oi < len(overrides):
                comp['band'] = overrides[oi]
                oi += 1

    result = []

    for ci, combo in enumerate(base_combos):
        components = [_format_component(c, band_mod) for c in combo]
        bcs_raw = ext_bcs.get(ci)
        bcs = _decode_bcs(bcs_raw)
        entry = OrderedDict()
        entry['components'] = components
        entry['bcs'] = bcs
        result.append(entry)

    for combo in add_combos:
        components = [_format_component(c, band_mod) for c in combo]
        entry = OrderedDict()
        entry['components'] = components
        entry['bcs'] = {"type": "single", "value": 0}
        result.append(entry)

    return result


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample1'
    log_path = list(PROJECT.glob(f'data/inputs/{sample}*.txt'))[0]
    with open(log_path) as f:
        log_text = f.read()

    combos = extract_lteca(log_text)
    out_path = PROJECT / 'data' / 'work' / f'lteca_{sample}.json'
    with open(out_path, 'w') as f:
        json.dump(combos, f, indent=2)
    print(f"Wrote {len(combos)} lteca combos to {out_path}")
