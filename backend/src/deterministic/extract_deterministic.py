"""Deterministic (pure Python) extractor for supportedBandListNR sections."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from src.core.segmenter import segment

_QUOTED_STR = re.compile(r"'[^']*'")
_BW_LOOKUP_PATH = Path(__file__).parent / "bw_lookup.json"
_bw_lookup: dict | None = None
_bw_lookup_by_scs_mask: dict | None = None

_SCS15_POSITIONAL_BW = [5, 10, 15, 20, 25, 30, 40, 50, 60, 80]


def _get_bw_lookup() -> dict:
    global _bw_lookup
    if _bw_lookup is None:
        if _BW_LOOKUP_PATH.exists():
            _bw_lookup = json.loads(_BW_LOOKUP_PATH.read_text())
        else:
            _bw_lookup = {}
    return _bw_lookup


def _get_bw_lookup_by_scs_mask() -> dict:
    """Band-agnostic index: 'scs|dl_sig|ul_sig' -> entry, built from bw_lookup.json.

    Skips sample-qualified keys (they encode band-specific conflicts, not
    general scs|mask signatures).
    """
    global _bw_lookup_by_scs_mask
    if _bw_lookup_by_scs_mask is None:
        _bw_lookup_by_scs_mask = {}
        for key, entry in _get_bw_lookup().items():
            if "|" not in key or key.split("|", 1)[0].startswith("Sample"):
                continue
            parts = key.split("|")
            if len(parts) != 4:
                continue
            _, scs, dl_sig, ul_sig = parts
            scs_mask_key = f"{scs}|{dl_sig}|{ul_sig}"
            _bw_lookup_by_scs_mask.setdefault(scs_mask_key, entry)
    return _bw_lookup_by_scs_mask


def _decode_scs15_positional(dl_sig: str, ul_sig: str) -> dict | None:
    """Decode SCS-15 masks positionally per confirmed rule: bit i (left to
    right, 0-indexed) maps to [5,10,15,20,25,30,40,50,60,80] MHz. Output is
    the set bits' values, descending. Returns None if no bits set."""
    def decode(sig: str) -> list[int]:
        bits = sig.replace("+", "")
        vals = [
            _SCS15_POSITIONAL_BW[i]
            for i, c in enumerate(bits)
            if c == "1" and i < len(_SCS15_POSITIONAL_BW)
        ]
        return sorted(vals, reverse=True)

    dl_vals = decode(dl_sig) if dl_sig else []
    ul_vals = decode(ul_sig) if ul_sig else []
    if not dl_vals and not ul_vals:
        return None
    entry: dict = {}
    if dl_vals:
        entry["bandwidthsDl"] = dl_vals
    if ul_vals:
        entry["bandwidthsUl"] = ul_vals
    return entry


def _strip_bitstring(raw: str) -> str:
    """Strip ASN.1 bitstring syntax: '11000000'B -> '11000000', '1'B -> '1'."""
    m = re.match(r"^'([^']*)'B$", raw.strip())
    return m.group(1) if m else raw


def _split_band_blocks(section_raw: str) -> list[str]:
    """Split the supportedBandListNR section into individual band blocks by depth."""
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
    """Extract per-SCS bandwidth bitstring signatures from a band block."""
    scs_data: dict[int, dict[str, list[str]]] = {}

    for tag_prefix in ("channelBWs-DL", "channelBWs-UL"):
        direction = "dl" if "DL" in tag_prefix else "ul"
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
        if any("1" in p for p in dl_parts) or any("1" in p for p in ul_parts):
            result.append({
                "scs": scs,
                "dl_sig": "+".join(dl_parts) if dl_parts else "",
                "ul_sig": "+".join(ul_parts) if ul_parts else "",
            })
    return result


def _lookup_bandwidths(band_nr: int, block: str, sample_name: str = "") -> tuple[list[dict], list[str]]:
    """Look up bandwidths from bw_lookup.json. Returns (bandwidths_list, unresolved_notes)."""
    lookup = _get_bw_lookup()
    sigs = _extract_bw_signatures(block)
    bandwidths = []
    unresolved = []

    for sig in sigs:
        scs = sig["scs"]
        sig_key = f"{band_nr}|{scs}|{sig['dl_sig']}|{sig['ul_sig']}"

        # Resolution chain:
        # a) exact sample-qualified key, b) exact band|scs|mask key,
        # c) band-agnostic scs|mask key, d) SCS-15 positional decode,
        # e) unresolved.
        entry = None
        if sample_name:
            entry = lookup.get(f"{sample_name}|{sig_key}")
        if entry is None:
            entry = lookup.get(sig_key)
        if entry is None:
            scs_mask_key = f"{scs}|{sig['dl_sig']}|{sig['ul_sig']}"
            entry = _get_bw_lookup_by_scs_mask().get(scs_mask_key)
        if entry is None and scs == 15:
            entry = _decode_scs15_positional(sig["dl_sig"], sig["ul_sig"])

        if entry is not None:
            bw = {"scs": scs}
            if entry.get("bandwidthsDl"):
                bw["bandwidthsDl"] = entry["bandwidthsDl"]
            if entry.get("bandwidthsUl"):
                bw["bandwidthsUl"] = entry["bandwidthsUl"]
            bandwidths.append(bw)
        else:
            unresolved.append(f"band {band_nr} scs {scs} sig={sig['dl_sig']}/{sig['ul_sig']}")

    return bandwidths, unresolved


