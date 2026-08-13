from dotenv import load_dotenv
load_dotenv()

import json
from huggingface_hub import InferenceClient

import os
import uuid
from typing import Literal

from fastapi import FastAPI, File, UploadFile, HTTPException
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams, PointStruct
from sentence_transformers import SentenceTransformer
from pydantic import BaseModel
import re
from pathlib import Path
# -------------------------
# Config
# -------------------------
COLLECTION_NAME = "uecap_chunks"
EMBED_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
VECTOR_SIZE = 384

RAT = Literal["nr", "eutra", "mrdc", "unknown"]

# -------------------------
# App + lazy singletons
# -------------------------
app = FastAPI(title="UE Capability Parser (RAG foundation)")

_qdrant: QdrantClient | None = None
_model: SentenceTransformer | None = None

def get_qdrant_client() -> QdrantClient:
    global _qdrant
    if _qdrant is not None:
        return _qdrant

    url = os.getenv("QDRANT_URL")
    api_key = os.getenv("QDRANT_API_KEY")
    if not url:
        raise RuntimeError("Missing env var QDRANT_URL")
    if not api_key:
        raise RuntimeError("Missing env var QDRANT_API_KEY")

    _qdrant = QdrantClient(url=url, api_key=api_key)
    return _qdrant

def get_embedder() -> SentenceTransformer:
    global _model
    if _model is None:
        _model = SentenceTransformer(EMBED_MODEL_NAME)
    return _model

# -------------------------
# Helpers: splitting + chunking
# -------------------------
def detect_rat_marker(line: str) -> RAT | None:
    if "value UE-NR-Capability" in line or "UE-NR-Capability :=" in line:
        return "nr"
    if "value UE-EUTRA-Capability" in line or "UE-EUTRA-Capability :=" in line:
        return "eutra"
    if "value UE-MRDC-Capability" in line or "UE-MRDC-Capability :=" in line:
        return "mrdc"
    return None

