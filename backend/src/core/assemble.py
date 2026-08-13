"""
Step 8 — Assembler: combine all pipeline outputs into final_Sample4.json
and deep-diff against golden.
"""

import json
import re
import sys
import time
import uuid
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'deterministic'))
from segmenter import segment
from extract_deterministic import extract_nr_bands
from extract_lteca import extract_lteca
from extract_endc import extract_endc

PROJECT = Path(__file__).resolve().parent.parent.parent

MIMO_MAP = {'oneLayer': 1, 'twoLayers': 2, 'fourLayers': 4, 'eightLayers': 8}


def load_step6(sample_name, project_root=None):
    path = (project_root or PROJECT) / 'data' / 'work' / f'step6_{sample_name}.json'
    with open(path) as f:
        return json.load(f)


def load_ie_components(sample_name, project_root=None):
    path = (project_root or PROJECT) / 'data' / 'work' / f'ie_components_{sample_name}.json'
    with open(path) as f:
        return json.load(f)


def compute_band_mimo_from_nrca(nrca_rows):
    """From nrca rows, compute max mimoDl/mimoUl per band."""
    band_dl = {}
    band_ul = {}
    for row in nrca_rows:
        for c in row['components']:
            b = c['band']
            md = c.get('mimoDl')
            mu = c.get('mimoUl')
            if md and md.get('value') is not None:
                band_dl[b] = max(band_dl.get(b, 0), md['value'])
            if mu and mu.get('value') is not None:
                band_ul[b] = max(band_ul.get(b, 0), mu['value'])
    return band_dl, band_ul


def compute_band_mimo_from_featuresets(log_text):
    """Resolve per-band mimo from featureSets via MRDC/NR combos."""
    from mapper_step6 import plist, parse_per_cc, parse_set, parse_combination, apply_ch90, MIMO_MAP

    dl_cc = [parse_per_cc(e, dl=True) for e in plist(log_text, 'featureSetsDownlinkPerCC ')]
    ul_cc = [parse_per_cc(e, dl=False) for e in plist(log_text, 'featureSetsUplinkPerCC ')]
    dl_sets = [parse_set(e, 'featureSetListPerDownlinkCC') for e in plist(log_text, 'featureSetsDownlink ')]
    ul_sets = [parse_set(e, 'featureSetListPerUplinkCC') for e in plist(log_text, 'featureSetsUplink ')]
    combinations = [parse_combination(e) for e in plist(log_text, 'featureSetCombinations')]

    if not dl_cc or not combinations:
        return {}, {}

    def resolve_dl_mimo(dl_set_idx):
        if dl_set_idx == 0 or dl_set_idx > len(dl_sets):
            return None
        cc_indices = dl_sets[dl_set_idx - 1]
        if not cc_indices or cc_indices[0] - 1 >= len(dl_cc):
            return None
        return dl_cc[cc_indices[0] - 1]['mimo']

    def resolve_ul_mimo(ul_set_idx):
        if ul_set_idx == 0 or ul_set_idx > len(ul_sets):
            return None
        cc_indices = ul_sets[ul_set_idx - 1]
        if not cc_indices or cc_indices[0] - 1 >= len(ul_cc):
            return None
        return ul_cc[cc_indices[0] - 1]['mimo']

    from extract_ca_deterministic import parse_list_entries, get_scalar, get_block, get_all_fields

    band_dl = {}
    band_ul = {}

    for anchor in ['supportedBandCombinationList']:
        mrdc_text = _extract_mrdc_text(log_text)
        entries = parse_list_entries(mrdc_text, anchor) if mrdc_text else None
        if not entries:
            entries = parse_list_entries(log_text, anchor)
        if not entries:
            continue

        for entry in entries:
            band_list_block = get_block(entry, 'bandList')
            if not band_list_block:
                continue
            nr_fields = get_all_fields(band_list_block, 'nr')
            fsc_str = get_scalar(entry, 'featureSetCombination')
            if fsc_str is None:
                continue
            fsc = int(fsc_str)
            if fsc >= len(combinations):
                continue

            combo = combinations[fsc]
            nr_band_indices = []
            band_idx = 0
            for item in band_list_block:
                if item[0] == 'field':
                    if item[1] == 'nr':
                        nr_items = item[2][1] if item[2][0] == 'block' else []
                        bn = get_scalar(nr_items, 'bandNR')
                        if bn:
                            nr_band_indices.append((int(bn), band_idx))
                    band_idx += 1

            for bn, bi in nr_band_indices:
                if bi >= len(combo):
                    continue
                for alt in combo[bi]:
                    dl_mimo = resolve_dl_mimo(alt['dl'])
                    ul_mimo = resolve_ul_mimo(alt['ul'])
                    if dl_mimo is not None:
                        band_dl[bn] = max(band_dl.get(bn, 0), dl_mimo)
                    if ul_mimo is not None:
                        band_ul[bn] = max(band_ul.get(bn, 0), ul_mimo)

    return band_dl, band_ul