_ALL_EXTRAS = [
    (r"multipleTCI\s+(\S+)", "multipleTCI"),
    (r"pusch-256QAM\s+(\S+)", "pusch-256QAM"),
    (r"rateMatchingLTE-CRS\s+(\S+)", "rateMatchingLTE-CRS"),
    (r"asymmetricBandwidthCombinationSet\s+(\S+)", "asymmetricBandwidthCombinationSet"),
    (r"modifiedMPR-Behaviour\s+'([^']*)'B?", "modifiedMPR-Behaviour"),
    (r"maxUplinkDutyCycle-PC2-FR1\s+(\S+)", "maxUplinkDutyCycle-PC2-FR1"),
    (r"powerBoosting-pi2BPSK\s+(\S+)", "powerBoosting-pi2BPSK"),
    (r"pucch-SpatialRelInfoMAC-CE\s+(\S+)", "pucch-SpatialRelInfoMAC-CE"),
]


def _discover_extras_fields(blocks: list[str]) -> list[tuple[str, str]]:
    """Scan all band blocks to find which optional extras fields exist in this log."""
    all_text = "\n".join(blocks)
    present = []
    for pattern, key in _ALL_EXTRAS:
        if re.search(pattern, all_text):
            present.append((pattern, key))
    return present


def _extract_one_band(block: str, sample_name: str = "",
                      extras_fields: list[tuple[str, str]] | None = None) -> tuple[dict[str, Any], list[str]]:
    """Extract fields from a single band block. Returns (band_dict, unresolved_bws)."""
    result: dict[str, Any] = {}

    m = re.search(r"bandNR\s+(\d+)", block)
    if m:
        result["band"] = int(m.group(1))

    band_nr = 0
    m_bn = re.search(r"bandNR\s+(\d+)", block)
    if m_bn:
        band_nr = int(m_bn.group(1))
    is_fr2 = band_nr >= 257
    has_256qam = bool(re.search(r"pusch-256QAM\s+supported", block))
    result["modulationDl"] = {"type": "single", "value": "qam64" if is_fr2 else "qam256"}
    result["modulationUl"] = {"type": "single", "value": "qam256" if has_256qam else "qam64"}

    m = re.search(r"ue-PowerClass\s+(\S+)", block)
    if m:
        result["powerClass"] = m.group(1).rstrip(",")

    if re.search(r"rateMatchingLTE-CRS\s+supported", block):
        result["rateMatchingLteCrs"] = True

    band_nr = result.get("band", 0)
    bandwidths, unresolved = _lookup_bandwidths(band_nr, block, sample_name)
    if bandwidths:
        result["bandwidths"] = bandwidths

    extras: dict[str, Any] = {}
    if "band" in result:
        extras["bandNR"] = result["band"]
    if extras_fields is None:
        extras_fields = _ALL_EXTRAS
    for pattern, key in extras_fields:
        m = re.search(pattern, block)
        if m:
            val = m.group(1).rstrip(",")
            extras[key] = _strip_bitstring(val)
        else:
            extras[key] = ""
    result["extras"] = extras

    return result, unresolved


def extract_nr_bands(section_raw: str, sample_name: str = "") -> list[dict]:
    """Parse supportedBandListNR raw text into list of band dicts.

    Returns the band list. Prints warnings for any unresolved bandwidths.
    """
    blocks = _split_band_blocks(section_raw)
    band_blocks = [b for b in blocks if re.search(r"bandNR\s+\d+", b)]
    extras_fields = _discover_extras_fields(band_blocks)
    bands = []
    all_unresolved = []
    for block in band_blocks:
        band, unresolved = _extract_one_band(block, sample_name, extras_fields)
        bands.append(band)
        all_unresolved.extend(unresolved)
    if all_unresolved:
        for u in all_unresolved:
            print(f"  UNRESOLVED BW: {u}", file=sys.stderr)
    return bands


def run(sample_name='Sample4', project_root=None):
    """Run extraction for a sample, write output, return bands list."""
    project_root = project_root or Path(__file__).resolve().parent.parent.parent
    from glob import glob as _glob
    log_files = _glob(str(project_root / 'data' / 'inputs' / f'{sample_name}*.txt'))
    if not log_files:
        print(f"ERROR: {sample_name} log not found", file=sys.stderr)
        return []
    log_path = log_files[0]
    sections = segment(log_path)
    nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
    if not nr_raw:
        print(f"WARNING: No supportedBandListNR section found in {sample_name}.")
        return []
    bands = extract_nr_bands(nr_raw, sample_name=sample_name)
    out_path = project_root / 'data' / 'work' / f'nr_bands_{sample_name}.json'
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(bands, f, indent=2)
    print(f"Wrote {len(bands)} NR bands to {out_path}")
    return bands


if __name__ == "__main__":
    if len(sys.argv) >= 2 and not sys.argv[1].endswith('.txt'):
        run(sys.argv[1])
    elif len(sys.argv) >= 2:
        sections = segment(sys.argv[1])
        nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
        if not nr_raw:
            print("No supportedBandListNR section found.")
            sys.exit(1)
        sample = Path(sys.argv[1]).stem.split("_")[0]
        bands = extract_nr_bands(nr_raw, sample_name=sample)
        print(json.dumps(bands, indent=2))
    else:
        run()
