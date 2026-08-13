"""LLM-based extractor for NR bands using Groq."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from src.core.segmenter import segment

load_dotenv()

GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")

SCHEMA_EXAMPLE = """{
  "band": 25,
  "modulationDl": {"type": "single", "value": "qam256"},
  "modulationUl": {"type": "single", "value": "qam256"},
  "powerClass": "pc3",
  "bandwidths": [{"scs": 15, "bandwidthsDl": [40,30,25,20,15,10,5], "bandwidthsUl": [40,30,25,20,15,10,5]}],
  "rateMatchingLteCrs": true,
  "extras": {"bandNR": 25, "multipleTCI": "supported", "pusch-256QAM": "supported"}
}"""

PROMPT = f"""Extract every NR band from this supportedBandListNR ASN.1 section into JSON.

Output a JSON array of band objects matching this exact schema (one entry shown):
{SCHEMA_EXAMPLE}

Rules:
- Output JSON only, no prose, no markdown fences.
- Do not omit any band or any field present in the source.
- For channelBWs bitstrings, decode them into actual MHz bandwidth lists.
- rateMatchingLteCrs: true if rateMatchingLTE-CRS is "supported", else false.
- modulationDl is always qam256 for NR. modulationUl is qam256 if pusch-256QAM supported, else qam64.
- powerClass: extract from ue-PowerClass field (e.g. "pc3", "pc2").
- extras should include: bandNR, multipleTCI, pusch-256QAM, rateMatchingLTE-CRS, modifiedMPR-Behaviour, powerBoosting-pi2BPSK, asymmetricBandwidthCombinationSet (empty string if absent).

Section text follows:
"""


def extract_nr_bands_llm(section_raw: str) -> list[dict]:
    """Send NR bands section to Groq LLM and parse the JSON response."""
    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    # Strip mimo-ParametersPerBand blocks (brace-depth aware) to fit token limits
    lines = section_raw.splitlines(keepends=True)
    out_lines: list[str] = []
    skip_depth: int | None = None
    skip_pending = False
    depth = 0
    for line in lines:
        cleaned = re.sub(r"'[^']*'", "", line)
        opens = cleaned.count("{")
        closes = cleaned.count("}")
        if skip_pending and opens > 0:
            skip_depth = depth
            depth += opens - closes
            skip_pending = False
            continue
        if skip_depth is not None:
            depth += opens - closes
            if depth <= skip_depth:
                skip_depth = None
            continue
        if "mimo-ParametersPerBand" in line.strip():
            if opens > 0:
                skip_depth = depth
                depth += opens - closes
            else:
                skip_pending = True
            continue
        out_lines.append(line)
        depth += opens - closes
    text = "".join(out_lines)[:30000]

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[{"role": "user", "content": PROMPT + text}],
        temperature=0,
        max_tokens=8000,
    )

    content = response.choices[0].message.content.strip()

    # Strip markdown fences if present
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```$", "", content)

    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        print(f"LLM JSON parse error: {e}", file=sys.stderr)
        print(f"Raw response:\n{content[:500]}", file=sys.stderr)
        return []


def extract_llm_nr_bands(log_path: str) -> list[dict]:
    """Segment a log file and run the LLM NR-band extractor on it.

    Raises ValueError if no supportedBandListNR section is found.
    """
    sections = segment(log_path)
    nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
    if not nr_raw:
        raise ValueError("No supportedBandListNR section found.")
    return extract_nr_bands_llm(nr_raw)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.extract_llm <file.txt>", file=sys.stderr)
        sys.exit(1)
    try:
        bands = extract_llm_nr_bands(sys.argv[1])
    except ValueError as e:
        print(str(e))
        sys.exit(1)
    print(json.dumps(bands, indent=2))
