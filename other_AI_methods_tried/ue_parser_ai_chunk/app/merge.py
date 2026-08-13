from __future__ import annotations

from typing import Any

def merge_partial(results: list[dict[str, Any]]) -> dict[str, Any]:
    nr_bands = set()
    lte_bands = set()
    fsc = set()

    ca: list[dict[str, Any]] = []
    seen_ca = set()

    evidence: list[dict[str, Any]] = []
    seen_evidence = set()

    def _norm_any(x: Any) -> str:
        return str(x).strip().lower().replace(" ", "")

    for r in results:
        # NR bands
        for b in (r.get("nr_bands") or []):
            try:
                nr_bands.add(int(b))
            except Exception:
                pass

        # LTE bands
        for b in (r.get("lte_bands") or []):
            try:
                lte_bands.add(int(b))
            except Exception:
                pass

        # Feature Set Combinations
        for x in (r.get("featureSetCombinations") or []):
            try:
                fsc.add(int(x))
            except Exception:
                pass

        # CA combos (objects only)
        for combo in (r.get("ca_combos") or []):
            if not isinstance(combo, dict):
                continue
            k = _norm_any(combo)
            if k in seen_ca:
                continue
            seen_ca.add(k)
            ca.append(combo)

        # Evidence: drop null/invalid rows + dedupe
        for ev in (r.get("evidence") or []):
            if not isinstance(ev, dict):
                continue

            anchor = ev.get("anchor")
            start = ev.get("start_line")
            end = ev.get("end_line")

            # remove garbage evidence objects like {anchor:null,start:null,end:null}
            if anchor is None or start is None or end is None:
                continue

            key = (anchor, int(start), int(end))
            if key in seen_evidence:
                continue
            seen_evidence.add(key)

            evidence.append({"anchor": anchor, "start_line": int(start), "end_line": int(end)})

    return {
        "nr_bands": sorted(nr_bands),
        "lte_bands": sorted(lte_bands),
        "featureSetCombinations": sorted(fsc),
        "ca_combos": ca,
        "evidence": evidence,
    }