def _extract_mrdc_text(full_text):
    """Return the UE-MRDC-Capability block text."""
    anchor = 'value UE-MRDC-Capability'
    idx = full_text.find(anchor)
    if idx < 0:
        return None
    brace = full_text.find('{', idx)
    if brace < 0:
        return None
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
    return None


def enrich_nr_bands(bands, nrca_rows, log_text=''):
    """Add mimoDl, mimoUl, maxUplinkDutyCycle to nrBands."""
    band_dl, band_ul = compute_band_mimo_from_nrca(nrca_rows)

    if log_text:
        fs_dl, fs_ul = compute_band_mimo_from_featuresets(log_text)
        for b, v in fs_dl.items():
            band_dl[b] = max(band_dl.get(b, 0), v)
        for b, v in fs_ul.items():
            band_ul[b] = max(band_ul.get(b, 0), v)

    enriched = []
    for b in bands:
        out = OrderedDict()
        band_num = b['band']
        out['band'] = band_num

        if band_num in band_dl:
            out['mimoDl'] = {"type": "single", "value": band_dl[band_num]}
        if band_num in band_ul:
            out['mimoUl'] = {"type": "single", "value": band_ul[band_num]}

        out['modulationDl'] = b['modulationDl']
        out['modulationUl'] = b['modulationUl']

        is_pc2 = b.get('powerClass') == 'pc2'
        duty_cycle_extra = b.get('extras', {}).get('maxUplinkDutyCycle-PC2-FR1', '')
        if is_pc2:
            if duty_cycle_extra and duty_cycle_extra.startswith('n'):
                out['maxUplinkDutyCycle'] = int(duty_cycle_extra[1:])
            else:
                out['maxUplinkDutyCycle'] = 50

        out['powerClass'] = b['powerClass']

        if 'bandwidths' in b:
            out['bandwidths'] = b['bandwidths']

        if b.get('rateMatchingLteCrs'):
            out['rateMatchingLteCrs'] = True

        out['extras'] = b.get('extras', {})
        enriched.append(out)

    enriched.sort(key=lambda x: x['band'])
    return enriched


def _extract_eutra_requested_bands(log_text):
    """Extract requestedBands-r11 from UE-EUTRA-Capability."""
    eutra_start, _ = _find_cap_block(log_text, 'value UE-EUTRA-Capability')
    if eutra_start is None:
        return []
    region = log_text[eutra_start:]
    m = re.search(r'requestedBands-r11\s*\{', region)
    if not m:
        return []
    start = m.end() - 1
    depth = 0
    i = start
    while i < len(region):
        if region[i] == '{':
            depth += 1
        elif region[i] == '}':
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = region[start:i + 1]
    return [int(x) for x in re.findall(r'(\d+)', block)]


