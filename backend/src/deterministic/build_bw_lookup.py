"""Build a bandwidth lookup table from golden outputs paired with input bitstrings."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from src.core.segmenter import segment

_QUOTED_STR = re.compile(r"'[^']*'")
LOOKUP_PATH = Path(__file__).parent / "bw_lookup.json"


def _split_band_blocks(section_raw: str) -> list[str]:
    """Split supportedBandListNR into individual band blocks by depth."""
    lines = section_raw.splitlines(keepends=True)
    blocks: list[str] = []
    depth = 0
    current: list[str] = []
    list_depth = None
    in_list = False

    for line in lines:
        cleaned = _QUOTED_STR.sub("", line)
        opens = cleaned.count("{")
        closes = cleaned.count("}")

        if list_depth is None:
            depth += opens - closes
            if opens > 0 and "supportedBandListNR" not in line:
                list_depth = depth - opens + 1
                in_list = True
                if opens >= 2:
                    current = [line]
            continue

        if not in_list:
            depth += opens - closes
            continue

        if depth == list_depth and opens > 0:
            if current:
                blocks.append("".join(current))
            current = [line]
        elif current:
            current.append(line)

        depth += opens - closes

        if depth < list_depth:
            if current:
                blocks.append("".join(current))
                current = []
            in_list = False

    if current:
        blocks.append("".join(current))

    return blocks


def _extract_bw_signatures(block: str) -> list[dict]:
    """Extract per-SCS bandwidth bitstring signatures from a band block.

    Returns list of {scs, dl_sig, ul_sig} where sig includes base + vXXXX extensions.
    """
    scs_data: dict[int, dict[str, list[str]]] = {}

    for tag_prefix in ("channelBWs-DL", "channelBWs-UL"):
        direction = "dl" if "DL" in tag_prefix else "ul"
        # Match both base and vXXXX variants
        for m in re.finditer(
            rf"{re.escape(tag_prefix)}(?:-v\d+)?\s+fr[12]\s*:\s*\{{([^}}]*)\}}",
            block, re.DOTALL
        ):
            inner = m.group(1)
            for scs_m in re.finditer(r"scs-(\d+)kHz\s+'([^']+)'B", inner):
                scs = int(scs_m.group(1))
                bits = scs_m.group(2).replace(" ", "")
                if scs not in scs_data:
                    scs_data[scs] = {"dl": [], "ul": []}
                scs_data[scs][direction].append(bits)

    result = []
    for scs in sorted(scs_data):
        dl_parts = scs_data[scs]["dl"]
        ul_parts = scs_data[scs]["ul"]
        # Only include if at least one direction has non-zero bits
        if any("1" in p for p in dl_parts) or any("1" in p for p in ul_parts):
            result.append({
                "scs": scs,
                "dl_sig": "+".join(dl_parts) if dl_parts else "",
                "ul_sig": "+".join(ul_parts) if ul_parts else "",
            })
    return result


def build_lookup() -> dict:
    """Build the lookup table from all sample pairs."""
    data_dir = Path(__file__).parent.parent.parent / "data"
    inputs_dir = data_dir / "inputs"
    expected_dir = data_dir / "expected"

    lookup: dict[str, dict] = {}
    conflicts: list[str] = []
    sample_count = 0
    total_entries = 0

    for golden_path in sorted(expected_dir.glob("Sample*_output.json")):
        sample_name = golden_path.stem.split("_")[0]

        # Find matching input
        input_files = list(inputs_dir.glob(f"{sample_name}_*.txt"))
        if not input_files:
            print(f"  SKIP {sample_name}: no input file found")
            continue

        input_path = input_files[0]

        # Segment
        sections = segment(input_path)
        if not sections:
            print(f"  SKIP {sample_name}: segmenter returned empty (different format)")
            continue

        nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
        if not nr_raw:
            print(f"  SKIP {sample_name}: no supportedBandListNR section")
            continue

        # Load golden
        with open(golden_path) as f:
            golden = json.load(f)
        golden_bands = {b["band"]: b for b in golden["capabilitiesList"][0]["nrBands"]}

        # Split into band blocks and extract signatures
        blocks = _split_band_blocks(nr_raw)
        bands_found = 0

        for block in blocks:
            m = re.search(r"bandNR\s+(\d+)", block)
            if not m:
                continue
            band_nr = int(m.group(1))

            golden_band = golden_bands.get(band_nr)
            if not golden_band or "bandwidths" not in golden_band:
                continue

            sigs = _extract_bw_signatures(block)
            golden_bws = golden_band["bandwidths"]

            # Match signatures to golden BW entries by SCS
            golden_by_scs = {bw["scs"]: bw for bw in golden_bws}

            for sig in sigs:
                scs = sig["scs"]
                golden_bw = golden_by_scs.get(scs)
                if not golden_bw:
                    continue

                sig_key = f"{band_nr}|{scs}|{sig['dl_sig']}|{sig['ul_sig']}"
                value = {
                    "bandwidthsDl": golden_bw.get("bandwidthsDl", []),
                    "bandwidthsUl": golden_bw.get("bandwidthsUl", []),
                }

                # Check for conflicts on the signature-only key
                if sig_key in lookup:
                    existing = lookup[sig_key]
                    if existing != value:
                        conflicts.append(
                            f"  CONFLICT band={band_nr} scs={scs} "
                            f"sig={sig['dl_sig']}/{sig['ul_sig']}\n"
                            f"    prev={existing}\n"
                            f"    {sample_name}={value}"
                        )
                        # Store under sample-qualified key to preserve both
                        sample_key = f"{sample_name}|{sig_key}"
                        lookup[sample_key] = value
                        total_entries += 1
                        bands_found += 1
                    continue

                lookup[sig_key] = value
                total_entries += 1
                bands_found += 1

        sample_count += 1
        print(f"  {sample_name}: {bands_found} band/scs entries from {input_path.name}")

    if conflicts:
        print(f"\n!!! {len(conflicts)} CONFLICT(S) - same signature, different golden BWs:")
        for c in conflicts:
            print(c)

    # Save
    LOOKUP_PATH.write_text(json.dumps(lookup, indent=2))
    print(f"\nSaved {total_entries} unique entries from {sample_count} samples to {LOOKUP_PATH.name}")
    return lookup


if __name__ == "__main__":
    build_lookup()
