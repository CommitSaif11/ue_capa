from __future__ import annotations
import os
import json
import uuid
from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel

from app.chunking import chunk_by_structure
from app.extract import call_hf_extract, HFError
from app.merge import merge_partial

app = FastAPI(title="UE Capa Truth Extractor")

UPLOAD_DIR = os.path.join(os.getcwd(), "uploads")
RESULTS_DIR = os.path.join(os.getcwd(), "results")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(RESULTS_DIR, exist_ok=True)

class ExtractRequest(BaseModel):
    file_id: str
    chunks_per_batch: int = 5
    max_batches: int | None = None  # for free-tier testing
    force: bool = False

@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    file_id = str(uuid.uuid4())
    path = os.path.join(UPLOAD_DIR, f"{file_id}.txt")
    content = await file.read()
    # assume text input; if not, decode errors replaced
    txt = content.decode("utf-8", errors="replace")
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)

    return {"file_id": file_id, "path": path, "bytes": len(content)}

@app.post("/extract_full")
def extract_full(req: ExtractRequest):
    in_path = os.path.join(UPLOAD_DIR, f"{req.file_id}.txt")
    if not os.path.exists(in_path):
        raise HTTPException(status_code=404, detail="file_id not found")

    out_path = os.path.join(RESULTS_DIR, f"{req.file_id}.json")
    if os.path.exists(out_path) and not req.force:
        with open(out_path, "r", encoding="utf-8") as f:
            return json.load(f)

    with open(in_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    chunks = chunk_by_structure(lines)
    partials: list[dict] = []

    # batch chunks
    batches = [
        chunks[i:i + req.chunks_per_batch]
        for i in range(0, len(chunks), req.chunks_per_batch)
    ]

    if req.max_batches is not None:
        batches = batches[: req.max_batches]

    for batch in batches:
        batch_text = []
        for c in batch:
            # provide line range markers to help evidence
            batch_text.append(f"\n<<<CHUNK start_line={c.start_line} end_line={c.end_line} anchor={c.anchor}>>>\n")
            batch_text.append(c.text)
        joined = "\n".join(batch_text)

        try:
            partial = call_hf_extract(joined)
        except HFError as e:
            raise HTTPException(status_code=502, detail=str(e))

        partials.append(partial)

    final = merge_partial(partials)
    final["file_id"] = req.file_id
    final["num_chunks"] = len(chunks)
    final["num_batches"] = len(batches)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(final, f, indent=2)

    return final

@app.get("/results/{file_id}")
def get_results(file_id: str):
    out_path = os.path.join(RESULTS_DIR, f"{file_id}.json")
    if not os.path.exists(out_path):
        raise HTTPException(status_code=404, detail="no results yet")
    with open(out_path, "r", encoding="utf-8") as f:
        return json.load(f)