def parse_ue_cap_filters(log_text):
    """Parse ueCapFilters from the log: rat-Type entries + appliedFreqBandListFilter bands."""
    filters = []

    rat_types = []
    enquiry_end = log_text.find('value UE-NR-Capability')
    if enquiry_end < 0:
        enquiry_end = log_text.find('value UE-EUTRA-Capability')
    if enquiry_end < 0:
        enquiry_end = len(log_text)
    for m in re.finditer(r'rat-Type\s+(\S+)', log_text[:enquiry_end]):
        rat_types.append(m.group(1).rstrip(','))

    nr_start, _ = _find_cap_block(log_text, 'value UE-NR-Capability')
    mrdc_start, _ = _find_cap_block(log_text, 'value UE-MRDC-Capability')

    nr_nr_bands, nr_eutra_bands = _extract_filter_bands(log_text, nr_start)
    mrdc_nr_bands, mrdc_eutra_bands = _extract_filter_bands(log_text, mrdc_start)

    eutra_requested = _extract_eutra_requested_bands(log_text)

    rat_map = {'nr': 'NR', 'eutra-nr': 'EUTRA_NR', 'eutra': 'EUTRA'}

    for rt in rat_types:
        rat_label = rat_map.get(rt, rt.upper())
        entry = OrderedDict()

        if rt == 'eutra':
            entry['type'] = 'UeCapabilityFilterLte'
            entry['rat'] = rat_label
            entry['lteBands'] = [{"band": b} for b in eutra_requested]
        elif rt == 'nr':
            entry['type'] = 'UeCapabilityFilterNr'
            entry['rat'] = rat_label
            if nr_eutra_bands:
                entry['lteBands'] = [{"band": b} for b in nr_eutra_bands]
            entry['nrBands'] = [{"band": b} for b in nr_nr_bands]
        elif rt == 'eutra-nr':
            entry['type'] = 'UeCapabilityFilterNr'
            entry['rat'] = rat_label
            lte_bands = mrdc_eutra_bands if mrdc_eutra_bands else nr_eutra_bands
            nr_bands = mrdc_nr_bands if mrdc_nr_bands else nr_nr_bands
            if lte_bands:
                entry['lteBands'] = [{"band": b} for b in lte_bands]
            entry['nrBands'] = [{"band": b} for b in nr_bands]
        else:
            entry['type'] = 'UeCapabilityFilterNr'
            entry['rat'] = rat_label
            entry['nrBands'] = [{"band": b} for b in nr_nr_bands]

        filters.append(entry)

    if not filters:
        print("WARNING: ueCapFilters not found in log")
    return filters


def _find_cap_block(text, anchor):
    idx = text.find(anchor)
    if idx < 0:
        return None, None
    brace = text.find('{', idx)
    if brace < 0:
        return None, None
    depth = 0
    i = brace
    while i < len(text):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return brace + 1, i
        i += 1
    return None, None


def _extract_filter_bands(text, cap_start):
    """Extract NR and EUTRA bands from appliedFreqBandListFilter.
    Returns (nr_bands, eutra_bands)."""
    if cap_start is None:
        return [], []
    region = text[cap_start:]
    m = re.search(r'appliedFreqBandListFilter\s*\{', region)
    if not m:
        return [], []
    start = m.end() - 1
    depth = 0
    i = start
    while i < len(region):
        if region[i] == '{':
            depth += 1
        elif region[i] == '}':
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = region[start:i + 1]
    nr_bands = [int(x) for x in re.findall(r'bandNR\s+(\d+)', block)]
    eutra_bands = [int(x) for x in re.findall(r'bandEUTRA\s+(\d+)', block)]
    return nr_bands, eutra_bands


def _extract_eutra_text(full_text):
    anchor = 'value UE-EUTRA-Capability'
    idx = full_text.find(anchor)
    if idx < 0:
        return None
    brace = full_text.find('{', idx)
    if brace < 0:
        return None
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
    return None


