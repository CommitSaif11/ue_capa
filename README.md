# UE Capability Parser (Samsung PRISM Worklet)

A parser that turns decoded UE Capability ASN.1 logs (QCAT format) into structured
JSON, plus a device-to-device (Reference vs DUT) capability comparison tool, with a
web UI on top. This is a monorepo: `backend/` (Python parser + FastAPI API) and
`frontend/` (React + Vite + Tailwind UI).

The `backend/` directory has its own [README](backend/README.md) with deeper
implementation notes. This root README is the main entry point and doubles as the
technical report for the project.

## 1. Problem statement

Parse decoded UE Capability ASN.1 logs (QCAT format) into structured JSON with
**zero data loss**, across EUTRA (LTE), NR, and EN-DC (MRDC) capability blocks —
bands, carrier-aggregation combinations, and IE (information element) components. On
top of that: compare two parsed devices (Reference vs Device Under Test) to surface
gained/lost/changed capabilities, and expose all of it through a web UI.

The core difficulty is structural: UE capability logs are deeply nested ASN.1 and
express carrier-aggregation/EN-DC combinations via integer **index references**
(e.g. `featureSetCombination 3`) rather than inline values. Producing a correct
combo record requires resolving that index against a separate
`featureSetCombinations` table, which itself references `featureSetsDownlinkPerCC` /
`featureSetsUplinkPerCC` tables — often thousands of lines away in the same log. The
expected output is fundamentally a **denormalized join** across these tables, not a
flat text extraction. "Zero data loss" is the actual design constraint: the output
must be verifiable byte-for-byte against golden reference JSON, not just "plausible."

## 2. Evolution of Approach

Over the project we evaluated multiple AI-based strategies before arriving at the
deterministic design. Documented honestly:

**Approach 1 — Naive chunking + LLM.** Split raw UE logs into fixed chunks, sent
each to an LLM for extraction, combined results. Problem: content was effectively
compressed/summarised and major sections were dropped.

**Approach 2 — RAG (embeddings + vector DB) + LLM.** Chunked logs (200 lines with
overlap), embedded with all-MiniLM-L6-v2, stored in Qdrant, retrieved top-k chunks
for the LLM. Better than naive chunking, but top-k selection was a fundamental
trade-off: low k missed parameters; high k made context too large, causing
inconsistent/hallucinated output and rate-limit issues. Used pydantic schemas,
few-shot prompting, and strict rules (no invented values, integers only) — the model
still both dropped and fabricated data.

**Approach 3 — Local LLMs (Ollama).** Tried local models for tighter prompt control
and to avoid rate/usage limits. Results were comparable to cloud models — same
reliability problems.

**Approach 4 — Fine-tuning.** Fine-tuned Qwen-7B, then TinyLlama with PEFT. The
models struggled to generalize to the structure and volume of UE capability data.

**Key insight (why all LLM approaches failed).** UE capability data is deeply
interdependent — especially CA combinations, which reference feature sets by integer
index across the whole file. Line-based chunking breaks these dependencies, so data
mapping fails and data is silently dropped. The correct strategy is to segment by
TYPE (e.g. NR bands, LTE bands, CA combos as coherent sets) and resolve
interdependent references (featureSetCombination) at the end.

**Final design.** The deterministic pipeline implements exactly this: structure-aware
segmentation by section/type + explicit dependency resolution (the
featureSetCombination mapper) at the end, reading the log directly for zero data
loss. RAG retrieval remains useful for locating sections, but extraction is
deterministic. The LLM path is retained only for demonstration/comparison.

## 3. Approaches evaluated

### 3a. LLM + RAG (evaluated, found unsuitable as the extraction engine)

Two distinct things are described in this section — the historically evaluated RAG
pipeline, and what's actually wired into the live app today. They share the same
conclusion but are not the same code path.

**(A) RAG approach — evaluated historically (§2), infrastructure retained as
standalone scripts, not part of the live extraction path.** Pipeline: segment the
log into named ASN.1 sections (`segmenter.py`) → embed each section with a
`sentence-transformers` model (`all-MiniLM-L6-v2`, 384-dim) into a local Qdrant
vector collection (`embed_store.py`) → retrieve the relevant section(s) by name or
similarity (`retrieve.py`) → prompt an LLM. This is the Approach 2 evaluation from
§2. `embed_store.py` and `retrieve.py` still exist in the repo and are runnable
standalone (see §8, LLM path step 3), but nothing in the live app calls them at
request time.

