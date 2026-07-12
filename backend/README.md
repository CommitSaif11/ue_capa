# UE Capability ASN.1 Parser

AI-based parser that turns decoded UE Capability ASN.1 logs (QCAT format) into
structured JSON, plus a device REF-vs-DUT comparison tool, with a web UI on top.

## 1. Overview

Mobile devices report their radio capabilities (LTE, NR, EN-DC) as ASN.1-encoded
UE Capability messages. This project parses the human-readable decoded form of
those logs (as exported by QCAT) into a structured JSON representation with
**zero data loss**, covering all three RAT capability blocks:

- **EUTRA** (LTE)
- **NR**
- **EUTRA-NR (EN-DC)**

On top of parsing, it supports **device comparison**: given a reference (REF)
device log and a device-under-test (DUT) log, it produces a structured diff of
supported bands, CA combos, and IE-level fields between the two.

A React web UI lets a user upload one log (Single Log mode) or two logs
(Compare mode) and browse the parsed output interactively.

## 2. Key Results

Deterministic parser, verified against Samsung's golden `output.json` for each
sample:

| Sample | Result |
|---|---|
| Sample1 | 0 mismatch vs golden (NR-only) |
| Sample2 | 0 mismatch vs golden (NR-only) |
| Sample4 | 0 mismatch vs golden (EN-DC) |
| Sample5 | 0 mismatch vs golden (EN-DC) |
| Sample3 | dual-block (UTS) log — 55/56 NR-CA combo keys byte-perfect; see [Known Limitations](#8-known-limitations) |
| Sample6 | different (Keysight) log format, not yet supported |

An LLM-based extraction approach (Groq) was also evaluated as a comparison
baseline against the deterministic extractor. It is not wired into the live
UI — see the LLM extractor files under `src/` (`extract_llm.py`,
`extract_llm_unitwise.py`).

## 3. Architecture / Flow

Pipeline stages, run in order by `src/run_pipeline.py`:

```
raw QCAT log
   -> segment (split into EUTRA / NR / MRDC sections)
   -> deterministic extraction (bands, CA combos, IE components)
   -> dependency mapping (resolve featureSetCombination indices)
   -> assemble (merge everything into final JSON)
   -> final JSON (+ optional diff vs golden)
```

Main `src/` files:

- `segmenter.py` — splits a raw decoded log into its EUTRA / NR / MRDC
  capability sections (pure text, no ASN.1 library).
- `extract_deterministic.py` — extracts NR band capabilities
  (`supportedBandListNR` and related sections).
- `extract_ca_deterministic.py` — extracts NR carrier-aggregation (CA) combos
  from `supportedBandCombinationList` (base + `-v1540`/`-v1560`/`-v1610`
  layers, plus the `UplinkTxSwitch-r16` variant).
- `extract_lteca.py` — extracts LTE CA combos from
  `supportedBandCombination-r10` (+ `-r11` additions).
- `extract_endc.py` — extracts EN-DC combos from MRDC's
  `supportedBandCombinationList` (LTE + NR components per combo).
- `extract_ie_components.py` — flattens the full ASN.1 IE tree (NR, MRDC,
  EUTRA) into key/value pairs, including deeply nested
  `nonCriticalExtension` chains.
- `mapper_step6.py` — the dependency mapper: resolves `featureSetCombination`
  integer indices into denormalized fields (mimoDl/Ul, modulation, maxBwDl/Ul,
  maxScs, bw90mhzSupported) copied onto each CA combo component.
- `assemble.py` — combines all extractor outputs (nrBands, nrca, lteBands,
  lteca, endc, ueCapFilters, ratCapabilities, IE components, metadata) into
  the final per-sample JSON, and runs a deep diff against golden output when
  available.
- `run_pipeline.py` — CLI entry point that runs all stages for one sample.
- `compare_devices.py` — compares two already-parsed outputs (REF vs DUT) and
  produces a structured comparison report.
- `compare.py` / `compare_vs_golden.py` / `compare_report_html.py` — QC/scoring
  helpers that diff a parser's output against golden data.
- `build_bw_lookup.py` / `bw_lookup.json` — band/SCS -> bandwidth lookup table
  used by the NR bandwidth resolution logic.
- `embed_store.py` / `retrieve.py` — segment-level embedding + retrieval
  (structure-aware RAG) used for QC/validation, not for the deterministic
  extraction path itself.
- `extract_llm.py` / `extract_llm_unitwise.py` — LLM-based extractors (Groq),
  used only as a comparison baseline (see [Overview](#1-overview)).

`qc/` — `run_qc.py`, `validate_deterministic.py`, `validate_llm.py`: batch QC
scripts that run the pipeline across all samples and score against golden
output.

## 4. Tech Stack

**Backend**
- Python 3.10+
- FastAPI (`api/main.py`) — HTTP API
- Uvicorn — ASGI server
- Pydantic, python-dotenv, python-multipart
- Groq (LLM comparison extractor only)
- Qdrant client + sentence-transformers (retrieval/QC path only)

Real dependency lists:
- `pyproject.toml`: `fastapi`, `groq`, `pydantic`, `python-dotenv`,
  `python-multipart`, `qdrant-client`, `sentence-transformers`, `uvicorn`
- `api/requirements.txt`: `fastapi`, `uvicorn`, `python-multipart`

**Frontend** (`frontend/package.json`)
- React 18, React DOM
- Vite 8 (dev server / build)
- Tailwind CSS 3, PostCSS, Autoprefixer
- `@vitejs/plugin-react`

## 5. Setup & Run

Sample QCAT logs are **not included** in this repo (confidential). Supply
your own decoded `.txt` logs via the upload UI, or place them under
`data/inputs/` locally for the sample-based endpoints/CLI to find.

### Backend — install & run the pipeline on a sample

**PowerShell**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r api\requirements.txt
python src\run_pipeline.py Sample1
```

**bash**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r api/requirements.txt
python src/run_pipeline.py Sample1
```

### Backend — start the API

**PowerShell / bash**
```bash
cd backend/api
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### Frontend

**PowerShell / bash**
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## 6. API Endpoints

All defined in `api/main.py`:

| Method | Path | Purpose | Input |
|---|---|---|---|
| GET | `/samples` | List known samples and their verification status | — |
| GET | `/output/{sample}` | Return the pre-generated final JSON for a sample | path: `sample` |
| GET | `/diff/{sample}` | Run QC diff of a sample's output vs golden | path: `sample` |
| POST | `/run/{sample}` | Run the live pipeline on a known sample | path: `sample` |
| POST | `/run-upload` | Run the live pipeline on an uploaded log | multipart `.txt` file |
| GET | `/compare/{sample}` | Compare pre-generated REF/DUT outputs for a sample | path: `sample` |
| POST | `/compare-upload` | Run the pipeline on two uploaded logs and compare them | multipart `ref_file` + `dut_file` (`.txt`) |

## 7. Frontend Usage

- **Single Log mode** (`SingleLogPanel.jsx`): upload one decoded `.txt` log,
  view parsed LTE bands, NR bands, and NR CA combo tables.
- **Compare mode** (`ComparePanel.jsx`): upload a REF and a DUT log, view the
  structured comparison between the two devices.
- **Mode switch**: `ModeTabs.jsx`.
- **Parser toggle** (`ParserToggle.jsx`): switch between the deterministic
  parser (live, default) and the LLM parser. The LLM path is currently a
  demonstration stub — it is not wired to a live backend endpoint.

## 8. Known Limitations

- **Band 41 @ SCS30 bandwidth signature**: when a bandwidth value falls
  outside the learned lookup table, it is flagged as unresolved rather than
  guessed.
- **Sample3** (dual-block UTS log): 4 keys have a pre-existing golden-data
  anomaly, and 1 key (`41,41,fsc11`) has a component-order swap edge case.
  20 of the 56 NR-CA combo keys are UTS-derived and currently have an
  undercounted row expansion (root cause diagnosed, fix not yet implemented).
- **Sample6**: a different (Keysight) log format with no braces — needs a
  separate parser, not currently implemented.
- **LLM path**: evaluated as a comparison baseline only; not connected to the
  live UI.

## 9. Project Structure

```
backend/
  api/
    main.py              # FastAPI app, endpoint definitions
    pipeline_bridge.py    # bridges API <-> src/ pipeline, no src/ modification
    requirements.txt
  src/
    segmenter.py
    extract_deterministic.py
    extract_ca_deterministic.py
    extract_lteca.py
    extract_endc.py
    extract_ie_components.py
    mapper_step6.py
    assemble.py
    run_pipeline.py
    compare_devices.py
    compare.py / compare_vs_golden.py / compare_report_html.py
    build_bw_lookup.py / bw_lookup.json
    embed_store.py / retrieve.py
    extract_llm.py / extract_llm_unitwise.py
  qc/
    run_qc.py
    validate_deterministic.py
    validate_llm.py
  data/
    reference/            # reference images (band tables)
    inputs/                # sample logs (gitignored, not included)
    expected/               # golden outputs (gitignored, not included)
    work/                    # pipeline intermediate/output files (gitignored)
  pyproject.toml
  README.md

frontend/
  src/
    App.jsx
    config.js
    components/
      ModeTabs.jsx
      ParserToggle.jsx
      SingleLogPanel.jsx
      ComparePanel.jsx
      compare/
      tables/
    utils/
      format.js
  package.json
  vite.config.js
  tailwind.config.js
```