def extract_nr_nsa_bands_eutra(log_text):
    if 'value UE-EUTRA-Capability' not in log_text:
        return []
    mrdc_start, _ = _find_cap_block(log_text, 'value UE-MRDC-Capability')
    if mrdc_start is None:
        return []
    region = log_text[mrdc_start:]
    m = re.search(r'appliedFreqBandListFilter\s*\{', region)
    if not m:
        return []
    start = m.end() - 1
    depth = 0
    i = start
    while i < len(region):
        if region[i] == '{':
            depth += 1
        elif region[i] == '}':
            depth -= 1
            if depth == 0:
                break
        i += 1
    block = region[start:i + 1]
    nr_bands_set = set(int(x) for x in re.findall(r'bandNR\s+(\d+)', block))

    nr_start = log_text.find('value UE-NR-Capability')
    if nr_start >= 0:
        nr_section = log_text[nr_start:]
        for bm in re.finditer(r'supportedBandListNR\s*\{', nr_section):
            s = bm.end() - 1
            d, j = 0, s
            while j < len(nr_section):
                if nr_section[j] == '{': d += 1
                elif nr_section[j] == '}':
                    d -= 1
                    if d == 0: break
                j += 1
            sbl = nr_section[s:j + 1]
            for bn in re.findall(r'bandNR\s+(\d+)', sbl):
                nr_bands_set.add(int(bn))
            break

    return [{"band": b} for b in sorted(nr_bands_set)]


def extract_lte_categories(log_text):
    eutra = _extract_eutra_text(log_text)
    if not eutra:
        return None, None

    cat_dl = None
    for pat in [r'ue-CategoryDL-v1450\s+(\d+)',
                r'ue-CategoryDL-v1330\s+(\d+)',
                r'ue-CategoryDL-v1260\s+(\d+)',
                r'ue-CategoryDL-r12\s+(\d+)']:
        m = re.search(pat, eutra)
        if m:
            cat_dl = int(m.group(1))
            break

    cat_ul = None
    for pat in [r'ue-CategoryUL-v1430\s+n?(\d+)',
                r'ue-CategoryUL-r12\s+(\d+)']:
        m = re.search(pat, eutra)
        if m:
            cat_ul = int(m.group(1))
            break

    return cat_dl, cat_ul


def extract_alt_tbs_indexes(log_text):
    eutra = _extract_eutra_text(log_text)
    if not eutra:
        return []
    result = []
    if re.search(r'alternativeTBS-Indices-r12\s+supported', eutra):
        result.extend(['26a', '33b'])
    if re.search(r'alternativeTBS-Index-r14\s+supported', eutra):
        result.append('33a')
    if not result and ('alternativeTBS' in eutra):
        print("WARNING: altTbsIndexes source not found (unknown variant)")
    return sorted(result)


def _extract_brace_block(text, anchor):
    m = re.search(re.escape(anchor) + r'\s*\{', text)
    if not m:
        return ''
    s = m.end() - 1
    depth = 0
    i = s
    while i < len(text):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return text[s:i + 1]
        i += 1
    return ''


def _parse_eutra_ca_combos(eutra, anchor):
    block = _extract_brace_block(eutra, anchor)
    if not block:
        return []
    combos = []
    components = []
    current_band = None
    current_mimo = None
    depth = 0
    for line in block.split('\n'):
        for ch in line:
            if ch == '{':
                depth += 1
                if depth == 2:
                    components = []
                elif depth == 3:
                    current_band = None
                    current_mimo = None
            elif ch == '}':
                if depth == 3 and current_band is not None:
                    components.append((current_band, current_mimo))
                elif depth == 2 and components:
                    combos.append(components)
                depth -= 1
        bm = re.search(r'bandEUTRA-r10\s+(\d+)', line)
        if bm:
            current_band = int(bm.group(1))
        mm = re.search(r'supportedMIMO-CapabilityDL-r10\s+(\w+)', line)
        if mm:
            current_mimo = MIMO_MAP.get(mm.group(1), 1)
    return combos


