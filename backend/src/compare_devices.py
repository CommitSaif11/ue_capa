"""Diff two parsed UE capability outputs (Reference device vs DUT).

CLI:
    python src/compare_devices.py <ref_json> <dut_json> --out <output.json>
"""
import argparse
import json
import sys


BAND_KEYED_SECTIONS = ["nrBands", "lteBands", "nrNsaBandsEutra"]
COMBO_SECTIONS = ["nrca", "lteca", "endc"]
ALL_SECTIONS = BAND_KEYED_SECTIONS + COMBO_SECTIONS

FIELDS_TO_DIFF = [
    "mimoDl",
    "mimoUl",
    "modulationDl",
    "modulationUl",
    "powerClass",
    "maxUplinkDutyCycle",
]

# A field entirely absent from a device's parsed output (schema-level absence,
# not a decode failure).
NOT_PRESENT = "(not present)"

# nrBands-specific: the SCS bitmask signature for a band could not be decoded
# into an explicit bandwidth list.
BANDWIDTH_NOT_DECODED = "(bandwidth signature not decoded)"


def load_capabilities(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    cap_list = data.get("capabilitiesList") or []
    if not cap_list:
        return {}
    return cap_list[0]


def band_key(entry):
    return str(entry.get("band"))


def component_signature(components):
    parts = []
    for c in components or []:
        band = c.get("band")
        bw_dl = c.get("bwClassDl") or ""
        bw_ul = c.get("bwClassUl") or ""
        cls = f"{bw_dl}{bw_ul}" if bw_ul else bw_dl
        parts.append(f"{band}{cls}")
    return "+".join(parts)


def combo_key(section, entry):
    if section == "endc":
        lte_sig = component_signature(entry.get("componentsLte"))
        nr_sig = component_signature(entry.get("componentsNr"))
        return f"LTE[{lte_sig}]+NR[{nr_sig}]"
    return component_signature(entry.get("components"))


def index_section(section, entries):
    indexed = {}
    for entry in entries or []:
        if section in BAND_KEYED_SECTIONS:
            key = band_key(entry)
        else:
            key = combo_key(section, entry)
        if not key or key == "None":
            continue
        indexed[key] = entry
    return indexed


def field_value(entry, field):
    """Return (value, present) for a field. present=False means the field is
    entirely absent from that device's parsed output (not a decode failure)."""
    if entry is None or field not in entry:
        return NOT_PRESENT, False
    return entry[field], True


def is_noise_suppressed(ref_val, ref_present, dut_val, dut_present):
    """Absent-on-one-side vs empty-string-on-the-other is a schema/extras
    discovery artifact, not a real capability difference."""
    if not ref_present and dut_present and dut_val == "":
        return True
    if not dut_present and ref_present and ref_val == "":
        return True
    return False


def diff_bandwidths(band, ref_entry, dut_entry, unresolved_bandwidths):
    changes = []
    ref_has = ref_entry is not None and "bandwidths" in ref_entry
    dut_has = dut_entry is not None and "bandwidths" in dut_entry

    if ref_has and dut_has:
        ref_val = ref_entry["bandwidths"]
        dut_val = dut_entry["bandwidths"]
        if ref_val != dut_val:
            changes.append({"band": band, "field": "bandwidths", "ref": ref_val, "dut": dut_val})
    elif ref_has and not dut_has:
        changes.append({"band": band, "field": "bandwidths",
                         "ref": ref_entry["bandwidths"], "dut": BANDWIDTH_NOT_DECODED})
    elif dut_has and not ref_has:
        changes.append({"band": band, "field": "bandwidths",
                         "ref": BANDWIDTH_NOT_DECODED, "dut": dut_entry["bandwidths"]})
    else:
        unresolved_bandwidths.append(band)

    return changes


def diff_band_entry(section, band, ref_entry, dut_entry, unresolved_bandwidths):
    changes = []
    for field in FIELDS_TO_DIFF:
        ref_val, ref_present = field_value(ref_entry, field)
        dut_val, dut_present = field_value(dut_entry, field)
        if ref_val == dut_val:
            continue
        if is_noise_suppressed(ref_val, ref_present, dut_val, dut_present):
            continue
        changes.append({"band": band, "field": field, "ref": ref_val, "dut": dut_val})

    if section == "nrBands":
        changes.extend(diff_bandwidths(band, ref_entry, dut_entry, unresolved_bandwidths))

    ref_extras = ref_entry.get("extras") or {}
    dut_extras = dut_entry.get("extras") or {}
    extra_keys = sorted(set(ref_extras) | set(dut_extras))
    for key in extra_keys:
        ref_present = key in ref_extras
        dut_present = key in dut_extras
        ref_val = ref_extras.get(key, NOT_PRESENT)
        dut_val = dut_extras.get(key, NOT_PRESENT)
        if ref_val == dut_val:
            continue
        if is_noise_suppressed(ref_val, ref_present, dut_val, dut_present):
            continue
        changes.append({"band": band, "field": f"extras.{key}", "ref": ref_val, "dut": dut_val})
    return changes


def diff_combo_entry(key, ref_entry, dut_entry):
    changes = []
    for field in FIELDS_TO_DIFF:
        ref_val, ref_present = field_value(ref_entry, field)
        dut_val, dut_present = field_value(dut_entry, field)
        if ref_val == dut_val:
            continue
        if is_noise_suppressed(ref_val, ref_present, dut_val, dut_present):
            continue
        changes.append({"band": key, "field": field, "ref": ref_val, "dut": dut_val})
    return changes


def compare_section(section, ref_entries, dut_entries):
    ref_idx = index_section(section, ref_entries)
    dut_idx = index_section(section, dut_entries)

    ref_keys = set(ref_idx)
    dut_keys = set(dut_idx)

    both_keys = sorted(ref_keys & dut_keys, key=str)
    only_ref = sorted(ref_keys - dut_keys, key=str)
    only_dut = sorted(dut_keys - ref_keys, key=str)

    changed = []
    unresolved_bandwidths = []
    for key in both_keys:
        if section in BAND_KEYED_SECTIONS:
            changed.extend(diff_band_entry(section, key, ref_idx[key], dut_idx[key], unresolved_bandwidths))
        else:
            changed.extend(diff_combo_entry(key, ref_idx[key], dut_idx[key]))

    all_keys = sorted(ref_keys | dut_keys, key=str)
    full = [
        {
            "key": key,
            "ref": ref_idx.get(key),
            "dut": dut_idx.get(key),
            "in_both": key in ref_idx and key in dut_idx,
        }
        for key in all_keys
    ]

    return {
        "both": both_keys,
        "only_ref": only_ref,
        "only_dut": only_dut,
        "changed": changed,
        "full": full,
        "unresolved_bandwidths": unresolved_bandwidths,
    }


def build_report(ref_cap, dut_cap):
    report = {}
    summary = {}
    unresolved_bandwidths = []
    for section in ALL_SECTIONS:
        result = compare_section(section, ref_cap.get(section), dut_cap.get(section))
        unresolved_bandwidths.extend(result.pop("unresolved_bandwidths"))
        report[section] = result
        summary[section] = {
            "both": len(result["both"]),
            "only_ref": len(result["only_ref"]),
            "only_dut": len(result["only_dut"]),
            "changed": len(result["changed"]),
        }

    unresolved_bandwidths = sorted(set(unresolved_bandwidths), key=lambda b: int(b))

    meta = {
        "notes": [
            "Bands listed in unresolved_bandwidths have a bandwidth bitmask signature not "
            "present in the reference set; values are omitted rather than inferred.",
        ]
    }

    return {
        "summary": summary,
        "meta": meta,
        "unresolved_bandwidths": unresolved_bandwidths,
        **report,
    }


def print_text_summary(report):
    print("=" * 60)
    print("DEVICE CAPABILITY COMPARISON (Reference vs DUT)")
    print("=" * 60)
    for section in ALL_SECTIONS:
        s = report["summary"][section]
        print(f"\n[{section}]")
        print(f"  both={s['both']}  only_ref(lost)={s['only_ref']}  "
              f"only_dut(gained)={s['only_dut']}  changed_fields={s['changed']}")
        result = report[section]
        if result["only_ref"]:
            print(f"  Lost by DUT: {', '.join(map(str, result['only_ref']))}")
        if result["only_dut"]:
            print(f"  Gained by DUT: {', '.join(map(str, result['only_dut']))}")
        if result["changed"]:
            print("  Notable changes:")
            for c in result["changed"][:10]:
                print(f"    band/key={c['band']} field={c['field']} ref={c['ref']!r} dut={c['dut']!r}")
            if len(result["changed"]) > 10:
                print(f"    ... and {len(result['changed']) - 10} more")

    unresolved = report.get("unresolved_bandwidths", [])
    print(f"\n[unresolved_bandwidths]")
    print(f"  bands with no decodable bandwidth signature on either side: "
          f"{', '.join(map(str, unresolved)) if unresolved else '(none)'}")
    print()


def compare(ref_json_dict, dut_json_dict):
    """Compare two full parsed outputs (each the final assembled JSON dict).

    Extracts capabilitiesList[0] from each and returns the same report
    produced by the CLI.
    """
    ref_cap = ((ref_json_dict or {}).get("capabilitiesList") or [{}])[0]
    dut_cap = ((dut_json_dict or {}).get("capabilitiesList") or [{}])[0]
    return build_report(ref_cap, dut_cap)


def main():
    parser = argparse.ArgumentParser(description="Compare two UE capability JSON outputs")
    parser.add_argument("ref_json", help="Path to reference device final_*.json")
    parser.add_argument("dut_json", help="Path to DUT final_*.json")
    parser.add_argument("--out", required=True, help="Path to write comparison report JSON")
    args = parser.parse_args()

    with open(args.ref_json, "r", encoding="utf-8") as f:
        ref_json_dict = json.load(f)
    with open(args.dut_json, "r", encoding="utf-8") as f:
        dut_json_dict = json.load(f)

    report = compare(ref_json_dict, dut_json_dict)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print_text_summary(report)
    print(f"Full report written to {args.out}")


if __name__ == "__main__":
    sys.exit(main())
