"""
QC Runner — CLI entry point for deterministic (Mode A) and LLM (Mode B) QC.

Usage:
  python qc/run_qc.py --sample Sample4 --mode a      # deterministic only
  python qc/run_qc.py --sample Sample4 --mode b      # LLM advisory only
  python qc/run_qc.py --sample Sample4 --mode both    # run both modes
"""

import argparse
import json
import sys
from pathlib import Path

REPORTS_DIR = Path(__file__).resolve().parent / 'reports'


def save_report(report, sample_name, mode_label):
    REPORTS_DIR.mkdir(exist_ok=True)
    filename = f'qc_{mode_label}_{sample_name}.json'
    path = REPORTS_DIR / filename
    with open(path, 'w') as f:
        json.dump(report, f, indent=2, default=str)
    return path


def run_mode_a(sample_name):
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'deterministic'))
    from validate_deterministic import validate, print_report
    report = validate(sample_name)
    print_report(report)
    path = save_report(report, sample_name, 'deterministic')
    print(f"  Report saved: {path}")
    return report


def run_mode_b(sample_name):
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'llm'))
    from validate_llm import validate, print_report
    report = validate(sample_name)
    print_report(report)
    path = save_report(report, sample_name, 'llm')
    print(f"  Report saved: {path}")
    return report


def main():
    parser = argparse.ArgumentParser(description='QC Validator for UE Capability Parser')
    parser.add_argument('--sample', default='Sample4', help='Sample name (e.g. Sample4)')
    parser.add_argument('--mode', default='both', choices=['a', 'b', 'both'],
                        help='a=deterministic, b=LLM advisory, both=run both')
    args = parser.parse_args()

    results = {}
    if args.mode in ('a', 'both'):
        results['mode_a'] = run_mode_a(args.sample)
    if args.mode in ('b', 'both'):
        results['mode_b'] = run_mode_b(args.sample)

    return results


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