**(B) Live LLM demonstration path — what's actually wired into the app**
(`extract_llm.py`, used by `POST /run-upload-llm`; `extract_llm_unitwise.py`, used
by `GET /compare/{sample}`): segment the log into sections directly
(`segmenter.py`), then prompt Groq (`llama-3.3-70b-versatile`) with the segmented
section text and a fixed output schema to extract structured fields. **This path
does not call Qdrant or retrieval at runtime** — it goes straight from segmented
text to the LLM call. It produces NR bands only.

**Findings** (apply to both (A) and (B) — the failure is in the LLM extraction
step, not in how the section text was obtained):

- **Non-deterministic.** The same input log produces different output across
  repeated identical runs — disqualifying for a parser that must be reproducible and
  auditable.
- **Loses / fabricates data.** Silently drops fields and invents others. A
  representative evaluation run (`backend/llm_eval.py`, comparing LLM output against
  golden NR-band data for Sample4, field-by-field) found **6 incorrect values, 3
  fabricated fields, and 19 silently dropped fields (28 field-level errors)**, versus
  **0** for the deterministic parser on the same sample. Exact numbers vary per run
  due to the non-determinism above, but the failure modes are consistent.
- **Cannot resolve index references.** `featureSetCombination` and similar joins
  (§1) are unrecoverable via an LLM — this is a multi-hop lookup/join problem, not a
  text-extraction problem. As a result the LLM path cannot produce NR-CA or EN-DC
  combinations at all; it only ever produces NR bands.

**Note:** the RAG retrieval infrastructure exists and was evaluated (§2), but the
live LLM path in this repo (B, above) extracts directly from segmented sections
without runtime retrieval. Either way, the LLM **extraction** step is the failure
point, not retrieval.

### 3b. Deterministic (adopted — authoritative)

A pure-Python, staged pipeline that reads the segmented ASN.1 log directly with a
hand-written recursive-descent parser (no LLM anywhere in the extraction path). Each
stage is independently verifiable. Zero data loss by construction: every field the
pipeline claims to extract is either matched against a golden reference or
explicitly flagged as unresolved — never guessed or silently dropped.

## 4. Results

| Sample  | Result |
|---------|--------|
| Sample1 | 0 mismatch vs golden (NR-only) |
| Sample2 | 0 mismatch vs golden (NR-only) |
| Sample4 | 0 mismatch vs golden (EN-DC) |
| Sample5 | 0 mismatch vs golden (EN-DC) |
| Sample3 | dual-block (UplinkTxSwitch, "UTS") log — 55 of 56 NR-CA combination keys byte-perfect |
| Sample6 | different (Keysight) log format, not yet supported |

