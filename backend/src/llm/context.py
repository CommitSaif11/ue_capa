"""Context/state helpers for the per-unit LLM band extractor.

Two layers, both fed into every band's prompt:
  - GLOBAL CONTEXT: facts about the capability message as a whole (release,
    total band count), pulled once via RAG retrieval (Qdrant) plus light
    regex extraction, so an isolated band block doesn't look like the entire
    file to the model. Best-effort — degrades to "" if Qdrant/embeddings are
    unavailable, so this stays optional infrastructure, not a hard
    dependency of the extractor.
  - SESSION STATE: a running summary of bands already extracted for this
    file, fed back into the prompt for every subsequent block so the model
    stays consistent across chunks instead of treating each one as a fresh,
    memoryless request. Persisted to disk per source file (see _state_path),
    so it also carries over across separate calls to the extractor for the
    same file — e.g. a retry, or a second API request against the same
    sample — not just within one call.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from src.llm.retrieve import retrieve_by_section

# Where persisted session state lives, keyed by source file name. Sits next
# to the rest of the pipeline's scratch output (data/work/), which is
# gitignored and safe to treat as disposable/regenerable.
STATE_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "work" / "llm_session_state"


def build_global_context(log_path: str | Path | None) -> str:
    """Best-effort GLOBAL CONTEXT block via RAG retrieval (Qdrant)."""
    if not log_path:
        return ""

    source_name = Path(log_path).name
    facts: list[str] = []

    try:
        # Idempotent (stable point ids keyed by source_file+section_name) —
        # safe to call even if this file was already embedded.
        from src.llm.embed_store import embed_file
        embed_file(log_path)
    except Exception as e:
        print(f"  [context] embed skipped: {e}", file=sys.stderr)

    try:
        hits = retrieve_by_section("value UE-NR-Capability ::=", prefix=True)
        hits = [h for h in hits if h["source_file"] == source_name]
        for h in hits:
            raw = h["raw"]
            m = re.search(r"accessStratumRelease\s+rel-?(\d+)", raw)
            if m:
                facts.append(f"accessStratumRelease: rel-{m.group(1)}")
                break
    except Exception as e:
        print(f"  [context] retrieval skipped: {e}", file=sys.stderr)
        return ""

    try:
        band_hits = retrieve_by_section("supportedBandListNR")
        band_hits = [h for h in band_hits if h["source_file"] == source_name]
        if band_hits:
            total_bands = len(re.findall(r"bandNR\s+\d+", band_hits[0]["raw"]))
            if total_bands:
                facts.append(f"this message declares {total_bands} total NR bands")
    except Exception:
        pass

    if not facts:
        return ""

    return (
        "GLOBAL CONTEXT (facts about the full capability message this band "
        "belongs to, for situational awareness only):\n- "
        + "\n- ".join(facts)
        + "\n"
    )


def session_state_text(seen: list[dict]) -> str:
    """Recap of bands already extracted so far for this file, so each new
    chunk isn't processed with zero memory of the ones before it."""
    if not seen:
        return ""
    recent = seen[-5:]
    lines = [
        f"band {b['band']}: powerClass={b.get('powerClass')!r}"
        for b in recent
    ]
    return (
        "SESSION STATE (bands already extracted earlier for this file, most "
        "recent last — for consistency checking only, do not copy their "
        "values into this band):\n- " + "\n- ".join(lines) + "\n"
    )


def state_path(log_path: str | Path) -> Path:
    return STATE_DIR / f"{Path(log_path).name}.json"


def load_persisted_state(log_path: str | Path | None) -> list[dict]:
    """Load bands extracted for this file in earlier calls (e.g. a previous
    API request or a retried run), so session state carries over rather than
    resetting to empty every time the extractor is invoked. Best-effort: a
    missing/corrupt state file just means an empty history.
    """
    if not log_path:
        return []
    path = state_path(log_path)
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  [context] persisted state unreadable, ignoring: {e}", file=sys.stderr)
        return []


def save_persisted_state(log_path: str | Path | None, prior: list[dict], new: list[dict]) -> None:
    """Merge newly extracted bands into the persisted history for this file
    (by band number, newest wins) and write it back to disk."""
    if not log_path:
        return
    try:
        merged: dict[int | str, dict] = {b.get("band", i): b for i, b in enumerate(prior)}
        for b in new:
            merged[b.get("band", len(merged))] = b
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        state_path(log_path).write_text(json.dumps(list(merged.values()), indent=2), encoding="utf-8")
    except Exception as e:
        print(f"  [context] failed to persist session state: {e}", file=sys.stderr)
