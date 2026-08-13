"""Embed segmented ASN.1 sections into Qdrant for RAG retrieval."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

from src.core.segmenter import segment

COLLECTION = "ue_sections"
VECTOR_SIZE = 384
QDRANT_URL = "http://localhost:6333"

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model


def _stable_id(source_file: str, section_name: str) -> int:
    h = hashlib.sha256(f"{source_file}::{section_name}".encode()).hexdigest()
    return int(h[:15], 16)


def embed_file(path: str | Path) -> int:
    path = Path(path)
    sections = segment(path)
    if not sections:
        print("No sections found.")
        return 0

    client = QdrantClient(url=QDRANT_URL)
    collections = [c.name for c in client.get_collections().collections]
    if COLLECTION not in collections:
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
        )

    model = _get_model()
    points = []
    for name, sec in sections.items():
        raw = sec["raw"]
        # Truncate to ~8000 chars for embedding (model max ~256 tokens)
        embedding = model.encode(raw[:8000]).tolist()
        points.append(PointStruct(
            id=_stable_id(str(path.name), name),
            vector=embedding,
            payload={
                "section_name": name,
                "source_file": str(path.name),
                "start_line": sec["start_line"],
                "end_line": sec["end_line"],
                "raw": raw,
            },
        ))

    client.upsert(collection_name=COLLECTION, points=points)
    return len(points)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.embed_store <file.txt>", file=sys.stderr)
        sys.exit(1)
    count = embed_file(sys.argv[1])
    print(f"Stored {count} sections in Qdrant collection '{COLLECTION}'.")