def _parse_v1090_overrides(eutra):
    block = _extract_brace_block(eutra, 'supportedBandCombination-v1090')
    if not block:
        return []
    result = []
    depth = 0
    current = []
    for line in block.split('\n'):
        for ch in line:
            if ch == '{':
                depth += 1
                if depth == 2:
                    current = []
            elif ch == '}':
                if depth == 2:
                    result.append(current)
                depth -= 1
        bm = re.search(r'bandEUTRA-v1090\s+(\d+)', line)
        if bm and depth >= 2:
            current.append(int(bm.group(1)))
    return result


def _parse_eutra_ca_combos_with_ul(eutra, anchor):
    block = _extract_brace_block(eutra, anchor)
    if not block:
        return []
    combos = []
    components = []
    current_band = None
    current_mimo = None
    current_has_ul = False
    depth = 0
    for line in block.split('\n'):
        for ch in line:
            if ch == '{':
                depth += 1
                if depth == 2:
                    components = []
                elif depth == 3:
                    current_band = None
                    current_mimo = None
                    current_has_ul = False
            elif ch == '}':
                if depth == 3 and current_band is not None:
                    components.append((current_band, current_mimo, current_has_ul))
                elif depth == 2 and components:
                    combos.append(components)
                depth -= 1
        bm = re.search(r'bandEUTRA-r10\s+(\d+)', line)
        if bm:
            current_band = int(bm.group(1))
        mm = re.search(r'supportedMIMO-CapabilityDL-r10\s+(\w+)', line)
        if mm:
            current_mimo = MIMO_MAP.get(mm.group(1), 1)
        if re.search(r'bandParametersUL-r10', line):
            current_has_ul = True
    return combos


