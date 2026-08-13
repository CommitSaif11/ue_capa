"""Split a decoded ASN.1 UE-capability log into named sections by brace-depth tracking."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

TOP_LEVEL_KEYWORDS = [
    "value UE-NR-Capability ::=",
    "value UE-MRDC-Capability ::=",
]

INNER_KEYWORDS = [
    "supportedBandListNR",
    "supportedBandCombinationList-v1540",
    "supportedBandCombinationList-v1560",
    "supportedBandCombinationList-v1610",
    "supportedBandCombinationList",
    "featureSets",
    "featureSetCombinations",
    "supportedBandListEUTRA",
    "rf-ParametersMRDC",
]

ALL_KEYWORDS = TOP_LEVEL_KEYWORDS + INNER_KEYWORDS

_QUOTED_STR = re.compile(r"'[^']*'")


def _count_braces(line: str) -> tuple[int, int]:
    cleaned = _QUOTED_STR.sub("", line)
    return cleaned.count("{"), cleaned.count("}")


def _match_keyword(trimmed: str, candidates: list[str]) -> Optional[str]:
    for kw in candidates:
        if trimmed.startswith(kw):
            return kw
    return None


class _Pending:
    __slots__ = ("keyword", "start_line", "base_depth", "lines", "opened")

    def __init__(self, keyword: str, start_line: int, base_depth: int):
        self.keyword = keyword
        self.start_line = start_line
        self.base_depth = base_depth
        self.lines: List[str] = []
        self.opened = False


def segment(path: str | Path) -> Dict[str, dict]:
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)

    result: Dict[str, dict] = {}
    depth = 0
    warnings: List[str] = []
    stack: List[_Pending] = []
    inside_top_level = False

    for i, line in enumerate(lines, start=1):
        trimmed = line.strip()

        # Detect top-level containers anywhere
        top_kw = _match_keyword(trimmed, TOP_LEVEL_KEYWORDS)
        if top_kw is not None:
            key = top_kw
            # Allow multiple occurrences: suffix with line number if key exists
            if key in result:
                key = f"{top_kw} (line {i})"
            stack.append(_Pending(key, i, depth))
            inside_top_level = True

        # Detect inner sections only when inside a top-level container
        if inside_top_level and top_kw is None:
            inner_kw = _match_keyword(trimmed, INNER_KEYWORDS)
            if inner_kw is not None:
                key = inner_kw
                if key in result:
                    key = f"{inner_kw} (line {i})"
                stack.append(_Pending(key, i, depth))

        for entry in stack:
            entry.lines.append(line)

        opens, closes = _count_braces(line)
        depth += opens - closes

        for entry in stack:
            if not entry.opened and depth > entry.base_depth:
                entry.opened = True

        remaining: List[_Pending] = []
        for entry in stack:
            if entry.opened and depth <= entry.base_depth:
                if depth != entry.base_depth:
                    warnings.append(
                        f"WARNING: section '{entry.keyword}' at line {entry.start_line} "
                        f"ended with depth {depth} (expected {entry.base_depth})"
                    )
                result[entry.keyword] = {
                    "raw": "".join(entry.lines),
                    "start_line": entry.start_line,
                    "end_line": i,
                }
                # Check if any top-level container just closed
                for tk in TOP_LEVEL_KEYWORDS:
                    if entry.keyword == tk or entry.keyword.startswith(tk + " ("):
                        inside_top_level = any(
                            e.keyword == tk or e.keyword.startswith(tk + " (")
                            for e in remaining
                        )
            else:
                remaining.append(entry)
        stack = remaining

    for entry in stack:
        warnings.append(
            f"WARNING: section '{entry.keyword}' at line {entry.start_line} "
            f"never closed (depth {depth}, expected {entry.base_depth})"
        )
        result[entry.keyword] = {
            "raw": "".join(entry.lines),
            "start_line": entry.start_line,
            "end_line": len(lines),
        }

    for w in warnings:
        print(w, file=sys.stderr)

    return result


def print_summary(path: str | Path) -> None:
    path = Path(path)
    file_text = path.read_text(encoding="utf-8", errors="replace")
    total_chars = len(file_text)
    total_lines = len(file_text.splitlines())
    sections = segment(path)

    if not sections:
        print("No ASN.1 brace-tree sections found (file may use a different format).")
        return

    print(f"\n{'Section':<45} {'Lines':>12}  {'Chars':>8}")
    print("-" * 70)
    for name, sec in sections.items():
        n_lines = sec["end_line"] - sec["start_line"] + 1
        n_chars = len(sec["raw"])
        print(f"{name:<45} {sec['start_line']:>5}-{sec['end_line']:<5}  {n_lines:>5}L  {n_chars:>7}c")
    print("-" * 70)

    covered = set()
    for sec in sections.values():
        covered.update(range(sec["start_line"], sec["end_line"] + 1))
    print(f"{'Unique lines covered':<45} {'':>12}  {len(covered):>5} / {total_lines}")
    print(f"{'File total chars':<45} {'':>12}  {total_chars:>7}c")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.segmenter <file.txt>", file=sys.stderr)
        sys.exit(1)
    print_summary(sys.argv[1])
