"""Compare deterministic vs LLM extraction of NR bands to quantify data loss."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from src.core.segmenter import segment
from src.deterministic.extract_deterministic import extract_nr_bands
from src.llm.extract_llm import extract_nr_bands_llm


def _count_fields(band: dict, prefix: str = "") -> dict[str, object]:
    """Flatten a band dict into dot-path keys for comparison."""
    flat: dict[str, object] = {}
    for k, v in band.items():
        key = f"{prefix}{k}" if not prefix else f"{prefix}.{k}"
        if isinstance(v, dict):
            flat.update(_count_fields(v, key))
        elif isinstance(v, list):
            flat[key] = v
        else:
            flat[key] = v
    return flat


def compare(path: str | Path) -> None:
    sections = segment(path)
    nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
    if not nr_raw:
        print("No supportedBandListNR section found.")
        return

    print("Running deterministic extractor...")
    det_bands = extract_nr_bands(nr_raw)
    print(f"  ->{len(det_bands)} bands\n")

    print("Running LLM extractor (Groq)...")
    llm_bands = extract_nr_bands_llm(nr_raw)
    print(f"  ->{len(llm_bands)} bands\n")

    det_by_band = {b["band"]: b for b in det_bands if "band" in b}
    llm_by_band = {b.get("band"): b for b in llm_bands if b.get("band")}

    all_band_ids = sorted(set(det_by_band) | set(llm_by_band))

    total_det_fields = 0
    total_llm_fields = 0
    total_mismatches = 0

    print(f"{'Band':>6}  {'Det fields':>10}  {'LLM fields':>10}  {'Dropped':>8}  {'Added':>6}  {'Changed':>8}")
    print("-" * 65)

    for bid in all_band_ids:
        det = det_by_band.get(bid, {})
        llm = llm_by_band.get(bid, {})

        det_flat = _count_fields(det)
        llm_flat = _count_fields(llm)

        det_keys = set(det_flat)
        llm_keys = set(llm_flat)

        dropped = det_keys - llm_keys
        added = llm_keys - det_keys
        changed = {k for k in det_keys & llm_keys if det_flat[k] != llm_flat[k]}

        total_det_fields += len(det_keys)
        total_llm_fields += len(llm_keys)
        total_mismatches += len(dropped) + len(changed)

        print(f"{bid:>6}  {len(det_keys):>10}  {len(llm_keys):>10}  "
              f"{len(dropped):>8}  {len(added):>6}  {len(changed):>8}")

        if dropped:
            for k in sorted(dropped):
                print(f"         DROPPED: {k}")
        if changed:
            for k in sorted(changed):
                print(f"         CHANGED: {k}: det={det_flat[k]} -> llm={llm_flat[k]}")

    print("-" * 65)
    print(f"{'TOTAL':>6}  {total_det_fields:>10}  {total_llm_fields:>10}  "
          f"mismatches: {total_mismatches}")

    if total_det_fields > 0:
        accuracy = (total_det_fields - total_mismatches) / total_det_fields * 100
        print(f"\nLLM field-level accuracy vs deterministic: {accuracy:.1f}%")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.compare <file.txt>", file=sys.stderr)
        sys.exit(1)
    compare(sys.argv[1])