def extract_lte_bands(log_text):
    eutra = _extract_eutra_text(log_text)
    if not eutra:
        return []

    has_ul256 = bool(re.search(r'ul-256QAM-r14\s+supported', eutra))

    m = re.search(r'supportedBandListEUTRA\s*\{', eutra)
    if not m:
        return []
    start = m.end() - 1
    depth = 0
    i = start
    while i < len(eutra):
        if eutra[i] == '{':
            depth += 1
        elif eutra[i] == '}':
            depth -= 1
            if depth == 0:
                break
        i += 1
    base_block = eutra[start:i + 1]

    base_bands = []
    band_entries = re.findall(r'\{[^{}]*\}', base_block)
    for entry in band_entries:
        bm = re.search(r'bandEUTRA\s+(\d+)', entry)
        hd = re.search(r'halfDuplex\s+(\w+)', entry)
        if bm:
            base_bands.append({
                'bandEUTRA': int(bm.group(1)),
                'halfDuplex': hd.group(1).upper() == 'TRUE' if hd else False,
            })

    v9e0_overrides = {}
    m9 = re.search(r'supportedBandListEUTRA-v9e0\s*\{', eutra)
    if m9:
        s9 = m9.end() - 1
        depth = 0
        i = s9
        while i < len(eutra):
            if eutra[i] == '{':
                depth += 1
            elif eutra[i] == '}':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        v9e0_block = eutra[s9:i + 1]
        v9e0_entries = re.findall(r'\{([^{}]*)\}', v9e0_block)
        for idx, entry in enumerate(v9e0_entries):
            bm = re.search(r'bandEUTRA-v9e0\s+(\d+)', entry)
            if bm:
                v9e0_overrides[idx] = int(bm.group(1))

    for idx, override_band in v9e0_overrides.items():
        if idx < len(base_bands):
            base_bands[idx]['bandEUTRA'] = override_band

    v1250_entries = []
    m12 = re.search(r'supportedBandListEUTRA-v1250\s*\{', eutra)
    if m12:
        s12 = m12.end() - 1
        depth = 0
        i = s12
        while i < len(eutra):
            if eutra[i] == '{':
                depth += 1
            elif eutra[i] == '}':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        v1250_block = eutra[s12:i + 1]
        for entry_m in re.finditer(r'\{([^{}]*)\}', v1250_block):
            entry = entry_m.group(1)
            dl256 = re.search(r'dl-256QAM-r12\s+(\w+)', entry)
            ul64 = re.search(r'ul-64QAM-r12\s+(\w+)', entry)
            v1250_entries.append({
                'dl-256QAM-r12': dl256.group(1) if dl256 else '',
                'ul-64QAM-r12': ul64.group(1) if ul64 else '',
            })

    band_max_mimo_dl = {}
    bands_with_ul = set()
    base_combos = _parse_eutra_ca_combos_with_ul(eutra, 'supportedBandCombination-r10')
    v1090_overrides_list = _parse_v1090_overrides(eutra)
    for ci, combo in enumerate(base_combos):
        v1090 = v1090_overrides_list[ci] if ci < len(v1090_overrides_list) else []
        override_idx = 0
        for band, mimo, has_ul in combo:
            actual_band = band
            if band > 63 and override_idx < len(v1090):
                actual_band = v1090[override_idx]
                override_idx += 1
            if mimo is not None:
                band_max_mimo_dl[actual_band] = max(band_max_mimo_dl.get(actual_band, 0), mimo)
            if has_ul:
                bands_with_ul.add(actual_band)
    for combo in _parse_eutra_ca_combos_with_ul(eutra, 'supportedBandCombinationAdd-r11'):
        for band, mimo, has_ul in combo:
            if mimo is not None:
                band_max_mimo_dl[band] = max(band_max_mimo_dl.get(band, 0), mimo)
            if has_ul:
                bands_with_ul.add(band)

    result = []
    for idx, bb in enumerate(base_bands):
        band_num = bb['bandEUTRA']
        out = OrderedDict()
        out['band'] = band_num

        mimo_dl = band_max_mimo_dl.get(bb['bandEUTRA'], None)
        if mimo_dl is None and band_num != bb.get('_orig'):
            mimo_dl = band_max_mimo_dl.get(band_num, None)
        if mimo_dl is not None:
            out['mimoDl'] = {"type": "single", "value": mimo_dl}

        band_has_ul = band_num in bands_with_ul
        if band_has_ul:
            out['mimoUl'] = {"type": "single", "value": 1}

        v1250 = v1250_entries[idx] if idx < len(v1250_entries) else {}
        has_dl256 = v1250.get('dl-256QAM-r12') == 'supported'
        has_ul64 = v1250.get('ul-64QAM-r12') == 'supported'
        out['modulationDl'] = {"type": "single", "value": "qam256" if has_dl256 else "qam64"}
        if band_has_ul:
            if has_ul256:
                out['modulationUl'] = {"type": "single", "value": "qam256"}
            else:
                out['modulationUl'] = {"type": "single", "value": "qam64" if has_ul64 else "qam16"}

        if band_has_ul:
            out['powerClass'] = 'pc3'

        extras = OrderedDict()
        extras['bandEUTRA'] = band_num
        extras['halfDuplex'] = bb['halfDuplex']
        if has_dl256:
            extras['v1250_dl-256QAM-r12'] = 'supported'
        if v1250:
            extras['v1250_ul-64QAM-r12'] = 'supported' if has_ul64 else ''
        v9e0_val = v9e0_overrides.get(idx)
        extras['v9e0_bandEUTRA-v9e0'] = v9e0_val if v9e0_val else ''
        out['extras'] = extras

        result.append(out)

    result.sort(key=lambda x: x['band'])
    return result


