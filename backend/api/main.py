"""
FastAPI backend for UE Capability Parser.
Serves pre-generated outputs, runs live pipeline, and provides QC diffs.
"""

import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
_bad = str(PROJECT)
sys.path[:] = [p for p in sys.path if p != _bad and p != '.']
sys.path.insert(0, str(Path(__file__).resolve().parent))

from typing import Any, Dict

from fastapi import Body, FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from pipeline_bridge import (
    KNOWN_SAMPLES,
    list_samples,
    get_output,
    run_diff,
    run_pipeline_live,
    run_pipeline_on_upload,
    run_llm_on_upload,
    get_compare,
)

SRC = PROJECT / 'src'


def _run_compare_devices(ref_output, dut_output):
    added = []
    for sub in ('core', 'deterministic'):
        sub_str = str(SRC / sub)
        if sub_str not in sys.path:
            sys.path.insert(0, sub_str)
            added.append(sub_str)
    try:
        from compare_devices import compare
        return compare(ref_output, dut_output)
    finally:
        for sub_str in added:
            sys.path.remove(sub_str)

app = FastAPI(title="UE Capability Parser API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _validate_sample(sample: str):
    if sample not in KNOWN_SAMPLES:
        raise HTTPException(status_code=400, detail=f"Unknown sample: {sample}. Valid: {KNOWN_SAMPLES}")


@app.get("/samples")
def endpoint_samples():
    return list_samples()


@app.get("/output/{sample}")
def endpoint_output(sample: str):
    _validate_sample(sample)
    data = get_output(sample)
    if data is None:
        raise HTTPException(status_code=404, detail=f"No output file for {sample}")
    return data


@app.get("/diff/{sample}")
def endpoint_diff(sample: str):
    _validate_sample(sample)
    try:
        report = run_diff(sample)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"QC diff failed: {e}")
    if 'error' in report:
        raise HTTPException(status_code=404, detail=report['error'])
    return report


@app.post("/run/{sample}")
def endpoint_run(sample: str):
    _validate_sample(sample)
    try:
        result = run_pipeline_live(sample)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {e}")
    return result


@app.post("/run-upload")
async def endpoint_run_upload(file: UploadFile = File(...)):
    if not file.filename or not file.filename.endswith('.txt'):
        raise HTTPException(status_code=400, detail="Only .txt files accepted")
    try:
        contents = await file.read()
        if len(contents) == 0:
            raise HTTPException(status_code=400, detail="Empty file")
        result = run_pipeline_on_upload(contents, file.filename)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline failed on upload: {e}")
    if result.get('error'):
        return JSONResponse(status_code=422, content=result)
    return result


@app.post("/run-upload-llm")
async def endpoint_run_upload_llm(file: UploadFile = File(...)):
    if not file.filename or not file.filename.endswith('.txt'):
        raise HTTPException(status_code=400, detail="Only .txt files accepted")
    contents = await file.read()
    if len(contents) == 0:
        raise HTTPException(status_code=400, detail="Empty file")
    try:
        nr_bands = run_llm_on_upload(contents, file.filename)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"LLM path unavailable: {e}")
    return {
        "nrBands": nr_bands,
        "note": "LLM+RAG extraction - NR bands only; provided for comparison. Not authoritative.",
    }


@app.post("/compare-upload")
async def endpoint_compare_upload(ref_file: UploadFile = File(...), dut_file: UploadFile = File(...)):
    for f in (ref_file, dut_file):
        if not f.filename or not f.filename.endswith('.txt'):
            raise HTTPException(status_code=400, detail=f"Only .txt files accepted (got {f.filename!r})")

    ref_bytes = await ref_file.read()
    dut_bytes = await dut_file.read()
    if len(ref_bytes) == 0:
        raise HTTPException(status_code=400, detail="ref_file is empty")
    if len(dut_bytes) == 0:
        raise HTTPException(status_code=400, detail="dut_file is empty")

    try:
        ref_result = run_pipeline_on_upload(ref_bytes, ref_file.filename)
        dut_result = run_pipeline_on_upload(dut_bytes, dut_file.filename)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {e}")

    if ref_result.get('error') or ref_result.get('output') is None:
        raise HTTPException(status_code=500, detail=f"Pipeline failed on ref_file: {ref_result.get('error')}")
    if dut_result.get('error') or dut_result.get('output') is None:
        raise HTTPException(status_code=500, detail=f"Pipeline failed on dut_file: {dut_result.get('error')}")

    try:
        comparison = _run_compare_devices(ref_result['output'], dut_result['output'])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Comparison failed: {e}")

    return {
        'ref': ref_result['output'],
        'dut': dut_result['output'],
        'comparison': comparison,
    }


@app.get("/compare/{sample}")
def endpoint_compare(sample: str):
    _validate_sample(sample)
    try:
        result = get_compare(sample)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Compare failed: {e}")
    if result is None:
        raise HTTPException(status_code=404, detail=f"No output file for {sample}")
    return result


@app.post("/export/excel")
def endpoint_export_excel(comparison_data: Dict[str, Any] = Body(...)):
    """Build an .xlsx workbook from a compare_devices.py report (as returned by
    /compare-upload's `comparison` field or /compare/{sample}) and return it as
    a file download."""
    src_str = str(SRC / 'core')
    added = src_str not in sys.path
    if added:
        sys.path.insert(0, src_str)
    try:
        from export_excel import generate_excel_report, make_export_filename
        excel_bytes = generate_excel_report(comparison_data)
        filename = make_export_filename()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Excel generation failed: {e}")
    finally:
        if added:
            sys.path.remove(src_str)

    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
