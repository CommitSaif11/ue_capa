"""Retrieve sections from Qdrant by exact name or semantic similarity."""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from qdrant_client import QdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchValue
from sentence_transformers import SentenceTransformer

COLLECTION = "ue_sections"
QDRANT_URL = "http://localhost:6333"

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model


def _point_to_dict(point, score: float | None = None) -> dict:
    p = point.payload
    d = {
        "section_name": p["section_name"],
        "raw": p["raw"],
        "start_line": p["start_line"],
        "end_line": p["end_line"],
        "source_file": p["source_file"],
    }
    if score is not None:
        d["score"] = score
    return d


def retrieve_by_section(section_name: str, prefix: bool = False) -> list[dict]:
    """Return EVERY point whose section_name matches.

    When prefix=True, matches any section_name that starts with the given
    string (e.g. "supportedBandCombinationList" also matches -v1540, -v1560,
    -v1610). Results are sorted by start_line for file-order stability.
    """
    client = QdrantClient(url=QDRANT_URL)
    if not prefix:
        filt = Filter(must=[FieldCondition(key="section_name", match=MatchValue(value=section_name))])
    else:
        filt = None  # scroll all, filter in Python for prefix
    results = []
    offset = None
    while True:
        batch, offset = client.scroll(
            collection_name=COLLECTION,
            scroll_filter=filt,
            limit=100,
            offset=offset,
            with_payload=True,
        )
        for p in batch:
            if prefix:
                if not p.payload["section_name"].startswith(section_name):
                    continue
            results.append(_point_to_dict(p))
        if offset is None:
            break
    results.sort(key=lambda r: r["start_line"])
    return results


def retrieve_similar(query: str, top_k: Optional[int] = None,
                     min_score: float = 0.0) -> list[dict]:
    """Semantic similarity search. Returns all results above min_score if top_k is None."""
    model = _get_model()
    vec = model.encode(query).tolist()
    client = QdrantClient(url=QDRANT_URL)
    limit = top_k if top_k is not None else 1000
    points = client.query_points(
        collection_name=COLLECTION,
        query=vec,
        limit=limit,
        with_payload=True,
        score_threshold=min_score if min_score > 0 else None,
    ).points
    return [_point_to_dict(p, score=p.score) for p in points]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Retrieve UE sections from Qdrant")
    parser.add_argument("--section", type=str, help="Exact section name filter")
    parser.add_argument("--prefix", action="store_true", help="Match section names by prefix")
    parser.add_argument("--query", type=str, help="Semantic similarity query")
    parser.add_argument("--top-k", type=int, default=None, help="Limit for similarity search")
    args = parser.parse_args()

    if args.section:
        hits = retrieve_by_section(args.section, prefix=args.prefix)
        print(f"Section filter: {args.section!r}  ->  {len(hits)} result(s)\n")
        for h in hits:
            lines = h["end_line"] - h["start_line"] + 1
            print(f"  {h['section_name']:<45} {h['source_file']:<40} "
                  f"lines {h['start_line']}-{h['end_line']} ({lines}L, {len(h['raw'])}c)")
    elif args.query:
        hits = retrieve_similar(args.query, top_k=args.top_k)
        print(f"Query: {args.query!r}  ->  {len(hits)} result(s)\n")
        for h in hits:
            print(f"  [{h['score']:.4f}] {h['section_name']:<40} "
                  f"lines {h['start_line']}-{h['end_line']} ({len(h['raw'])}c)")
    else:
        parser.print_help()
