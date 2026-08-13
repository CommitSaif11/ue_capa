"""
api.py - Minimal PRISM Backend (Reconstructed)
"""

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from ai_processor import enrich_output

app = FastAPI(title="PRISM AI Backend", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def home():
    return {"message": "PRISM AI Backend is running"}

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    try:
        content = await file.read()
        text = content.decode("utf-8", errors="replace")

        # Basic structure (since original parser is not available)
        parsed_data = {
            "status": "success",
            "filename": file.filename,
            "rat_type": "dual",
            "metadata": {
                "source_file": file.filename,
                "rat_type": "dual",
                "extraction_method": "reconstructed + AI"
            },
            "summary": {
                "lte_bands": 0,
                "nr_bands": 0,
                "lte_ca": 0,
                "nr_ca": 0,
                "mrdc": 0
            },
            "flags": [],
            "lteBands": [],
            "nrBands": [],
            "raw_text_preview": text[:1000]
        }

        # Call AI enrichment
        enriched_data = enrich_output(parsed_data)

        return enriched_data

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)