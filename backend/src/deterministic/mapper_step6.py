"""
Step 6 — Dependency mapper: expand base combos into fully resolved nrca rows.
Reads step-5 output + raw log, resolves featureSetCombination indices into
denormalized component fields matching golden output shape.
"""

import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_ca_deterministic import (
    parse_list_entries, get_scalar, get_block, get_bare_values
)

PROJECT = Path(__file__).resolve().parent.parent.parent

MIMO_MAP = {'oneLayer': 1, 'twoLayers': 2, 'fourLayers': 4, 'eightLayers': 8}
SCS_MAP = {'kHz15': 15, 'kHz30': 30, 'kHz60': 60, 'kHz120': 120}


def plist(text, anchor):
    entries = parse_list_entries(text, anchor)
    return entries if entries else []


def parse_per_cc(items, dl=True):
    prefix = 'DL' if dl else 'UL'
    scs = get_scalar(items, f'supportedSubcarrierSpacing{prefix}', '')
    bw_raw = get_scalar(items, f'supportedBandwidth{prefix}', '')
    ch90 = get_scalar(items, 'channelBW-90mhz', '')
    if dl:
        mimo = get_scalar(items, 'maxNumberMIMO-LayersPDSCH', '')
    else:
        mb = get_block(items, 'mimo-CB-PUSCH') or []
        mimo = get_scalar(mb, 'maxNumberMIMO-LayersCB-PUSCH', '')
    mod = get_scalar(items, f'supportedModulationOrder{prefix}', '')
    m = re.match(r'mhz(\d+)', bw_raw) if bw_raw else None
    return {
        'scs': SCS_MAP.get(scs),
        'bw': int(m.group(1)) if m else None,
        'mimo': MIMO_MAP.get(mimo),
        'ch90': ch90 == 'supported',
        'mod': mod,
    }


def parse_set(items, field):
    b = get_block(items, field) or []
    return [int(v) for v in get_bare_values(b)]


def parse_combination(combo_items):
    per_band = []
    for item in combo_items:
        if item[0] == 'anon_block':
            alts = []
            for bi in item[1]:
                if bi[0] == 'field' and bi[1] == 'nr' and bi[2][0] == 'block':
                    nr = bi[2][1]
                    dl = int(get_scalar(nr, 'downlinkSetNR', '0'))
                    ul = int(get_scalar(nr, 'uplinkSetNR', '0'))
                    alts.append({'dl': dl, 'ul': ul})
            per_band.append(alts)
    return per_band


def apply_ch90(bw, ch90):
    if ch90 and bw == 80:
        return 90
    return bw


def compute_perm(step5_rec, combinations):
    base_bands = step5_rec['bandList'].split(',')
    n = len(base_bands)
    fsc = step5_rec['featureSetCombination']
    combo = combinations[fsc]
    base_nums = [int(b) for b in base_bands]
    base_has_ul = [combo[i][0]['ul'] != 0 for i in range(n)]

    rev_items = []
    for idx in reversed(range(n)):
        rev_items.append((idx, base_nums[idx], base_has_ul[idx]))

    result = []
    i = 0
    while i < len(rev_items):
        j = i + 1
        while j < len(rev_items) and rev_items[j][1] == rev_items[i][1]:
            j += 1
        group = rev_items[i:j]
        group.sort(key=lambda x: (0 if x[2] else 1, x[0]))
        result.extend(group)
        i = j

    return [item[0] for item in result]


def wrap_single(value):
    return {"type": "single", "value": value}


def wrap_bw(bw_val):
    if isinstance(bw_val, list):
        if len(set(bw_val)) == 1:
            return wrap_single(bw_val[0])
        return {"type": "mixed", "value": bw_val}
    return wrap_single(bw_val)


def wrap_mod(mod_str):
    return wrap_single(mod_str)