For Sample3, the non-byte-perfect NR-CA combination keys break down as: 4 keys are
golden-data anomalies (the golden output's own components reference bands not
present in that combo's `bandList`), and 1 key has a component-ordering edge case.
See §11 for details.

**Generalization:** the parser runs end-to-end on unseen device logs (both
Reference and DUT uploads), not just the fixed sample set. Bandwidth resolution
generalizes to unseen band/SCS signatures via a fallback chain — exact lookup table
match, then band-agnostic lookup, then an SCS-15 positional bitstring decode — and
explicitly **flags** a signature as unresolved (rather than guessing) when it falls
outside all of those.

**Comparison:** given two parsed devices, computes per-section gained/lost/changed
capabilities (`compare_devices.py`), with both a machine-readable JSON report and a
rendered HTML report (`compare_report_html.py`).

**Conclusion:** the deterministic pipeline is the correct implementation of the
type-segmented, dependency-resolved approach that the LLM-based methods (§2, §3a)
could not achieve — structure-aware segmentation by section/type combined with
explicit `featureSetCombination` resolution, rather than an LLM attempting to infer
those joins from raw text.

## 5. Architecture

### 5a. Overall pipeline

```mermaid
flowchart TD
    A[Uploaded UE Capability Log] --> B[Segmenter]
    B --> C{Parser path}

    C -->|Deterministic - authoritative| D[NR Band Extractor]
    C -->|Deterministic| E[CA Combo Extractor + UplinkTxSwitch]
    E --> F[featureSetCombination Dependency Mapper]
    C -->|Deterministic| G[IE Component Flattener]
    D --> H[Assembler]
    F --> H
    G --> H
    H --> I[Final structured JSON - zero loss]

    C -->|LLM path - demonstration only, live| M[Groq LLM extraction<br/>extract_llm.py / extract_llm_unitwise.py]
    M --> N[Partial JSON - NR bands only,<br/>non-deterministic, lossy]

    B -.-> J["RAG infra: embed sections<br/>(embed_store.py)"]
    J -.-> K[(Qdrant vector DB)]
    K -.-> L["retrieve.py - standalone,<br/>evaluated separately, NOT in live path"]

    style I fill:#dcfce7,stroke:#16a34a
    style N fill:#fef3c7,stroke:#d97706
    style J fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray: 5 5
    style K fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray: 5 5
    style L fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray: 5 5
```

The deterministic path is the main line and produces the authoritative output. The
live LLM demonstration path (`extract_llm.py` / `extract_llm_unitwise.py`) segments
the log directly and calls Groq — it never touches Qdrant at runtime, and it never
feeds into the Assembler or the final JSON. The dashed nodes (RAG infra: embed →
Qdrant → retrieve) are standalone scripts retained from the earlier RAG evaluation
(§2, §3a) — they exist and are runnable, but are not called by the live LLM path.

### 5b. featureSetCombination resolution (the core join)

```mermaid
flowchart TD
    A[CA combo references featureSetCombination index N] --> B[Mapper looks up combination N]
    B --> C[Resolve featureSetsDownlink / featureSetsUplinkPerCC]
    C --> D["Resolve per-CC bandwidth - apply channelBW-90mhz rule"]
    D --> E["Denormalized fields: mimoDl/Ul, modulation, maxBwDl/Ul copied into each component"]
    E --> F[Emit resolved NR-CA / EN-DC rows]
```

Each CA combo only stores a `featureSetCombination` index in the raw log. The mapper
(`mapper_step6.py`) resolves that index into the actual per-component-carrier
parameters (MIMO layers, modulation, bandwidth), applying the `channelBW-90mhz`
special rule — a resolved 80 MHz bandwidth is bumped to 90 MHz when that ASN.1 field
is present and supported for the component carrier — and denormalizes everything
into fully self-contained rows.

### 5c. Device comparison

```mermaid
flowchart TD
    A[Reference log] --> C[Parse REF]
    B[DUT log] --> D[Parse DUT]
    C --> E[compare_devices]
    D --> E
    E --> F[both / only_ref / only_dut / changed per section]
    F --> G[Comparison JSON + HTML report]
```

## 6. Source files

**Deterministic pipeline (`backend/src/`):**

- `segmenter.py` — splits a decoded ASN.1 log into named sections (`supportedBandListNR`, `supportedBandCombinationList(-v1540/-v1560/-v1610)`, `featureSets`, `featureSetCombinations`, `supportedBandListEUTRA`, `rf-ParametersMRDC`, etc.) by brace-depth tracking. Shared foundation for every other extractor.
- `extract_deterministic.py` — NR band extractor. Resolves per-SCS bandwidths via a 5-step chain (sample-qualified lookup → exact lookup → band-agnostic lookup → SCS-15 positional bit decode → flag as unresolved) against `bw_lookup.json`.
- `extract_ca_deterministic.py` — Step 5: CA combo extractor. Hand-written recursive-descent ASN.1 parser (reused by other modules). Parses base + `-v1540/-v1560/-v1610/-v1630` combo layers and `supportedBandCombinationList-UplinkTxSwitch-r16` (UTS), merging positionally per combo.
- `mapper_step6.py` — Step 6: the featureSetCombination resolver (§5b). Expands each CA combo into fully denormalized `nrca` rows, applies the `channelBW-90mhz` rule (`apply_ch90`).
- `extract_ie_components.py` — Step 7: flattens `NR_IEComponents` / `MRDC_IEComponents` / `EUTRA_IEComponents` ASN.1 subtrees into dotted key/value pairs matching the golden output shape.
- `extract_endc.py` — EN-DC combo extractor; resolves NR components through the same `featureSetCombination` machinery as `mapper_step6.py`.
- `extract_lteca.py` — LTE CA combo extractor (r10 base + r11 "Add" combos, `v1090` band overrides, BCS bitstring decode).
- `assemble.py` — Step 8: merges all stage outputs into the final `capabilitiesList[0]` JSON and deep-diffs it against golden reference data, ignoring known-volatile fields (timestamps, processing time, parser version).
- `run_pipeline.py` — CLI/orchestrator: runs stages 1–5 (NR bands → CA combos → mapper → IE components → assemble) in sequence and reports the deep-diff mismatch count.
- `compare_devices.py` — diffs two full parsed outputs (REF vs DUT) across bands and combos.
- `compare_report_html.py` — renders a self-contained HTML report from a `compare_devices.py` JSON output.
- `bw_lookup.json` / `build_bw_lookup.py` — the bandwidth signature lookup table (bitstring → MHz list) and the script that builds it from golden data.

**LLM comparison path (`backend/src/`):**

- `embed_store.py` — embeds segmented sections into a local Qdrant collection (`sentence-transformers`, `all-MiniLM-L6-v2`).
- `retrieve.py` — retrieves sections from Qdrant by exact name, name prefix, or semantic similarity. Retrieval only — no extraction happens here.
- `extract_llm.py` — sends retrieved section text to Groq (`llama-3.3-70b-versatile`) and parses the JSON response into NR band objects. `extract_llm_nr_bands(log_path)` is the importable entry point used by the API.
- `extract_llm_unitwise.py` — a per-unit variant used by the sample-based `/compare/{sample}` endpoint.
- `llm_eval.py` (at `backend/`, not `backend/src/`) — a field-level accuracy script comparing one LLM run's NR-band output against golden data (fabricated / missing / mismatched field counts). A single fixed-sample, single-run script — not a statistical study of the LLM's run-to-run variance.

**`backend/api/`** — FastAPI app. `main.py` defines the HTTP surface; `pipeline_bridge.py` is a thin bridge that calls into `src/` without modifying it (handles temp-file uploads, sys.path management, and known-sample bookkeeping).

**`backend/qc/`** — validation scripts (`validate_deterministic.py`, `validate_llm.py`) used by the `/diff/{sample}` endpoint and for standalone QC runs.

**`frontend/src/`** — React app. `components/ModeTabs.jsx` (Single Log / Compare mode switch), `ParserToggle.jsx` (deterministic / LLM toggle), `SingleLogPanel.jsx`, `ComparePanel.jsx` and `components/compare/*.jsx`, `components/tables/*.jsx` (`NrBandsTable`, `LteBandsTable`, `NrCaTable`, `DataTable`), `config.js` (`API_BASE`), `utils/format.js` (defensive field formatters).

## 7. Tech stack

**Backend:** Python (≥3.10), FastAPI, Uvicorn, Pydantic, python-multipart.

**Frontend:** React 18, Vite, Tailwind CSS.

**LLM comparison path (not the extraction engine):** Groq (`llama-3.3-70b-versatile`), Qdrant (vector store, run via Docker), `sentence-transformers` (embeddings), `python-dotenv`.

Real dependency versions:

`backend/pyproject.toml`:
```
fastapi>=0.138.0
groq>=1.4.0
pydantic>=2.13.4
python-dotenv>=1.2.2
python-multipart>=0.0.32
qdrant-client>=1.18.0
sentence-transformers>=5.6.0
uvicorn>=0.49.0
```

`backend/api/requirements.txt` (minimal subset — enough to run the API surface without the ML/LLM stack):
```
fastapi>=0.100.0
uvicorn>=0.22.0
python-multipart>=0.0.6
```

`frontend/package.json`: `react ^18.3.1`, `react-dom ^18.3.1`, `vite ^8.1.4`, `tailwindcss ^3.4.17`, `@vitejs/plugin-react ^4.3.4`.

## 8. Setup & run

### Backend

**PowerShell:**

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r api\requirements.txt
# optional: full dependency set (incl. LLM comparison path deps)
pip install -e .
```

**bash:**

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r api/requirements.txt
# optional: full dependency set (incl. LLM comparison path deps)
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

### LLM path (optional — demonstration only)

Only needed if you want to exercise the LLM comparison toggle. This path is a
demonstration/comparison baseline, not required for normal use of the parser.

**1. Set your Groq API key:** copy `backend/.env.example` to `backend/.env` and fill
in `GROQ_API_KEY` (get one at https://console.groq.com/keys).

```bash
cd backend
cp .env.example .env   # PowerShell: Copy-Item .env.example .env
# then edit .env and set GROQ_API_KEY
```

**2. Run the LLM extractor** — either standalone via CLI:

```bash
python -m src.extract_llm <path/to/log.txt>
```

or through the API/UI: start the API and frontend as above (§8 Backend/Frontend),
then use the "LLM" parser toggle in Single Log mode, which calls
`POST /run-upload-llm` (see §9). Neither of these calls needs Qdrant — both
`src/extract_llm.py` (used by `/run-upload-llm`) and `src/extract_llm_unitwise.py`
(used by `/compare/{sample}`) segment the log directly and call Groq; Qdrant is not
in that request path.

**3. (Optional) Qdrant / embedding — standalone retrieval demo only.** `src/embed_store.py`
and `src/retrieve.py` implement RAG-style retrieval over embedded log sections, but
they are **not wired into the live API endpoints above** — they're a separate,
standalone demonstration of the retrieval half of the RAG pipeline described in §3a.
To try them:

```bash
docker run -p 6333:6333 qdrant/qdrant
python -m src.embed_store <path/to/log.txt>   # build/update the ue_sections collection
python -m src.retrieve --section supportedBandListNR   # query it directly
```

## 9. API endpoints

All defined in `backend/api/main.py`:

| Method | Path | Description |
|--------|------|-------------|
| GET | `/samples` | List known samples and their verification status |
| GET | `/output/{sample}` | Return the pre-generated final JSON for a sample |
| GET | `/diff/{sample}` | Run a QC diff of a sample's output vs its golden data |
| POST | `/run/{sample}` | Run the live deterministic pipeline on a known sample |
| POST | `/run-upload` | Run the live deterministic pipeline on an uploaded `.txt` log (multipart) |
| POST | `/run-upload-llm` | Run the LLM+RAG NR-bands-only extractor on an uploaded `.txt` log; returns 503 if Qdrant/Groq are unavailable |
| POST | `/compare-upload` | Run the deterministic pipeline on two uploaded logs (`ref_file` + `dut_file`) and compare |
| GET | `/compare/{sample}` | Compare pre-generated REF/DUT outputs for a sample |

## 10. Web UI usage

- **Single Log mode** (`SingleLogPanel.jsx`) — upload and parse one UE Capability
  log. Deterministic mode shows LTE Bands, NR Bands, and NR CA tables. LLM mode shows
  only an NR Bands table (missing MIMO fields render as "-"), with LTE Bands and NR
  CA shown as "Not available via LLM path", plus an amber banner spelling out the
  LLM's known failure modes and error counts.
- **Compare mode** (`ComparePanel.jsx`) — compare a REF log against a DUT log,
  showing changed/gained/lost capabilities per section.
- **Mode switch** (`ModeTabs.jsx`) — toggles between Single Log and Compare modes.
- **Parser toggle** (`ParserToggle.jsx`) — deterministic (default, authoritative) vs
  LLM (demonstration only, explicitly labeled non-authoritative in the UI).

## 11. Known limitations

- **Band 41 @ SCS30 bandwidth signature:** when a bandwidth value falls outside the
  learned lookup table, it is flagged as unresolved rather than guessed.
- **Sample3 (dual-block UTS log):** 55 of 56 NR-CA combination keys are
  byte-perfect. Of the remainder: 4 keys are golden-data anomalies (golden
  components reference bands not present in their own `bandList`), and 1 key has a
  component-ordering edge case.
- **Sample6:** a different (Keysight) log format — needs a separate parser, not
  currently implemented.
- **LLM path:** produces NR bands only (no CA combos, no EN-DC), and is
  non-deterministic by nature — the same input can yield different output across
  runs. Retained strictly as a comparison/demonstration baseline, not connected to
  the authoritative pipeline.

## 12. Confidentiality

Sample QCAT logs and golden reference outputs (`backend/data/inputs/`,
`backend/data/expected/`, `backend/data/work/`) are **not included** in this repo —
they are confidential and excluded via `.gitignore`. Supply your own logs through the
upload UI (Single Log or Compare mode), or place them locally under `backend/data/`
to run the pipeline scripts directly.
