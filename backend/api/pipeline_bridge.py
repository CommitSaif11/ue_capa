"""
Thin bridge that calls src/ pipeline functions without modifying them.
All src/ imports are deferred so the module can be imported safely.
"""

import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SRC = PROJECT / 'src'

KNOWN_SAMPLES = ['Sample1', 'Sample2', 'Sample3', 'Sample4', 'Sample5', 'Sample6']

SAMPLE_STATUS = {
    'Sample1': {'verified': True, 'leafPaths': 30541},
    'Sample2': {'verified': True, 'leafPaths': 36104},
    'Sample3': {'verified': False, 'note': 'dual-block, in progress'},
    'Sample4': {'verified': True, 'leafPaths': 11280},
    'Sample5': {'verified': True, 'leafPaths': None},
    'Sample6': {'verified': False, 'note': 'different format'},
}


def _clean_sys_path():
    """Remove the relative cwd marker from sys.path. Project root is kept —
    src/llm/* modules use absolute `from src.core...`/`from src.llm...`
    imports internally, which require it. (Historically this also stripped
    the project root to dodge a since-removed backend/inspect.py shadowing
    stdlib inspect; no such file exists anymore.)"""
    sys.path[:] = [p for p in sys.path if p != '.']


def _ensure_src_path():
    proj_str = str(PROJECT)
    if proj_str not in sys.path:
        sys.path.insert(0, proj_str)
    for sub in ('core', 'deterministic', 'llm'):
        sub_str = str(SRC / sub)
        if sub_str not in sys.path:
            sys.path.insert(0, sub_str)
    _clean_sys_path()


def list_samples():
    results = []
    for name in KNOWN_SAMPLES:
        info = SAMPLE_STATUS.get(name, {})
        final = PROJECT / 'data' / 'work' / f'final_{name}.json'
        entry = {
            'sample': name,
            'verified': info.get('verified', False),
            'hasOutput': final.exists(),
        }
        if info.get('leafPaths'):
            entry['leafPaths'] = info['leafPaths']
        if info.get('note'):
            entry['note'] = info['note']
        results.append(entry)
    return results


def get_output(sample_name):
    path = PROJECT / 'data' / 'work' / f'final_{sample_name}.json'
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def run_diff(sample_name):
    sys.path.insert(0, str(PROJECT / 'qc' / 'deterministic'))
    from validate_deterministic import validate
    return validate(sample_name)


def run_pipeline_live(sample_name):
    _ensure_src_path()
    from run_pipeline import run_pipeline
    _clean_sys_path()
    t0 = time.time()
    result = run_pipeline(sample_name)
    elapsed = round(time.time() - t0, 2)
    output = get_output(sample_name)
    return {
        'sample': sample_name,
        'elapsed_seconds': elapsed,
        'unexpected_diffs': result if isinstance(result, int) else 0,
        'output': output,
    }


def run_pipeline_on_upload(file_bytes, original_filename):
    """Run the pipeline on an uploaded file.

    Copies the file into a temp dir that mimics data/inputs/ naming so
    the pipeline's glob patterns find it, then runs the pipeline.
    """
    _ensure_src_path()

    upload_id = f"Upload_{uuid.uuid4().hex[:8]}"
    temp_dir = Path(tempfile.mkdtemp(prefix='ue_cap_'))
    temp_inputs = temp_dir / 'data' / 'inputs'
    temp_inputs.mkdir(parents=True)
    temp_work = temp_dir / 'data' / 'work'
    temp_work.mkdir(parents=True)
    temp_expected = temp_dir / 'data' / 'expected'
    temp_expected.mkdir(parents=True)

    input_file = temp_inputs / f'{upload_id}_{uuid.uuid4()}.txt'
    input_file.write_bytes(file_bytes)

    try:
        import run_pipeline as rp

        t0 = time.time()
        try:
            rp.run_pipeline(upload_id, project_root=temp_dir)
        except SystemExit:
            pass
        elapsed = round(time.time() - t0, 2)

        final_path = temp_work / f'final_{upload_id}.json'
        output = None
        if final_path.exists():
            with open(final_path) as f:
                output = json.load(f)

        return {
            'upload_id': upload_id,
            'elapsed_seconds': elapsed,
            'output': output,
            'error': None if output else 'Pipeline produced no output — file may be in an unsupported format',
        }
    except Exception as e:
        return {
            'upload_id': upload_id,
            'elapsed_seconds': 0,
            'output': None,
            'error': str(e),
        }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def run_llm_on_upload(file_bytes, original_filename):
    """Run the LLM (Groq + RAG) NR-bands-only extractor on an uploaded file.

    Raises an exception on any failure (missing key, Qdrant/Groq unreachable,
    no NR bands section, etc.) — caller is responsible for turning that into
    an HTTP response.
    """
    _ensure_src_path()

    temp_dir = Path(tempfile.mkdtemp(prefix='ue_cap_llm_'))
    input_file = temp_dir / f'upload_{uuid.uuid4().hex[:8]}.txt'
    input_file.write_bytes(file_bytes)

    try:
        from extract_llm import extract_llm_nr_bands
        _clean_sys_path()
        return extract_llm_nr_bands(str(input_file))
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def get_compare(sample_name):
    """Return deterministic output and LLM output side by side."""
    _ensure_src_path()

    det_output = get_output(sample_name)
    if det_output is None:
        return None

    llm_output = None
    llm_error = None
    try:
        from segmenter import segment
        from extract_llm_unitwise import extract_nr_bands_llm_unitwise
        _clean_sys_path()

        log_files = list(PROJECT.glob(f'data/inputs/{sample_name}*.txt'))
        if log_files:
            sections = segment(str(log_files[0]))
            nr_raw = sections.get('supportedBandListNR', {}).get('raw', '')
            if nr_raw:
                llm_output = extract_nr_bands_llm_unitwise(nr_raw, log_path=str(log_files[0]))
            else:
                llm_error = 'No supportedBandListNR section found'
        else:
            llm_error = f'No input file for {sample_name}'
    except Exception as e:
        llm_error = f'LLM extraction failed: {e}'

    det_nr_bands = None
    caps = det_output.get('capabilitiesList', [{}])
    if caps:
        det_nr_bands = caps[0].get('nrBands')

    return {
        'sample': sample_name,
        'deterministic': {
            'label': 'Deterministic extractor (verified, ground truth)',
            'nrBands': det_nr_bands,
        },
        'llm': {
            'label': 'LLM extractor (advisory — may lose/fabricate data, NOT authoritative)',
            'nrBands': llm_output,
            'error': llm_error,
        },
    }