def chunk_lines(lines: list[str], chunk_size_lines: int = 200, overlap_lines: int = 30):
    if chunk_size_lines <= 0:
        raise ValueError("chunk_size_lines must be > 0")
    if overlap_lines >= chunk_size_lines:
        raise ValueError("overlap_lines must be < chunk_size_lines")

    chunks: list[tuple[int, int, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        start = i
        end = min(i + chunk_size_lines, n)
        text = "".join(lines[start:end])
        chunks.append((start, end, text))
        if end == n:
            break
        i = max(0, end - overlap_lines)
    return chunks

def ensure_collection():
    client = get_qdrant_client()
    existing = {c.name for c in client.get_collections().collections}
    if COLLECTION_NAME in existing:
        return

    client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
    )

def cache_get(cache_key: str) -> dict | None:
    p = Path("cache") / f"{cache_key}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None

def cache_set(cache_key: str, data: dict) -> None:
    Path("cache").mkdir(parents=True, exist_ok=True)
    p = Path("cache") / f"{cache_key}.json"
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
# -------------------------
# Endpoints
# -------------------------
@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/qdrant/collections")
def qdrant_collections():
    client = get_qdrant_client()
    cols = client.get_collections()
    return {"collections": [c.name for c in cols.collections]}

@app.post("/ingest")
async def ingest(
    file: UploadFile = File(...),
    chunk_size_lines: int = 200,
    overlap_lines: int = 30,
):
    """
    Upload a decoded QCAT UE capability text file.
    We split into RAT sections (nr/eutra/mrdc/unknown), chunk each section,
    embed each chunk, and upsert into Qdrant.
    """
    if not file.filename.lower().endswith(".txt"):
        raise HTTPException(status_code=400, detail="Please upload a .txt file")

    raw_bytes = await file.read()
    text = raw_bytes.decode("utf-8", errors="replace")

    # Normalize to newline-terminated lines for consistent offsets
    raw_lines = text.splitlines()
    lines = [(ln + "\n") for ln in raw_lines]

    file_id = str(uuid.uuid4())

    # Tag lines with current RAT once we see a marker
    current_rat: RAT = "unknown"
    tagged: list[tuple[RAT, str]] = []
    for ln in lines:
        rat = detect_rat_marker(ln)
        if rat is not None:
            current_rat = rat
        tagged.append((current_rat, ln))

    grouped: dict[RAT, list[str]] = {"nr": [], "eutra": [], "mrdc": [], "unknown": []}
    for rat, ln in tagged:
        grouped[rat].append(ln)

    # Build chunks
    chunk_records: list[dict] = []
    for rat, rat_lines in grouped.items():
        if not rat_lines:
            continue
        for chunk_index, (start, end, chunk_text) in enumerate(
            chunk_lines(rat_lines, chunk_size_lines=chunk_size_lines, overlap_lines=overlap_lines)
        ):
            chunk_records.append(
                {
                    "rat": rat,
                    "chunk_index": chunk_index,
                    "start_line": start,
                    "end_line": end,
                    "text": chunk_text,
                }
            )

    if not chunk_records:
        raise HTTPException(status_code=400, detail="No text chunks produced from the file")

    # Embed
    embedder = get_embedder()
    chunk_texts = [c["text"] for c in chunk_records]
    vectors = embedder.encode(chunk_texts, normalize_embeddings=True)

    if vectors.shape[1] != VECTOR_SIZE:
        raise RuntimeError(f"Embedding dim mismatch: got {vectors.shape[1]}, expected {VECTOR_SIZE}")

    # Upsert
    ensure_collection()
    client = get_qdrant_client()

    points: list[PointStruct] = []
    for rec, vec in zip(chunk_records, vectors):
        chunk_id = str(uuid.uuid4())
        payload = {
            "file_id": file_id,
            "filename": file.filename,
            "rat": rec["rat"],
            "chunk_index": rec["chunk_index"],
            "start_line": rec["start_line"],
            "end_line": rec["end_line"],
            "text": rec["text"],
            "chunk_uuid": chunk_id,
        }
        points.append(PointStruct(id=chunk_id, vector=vec.tolist(), payload=payload))

    client.upsert(collection_name=COLLECTION_NAME, points=points)

    return {
        "file_id": file_id,
        "filename": file.filename,
        "collection": COLLECTION_NAME,
        "chunks_upserted": len(points),
        "chunk_size_lines": chunk_size_lines,
        "overlap_lines": overlap_lines,
        "note": "Ingest complete. Next: add /search to verify retrieval, then /extract using retrieved chunks.",
    }


from pydantic import BaseModel

class SearchRequest(BaseModel):
    query: str
    limit: int = 8
    file_id: str | None = None
    rat: str | None = None  # "nr" / "eutra" / "mrdc" / "unknown"

@app.post("/search")
def search(req: SearchRequest):
    """
    RAG retrieval:
    - Embed the query using MiniLM
    - Query Qdrant for nearest chunks
    - Return top matches (with optional file_id/rat filters applied in Python)
    """
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="query must be non-empty")

    if req.limit < 1 or req.limit > 50:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 50")

    client = get_qdrant_client()
    embedder = get_embedder()

    qvec = embedder.encode([req.query], normalize_embeddings=True)[0].tolist()
    limit_overfetch = req.limit * 3  # we overfetch because we filter in Python for MVP

    # ---- Qdrant query: compatible across versions ----
    if hasattr(client, "query_points"):
        resp = client.query_points(
            collection_name=COLLECTION_NAME,
            query=qvec,
            limit=limit_overfetch,
            with_payload=True,
            with_vectors=False,
        )
        hits = resp.points
    elif hasattr(client, "search_points"):
        resp = client.search_points(
            collection_name=COLLECTION_NAME,
            vector=qvec,
            limit=limit_overfetch,
            with_payload=True,
            with_vectors=False,
        )
        hits = resp.points
    else:
        raise HTTPException(
            status_code=500,
            detail="qdrant-client is missing query_points/search_points; upgrade/pin qdrant-client.",
        )

    # ---- Filter + format results ----
    results = []
    for h in hits:
        p = h.payload or {}

        if req.file_id and p.get("file_id") != req.file_id:
            continue
        if req.rat and p.get("rat") != req.rat:
            continue

        results.append(
            {
                "score": float(h.score) if h.score is not None else None,
                "point_id": str(h.id),
                "file_id": p.get("file_id"),
                "filename": p.get("filename"),
                "rat": p.get("rat"),
                "chunk_index": p.get("chunk_index"),
                "start_line": p.get("start_line"),
                "end_line": p.get("end_line"),
                "text": p.get("text") or "",
            }
        )

        if len(results) >= req.limit:
            break

    return {
        "query": req.query,
        "limit": req.limit,
        "file_id_filter": req.file_id,
        "rat_filter": req.rat,
        "returned": len(results),
        "matches": results,
    }


class SearchSummaryRequest(BaseModel):
    query: str
    limit: int = 8
    file_id: str | None = None
    rat: str | None = None  # "nr" / "eutra" / "mrdc" / "unknown"

@app.post("/search_summary")
def search_summary(req: SearchSummaryRequest):
    # Reuse /search logic by calling it directly (simple MVP)
    base = search(SearchRequest(**req.model_dump()))

    bands_nr: set[int] = set()
    bands_eutra: set[int] = set()
    fsc: set[int] = set()

    for m in base["matches"]:
        txt = m.get("text_preview") or ""
        for x in re.findall(r"\bbandNR\b\s*[:\-]?\s*(\d+)\b", txt):
            bands_nr.add(int(x))
        for x in re.findall(r"\bbandEUTRA\b\s*[:\-]?\s*(\d+)\b", txt):
            bands_eutra.add(int(x))
        for x in re.findall(r"\bfeatureSetCombination\s+(\d+)\b", txt):
            fsc.add(int(x))

    return {
        "query": base["query"],
        "filters": {
            "file_id": base["file_id_filter"],
            "rat": base["rat_filter"],
        },
        "returned": base["returned"],
        "bands_nr": sorted(bands_nr),
        "bands_eutra": sorted(bands_eutra),
        "featureSetCombinations": sorted(fsc)[:50],  # cap list
        "note": "If bands list is empty, increase limit or use a more specific query.",
    }


