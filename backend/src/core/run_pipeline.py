"""
Run the full pipeline for a given sample:
  1. NR bands (extract_deterministic)
  2. CA combos (extract_ca_deterministic)
  3. Mapper (mapper_step6)
  4. IE components (extract_ie_components)
  5. Assemble final output + deep-diff vs golden
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'deterministic'))

from extract_deterministic import run as run_nr_bands
from extract_ca_deterministic import extract_ca
from mapper_step6 import run as run_mapper
from extract_ie_components import run as run_ie
from assemble import assemble, deep_diff

import json

PROJECT = Path(__file__).resolve().parent.parent.parent


def run_pipeline(sample_name, project_root=None):
    root = project_root or PROJECT
    print(f"{'='*70}")
    print(f"PIPELINE: {sample_name}")
    print(f"{'='*70}")

    # 1. NR bands
    print(f"\n--- Stage 1: NR bands ---")
    run_nr_bands(sample_name, root)

    # 2. CA combos
    print(f"\n--- Stage 2: CA combos ---")
    log_files = list(root.glob(f'data/inputs/{sample_name}*.txt'))
    if not log_files:
        print(f"ERROR: {sample_name} log not found")
        sys.exit(1)
    log_path = str(log_files[0])
    records = extract_ca(log_path)
    out_path = root / 'data' / 'work' / f'ca_step5_{sample_name}.json'
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(records, f, indent=2)
    print(f"Wrote {len(records)} CA records to {out_path}")

    # 3. Mapper
    print(f"\n--- Stage 3: Mapper ---")
    run_mapper(sample_name, root)

    # 4. IE components
    print(f"\n--- Stage 4: IE components ---")
    run_ie(sample_name, root)

    # 5. Assemble
    print(f"\n--- Stage 5: Assemble ---")
    output = assemble(sample_name, root)

    # 6. Diff
    golden_path = root / 'data' / 'expected' / f'{sample_name}_output.json'
    if golden_path.exists():
        return deep_diff(output, golden_path)
    else:
        print(f"WARNING: No golden file at {golden_path}")
        return -1


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    run_pipeline(sample)
