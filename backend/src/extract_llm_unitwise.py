"""Per-unit LLM extractor: splits NR bands into individual blocks, sends each to Groq."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

from src.retrieve import retrieve_by_section
from src.segmenter import segment

load_dotenv()

PROMPT = """You are a 3GPP NR UE capability parser. Extract this ONE band entry into
a JSON object matching this exact schema. Output ONLY valid JSON, no prose,
no markdown fences, no extra text.

Schema:
{
  "band": <int>,
  "modulationDl": {"type": "single", "value": "<qam64|qam256>"},
  "modulationUl": {"type": "single", "value": "<qam64|qam256>"},
  "powerClass": "<pc2|pc3|...>",
  "bandwidths": [{"scs": <int kHz>, "bandwidthsDl": [<MHz desc>], "bandwidthsUl": [<MHz desc>]}],
  "rateMatchingLteCrs": true,
  "extras": {
    "bandNR": <int>,
    "multipleTCI": "<supported or empty string>",
    "pusch-256QAM": "<supported or empty string>",
    "rateMatchingLTE-CRS": "<supported or empty string>",
    "modifiedMPR-Behaviour": "<bitstring digits or empty string>",
    "powerBoosting-pi2BPSK": "<supported or empty string>",
    "asymmetricBandwidthCombinationSet": "<value or empty string>"
  }
}

Rules:
- modulationDl is always qam256 for NR.
- modulationUl is qam256 if pusch-256QAM is supported, otherwise qam64.
- For channelBWs bitstrings (e.g. '11110000 00'B), decode into MHz values.
  FR1 SCS-15kHz bit positions map to [5,10,15,20,25,30,40,50,60,80].
  FR1 SCS-30kHz bit positions map to [10,15,20,25,30,40,50,60,80,100].
  FR1 SCS-60kHz bit positions map to [10,15,20,25,30,40,50,60,80,100].
  Include v1590 extension BWs if present. List in DESCENDING order.
- If rateMatchingLTE-CRS is NOT present in the block, OMIT rateMatchingLteCrs
  entirely from the output (do not set it to false).
- Strip ASN.1 bitstring syntax: '11000000'B becomes "11000000", '1'B becomes "1".
- Do not invent fields not present. Do not reference other bands or sections.
- extras values that are absent should be empty string "".

Band block:
"""

_QUOTED = re.compile(r"'[^']*'")


def _split_band_blocks(section_raw: str) -> list[str]:
    """Split supportedBandListNR into individual band blocks by brace depth."""
    lines = section_raw.splitlines(keepends=True)
    blocks: list[str] = []
    depth = 0
    list_depth: int | None = None
    band_depth: int | None = None
    current: list[str] = []

    for line in lines:
        cleaned = _QUOTED.sub("", line)
        opens = cleaned.count("{")
        closes = cleaned.count("}")

        if list_depth is None:
            # Looking for the outer { of supportedBandListNR
            if "supportedBandListNR" in line:
                depth += opens - closes
                if opens > 0:
                    list_depth = depth
                else:
                    # { will be on next line
                    list_depth = -1  # sentinel: set on next open
                continue
            if depth == -1:
                # never happens in practice
                pass
            depth += opens - closes
            continue

        if list_depth == -1:
            # Waiting for the opening { of the list
            if opens > 0:
                list_depth = depth + opens
                depth += opens - closes
                continue
            depth += opens - closes
            continue

        if band_depth is None:
            # At list level, looking for { that starts a band entry
            if opens > 0 and depth == list_depth:
                band_depth = depth + 1
                current = [line]
                depth += opens - closes
                continue
            depth += opens - closes
            if depth < list_depth:
                break
            continue

        current.append(line)
        depth += opens - closes

        if depth <= list_depth:
            blocks.append("".join(current))
            current = []
            band_depth = None
            if depth < list_depth:
                break

    if current:
        blocks.append("".join(current))

    return blocks


def extract_nr_bands_llm_unitwise(section_raw: str) -> list[dict]:
    """Extract NR bands by sending each band block individually to Groq."""
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    blocks = _split_band_blocks(section_raw)
    results = []

    for i, block in enumerate(blocks):
        band_match = re.search(r"bandNR\s+(\d+)", block)
        band_id = band_match.group(1) if band_match else f"#{i}"
        print(f"  Sending band {band_id} ({len(block)} chars)...", end=" ", flush=True)

        try:
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": PROMPT + block}],
                temperature=0,
                max_tokens=2000,
            )
            content = response.choices[0].message.content.strip()
            content = re.sub(r"^```(?:json)?\s*", "", content)
            content = re.sub(r"\s*```$", "", content)
            parsed = json.loads(content)
            results.append(parsed)
            print("OK")
        except json.JSONDecodeError as e:
            print(f"PARSE ERROR: {e}")
        except Exception as e:
            print(f"API ERROR: {e}")

        # Rate-limit courtesy (Groq free tier)
        time.sleep(1)

    return results


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m src.extract_llm_unitwise <file.txt>", file=sys.stderr)
        sys.exit(1)
    sections = segment(sys.argv[1])
    nr_raw = sections.get("supportedBandListNR", {}).get("raw", "")
    if not nr_raw:
        print("No supportedBandListNR section found.")
        sys.exit(1)
    bands = extract_nr_bands_llm_unitwise(nr_raw)
    print(json.dumps(bands, indent=2))