def build_component(step5_comp, dl_resolved, ul_resolved):
    """Build a single golden-shaped component dict with correct field order."""
    comp = OrderedDict()
    comp['band'] = step5_comp['band']
    comp['bwClassDl'] = step5_comp['bwClassDl']
    if 'bwClassUl' in step5_comp:
        comp['bwClassUl'] = step5_comp['bwClassUl']

    if dl_resolved:
        comp['mimoDl'] = wrap_single(dl_resolved['mimoDl'])
    if ul_resolved:
        comp['mimoUl'] = wrap_single(ul_resolved['mimoUl'])
    if dl_resolved:
        comp['modulationDl'] = wrap_mod(dl_resolved['modulationDl'])
    if ul_resolved:
        comp['modulationUl'] = wrap_mod(ul_resolved['modulationUl'])
    if dl_resolved and dl_resolved['bw90mhzSupported']:
        comp['bw90mhzSupported'] = True
    if dl_resolved:
        comp['maxScs'] = dl_resolved['maxScs']
        comp['maxBwDl'] = wrap_bw(dl_resolved['maxBwDl'])
    if ul_resolved:
        comp['maxBwUl'] = wrap_single(ul_resolved['maxBwUl'])

    return comp


def run(sample_name, project_root=None):
    root = project_root or PROJECT
    log_path = list(root.glob(f'data/inputs/{sample_name}*.txt'))[0]
    step5_path = root / 'data' / 'work' / f'ca_step5_{sample_name}.json'

    with open(log_path) as f:
        text = f.read()
    with open(step5_path) as f:
        step5 = json.load(f)

    nr_start = text.find('value UE-NR-Capability')
    nr_text = text[nr_start:] if nr_start >= 0 else text

    dl_cc = [parse_per_cc(e, dl=True) for e in plist(text, 'featureSetsDownlinkPerCC ')]
    ul_cc = [parse_per_cc(e, dl=False) for e in plist(text, 'featureSetsUplinkPerCC ')]
    dl_sets = [parse_set(e, 'featureSetListPerDownlinkCC') for e in plist(text, 'featureSetsDownlink ')]
    ul_sets = [parse_set(e, 'featureSetListPerUplinkCC') for e in plist(text, 'featureSetsUplink ')]
    combinations = [parse_combination(e) for e in plist(nr_text, 'featureSetCombinations')]

    if not combinations:
        print(f"WARNING: {sample_name} has no featureSetCombinations block in the "
              f"NR-Capability section. Skipping mapper — nrca will be empty.")
        out_path = root / 'data' / 'work' / f'step6_{sample_name}.json'
        with open(out_path, 'w') as f:
            json.dump([], f)
        return []

    def resolve_dl(dl_set_idx):
        if dl_set_idx == 0:
            return None
        cc_indices = dl_sets[dl_set_idx - 1]
        ccs = [dl_cc[idx - 1] for idx in cc_indices]
        bws = [apply_ch90(cc['bw'], cc['ch90']) for cc in ccs]
        ch90 = any(cc['ch90'] for cc in ccs)

        if len(bws) == 1:
            bw_val = bws[0]
        elif len(set(bws)) == 1:
            bw_val = bws[0]
        else:
            bw_val = bws

        return {
            'mimoDl': ccs[0]['mimo'],
            'maxScs': ccs[0]['scs'],
            'maxBwDl': bw_val,
            'modulationDl': ccs[0]['mod'],
            'bw90mhzSupported': ch90,
        }

    def resolve_ul(ul_set_idx):
        if ul_set_idx == 0:
            return None
        cc_indices = ul_sets[ul_set_idx - 1]
        cc = ul_cc[cc_indices[0] - 1]
        return {
            'mimoUl': cc['mimo'],
            'maxBwUl': apply_ch90(cc['bw'], cc['ch90']),
            'modulationUl': cc['mod'],
        }

    all_rows = []

    for rec in step5:
        fsc = rec['featureSetCombination']
        combo = combinations[fsc]
        K = len(combo[0]) if combo else 0
        perm = compute_perm(rec, combinations)
        n = len(perm)

        custom_data = rec['customData']
        if isinstance(custom_data, dict):
            custom_data = [custom_data]
        bcs = rec.get('bcs')

        is_uts = bool(rec.get('is_uts'))
        band_pairs = rec.get('uts_band_pairs') or []

        # For UTS combos, the "default"/table rows (golden's
        # UplinkTxSwitch-r16 == "Mismatch" rows) are resolved against the
        # DROPPED base-list combo at the same positional index (its own fsc/
        # bandList/component order), NOT the UTS combo's own fsc — see
        # extract_ca_deterministic.py's uts_records loop, which attaches
        # uts_default_bandList/uts_default_fsc/uts_default_components.
        # Verified against golden row dumps for fsc 1, 3, 5, 9, 20, 46 (the
        # 6 previously-unexplained UTS keys) with zero regression on the
        # already-correct fsc=27. Only the UL-switch-variant rows use the
        # UTS combo's own fsc (switch_combo/switch_perm/switch_n below).
        default_fsc = rec.get('uts_default_fsc')
        if is_uts and default_fsc is not None:
            default_bandlist = rec['uts_default_bandList']
            default_components = rec['uts_default_components']
            default_combo = combinations[default_fsc]
            default_perm = compute_perm(
                {'bandList': default_bandlist, 'featureSetCombination': default_fsc},
                combinations)
            default_K = len(default_combo[0]) if default_combo else 0
            default_n = len(default_perm)
        else:
            default_combo = combo
            default_perm = perm
            default_K = K
            default_n = n
            default_components = rec['components']

        switch_combo, switch_perm, switch_n = combo, perm, n

        def build_row(row_j, switch_variant):
            use_combo = switch_combo if switch_variant else default_combo
            use_perm = switch_perm if switch_variant else default_perm
            use_n = switch_n if switch_variant else default_n
            use_step5_components = rec['components'] if switch_variant else default_components

            components = []
            for comp_j in range(use_n):
                base_i = use_perm[comp_j]
                alt = use_combo[base_i][row_j]
                step5_comp = use_step5_components[comp_j]

                dl = resolve_dl(alt['dl'])
                ul = resolve_ul(alt['ul'])
                components.append(build_component(step5_comp, dl, ul))

            if switch_variant and band_pairs:
                # UTS band-pair handling (verified against golden for
                # Sample3): both components named by a switch pair's
                # bandIndexUL1-r16/bandIndexUL2-r16 (positions into the UTS
                # combo's OWN original bandList) get 'ulTxSwitch': True on
                # the switch-variant row only. The default/table row no
                # longer needs a floored-mimoUl override: it now comes from
                # the dropped base combo's own natural (already-unswitched)
                # resolution, which golden confirms is already correct as-is.
                for pair in band_pairs:
                    for key_name in ('bandIndexUL1-r16', 'bandIndexUL2-r16'):
                        band_pos_1based = pair.get(key_name)
                        if band_pos_1based is None:
                            continue
                        orig_idx = band_pos_1based - 1
                        if orig_idx not in switch_perm:
                            continue
                        out_pos = switch_perm.index(orig_idx)
                        if out_pos >= len(components):
                            continue
                        components[out_pos]['ulTxSwitch'] = True

            row = OrderedDict()
            row['components'] = components
            if bcs is not None:
                row['bcs'] = bcs
            row['customData'] = custom_data
            return row

        for row_j in range(default_K):
            all_rows.append(build_row(row_j, switch_variant=False))

        # UTS-only: append one UL-switch-variant row per table row, for each
        # combo with a supportedBandPairListNR-r16 entry. Confirmed against
        # golden for Sample3 (20/20 UTS keys have exactly K = table_K switch
        # rows in addition to the base table_K rows; the base/table-row K
        # itself is only correctly table_K for a subset of keys — see
        # CONTEXT.md for keys where it diverges (repeated-band multiplier /
        # apparent golden data anomalies), not addressed here).
        if is_uts and band_pairs:
            for row_j in range(K):
                row = build_row(row_j, switch_variant=True)
                # Overwrite customData UplinkTxSwitch-r16 marker to '' for
                # switch-variant rows (vs 'Mismatch' for base table rows).
                cd = dict(row['customData'][0])
                cd['UplinkTxSwitch-r16'] = ''
                row['customData'] = [cd]
                all_rows.append(row)

    out_path = root / 'data' / 'work' / f'step6_{sample_name}.json'
    with open(out_path, 'w') as f:
        json.dump(all_rows, f, indent=2)

    print(f"Wrote {len(all_rows)} rows to {out_path}")
    return all_rows


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    run(sample)