def derive_rat_capabilities(ie_components, log_text=''):
    caps = []

    has_eutra = 'value UE-EUTRA-Capability' in log_text
    if has_eutra:
        eutra_release = 15
        m = re.search(r'value UE-EUTRA-Capability.*?accessStratumRelease\s+rel-?(\d+)',
                       log_text, re.DOTALL)
        if m:
            eutra_release = int(m.group(1))
        caps.append({"type": "RatCapabilitiesLte", "release": eutra_release, "rat": "EUTRA"})

    nr_ie = ie_components.get('NR_IEComponents', {})
    asr_items = nr_ie.get('accessStratumRelease', [])
    release = 16
    for item in asr_items:
        m = re.match(r'rel-?(\d+)', str(item.get('value', '')))
        if m:
            release = int(m.group(1))
    caps.append({"type": "RatCapabilitiesNr", "release": release, "rat": "NR"})

    return caps


def assemble(sample_name, project_root=None):
    t0 = time.time()

    root = project_root or PROJECT
    log_path = list(root.glob(f'data/inputs/{sample_name}*.txt'))[0]
    with open(log_path) as f:
        log_text = f.read()

    sections = segment(str(log_path))
    nr_raw = sections.get('supportedBandListNR', {}).get('raw', '')
    nr_bands_raw = extract_nr_bands(nr_raw, sample_name=sample_name)

    nrca_rows = load_step6(sample_name, root)
    ie_comp = load_ie_components(sample_name, root)

    nr_bands = enrich_nr_bands(nr_bands_raw, nrca_rows, log_text)
    ue_cap_filters = parse_ue_cap_filters(log_text)
    rat_caps = derive_rat_capabilities(ie_comp, log_text)

    lte_bands = extract_lte_bands(log_text)
    lteca_combos = extract_lteca(log_text)
    endc_combos = extract_endc(log_text)
    nr_nsa_bands_eutra = extract_nr_nsa_bands_eutra(log_text)
    cat_dl, cat_ul = extract_lte_categories(log_text)
    alt_tbs = extract_alt_tbs_indexes(log_text)

    elapsed_ms = int((time.time() - t0) * 1000)

    cap = OrderedDict()
    if endc_combos:
        cap['endc'] = endc_combos
    if lteca_combos:
        cap['lteca'] = lteca_combos
    if lte_bands:
        cap['lteBands'] = lte_bands
    if cat_dl is not None:
        cap['lteCategoryDl'] = cat_dl
    if cat_ul is not None:
        cap['lteCategoryUl'] = cat_ul
    if alt_tbs:
        cap['altTbsIndexes'] = alt_tbs
    cap['nrBands'] = nr_bands
    cap['nrca'] = nrca_rows
    if nr_nsa_bands_eutra:
        cap['nrNsaBandsEutra'] = nr_nsa_bands_eutra
    cap['logType'] = 'QC'
    cap['ueCapFilters'] = ue_cap_filters
    cap['ratCapabilities'] = rat_caps
    cap['metadata'] = {"processingTime": f"{elapsed_ms}ms", "description": sample_name}
    if 'EUTRA_IEComponents' in ie_comp:
        cap['EUTRA_IEComponents'] = ie_comp['EUTRA_IEComponents']
    cap['MRDC_IEComponents'] = ie_comp.get('MRDC_IEComponents', {})
    cap['NR_IEComponents'] = ie_comp.get('NR_IEComponents', {})
    cap['id'] = str(uuid.uuid4())
    cap['parserVersion'] = 'Test'
    cap['timestamp'] = int(time.time() * 1000)

    output = OrderedDict()
    output['capabilitiesList'] = [cap]
    output['description'] = sample_name
    output['id'] = str(uuid.uuid4())

    out_path = root / 'data' / 'work' / f'final_{sample_name}.json'
    with open(out_path, 'w') as f:
        json.dump(output, f, indent=2)

    print(f"Wrote final output to {out_path}")
    print(f"  nrBands: {len(nr_bands)}")
    print(f"  nrca: {len(nrca_rows)}")
    print(f"  lteca: {len(lteca_combos)}")
    print(f"  endc: {len(endc_combos)}")
    print(f"  lteBands: {len(lte_bands)}")
    print(f"  nrNsaBandsEutra: {len(nr_nsa_bands_eutra)}")
    print(f"  lteCategoryDl: {cat_dl}")
    print(f"  lteCategoryUl: {cat_ul}")
    print(f"  altTbsIndexes: {alt_tbs}")
    print(f"  ueCapFilters: {len(ue_cap_filters)}")
    print(f"  processingTime: {elapsed_ms}ms")

    return output


