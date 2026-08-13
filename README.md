# UE Capability Parser (Samsung PRISM Worklet)

A parser that turns decoded UE Capability ASN.1 logs (QCAT format) into structured
JSON, plus a device-to-device (Reference vs DUT) capability comparison tool, with a
web UI on top. This is a monorepo: `backend/` (Python parser + FastAPI API) and
`frontend/` (React + Vite + Tailwind UI).

The `backend/` directory has its own [README](backend/README.md) with deeper
implementation notes. This root README is the main entry point and doubles as the
technical report for the project.

## Where to find the LLM code

The LLM path is not confined to one folder — it touches extraction, API,
QC, and frontend. Full explanation in §3a; this is just the map:

| Location | What's there |
|---|---|
| `backend/src/llm/` | The actual extractors: `extract_llm.py` (single-shot), `extract_llm_unitwise.py` (hardened per-band, §3a), `schemas.py` (pydantic validation), `context.py` (GLOBAL CONTEXT/SESSION STATE), `embed_store.py`/`retrieve.py` (Qdrant RAG) |
| `backend/api/main.py` | `POST /run-upload-llm`, `GET /compare/{sample}` — the two HTTP endpoints that call into `src/llm/` |
| `backend/api/pipeline_bridge.py` | `run_llm_on_upload()`, `get_compare()` — the glue between the API and `src/llm/`, incl. `sys.path` setup |
| `backend/src/core/compare_vs_golden.py` | Scores the LLM extractor against golden data field-by-field — source of the accuracy tables in §3a |
| `backend/qc/llm/validate_llm.py` + `backend/qc/run_qc.py` | Batch QC mode for the LLM path (`--mode b`) |
| `backend/.env` / `.env.example` | `GROQ_API_KEY`, `GROQ_MODEL` — LLM path config |
| `frontend/src/components/ParserToggle.jsx` | The deterministic/LLM switch in the UI |
| `frontend/src/components/SingleLogPanel.jsx`, `ComparePanel.jsx` | Where the toggle is consumed — Single Log mode calls the live LLM endpoint, Compare mode shows a stub (§3a) |
| `other_AI_methods_tried/` | Earlier, since-abandoned LLM approaches (RAG backend, chunking, fine-tuning) — historical, not part of the live app; see [Evolution of Approach](#2-evolution-of-approach) |

### LLM path flowchart

The two live LLM entry points, what each calls, and where the RAG infra fits in
(optional/best-effort, dashed). Full narrative in §3a; source files in §6.

```mermaid
flowchart TD
    U["Uploaded .txt log"] --> SEG["segmenter.py<br/>split into named ASN.1 sections"]

    SEG --> EP1["POST /run-upload-llm"]
    SEG --> EP2["GET /compare/sample<br/>compare_vs_golden.py"]

    EP1 --> SS["extract_llm.py<br/>single-shot: whole supportedBandListNR<br/>section in one prompt"]
    EP2 --> UW["extract_llm_unitwise.py<br/>per-band: one prompt per band block"]

    UW --> CTX["context.py<br/>GLOBAL CONTEXT + SESSION STATE"]
    CTX -.best-effort.-> RET["retrieve.py"]
    RET -.-> QD[("Qdrant vector DB<br/>ue_sections collection")]
    QD -.-> EMB["embed_store.py<br/>all-MiniLM-L6-v2 embeddings"]
    EMB -.-> SEG

    SS --> GROQ1["Groq API<br/>GROQ_MODEL"]
    UW --> GROQ2["Groq API<br/>GROQ_MODEL"]

    GROQ1 --> PARSE1["Parse JSON response"]
    GROQ2 --> VAL["schemas.py<br/>strict pydantic validation, extra=forbid"]

    VAL -->|pass| ACC["Accept band block"]
    VAL -->|fail| REJ["Drop response in full<br/>no partial merge"]

    PARSE1 --> OUT1["NR bands JSON<br/>non-deterministic, NR-only,<br/>no CA / EN-DC"]
    ACC --> OUT2["NR bands JSON<br/>same limitations, hardened<br/>via honesty rule + context"]

    style OUT1 fill:#fef3c7,stroke:#d97706
    style OUT2 fill:#fef3c7,stroke:#d97706
    style REJ fill:#fee2e2,stroke:#dc2626
    style QD fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray: 5 5
    style RET fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray: 5 5
    style EMB fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray: 5 5
```

`extract_llm.py` (`/run-upload-llm`) never touches Qdrant. `extract_llm_unitwise.py`
(`/compare/{sample}`) attempts Qdrant retrieval best-effort for GLOBAL CONTEXT only —
it degrades to no context, not failure, if Qdrant is unavailable. Neither path ever
resolves `featureSetCombination` references, so neither can produce CA combos or
EN-DC data — see §3a "Cannot resolve index references."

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
(`backend/src/llm/extract_llm.py`, single-shot whole-section extraction, used by
`POST /run-upload-llm`; `backend/src/llm/extract_llm_unitwise.py`, per-band
extraction with hardening described below, used by `GET /compare/{sample}` and
`compare_vs_golden.py`): segment the log into sections directly
(`segmenter.py`), then prompt Groq with the segmented section text and a fixed
output schema to extract structured fields. **This path does not call Qdrant or
retrieval at runtime for its actual band values** — retrieval only feeds an
optional situational-awareness context block (below). It produces NR bands only.

**Prompt hardening applied to the per-band path
(`extract_llm_unitwise.py`).** Rather than one prompt for the whole
`supportedBandListNR` section, each band block is sent as its own request, and
the prompt encodes the specific failure modes found below as explicit rules:
an **honesty rule** (emit `null` for an uncertain value rather than a
plausible-looking guess — a wrong number scores as a mismatch, a declined
value merely as missing), a **verbatim lookup table** for the one bitstring
decode that has a fixed general rule (SCS-15 channelBWs) instead of asking
the model to derive it, and an explicit instruction that SCS-30/60/120/240
bitstrings have **no general rule** and must not be guessed by analogy to
SCS-15. The model's JSON response is then validated against a strict
`pydantic` schema (`backend/src/llm/schemas.py`, `extra="forbid"` plus typed
field/model validators) **before being accepted at all** — a response that
fails validation is dropped in full, not partially merged in, so an
inconsistent response is visibly absent rather than a silent partial match.
Two context layers are fed into every prompt
(`backend/src/llm/context.py`): a GLOBAL CONTEXT block of facts about the
whole capability message (pulled once via the Qdrant/RAG infra in (A), so an
isolated band block doesn't look like the entire file to the model — degrades
to empty string if Qdrant is unavailable, verified directly), and a SESSION
STATE recap of bands already extracted earlier in the same run, for
cross-band consistency checking.

**Findings** (apply to both (A) and (B) — the failure is in the LLM extraction
step, not in how the section text was obtained):

- **Non-deterministic.** The same input log produces different output across
  repeated identical runs — disqualifying for a parser that must be reproducible
  and auditable. Reconfirmed directly against the hardened per-band path,
  same model, same sample, `temperature=0`, no other changes: one run had 2 of
  8 band blocks rejected outright by the pydantic schema (bandwidth values
  returned as strings like `"40MHz"` instead of integers, `null` inside a
  non-nullable list), the other run had all 8 blocks pass validation cleanly.
- **Loses / fabricates data, mitigated but not eliminated by hardening.** An
  early evaluation run (`llm_eval.py`, a since-removed field-level scoring
  script superseded by `src/core/compare_vs_golden.py` below, comparing LLM
  output against golden NR-band data for Sample4, field-by-field,
  pre-hardening) found **6
  incorrect values, 3 fabricated fields, and 19 silently dropped fields (28
  field-level errors)**, versus **0** for the deterministic parser on the same
  sample. The current hardened per-band path (`compare_vs_golden.py`, Sample4,
  full field-level comparison) scores as follows — re-verified 2026-08-13:

  | Model | Match | Mismatch | Missing | Extra | Accuracy |
  |---|---|---|---|---|---|
  | `llama-3.3-70b-versatile` | 157 | 15 | 72 | 66 | 64.3% |
  | `openai/gpt-oss-120b` (current default) | 88 | 3 | 153 | 10 | 36.1% |

  Switching the default model lowered field-level mismatches (wrong-value
  errors) from 15 to 3, but also made the model decline far more values it
  wasn't confident about — which the honesty rule asks for, and the strict
  scorer counts as "missing" rather than credit, so raw accuracy dropped even
  as the more dangerous error type (silent wrong values) shrank. Exact numbers
  still vary run to run per the non-determinism finding above, but the
  direction (mismatch-mitigated, not eliminated) is consistent.
- **Cannot resolve index references.** `featureSetCombination` and similar joins
  (§1) are unrecoverable via an LLM — this is a multi-hop lookup/join problem, not a
  text-extraction problem. As a result the LLM path cannot produce NR-CA or EN-DC
  combinations at all; it only ever produces NR bands.

**Note:** the RAG retrieval infrastructure exists and was evaluated (§2), and is
now also used (best-effort, optional) to build the GLOBAL CONTEXT block above —
but the LLM **extraction** step itself remains the failure point, not retrieval.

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

LLM extraction accuracy against this same golden data is tracked separately —
see the results table and non-determinism findings in §3a, since the LLM path
is evaluated-and-rejected as the extraction engine, not part of this
deterministic result set.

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
live LLM demonstration path (`src/llm/extract_llm.py` / `extract_llm_unitwise.py`)
segments the log directly and calls Groq — neither ever feeds into the Assembler
or the final JSON. `extract_llm.py` (the single-shot path, `/run-upload-llm`)
never touches Qdrant. `extract_llm_unitwise.py` (the hardened per-band path,
`/compare/{sample}`, §3a) *does* call into the RAG infra (embed → Qdrant →
retrieve, dashed nodes) best-effort, to build its GLOBAL CONTEXT block — but
degrades to no context rather than failing if Qdrant is unavailable, so it's
still optional infrastructure, not a hard dependency of extraction.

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

`backend/src/` is split into three packages by concern: `core/`
(orchestration/assembly/comparison), `deterministic/` (the authoritative
extraction engine, no LLM anywhere in it), and `llm/` (the Groq comparison
baseline).

**`backend/src/core/`:**

- `segmenter.py` — splits a decoded ASN.1 log into named sections (`supportedBandListNR`, `supportedBandCombinationList(-v1540/-v1560/-v1610)`, `featureSets`, `featureSetCombinations`, `supportedBandListEUTRA`, `rf-ParametersMRDC`, etc.) by brace-depth tracking. Shared foundation for every other extractor (both deterministic and LLM paths).
- `run_pipeline.py` — CLI/orchestrator: runs stages 1–5 (NR bands → CA combos → mapper → IE components → assemble) in sequence and reports the deep-diff mismatch count.
- `assemble.py` — Step 8: merges all stage outputs into the final `capabilitiesList[0]` JSON and deep-diffs it against golden reference data, ignoring known-volatile fields (timestamps, processing time, parser version).
- `compare_devices.py` — diffs two full parsed outputs (REF vs DUT) across bands and combos.
- `compare_report_html.py` — renders a self-contained HTML report from a `compare_devices.py` JSON output.
- `compare_vs_golden.py` — field-level accuracy scorer for both the deterministic and LLM-unitwise extractors against golden data; produces the LLM accuracy tables in §4.
- `export_excel.py` — Excel export for comparison reports.

**`backend/src/deterministic/`:**

- `extract_deterministic.py` — NR band extractor. Resolves per-SCS bandwidths via a 5-step chain (sample-qualified lookup → exact lookup → band-agnostic lookup → SCS-15 positional bit decode → flag as unresolved) against `bw_lookup.json`.
- `extract_ca_deterministic.py` — Step 5: CA combo extractor. Hand-written recursive-descent ASN.1 parser (reused by other modules). Parses base + `-v1540/-v1560/-v1610/-v1630` combo layers and `supportedBandCombinationList-UplinkTxSwitch-r16` (UTS), merging positionally per combo.
- `mapper_step6.py` — Step 6: the featureSetCombination resolver (§5b). Expands each CA combo into fully denormalized `nrca` rows, applies the `channelBW-90mhz` rule (`apply_ch90`).
- `extract_ie_components.py` — Step 7: flattens `NR_IEComponents` / `MRDC_IEComponents` / `EUTRA_IEComponents` ASN.1 subtrees into dotted key/value pairs matching the golden output shape.
- `extract_endc.py` — EN-DC combo extractor; resolves NR components through the same `featureSetCombination` machinery as `mapper_step6.py`.
- `extract_lteca.py` — LTE CA combo extractor (r10 base + r11 "Add" combos, `v1090` band overrides, BCS bitstring decode).
- `bw_lookup.json` / `build_bw_lookup.py` — the bandwidth signature lookup table (bitstring → MHz list) and the script that builds it from golden data.

**`backend/src/llm/`** (comparison baseline, see §3a for how the prompt/schema/context work):

- `embed_store.py` — embeds segmented sections into a local Qdrant collection (`sentence-transformers`, `all-MiniLM-L6-v2`).
- `retrieve.py` — retrieves sections from Qdrant by exact name, name prefix, or semantic similarity. Retrieval only — no extraction happens here; it feeds the GLOBAL CONTEXT block in `context.py`.
- `extract_llm.py` — single-shot extractor: sends a whole segmented section to Groq and parses the JSON response into NR band objects. `extract_llm_nr_bands(log_path)` is the importable entry point used by `POST /run-upload-llm`.
- `extract_llm_unitwise.py` — the hardened per-band extractor (§3a): splits the section into individual band blocks, sends each with GLOBAL CONTEXT + SESSION STATE, validates the response against `schemas.py` before accepting it. Used by `GET /compare/{sample}` and `compare_vs_golden.py`.
- `schemas.py` — the strict pydantic output schema (`extra="forbid"`, typed field/model validators) every LLM response is validated against.
- `context.py` — GLOBAL CONTEXT (RAG-backed situational facts) and SESSION STATE (running recap of bands extracted so far, persisted per source file) helpers fed into every prompt.

**`backend/api/`** — FastAPI app. `main.py` defines the HTTP surface; `pipeline_bridge.py` is a thin bridge that calls into `src/` without modifying it (handles temp-file uploads, sys.path management, and known-sample bookkeeping).

**`backend/qc/`** — validation scripts (`qc/deterministic/validate_deterministic.py`, `qc/llm/validate_llm.py`) used by the `/diff/{sample}` endpoint and for standalone QC runs.

**`frontend/src/`** — React app. `components/ModeTabs.jsx` (Single Log / Compare mode switch), `ParserToggle.jsx` (deterministic / LLM toggle), `SingleLogPanel.jsx`, `ComparePanel.jsx` and `components/compare/*.jsx`, `components/tables/*.jsx` (`NrBandsTable`, `LteBandsTable`, `NrCaTable`, `DataTable`), `config.js` (`API_BASE`), `utils/format.js` (defensive field formatters).

## 7. Tech stack

**Backend:** Python (≥3.10), FastAPI, Uvicorn, Pydantic, python-multipart.

**Frontend:** React 18, Vite, Tailwind CSS.

**LLM comparison path (not the extraction engine):** Groq (`openai/gpt-oss-120b` default, configurable via `GROQ_MODEL`; evaluated against `llama-3.3-70b-versatile` in §4), Qdrant (vector store, run via Docker, optional — degrades gracefully if unavailable), `sentence-transformers` (embeddings), `python-dotenv`.

Real dependency versions:

`backend/pyproject.toml` (full set, `uv sync` or `pip install -e .`):
```
fastapi>=0.138.0
groq>=1.4.0
openpyxl>=3.1.5
pydantic>=2.13.4
python-dotenv>=1.2.2
python-multipart>=0.0.32
qdrant-client>=1.18.0
sentence-transformers>=5.6.0
uvicorn>=0.49.0
```

`backend/api/requirements.txt` (minimal subset — deterministic pipeline + Excel
export, no LLM/ML stack; enough to run the API surface without the LLM path):
```
fastapi>=0.100.0
uvicorn>=0.22.0
python-multipart>=0.0.6
openpyxl>=3.1.5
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
python -m src.core.run_pipeline <SampleName>
```

Alternatively, this project's lockfile (`backend/uv.lock`) is maintained with
[uv](https://docs.astral.sh/uv/); if you have `uv` installed, `cd backend && uv sync`
installs the exact locked full dependency set (incl. LLM path) into `.venv` in
one step, as a substitute for the `pip install` lines above.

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
python -m src.llm.extract_llm <path/to/log.txt>              # single-shot
python -m src.llm.extract_llm_unitwise <path/to/log.txt>      # hardened per-band (§3a)
```

or through the API/UI: start the API and frontend as above (§8 Backend/Frontend),
then use the "LLM" parser toggle in Single Log mode, which calls
`POST /run-upload-llm` (see §9). **Qdrant is optional for both call paths, not
required:** `src/llm/extract_llm.py` (used by `/run-upload-llm`) never touches
Qdrant at all — it segments the log and calls Groq directly.
`src/llm/extract_llm_unitwise.py` (used by `/compare/{sample}` and
`compare_vs_golden.py`) *does* attempt Qdrant retrieval for its GLOBAL CONTEXT
block (§3a), but best-effort — if Qdrant isn't running it logs a skip message
and continues with no context, rather than failing. Verified directly: both
paths were run end-to-end with Qdrant down and produced valid extracted output.

**3. (Optional) Qdrant / embedding — powers GLOBAL CONTEXT, degrades gracefully
without it.** `src/llm/embed_store.py` and `src/llm/retrieve.py` implement
RAG-style retrieval over embedded log sections. Historically this was evaluated
as the primary retrieval mechanism (§3a, Approach (A)); it's now also called
best-effort from `src/llm/context.py` to build the GLOBAL CONTEXT block fed into
the per-band prompt. To run it standalone or to enable GLOBAL CONTEXT for the
live per-band path:

```bash
docker run -p 6333:6333 qdrant/qdrant
python -m src.llm.embed_store <path/to/log.txt>   # build/update the ue_sections collection
python -m src.llm.retrieve --section supportedBandListNR   # query it directly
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
