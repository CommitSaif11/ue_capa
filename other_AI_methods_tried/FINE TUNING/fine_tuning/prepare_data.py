"""
prepare_data.py
Converts UE Capability sample logs into training data (train.jsonl)
"""

import json
from pathlib import Path

# Folder containing your sample .txt files
data_dir = Path("data")
output_file = Path("train.jsonl")

system_prompt = """You are an expert 3GPP UE Capability Analyst.
You receive raw UE Capability logs and return:
1. Structured JSON
2. Human-readable summary
3. Semantic validation (issues, missing fields, recommendations)"""

samples = []

# Read all .txt files from the data folder
for txt_file in sorted(data_dir.glob("*.txt")):
    content = txt_file.read_text(encoding="utf-8", errors="replace")
    
    samples.append({
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Analyze this UE capability log:\n\n{content}"},
            {"role": "assistant", "content": "TODO: Replace this with desired high-quality output later"}
        ]
    })

# Save as JSONL
with open(output_file, "w", encoding="utf-8") as f:
    for sample in samples:
        f.write(json.dumps(sample) + "\n")

print(f"Created train.jsonl with {len(samples)} samples")
print(f"File location: {output_file.absolute()}")