# ---------------------------------------------------------------------------
# Deep diff
# ---------------------------------------------------------------------------

def flatten_json(obj, prefix=''):
    """Recursively flatten JSON into {dotted_path: leaf_value}."""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            flatten_json(v, f"{prefix}.{k}" if prefix else k, out=out) if False else out.update(flatten_json(v, f"{prefix}.{k}" if prefix else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(flatten_json(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


EXPECTED_DIFF_PATTERNS = [
    r'\.processingTime$',
    r'\.id$',
    r'^id$',
    r'\.timestamp$',
    r'^capabilitiesList\[0\]\.id$',
    r'\.parserVersion$',
]


def is_expected_diff(path):
    for pat in EXPECTED_DIFF_PATTERNS:
        if re.search(pat, path):
            return True
    return False


def deep_diff(output, golden_path):
    with open(golden_path) as f:
        golden = json.load(f)

    flat_out = flatten_json(output)
    flat_gold = flatten_json(golden)

    all_keys = set(flat_out.keys()) | set(flat_gold.keys())

    sections = ['nrBands', 'nrca', 'logType', 'ueCapFilters', 'ratCapabilities',
                'metadata', 'MRDC_IEComponents', 'NR_IEComponents',
                'lteBands', 'lteca', 'endc', 'lteCategoryDl', 'lteCategoryUl',
                'altTbsIndexes', 'nrNsaBandsEutra', 'EUTRA_IEComponents']

    def section_of(path):
        m = re.match(r'capabilitiesList\[0\]\.(\w+)', path)
        if m:
            return m.group(1)
        return '_top'

    diffs_by_section = {}
    expected_diffs = []

    for key in sorted(all_keys):
        v_out = flat_out.get(key)
        v_gold = flat_gold.get(key)
        if v_out == v_gold:
            continue

        if is_expected_diff(key):
            expected_diffs.append((key, v_out, v_gold))
            continue

        sec = section_of(key)
        diffs_by_section.setdefault(sec, []).append((key, v_out, v_gold))

    print(f"\n{'='*70}")
    print("DEEP DIFF vs GOLDEN")
    print(f"{'='*70}")
    print(f"Total leaf paths: output={len(flat_out)} golden={len(flat_gold)}")

    for sec in sections + ['_top']:
        diffs = diffs_by_section.get(sec, [])
        label = sec if sec != '_top' else '(top-level)'
        print(f"\n  {label}: {len(diffs)} unexpected diffs")
        for path, vo, vg in diffs[:10]:
            print(f"    {path}")
            print(f"      output: {vo!r}")
            print(f"      golden: {vg!r}")
        if len(diffs) > 10:
            print(f"    ... and {len(diffs) - 10} more")

    print(f"\n  EXPECTED diffs (ok): {len(expected_diffs)}")
    for path, vo, vg in expected_diffs:
        print(f"    {path}: output={vo!r} golden={vg!r}")

    total_unexpected = sum(len(v) for v in diffs_by_section.values())
    print(f"\n{'='*70}")
    print(f"TOTAL UNEXPECTED differing leaf paths: {total_unexpected}")
    print(f"{'='*70}")
    return total_unexpected


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    output = assemble(sample)
    golden_path = PROJECT / 'data' / 'expected' / f'{sample}_output.json'
    if golden_path.exists():
        deep_diff(output, golden_path)
