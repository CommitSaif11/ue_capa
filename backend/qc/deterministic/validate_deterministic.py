"""
Mode A — Deterministic QC: deep field-by-field diff of final output vs golden.
Self-contained — no imports from src/.
"""

import json
import re
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent.parent

EXPECTED_DIFF_PATTERNS = [
    r'\.processingTime$',
    r'\.id$',
    r'^id$',
    r'\.timestamp$',
    r'^capabilitiesList\[0\]\.id$',
    r'\.parserVersion$',
]

SECTIONS = [
    'nrBands', 'nrca', 'logType', 'ueCapFilters', 'ratCapabilities',
    'metadata', 'MRDC_IEComponents', 'NR_IEComponents',
    'lteBands', 'lteca', 'endc', 'lteCategoryDl', 'lteCategoryUl',
    'altTbsIndexes', 'nrNsaBandsEutra', 'EUTRA_IEComponents',
]


def flatten_json(obj, prefix=''):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten_json(v, f"{prefix}.{k}" if prefix else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(flatten_json(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def is_expected_diff(path):
    for pat in EXPECTED_DIFF_PATTERNS:
        if re.search(pat, path):
            return True
    return False


def section_of(path):
    m = re.match(r'capabilitiesList\[0\]\.(\w+)', path)
    if m:
        return m.group(1)
    return '_top'


def validate(sample_name):
    final_path = PROJECT / 'data' / 'work' / f'final_{sample_name}.json'
    golden_path = PROJECT / 'data' / 'expected' / f'{sample_name}_output.json'

    if not final_path.exists():
        return {'sample': sample_name, 'error': f'Final output not found: {final_path}'}
    if not golden_path.exists():
        return {'sample': sample_name, 'error': f'Golden file not found: {golden_path}'}

    with open(final_path) as f:
        output = json.load(f)
    with open(golden_path) as f:
        golden = json.load(f)

    flat_out = flatten_json(output)
    flat_gold = flatten_json(golden)
    all_keys = set(flat_out.keys()) | set(flat_gold.keys())

    matched = 0
    expected_diffs = []
    unexpected_diffs_by_section = {}

    for key in sorted(all_keys):
        v_out = flat_out.get(key)
        v_gold = flat_gold.get(key)
        if v_out == v_gold:
            matched += 1
            continue
        if is_expected_diff(key):
            expected_diffs.append({'path': key, 'output': v_out, 'golden': v_gold})
            continue
        sec = section_of(key)
        unexpected_diffs_by_section.setdefault(sec, []).append({
            'path': key, 'output': v_out, 'golden': v_gold,
        })

    total_unexpected = sum(len(d) for d in unexpected_diffs_by_section.values())
    verdict = 'PASS' if total_unexpected == 0 else 'FAIL'

    section_summary = {}
    for sec in SECTIONS + ['_top']:
        diffs = unexpected_diffs_by_section.get(sec, [])
        section_summary[sec] = {
            'unexpected_diffs': len(diffs),
            'details': diffs[:10],
        }

    report = {
        'sample': sample_name,
        'verdict': verdict,
        'total_leaf_paths_output': len(flat_out),
        'total_leaf_paths_golden': len(flat_gold),
        'matched': matched,
        'expected_diffs': len(expected_diffs),
        'unexpected_diffs': total_unexpected,
        'sections': section_summary,
    }
    return report


def print_report(report):
    if 'error' in report:
        print(f"[{report['sample']}] ERROR: {report['error']}")
        return

    print(f"\n{'='*70}")
    print(f"  DETERMINISTIC QC — {report['sample']}")
    print(f"{'='*70}")
    print(f"  Verdict:            {report['verdict']}")
    print(f"  Leaf paths:         output={report['total_leaf_paths_output']}  golden={report['total_leaf_paths_golden']}")
    print(f"  Matched:            {report['matched']}")
    print(f"  Expected diffs:     {report['expected_diffs']}")
    print(f"  Unexpected diffs:   {report['unexpected_diffs']}")

    for sec in SECTIONS + ['_top']:
        info = report['sections'].get(sec, {})
        n = info.get('unexpected_diffs', 0)
        label = sec if sec != '_top' else '(top-level)'
        if n > 0:
            print(f"\n  {label}: {n} unexpected diffs")
            for d in info.get('details', []):
                print(f"    {d['path']}")
                print(f"      output: {d['output']!r}")
                print(f"      golden: {d['golden']!r}")
        else:
            print(f"  {label}: 0 unexpected diffs")
    print()


if __name__ == '__main__':
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    r = validate(name)
    print_report(r)
