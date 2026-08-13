"""Compare deterministic + LLM unitwise extractors against Samsung's golden output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from src.core.segmenter import segment
from src.deterministic.extract_deterministic import extract_nr_bands
from src.llm.extract_llm_unitwise import extract_nr_bands_llm_unitwise


def _flatten(obj: object, prefix: str = "") -> dict[str, object]:
    """Flatten nested dict/list into dot-path keys for field-level comparison."""
    flat: dict[str, object] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, (dict, list)):
                flat.update(_flatten(v, key))
            else:
                flat[key] = v
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            key = f"{prefix}[{i}]"
            if isinstance(item, (dict, list)):
                flat.update(_flatten(item, key))
            else:
                flat[key] = item
    return flat


def _compare_band(golden: dict, extracted: dict) -> dict:
    """Compare one band. Returns {matches, mismatches, missing, extra, details}."""
    g = _flatten(golden)
    e = _flatten(extracted)
    gk = set(g)
    ek = set(e)

    matches = []
    mismatches = []
    for k in sorted(gk & ek):
        if g[k] == e[k]:
            matches.append(k)
        else:
            mismatches.append((k, g[k], e[k]))
    missing = sorted(gk - ek)
    extra = sorted(ek - gk)

    return {
        "matches": matches,
        "mismatches": mismatches,
        "missing": missing,
        "extra": extra,
    }


def _print_report(name: str, golden_bands: list[dict], extracted_bands: list[dict]) -> dict:
    """Print per-band comparison and return totals."""
    ext_by_band = {b.get("band"): b for b in extracted_bands}
    total = {"match": 0, "mismatch": 0, "missing": 0, "extra": 0}

    for gb in golden_bands:
        bid = gb["band"]
        eb = ext_by_band.get(bid)
        if eb is None:
            gf = _flatten(gb)
            total["missing"] += len(gf)
            print(f"  Band {bid}: MISSING from {name} (golden has {len(gf)} fields)")
            continue

        r = _compare_band(gb, eb)
        nm = len(r["matches"])
        nd = len(r["mismatches"])
        ns = len(r["missing"])
        nx = len(r["extra"])
        total["match"] += nm
        total["mismatch"] += nd
        total["missing"] += ns
        total["extra"] += nx

        status = "PERFECT" if nd == 0 and ns == 0 else f"{nd} mismatch, {ns} missing, {nx} extra"
        print(f"  Band {bid}: {nm} match, {status}")

        for field, gv, ev in r["mismatches"]:
            print(f"    MISMATCH {field}: golden={gv!r}  {name}={ev!r}")
        for field in r["missing"]:
            gv = _flatten(gb).get(field)
            print(f"    MISSING  {field}: golden={gv!r}")
        for field in r["extra"]:
            ev = _flatten(eb).get(field)
            print(f"    EXTRA    {field}: {name}={ev!r}")

    # Check for bands in extracted but not in golden
    golden_ids = {b["band"] for b in golden_bands}
    for b in extracted_bands:
        bid = b.get("band")
        if bid and bid not in golden_ids:
            ef = _flatten(b)
            total["extra"] += len(ef)
            print(f"  Band {bid}: EXTRA in {name} (not in golden, {len(ef)} fields)")

    return total


def compare_vs_golden(input_path: str | Path) -> None:
    input_path = Path(input_path)

    # Derive expected output path
    sample_name = input_path.stem.split("_")[0]
    golden_path = input_path.parent.parent / "expected" / f"{sample_name}_output.json"
    if not golden_path.exists():
        print(f"Golden file not found: {golden_path}")
        return

    with open(golden_path) as f:
        golden = json.load(f)
    golden_bands = golden["capabilitiesList"][0]["nrBands"]
    print(f"Golden: {len(golden_bands)} NR bands from {golden_path.name}\n")

    sections = segment(input_path)
    nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
    if not nr_raw:
        print("No supportedBandListNR section found.")
        return

    # Deterministic extraction
    print("=== DETERMINISTIC EXTRACTOR ===")
    det_bands = extract_nr_bands(nr_raw, sample_name=sample_name)
    print(f"Extracted {len(det_bands)} bands\n")
    det_totals = _print_report("det", golden_bands, det_bands)

    # LLM unitwise extraction
    print("\n=== LLM UNITWISE EXTRACTOR ===")
    llm_bands = extract_nr_bands_llm_unitwise(nr_raw, log_path=input_path)
    print(f"Extracted {len(llm_bands)} bands\n")
    llm_totals = _print_report("llm", golden_bands, llm_bands)

    # Summary
    print("\n" + "=" * 65)
    print("SUMMARY vs GOLDEN")
    print(f"{'':>25} {'Match':>8} {'Mismatch':>10} {'Missing':>9} {'Extra':>7}")
    for label, t in [("Deterministic", det_totals), ("LLM unitwise", llm_totals)]:
        total_golden = t["match"] + t["mismatch"] + t["missing"]
        acc = t["match"] / total_golden * 100 if total_golden else 0
        print(f"{label:>25} {t['match']:>8} {t['mismatch']:>10} {t['missing']:>9} {t['extra']:>7}  ({acc:.1f}%)")
    print("=" * 65)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.compare_vs_golden <file.txt>", file=sys.stderr)
        sys.exit(1)
    compare_vs_golden(sys.argv[1])
