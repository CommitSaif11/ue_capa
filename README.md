# UE Capability Parser & REF-vs-DUT Comparison

An AI-assisted parser that turns decoded UE Capability ASN.1 logs (QCAT format) into
structured JSON, plus a device REF-vs-DUT comparison tool with a web UI on top.

This is a monorepo:

```
backend/   - Python parser (deterministic pipeline + LLM comparison baseline) + FastAPI API
frontend/  - React + Vite + Tailwind web UI
```

The `backend/` directory has its own [README](backend/README.md) with deeper
implementation detail on the parsing pipeline. This root README is the main entry
point and covers the whole repo (setup, running, API, and UI).

## Key results

The primary extraction method is a **deterministic parser**. An LLM-based approach
was evaluated as a comparison baseline and is not used for production output.

| Sample  | Result |
|---------|--------|
| Sample1 | 0 mismatch vs golden (NR-only) |
| Sample2 | 0 mismatch vs golden (NR-only) |
| Sample4 | 0 mismatch vs golden (EN-DC) |
| Sample5 | 0 mismatch vs golden (EN-DC) |
| Sample3 | dual-block (UTS) log — 55/56 NR-CA combo keys byte-perfect |
| Sample6 | different (Keysight) log format, not yet supported |

**LLM approach (Groq):** evaluated as a comparison baseline against the deterministic
extractor. It was found to fabricate and lose data relative to the deterministic
pipeline, so it is kept only for comparison/QC purposes and is **not** wired into the
live UI or API.

## Repo structure

```
backend/
  api/            FastAPI app (main.py, pipeline_bridge.py, requirements.txt)
  src/            Deterministic pipeline + LLM comparison baseline
  qc/              QC / validation scripts (incl. validate_llm.py)
  data/           Sample data (see "Sample data" note below — mostly gitignored)
  pyproject.toml  Full backend dependency set
  README.md       Backend-specific documentation

frontend/
  src/
    components/   ModeTabs, ParserToggle, SingleLogPanel, ComparePanel, compare/*, tables/*
    config.js     API_BASE pointing at the backend
    App.jsx, main.jsx, index.css
  package.json    Vite/React/Tailwind scripts and dependencies
```

## Setup & run

### Backend

**PowerShell:**

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r api\requirements.txt
# optional: full dependency set (incl. LLM comparison baseline deps)
pip install -e .
```

**bash:**

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r api/requirements.txt
# optional: full dependency set (incl. LLM comparison baseline deps)
pip install -e .
```

Run the deterministic pipeline against a sample (defaults to `Sample4` if omitted):

```bash
python src/run_pipeline.py <SampleName>
```

Start the API:

```bash
cd backend/api
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The frontend talks directly to the backend at
`http://127.0.0.1:8000` (`frontend/src/config.js`, `API_BASE`) — the backend sends
permissive CORS headers, so no dev-server proxy is used. Make sure the backend API is
running first.

## API endpoints

All defined in `backend/api/main.py`:

| Method | Path | Description |
|--------|------|-------------|
| GET | `/samples` | List known samples and their verification status |
| GET | `/output/{sample}` | Return the pre-generated final JSON for a sample |
| GET | `/diff/{sample}` | Run a QC diff of a sample's output vs its golden data |
| POST | `/run/{sample}` | Run the live pipeline on a known sample |
| POST | `/run-upload` | Run the live pipeline on an uploaded `.txt` log (multipart) |
| POST | `/compare-upload` | Run the pipeline on two uploaded logs (`ref_file` + `dut_file`) and compare |
| GET | `/compare/{sample}` | Compare pre-generated REF/DUT outputs for a sample |

## Frontend usage

- **Single Log mode** (`SingleLogPanel.jsx`) — parse and inspect one UE Capability log.
- **Compare mode** (`ComparePanel.jsx`) — compare a REF log against a DUT log
  (`CompareChangedTable`, `CompareComboColumns`, `CompareSection`,
  `CompareSummaryTable`, `CompareUnresolved`).
- **Mode switch** (`ModeTabs.jsx`) — toggles between Single Log and Compare modes.
- **Parser toggle** (`ParserToggle.jsx`) — switches between the deterministic parser
  (live, default) and the LLM parser. The LLM path is currently a demonstration stub
  and is not wired to a live backend endpoint.

## Tech stack

- **Backend:** Python, FastAPI, Uvicorn, Pydantic
- **Frontend:** React 18, Vite, Tailwind CSS
- **LLM comparison baseline (not wired to live UI):** Groq, Qdrant (vector store),
  sentence-transformers (embeddings), python-dotenv

## Known limitations

- **Band 41 @ SCS30 bandwidth signature:** when a bandwidth value falls outside the
  learned lookup table, it is flagged as unresolved rather than guessed.
- **Sample3 (dual-block UTS log):** 4 keys have a pre-existing golden-data anomaly,
  and 1 key (`41,41,fsc11`) has a component-order swap edge case. 20 of the 56
  NR-CA combo keys are UTS-derived and currently have an undercounted row expansion
  (root cause diagnosed, fix not yet implemented).
- **Sample6:** a different (Keysight) log format with no braces — needs a separate
  parser, not currently implemented.
- **LLM path:** evaluated as a comparison baseline only; not connected to the live
  API or UI.

## Sample data

Sample QCAT logs and golden outputs (`backend/data/inputs/`, `backend/data/expected/`,
`backend/data/work/`) are **not included** in this repo — they are confidential and
excluded via `.gitignore`. Supply your own logs through the upload UI (Single Log or
Compare mode), or place them locally under `backend/data/` to run the pipeline scripts
directly.
