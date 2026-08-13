"""
ENDC combo extractor.
Parses MRDC supportedBandCombinationList + v1540/v1590 layers, resolves NR
components via featureSetCombination, outputs endc combos.
"""

import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_ca_deterministic import (
    parse_list_entries, get_block, get_all_fields, get_scalar, get_bare_values
)
from mapper_step6 import (
    plist, parse_per_cc, parse_set, parse_combination, apply_ch90,
    wrap_single, wrap_bw, wrap_mod, build_component,
)

PROJECT = Path(__file__).resolve().parent.parent.parent


def _decode_bcs(raw):
    if raw is None:
        return {"type": "single", "value": 0}
    bits = raw.strip("'Bb")
    positions = [i for i, ch in enumerate(bits) if ch == '1']
    if len(positions) == 1 and positions[0] == 0:
        return {"type": "single", "value": 0}
    return {"type": "multi", "value": positions}


def _format_srs(bandlist_srs_values, band_nums):
    """Format SRS-TxPortSwitch as 'tXrY(band-band-...)' or '-'."""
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


def extract_endc(log_text):
    if 'value UE-EUTRA-Capability' not in log_text:
        return []
    mrdc_anchor = 'value UE-MRDC-Capability'
    if mrdc_anchor not in log_text:
        return []

    mrdc = log_text[log_text.find(mrdc_anchor):]

    has_intra_support = 'intraBandENDC-Support' in mrdc
    has_diff_larger_scs = 'diffNumerologyWithinPUCCH-GroupLargerSCS' in mrdc

    base_entries = parse_list_entries(mrdc, 'supportedBandCombinationList')
    if not base_entries:
        return []

    v1540_entries = parse_list_entries(mrdc, 'supportedBandCombinationList-v1540') or []
    v1560_entries = parse_list_entries(mrdc, 'supportedBandCombinationList-v1560') or []
    v1590_entries = parse_list_entries(mrdc, 'supportedBandCombinationList-v1590') or []

    dl_cc = [parse_per_cc(e, dl=True) for e in plist(log_text, 'featureSetsDownlinkPerCC ')]
    ul_cc = [parse_per_cc(e, dl=False) for e in plist(log_text, 'featureSetsUplinkPerCC ')]
    dl_sets = [parse_set(e, 'featureSetListPerDownlinkCC') for e in plist(log_text, 'featureSetsDownlink ')]
    ul_sets = [parse_set(e, 'featureSetListPerUplinkCC') for e in plist(log_text, 'featureSetsUplink ')]
    combinations = [parse_combination(e) for e in plist(log_text, 'featureSetCombinations')]

    def resolve_dl(dl_set_idx):
        if dl_set_idx == 0 or dl_set_idx > len(dl_sets):
            return None
        cc_indices = dl_sets[dl_set_idx - 1]
        ccs = [dl_cc[idx - 1] for idx in cc_indices]
        bws = [apply_ch90(cc['bw'], cc['ch90']) for cc in ccs]
        ch90 = any(cc['ch90'] for cc in ccs)
        bw_val = bws[0] if len(set(bws)) == 1 else bws
        return {
            'mimoDl': ccs[0]['mimo'],
            'maxScs': ccs[0]['scs'],
            'maxBwDl': bw_val,
            'modulationDl': ccs[0]['mod'],
            'bw90mhzSupported': ch90,
        }

    def resolve_ul(ul_set_idx):
        if ul_set_idx == 0 or ul_set_idx > len(ul_sets):
            return None
        cc_indices = ul_sets[ul_set_idx - 1]
        cc = ul_cc[cc_indices[0] - 1]
        return {
            'mimoUl': cc['mimo'],
            'maxBwUl': apply_ch90(cc['bw'], cc['ch90']),
            'modulationUl': cc['mod'],
        }

    result = []

    for ci, entry in enumerate(base_entries):
        bl = get_block(entry, 'bandList')
        if not bl:
            continue

        eutra_fields = get_all_fields(bl, 'eutra')
        nr_fields = get_all_fields(bl, 'nr')

        lte_comps_raw = []
        for ef in eutra_fields:
            inner = ef[1] if ef[0] == 'block' else []
            band = get_scalar(inner, 'bandEUTRA')
            bw_dl = get_scalar(inner, 'ca-BandwidthClassDL-EUTRA')
            bw_ul = get_scalar(inner, 'ca-BandwidthClassUL-EUTRA')
            comp = OrderedDict()
            comp['band'] = int(band)
            if bw_dl:
                comp['bwClassDl'] = bw_dl.upper()
            if bw_ul:
                comp['bwClassUl'] = bw_ul.upper()
            lte_comps_raw.append(comp)

        nr_comps_raw = []
        for nf in nr_fields:
            inner = nf[1] if nf[0] == 'block' else []
            band = get_scalar(inner, 'bandNR')
            bw_dl = get_scalar(inner, 'ca-BandwidthClassDL-NR')
            bw_ul = get_scalar(inner, 'ca-BandwidthClassUL-NR')
            comp = OrderedDict()
            comp['band'] = int(band)
            if bw_dl:
                comp['bwClassDl'] = bw_dl.upper()
            if bw_ul:
                comp['bwClassUl'] = bw_ul.upper()
            nr_comps_raw.append(comp)

        fsc = int(get_scalar(entry, 'featureSetCombination', '0'))

        # Resolve NR components via featureSetCombination
        nr_comps_resolved = []
        if fsc < len(combinations):
            combo = combinations[fsc]
            # Band indices in combo: eutra bands first, then NR bands
            nr_start_idx = len(eutra_fields)
            for ni, nr_comp in enumerate(nr_comps_raw):
                band_idx = nr_start_idx + ni
                if band_idx < len(combo) and combo[band_idx]:
                    alt = combo[band_idx][0]
                    dl = resolve_dl(alt['dl'])
                    ul = resolve_ul(alt['ul'])
                    nr_comps_resolved.append(build_component(nr_comp, dl, ul))
                else:
                    nr_comps_resolved.append(nr_comp)
        else:
            nr_comps_resolved = nr_comps_raw

        # Component ordering: reverse, UL-bearing first within same-band group
        def reorder(comps):
            rev = list(reversed(comps))
            result = []
            i = 0
            while i < len(rev):
                j = i + 1
                while j < len(rev) and rev[j]['band'] == rev[i]['band']:
                    j += 1
                group = rev[i:j]
                group.sort(key=lambda c: (0 if 'bwClassUl' in c else 1))
                result.extend(group)
                i = j
            return result

        lte_comps = reorder(lte_comps_raw)
        nr_comps = reorder(nr_comps_resolved)

        # BCS
        bcs_nr_raw = get_scalar(entry, 'supportedBandwidthCombinationSet')
        bcs_nr = _decode_bcs(bcs_nr_raw)

        ca_eutra = get_block(entry, 'ca-ParametersEUTRA') or []
        bcs_eutra_raw = get_scalar(ca_eutra, 'supportedBandwidthCombinationSetEUTRA-v1530')
        bcs_eutra = _decode_bcs(bcs_eutra_raw)

        # v1590 for bcsIntraEndc
        bcs_intra_raw = None
        if ci < len(v1590_entries):
            bcs_intra_raw = get_scalar(v1590_entries[ci], 'supportedBandwidthCombinationSetIntraENDC')
        bcs_intra = _decode_bcs(bcs_intra_raw) if bcs_intra_raw else None

        # mrdc-Parameters
        mp = get_block(entry, 'mrdc-Parameters') or []
        dynamic_ps = get_scalar(mp, 'dynamicPowerSharingENDC', '')
        sim_rxtx = get_scalar(mp, 'simultaneousRxTxInterBandENDC', '')
        intra_support = get_scalar(mp, 'intraBandENDC-Support', '')

        # powerClass-v1530
        power_class = get_scalar(entry, 'powerClass-v1530', '')

        # ca-ParametersNR (base)
        ca_nr_base = get_block(entry, 'ca-ParametersNR') or []
        sim_rxtx_ca = get_scalar(ca_nr_base, 'simultaneousRxTxInterBandCA', '')
        diff_num_smaller = get_scalar(ca_nr_base, 'diffNumerologyWithinPUCCH-GroupSmallerSCS', '')
        diff_num_larger = get_scalar(ca_nr_base, 'diffNumerologyWithinPUCCH-GroupLargerSCS', '')

        # v1560: ca-ParametersNR-v1560 may carry diffNumerology fields
        if ci < len(v1560_entries):
            ca_nr_v1560 = get_block(v1560_entries[ci], 'ca-ParametersNR-v1560') or []
            if not diff_num_larger:
                diff_num_larger = get_scalar(ca_nr_v1560, 'diffNumerologyWithinPUCCH-GroupLargerSCS', '')
            if not diff_num_smaller:
                diff_num_smaller = get_scalar(ca_nr_v1560, 'diffNumerologyWithinPUCCH-GroupSmallerSCS', '')

        # v1540: SRS-TxPortSwitch per band, CSI fields
        srs_str = '-'
        max_nzp = ''
        total_ports = ''
        sim_csi = ''
        if ci < len(v1540_entries):
            v1540 = v1540_entries[ci]
            bl_v1540 = get_block(v1540, 'bandList-v1540') or []
            srs_vals = []
            for item in bl_v1540:
                if item[0] == 'anon_block':
                    srs_block = get_block(item[1], 'srs-TxSwitch')
                    srs = get_scalar(srs_block, 'supportedSRS-TxPortSwitch', '') if srs_block else ''
                    srs_vals.append(srs)

            all_band_nums = [c['band'] for c in lte_comps_raw] + [c['band'] for c in nr_comps_raw]
            srs_str = _format_srs(srs_vals, all_band_nums)

            ca_nr_v1540 = get_block(v1540, 'ca-ParametersNR-v1540') or []
            csi_block = get_block(ca_nr_v1540, 'csi-RS-IM-ReceptionForFeedbackPerBandComb') or []
            max_nzp_s = get_scalar(csi_block, 'maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC', '')
            total_ports_s = get_scalar(csi_block, 'totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC', '')
            sim_csi_s = get_scalar(ca_nr_v1540, 'simultaneousCSI-ReportsAllCC', '')
            max_nzp = int(max_nzp_s) if max_nzp_s else ''
            total_ports = int(total_ports_s) if total_ports_s else ''
            sim_csi = int(sim_csi_s) if sim_csi_s else ''

        # bandList CSV: all bands in original bandList order
        all_bands_csv = ','.join(
            [str(c['band']) for c in lte_comps_raw] +
            [str(c['band']) for c in nr_comps_raw]
        )

        # customData
        bcs_intra_val = bcs_intra_raw.strip("'Bb") if bcs_intra_raw else ''
        bcs_eutra_val = bcs_eutra_raw.strip("'Bb") if bcs_eutra_raw else ''
        bcs_nr_val = bcs_nr_raw.strip("'Bb") if bcs_nr_raw else ''

        custom_data = OrderedDict()
        custom_data['bandList'] = all_bands_csv
        custom_data['supportedSRS-TxPortSwitch'] = srs_str
        custom_data['featureSetCombination'] = fsc
        custom_data['dynamicPowerSharingENDC'] = dynamic_ps
        custom_data['simultaneousRxTxInterBandENDC'] = sim_rxtx
        custom_data['powerClass-v1530'] = power_class
        if has_intra_support:
            custom_data['intraBandENDC-Support'] = intra_support
            custom_data['supportedBandwidthCombinationSetIntraENDC'] = bcs_intra_val
        custom_data['supportedBandwidthCombinationSetEUTRA-v1530'] = bcs_eutra_val
        custom_data['supportedBandwidthCombinationSet'] = bcs_nr_val
        custom_data['maxNumberSimultaneousNZP-CSI-RS-ActBWP-AllCC'] = max_nzp
        custom_data['totalNumberPortsSimultaneousNZP-CSI-RS-ActBWP-AllCC'] = total_ports
        custom_data['simultaneousCSI-ReportsAllCC'] = sim_csi
        if not has_intra_support:
            custom_data['supportedBandwidthCombinationSetIntraENDC'] = bcs_intra_val
        custom_data['simultaneousRxTxInterBandCA'] = sim_rxtx_ca
        if has_diff_larger_scs:
            custom_data['diffNumerologyWithinPUCCH-GroupLargerSCS'] = diff_num_larger
        custom_data['diffNumerologyWithinPUCCH-GroupSmallerSCS'] = diff_num_smaller

        row = OrderedDict()
        row['componentsLte'] = lte_comps
        row['componentsNr'] = nr_comps
        row['bcsNr'] = bcs_nr
        row['bcsEutra'] = bcs_eutra
        if bcs_intra is not None:
            row['bcsIntraEndc'] = bcs_intra
        row['customData'] = [custom_data]

        result.append(row)

    return result


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample1'
    log_path = list(PROJECT.glob(f'data/inputs/{sample}*.txt'))[0]
    with open(log_path) as f:
        log_text = f.read()

    combos = extract_endc(log_text)
    out_path = PROJECT / 'data' / 'work' / f'endc_{sample}.json'
    with open(out_path, 'w') as f:
        json.dump(combos, f, indent=2)
    print(f"Wrote {len(combos)} endc combos to {out_path}")