class ExtractNRBandsRequest(BaseModel):
    file_id: str
    limit_per_query: int = 20  # increase if you want more coverage

@app.post("/extract_nr_bands")
def extract_nr_bands(req: ExtractNRBandsRequest):
    """
    Extract NR supported bands for a given ingested file_id.
    Uses RAG retrieval + regex aggregation (no LLM yet).
    """
    queries = [
        "supportedBandListNR bandNR",
        "bandList nr bandNR",
        "rf-Parameters supportedBandListNR",
        "bandNR ca-BandwidthClassDL-NR",
    ]

    bands_nr: set[int] = set()

    for q in queries:
        base = search(
            SearchRequest(
                query=q,
                limit=req.limit_per_query,
                file_id=req.file_id,
                rat="nr",
            )
        )

        for m in base["matches"]:
            txt = m.get("text_preview") or ""
            for x in re.findall(r"\bbandNR\s+(\d+)\b", txt):
                bands_nr.add(int(x))

    return {
        "file_id": req.file_id,
        "nr": {
            "bands": sorted(bands_nr),
        },
        "note": "Regex-based extraction (no LLM). Next we’ll add EUTRA + MRDC and CA combos.",
    }


def hf_chat_json(prompt_obj: dict) -> dict:
    token = os.getenv("HF_TOKEN")
    model = os.getenv("HF_MODEL", "Qwen/Qwen2.5-7B-Instruct")

    if not token:
        raise HTTPException(status_code=500, detail="Missing env var HF_TOKEN")

    client = InferenceClient(model=model, token=token)

    # We demand JSON-only output
    system = "You are an information extraction engine. Return ONLY valid JSON. No markdown. No explanations."

    # Many HF chat models follow OpenAI-like chat format through huggingface_hub
    resp = client.chat.completions.create(
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(prompt_obj)},
        ],
        temperature=0,
        max_tokens=2000,
    )

    content = resp.choices[0].message.content or ""
    try:
        return json.loads(content)
    except Exception:
        # Fail with a useful error, but don’t dump everything
        raise HTTPException(
            status_code=502,
            detail=f"HF model did not return valid JSON. First 400 chars: {content[:400]}",
        )
    

class ExtractFullHFRequest(BaseModel):
    file_id: str
    rat: str | None = None
    max_chunks: int = 14   # keep small for free tier
    query: str | None = None

@app.post("/extract_full_hf")
def extract_full_hf(req: ExtractFullHFRequest):
    # 0) Cache check first (saves HF free credits)
    model = os.getenv("HF_MODEL", "Qwen/Qwen2.5-7B-Instruct")
    cache_key = f"{req.file_id}_{req.rat or 'all'}_{model.replace('/','__')}"
    cached = cache_get(cache_key)
    if cached is not None:
        return {"cached": True, **cached}

    # 1) Retrieve context from Qdrant (RAG)
    base_query = req.query or (
        "Find supported NR bands (bandNR), EUTRA bands (bandEUTRA), featureSetCombination."
    )

    retrieval = search(
        SearchRequest(
            query=base_query,
            limit=req.max_chunks,
            file_id=req.file_id,
            rat=req.rat,
        )
    )

    chunks = []
    for m in retrieval["matches"]:
        chunks.append(
            {
                "rat": m.get("rat"),
                "start_line": m.get("start_line"),
                "end_line": m.get("end_line"),
                # IMPORTANT: use full text, not preview
                "text": m.get("text") or "",
            }
        )

    if not chunks:
        raise HTTPException(status_code=404, detail="No chunks retrieved for this file_id")

    # 2) LLM prompt (short, capped output to avoid truncation)
    prompt_obj = {
        "task": "Extract UE capabilities from chunks into STRICT JSON.",
        "rules": [
            "Return ONLY JSON (no markdown).",
            "Do not invent values. If unknown, use null or empty list.",
            "Bands and featureSetCombination must be integers.",
            "Keep output SHORT: max 20 bands per RAT; max 50 featureSetCombinations; max 5 evidence items.",
            "Each evidence quote max 160 characters.",
            "Do NOT include raw chunk text in the output.",
        ],
        "output_schema": {
            "file_id": "string",
            "rat_scope": "nr|eutra|mrdc|all",
            "nr": {"supported_bands": ["int"], "feature_set_combinations": ["int"]},
            "eutra": {"supported_bands": ["int"]},
            "mrdc": {"present": "bool|null"},
            "evidence": [
                {"rat": "string", "start_line": "int", "end_line": "int", "quote": "string"}
            ],
        },
        "file_id": req.file_id,
        "rat_scope": req.rat or "all",
        "chunks": chunks,
    }

    # 3) Call HF model
    data = hf_chat_json(prompt_obj)

    # 4) Save cache and return
    cache_set(cache_key, data)
    return {"cached": False, **data}