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
| Sample3 | dual-block (UTS) log — 55/56 NR-CA combo keys byte-perfect; see [Known Limitations](#9-known-limitations) |
| Sample6 | different (Keysight) log format, not yet supported |

An LLM-based extraction approach (Groq) was also evaluated as a comparison
baseline against the deterministic extractor — see the LLM extractor files
under `src/llm/` (`extract_llm.py`, `extract_llm_unitwise.py`). The
single-file extraction path is wired to the UI (Single Log mode's LLM parser
toggle, `/run-upload-llm`); the two-file REF-vs-DUT comparison path is not
implemented for the LLM extractor (Compare mode's LLM toggle shows an
explanatory stub — see [Known Limitations](#9-known-limitations)).

**Recorded LLM runs** (`src/llm/extract_llm_unitwise.py`, per-band extraction
with RAG global context + session state + strict pydantic validation, via
`compare_vs_golden.py`), for Sample4 against the same golden `output.json` the
deterministic parser matches with 0 mismatches (see table above):

| Sample | Model | Match | Mismatch | Missing | Extra | Accuracy |
|---|---|---|---|---|---|---|
| Sample4 | `llama-3.3-70b-versatile` | 157 | 15 | 72 | 66 | 64.3% |
| Sample4 | `openai/gpt-oss-120b` (current default) | 88 | 3 | 153 | 10 | 36.1% |

Both rows re-verified 2026-08-13. Switching the default model to
`openai/gpt-oss-120b` (see `GROQ_MODEL` in `.env`) lowered field-level
mismatches (15 â†’ 3) but also made the model decline far more values it
wasn't confident about (returned `null`/omitted), which the strict scorer
counts as "missing" rather than credit — hence the lower raw accuracy despite
fewer outright wrong answers. The "Missing"/"Extra" counts on both rows are
dominated by SCS-30/60 channel-bandwidth values the model correctly declined
to guess (per the prompt's honesty rule — see
[Known Limitations](#9-known-limitations)) rather than fabricated wrong
numbers, so "Mismatch" is the more meaningful error signal.

**Run-to-run non-determinism, observed directly:** running the same model
(`openai/gpt-oss-120b`, `temperature=0`) against the same Sample4 input twice
in a row produced different results — one run had 2 of 8 band blocks
rejected outright by the pydantic schema (the model returned bandwidth
values as strings like `"40MHz"` instead of integers, and `null` inside a
list typed as non-nullable), the other run had all 8 blocks pass validation
cleanly. This is expected LLM behavior, not a schema/prompt bug — see
[How the LLM path works](#3-how-the-llm-path-works) below for why the
extractor is designed to drop rather than partially-accept a bad response.

## 3. How the LLM Path Works

The LLM path (`src/llm/`) is a from-scratch prompt-engineering exercise, not a
wrapper around the deterministic parser. It exists to answer "how close can a
general-purpose LLM get to the deterministic parser's output, with reasonable
effort put into the prompt?" — the answer, per §2, is "closer than naive
prompting, but still not authoritative." Three files implement it:

**1. Per-unit extraction, not whole-file (`extract_llm_unitwise.py`).** The
`supportedBandListNR` section is split into individual band blocks
(`_split_band_blocks`, brace-depth tracking) and each block is sent to Groq as
its own request. This is the single biggest accuracy lever: an early
whole-file-in-one-prompt approach (§2 root README, Approach 1/2) lost data to
context-window pressure and cross-band confusion; one band per request removes
that failure mode entirely, at the cost of one API round-trip per band
(`time.sleep(1)` between calls for Groq free-tier rate limits).

**2. Prompt hardening.** `PROMPT_TEMPLATE` in `extract_llm_unitwise.py`
encodes rules learned from the earlier RAG evaluation's failure modes (root
README §2/§3a) as explicit, checkable instructions rather than hoping the
model infers them:
- **Explicit schema in the prompt**, restated as "your output is validated
  immediately after — any extra field is rejected outright" so the model
  knows non-compliance has a concrete consequence, not just a style
  preference.
- **An honesty rule over a completeness rule**: the model is told to emit
  `null` for a value it isn't certain of rather than a plausible-looking
  guess, because a wrong number is scored as a mismatch (bad) while a
  declined value is scored as merely missing (better, and visible in the
  accuracy table in §2 as the "Missing" column).
- **A fixed lookup table given verbatim** for the one case that does have a
  general rule (SCS-15 channelBWs bitstring -> MHz position mapping) instead
  of asking the model to derive or recall it — removes an entire class of
  arithmetic/memory errors for that one field.
- **An explicit "no general rule exists" instruction** for SCS-30/60/120/240
  bitstrings (they're band-specific per 3GPP 38.101-1, unlike SCS-15) so the
  model doesn't pattern-match the SCS-15 rule onto them by analogy — this is
  the single largest source of the "Missing" count in §2's table, and it is
  the model behaving correctly per the prompt, not a defect.
- **Business-logic rules stated as rules, not left implicit**: e.g.
  `maxUplinkDutyCycle` is only valid when `powerClass` is `pc2`, and defaults
  to `50` if the field is pc2 but the source block doesn't state it
  (matching the deterministic parser's own handling of the 3GPP default).

**3. Strict pydantic validation (`schemas.py`).** The model's raw JSON
response is parsed and validated against `NrBandExtraction` before it is
accepted at all:
- `ConfigDict(extra="forbid")` on every nested model rejects any field the
  model invents that isn't in the schema — the prompt's "any extra field is
  rejected" claim is actually enforced, not just stated.
- Field-level validators reject out-of-range values the prompt asked for but
  didn't type-check textually (`scs` must be one of 15/30/60/120/240,
  `powerClass` must match `pc[0-9]`, `modulationDl/Ul.value` must be
  `qam64`/`qam256`).
- A `model_validator` re-checks the `maxUplinkDutyCycle`-requires-`pc2` rule
  in code, independent of whether the model actually followed the prompt's
  instruction — catches the case where the model states the rule back
  correctly in reasoning but violates it in the JSON.
- **A response that fails validation is dropped in full, not partially
  accepted.** This is deliberate: a band that's half-right and silently
  merged in is worse than a band that's visibly absent, because the former
  looks like a false negative for QC and the latter is honest about what
  wasn't extracted. It's also the direct explanation for the non-determinism
  behavior documented in §2 — a run where the model drifts off-schema for a
  band loses that band outright rather than degrading gracefully.

**4. Context fed into every prompt (`context.py`).** Two layers, both
optional/best-effort so the extractor never hard-fails on their absence:
- **GLOBAL CONTEXT** — facts about the capability message as a whole
  (`accessStratumRelease`, total declared NR band count), pulled once via RAG
  retrieval against a local Qdrant collection (embedding via
  `sentence-transformers`, same infra as the historically-evaluated RAG path,
  root README §3a) plus light regex extraction on the retrieved section. Its
  purpose is narrow: without it, an isolated band block looks like the entire
  file to the model, with no sense of what release or how many peer bands
  exist. If Qdrant isn't running (verified directly — see below), this
  degrades to an empty string and extraction proceeds unaffected; it is
  observability, not a data source the extractor depends on for its actual
  band-level values.
- **SESSION STATE** — a running recap of bands already extracted earlier in
  the same run (last 5, `session_state_text`), appended to every subsequent
  prompt so the model isn't memoryless between blocks. The prompt explicitly
  tells the model this is "for consistency checking only, do not copy their
  values" — it's meant to catch the model contradicting itself across bands,
  not to let it interpolate values for the current band from a neighbor.
  State is also persisted to disk per source file
  (`data/work/llm_session_state/`) so it survives across separate calls to
  the extractor for the same upload (e.g. a retry, or a second API request
  against the same sample) rather than resetting every time.

**Verified end-to-end, 2026-08-13:** both the direct CLI path
(`python -m src.llm.extract_llm_unitwise <file>`) and the live API path
(`POST /run-upload-llm` -> `pipeline_bridge.run_llm_on_upload` ->
`src/llm/extract_llm.py`) were run against a real sample log with Qdrant
*not* running. Both completed successfully: the context layer logged
"embed skipped" / "retrieval skipped" (`[WinError 10061] ... connection
refused`) and degraded to no global context as designed, while band
extraction itself proceeded and returned valid, schema-passing output for
all 8 NR bands in the test sample. This confirms the "RAG context is
optional infrastructure, not a hard dependency" design claim actually holds
at runtime, not just in the code comments.

## 4. Architecture / Flow

Pipeline stages, run in order by `src/core/run_pipeline.py`. `src/` is split
into three packages by concern: `src/core/` (orchestration, assembly,
comparison — imports from the other two), `src/deterministic/` (the
authoritative extraction engine, no LLM anywhere in it), and `src/llm/` (the
Groq-based comparison baseline, §3 above):

```
raw QCAT log
   -> segment (split into EUTRA / NR / MRDC sections)
   -> deterministic extraction (bands, CA combos, IE components)
   -> dependency mapping (resolve featureSetCombination indices)
   -> assemble (merge everything into final JSON)
   -> final JSON (+ optional diff vs golden)
```

**`src/core/` — orchestration & comparison:**
- `segmenter.py` — splits a raw decoded log into its EUTRA / NR / MRDC
  capability sections (pure text, no ASN.1 library). Shared by both the
  deterministic and LLM paths.
- `run_pipeline.py` — CLI entry point that runs all deterministic stages for
  one sample.
- `assemble.py` — combines all extractor outputs (nrBands, nrca, lteBands,
  lteca, endc, ueCapFilters, ratCapabilities, IE components, metadata) into
  the final per-sample JSON, and runs a deep diff against golden output when
  available.
- `compare_devices.py` — compares two already-parsed outputs (REF vs DUT) and
  produces a structured comparison report.
- `compare.py` / `compare_vs_golden.py` / `compare_report_html.py` — QC/scoring
  helpers that diff a parser's output against golden data (the LLM accuracy
  table in §2 is produced by `compare_vs_golden.py`).
- `export_excel.py` — Excel export for comparison reports.

**`src/deterministic/` — the authoritative extraction engine:**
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
- `build_bw_lookup.py` / `bw_lookup.json` — band/SCS -> bandwidth lookup table
  used by the NR bandwidth resolution logic.
- `band_utils.py` — shared band-parsing helpers.

**`src/llm/` — the Groq-based comparison baseline (see §3):**
- `extract_llm.py` — single-shot whole-section extractor, used by
  `/run-upload-llm`.
- `extract_llm_unitwise.py` — per-band extractor with context/session state
  and strict validation, used by `/compare/{sample}` and
  `compare_vs_golden.py`.
- `schemas.py` — the strict pydantic output schema (§3).
- `context.py` — GLOBAL CONTEXT / SESSION STATE helpers (§3).
- `embed_store.py` / `retrieve.py` — segment-level embedding + retrieval
  (Qdrant-backed RAG) feeding GLOBAL CONTEXT; optional, degrades gracefully
  if Qdrant is unavailable (verified in §3).

`qc/` — `run_qc.py`, `qc/deterministic/validate_deterministic.py`,
`qc/llm/validate_llm.py`: batch QC scripts that run the pipeline across all
samples and score against golden output.

## 5. Tech Stack

**Backend**
- Python 3.10+
- FastAPI (`api/main.py`) — HTTP API
- Uvicorn — ASGI server
- Pydantic, python-dotenv, python-multipart
- openpyxl — Excel export (`src/core/export_excel.py`)
- Groq — LLM comparison extractor only (§3)
- Qdrant client + sentence-transformers — optional RAG retrieval, feeds the
  LLM path's GLOBAL CONTEXT (§3) and standalone QC; not used by the
  deterministic path

Real dependency lists:
- `pyproject.toml` (full set — `uv sync` or `pip install -e .`): `fastapi`,
  `groq`, `openpyxl`, `pydantic`, `python-dotenv`, `python-multipart`,
  `qdrant-client`, `sentence-transformers`, `uvicorn`
- `api/requirements.txt` (minimal — deterministic path + Excel export only,
  no LLM/ML stack): `fastapi`, `uvicorn`, `python-multipart`, `openpyxl`

**Frontend** (`frontend/package.json`)
- React 18, React DOM
- Vite 8 (dev server / build)
- Tailwind CSS 3, PostCSS, Autoprefixer
- `@vitejs/plugin-react`

## 6. Setup & Run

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
python -m src.core.run_pipeline Sample1
```

**bash**
```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r api/requirements.txt
python -m src.core.run_pipeline Sample1
```

### Backend — start the API

**PowerShell / bash**
```bash
cd backend/api
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### Backend — LLM path setup (optional, only needed for §3)

The steps above install `api/requirements.txt` (deterministic path only) and
are enough to run the API and Single Log / Compare mode with the
**deterministic** parser toggle. The **LLM** parser toggle additionally needs
Groq (+ optionally Qdrant). None of this is required for normal use of the
parser — it's the comparison/demonstration baseline described in §3.

**1. Install the full dependency set** (adds `groq`, `qdrant-client`,
`sentence-transformers` on top of the minimal set above). This repo's
`uv.lock` is the source of truth for exact pinned versions; either of these
works from `backend/`:
```bash
uv sync                # if you have uv (https://docs.astral.sh/uv/) — fastest, uses the lockfile
# — or —
pip install -e .        # plain pip, resolves from pyproject.toml directly
```

**2. Set your Groq API key** — copy `.env.example` to `.env` and fill in
`GROQ_API_KEY` (get one at https://console.groq.com/keys):
```bash
cp .env.example .env   # PowerShell: Copy-Item .env.example .env
# then edit .env and set GROQ_API_KEY
```
`.env` also controls `GROQ_MODEL` (defaults to `openai/gpt-oss-120b` if
unset — see the accuracy comparison in §2).

**3. (Optional) Start Qdrant.** Only needed for the per-band LLM path's
GLOBAL CONTEXT (§3) — without it, that path just logs a skip message and
proceeds with no context (verified in §3); the single-shot LLM path
(`/run-upload-llm`) never touches Qdrant regardless. Requires Docker:
```bash
docker run -p 6333:6333 qdrant/qdrant
```
This runs Qdrant in the foreground on `localhost:6333` (the default the code
expects — no config needed on the Python side); leave it running in its own
terminal while you use the LLM path. Add `-d` to run it detached, or
`-v qdrant_storage:/qdrant/storage` to persist data across restarts if you
want the embedded collection to survive a container restart (not required —
`embed_file` re-embeds idempotently on each LLM call).

**4. Run the LLM extractor:**
```bash
python -m src.llm.extract_llm <path/to/log.txt>              # single-shot, whole section
python -m src.llm.extract_llm_unitwise <path/to/log.txt>      # hardened per-band (§3)
```
or through the API/UI — start the API and frontend as usual, then use the
"LLM" toggle in Single Log mode (calls `POST /run-upload-llm`, §7).

**5. (Optional) Drive the embedding/retrieval scripts directly**, independent
of the extractor call above:
```bash
python -m src.llm.embed_store <path/to/log.txt>              # build/update the collection
python -m src.llm.retrieve --section supportedBandListNR      # query it directly
```

### Frontend

**PowerShell / bash**
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

## 7. API Endpoints

All defined in `api/main.py`:

| Method | Path | Purpose | Input |
|---|---|---|---|
| GET | `/samples` | List known samples and their verification status | — |
| GET | `/output/{sample}` | Return the pre-generated final JSON for a sample | path: `sample` |
| GET | `/diff/{sample}` | Run QC diff of a sample's output vs golden | path: `sample` |
| POST | `/run/{sample}` | Run the live pipeline on a known sample | path: `sample` |
| POST | `/run-upload` | Run the live pipeline on an uploaded log | multipart `.txt` file |
| POST | `/run-upload-llm` | Run the LLM extractor (§3) on an uploaded log; 503 if Groq is unavailable | multipart `.txt` file |
| GET | `/compare/{sample}` | Compare pre-generated REF/DUT outputs for a sample | path: `sample` |
| POST | `/compare-upload` | Run the pipeline on two uploaded logs and compare them | multipart `ref_file` + `dut_file` (`.txt`) |

## 8. Frontend Usage

- **Single Log mode** (`SingleLogPanel.jsx`): upload one decoded `.txt` log,
  view parsed LTE bands, NR bands, and NR CA combo tables.
- **Compare mode** (`ComparePanel.jsx`): upload a REF and a DUT log, view the
  structured comparison between the two devices.
- **Mode switch**: `ModeTabs.jsx`.
- **Parser toggle** (`ParserToggle.jsx`): switch between the deterministic
  parser (live, default) and the LLM parser. In Single Log mode the LLM
  toggle is wired to a live backend endpoint (`/run-upload-llm`); in Compare
  mode it is a demonstration stub (no LLM REF-vs-DUT endpoint exists yet).

## 9. Known Limitations

- **Band 41 @ SCS30 bandwidth signature**: when a bandwidth value falls
  outside the learned lookup table, it is flagged as unresolved rather than
  guessed.
- **Sample3** (dual-block UTS log): 4 keys have a pre-existing golden-data
  anomaly, and 1 key (`41,41,fsc11`) has a component-order swap edge case.
  20 of the 56 NR-CA combo keys are UTS-derived and currently have an
  undercounted row expansion (root cause diagnosed, fix not yet implemented).
- **Sample6**: a different (Keysight) log format with no braces — needs a
  separate parser, not currently implemented.
- **LLM path**: single-file extraction is live (Single Log mode); accuracy
  is materially lower than the deterministic parser (see the results table
  in [Key Results](#2-key-results)) and it is advisory-only, never
  authoritative. Two-file REF-vs-DUT comparison on the LLM path is not
  implemented — no backend endpoint runs the LLM extractor on both uploaded
  files and diffs them (Compare mode's LLM toggle shows an explanatory
  stub instead).

## 10. Project Structure

```
backend/
  api/
    main.py              # FastAPI app, endpoint definitions
    pipeline_bridge.py    # bridges API <-> src/ pipeline, no src/ modification
    requirements.txt
  src/
    core/                  # orchestration, assembly, comparison (§4)
      segmenter.py
      run_pipeline.py
      assemble.py
      compare.py / compare_vs_golden.py / compare_devices.py / compare_report_html.py
      export_excel.py
    deterministic/         # authoritative extraction engine, no LLM (§4)
      extract_deterministic.py
      extract_ca_deterministic.py
      extract_lteca.py
      extract_endc.py
      extract_ie_components.py
      mapper_step6.py
      build_bw_lookup.py / bw_lookup.json
      band_utils.py
    llm/                   # Groq comparison baseline (§3)
      extract_llm.py
      extract_llm_unitwise.py
      schemas.py
      context.py
      embed_store.py / retrieve.py
  qc/
    run_qc.py
    deterministic/validate_deterministic.py
    llm/validate_llm.py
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
