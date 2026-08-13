"""Per-unit LLM extractor: splits NR bands into individual blocks, sends each to Groq.

See src/llm/context.py for the GLOBAL CONTEXT / SESSION STATE mechanics fed
into every prompt, and src/llm/schemas.py for the strict pydantic schema
every response is validated against before being accepted.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq
from pydantic import ValidationError

from src.core.segmenter import segment
from src.llm.context import (
    build_global_context,
    load_persisted_state,
    save_persisted_state,
    session_state_text,
)
from src.llm.schemas import NrBandExtraction

load_dotenv()

GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")

# Bit-position -> MHz mapping for SCS-15kHz channelBWs bitstrings. This is the
# one positional rule that holds generally (see
# src/deterministic/extract_deterministic.py::_SCS15_POSITIONAL_BW); it is
# given to the model verbatim instead of asking it to derive/guess it.
_SCS15_POSITIONAL_BW = [5, 10, 15, 20, 25, 30, 40, 50, 60, 80]

PROMPT_TEMPLATE = """You are a 3GPP NR UE capability parser. Extract this ONE band entry into
a JSON object matching this exact schema. Output ONLY valid JSON, no prose,
no markdown fences, no extra text.

Schema:
{{
  "band": <int>,
  "modulationDl": {{"type": "single", "value": "<qam64|qam256>"}},
  "modulationUl": {{"type": "single", "value": "<qam64|qam256>"}},
  "powerClass": "<pc2|pc3|...>",
  "bandwidths": [{{"scs": <int kHz>, "bandwidthsDl": [<MHz desc, or null if unresolved>], "bandwidthsUl": [<MHz desc, or null if unresolved>]}}],
  "rateMatchingLteCrs": true,
  "maxUplinkDutyCycle": <int, only if powerClass is pc2>,
  "extras": {{
    "bandNR": <int>,
    "multipleTCI": "<supported or empty string>",
    "pusch-256QAM": "<supported or empty string>",
    "rateMatchingLTE-CRS": "<supported or empty string>",
    "modifiedMPR-Behaviour": "<bitstring digits or empty string>",
    "powerBoosting-pi2BPSK": "<supported or empty string>",
    "asymmetricBandwidthCombinationSet": "<value or empty string>"
  }}
}}

Your JSON is validated against a strict schema immediately after you respond:
any field not listed above is REJECTED (no extra/unexpected keys allowed),
every field's type is checked, powerClass must match pattern "pc<digit>",
scs must be one of 15/30/60/120/240, and maxUplinkDutyCycle is rejected
outright if powerClass is not "pc2". A response that fails validation is
discarded entirely — it does not partially count. Match the schema exactly.

STRICT ACCURACY RULES (read carefully — the output is checked field-by-field
against a golden reference and every fabricated or guessed value counts as a
defect):
- Never invent, estimate, or infer a numeric value that is not explicitly
  present or explicitly derivable from the block using a rule given below.
  If you are not certain, use null rather than a plausible-looking number.
- Every field you output must trace back to literal text in the block below.
  Do not pull values from memory of "typical" NR bands.
- modulationDl is always qam256 for NR.
- modulationUl is qam256 if pusch-256QAM is supported, otherwise qam64.
- channelBWs bitstring decoding (e.g. '11110000 00'B):
  * For SCS-15kHz ONLY, bit position i (left to right, 0-indexed, ignoring
    spaces) maps to this fixed table — use it exactly, do not recompute it:
    {scs15_table}
    Example: bits "1111000000" -> positions 0,1,2,3 are 1 -> [5,10,15,20],
    output in DESCENDING order: [20,15,10,5].
  * For SCS-30kHz, SCS-60kHz, and any other SCS, there is NO fixed positional
    table you can rely on — the mapping is band-specific per 3GPP 38.101-1.
    If you cannot find the exact bandwidth values written elsewhere in the
    block (they are sometimes listed explicitly), set bandwidthsDl and
    bandwidthsUl to null for that SCS entry. Do NOT guess by reusing the
    SCS-15 table or by pattern-matching against other bands.
  * Include v1590 extension BWs if present, using the same positional/null
    rules for the matching SCS.
- maxUplinkDutyCycle: only include this top-level field if powerClass is
  "pc2". Look for "maxUplinkDutyCycle-PC2-FR1" in the block:
  * If present as e.g. "n50", output the integer 50 (strip the leading "n").
  * If powerClass is pc2 but the field is absent from the block, output 50
    (the 3GPP default for PC2 when unspecified).
  * If powerClass is not pc2, omit this field entirely.
- If rateMatchingLTE-CRS is NOT present in the block, OMIT rateMatchingLteCrs
  entirely from the output (do not set it to false).
- Strip ASN.1 bitstring syntax: '11000000'B becomes "11000000", '1'B becomes "1".
- Do not invent fields not present. Do not reference other bands or sections
  except the GLOBAL CONTEXT / SESSION STATE notes below, which are for your
  situational awareness only — never copy values from them into this band's
  output unless the block itself confirms them.
- extras values that are absent should be empty string "".

Before you output, silently verify: (1) every numeric value is either copied
verbatim from the block or produced by a rule above, (2) nothing was guessed,
(3) the JSON is syntactically valid with no trailing commas or comments.

{global_context}
{session_state}
Band block:
{block}
"""

_QUOTED = re.compile(r"'[^']*'")


def _scs15_table_text() -> str:
    pairs = ", ".join(f"bit{i}->{mhz}MHz" for i, mhz in enumerate(_SCS15_POSITIONAL_BW))
    return f"[{pairs}]"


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


def extract_nr_bands_llm_unitwise(section_raw: str, log_path: str | Path | None = None) -> list[dict]:
    """Extract NR bands by sending each band block individually to Groq.

    log_path, when provided, is used to build a RAG-backed GLOBAL CONTEXT
    (via Qdrant) shared across every block, and to load/persist SESSION
    STATE for this file across separate calls (data/work/llm_session_state/).
    It is optional and the function degrades gracefully without it.
    """
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    blocks = _split_band_blocks(section_raw)
    results: list[dict] = []

    global_context = build_global_context(log_path)
    prior_state = load_persisted_state(log_path)

    for i, block in enumerate(blocks):
        band_match = re.search(r"bandNR\s+(\d+)", block)
        band_id = band_match.group(1) if band_match else f"#{i}"
        print(f"  Sending band {band_id} ({len(block)} chars)...", end=" ", flush=True)

        prompt = PROMPT_TEMPLATE.format(
            scs15_table=_scs15_table_text(),
            global_context=global_context,
            session_state=session_state_text(prior_state + results),
            block=block,
        )

        try:
            response = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=2000,
            )
            content = response.choices[0].message.content.strip()
            content = re.sub(r"^```(?:json)?\s*", "", content)
            content = re.sub(r"\s*```$", "", content)
            parsed = json.loads(content)
            validated = NrBandExtraction.model_validate(parsed)
            results.append(validated.model_dump(exclude_none=True, by_alias=True))
            print("OK")
        except json.JSONDecodeError as e:
            print(f"PARSE ERROR: {e}")
        except ValidationError as e:
            print(f"SCHEMA VALIDATION ERROR (band {band_id}, dropped): {e}")
        except Exception as e:
            print(f"API ERROR: {e}")

        # Rate-limit courtesy (Groq free tier)
        time.sleep(1)

    save_persisted_state(log_path, prior_state, results)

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
    bands = extract_nr_bands_llm_unitwise(nr_raw, log_path=sys.argv[1])
    print(json.dumps(bands, indent=2))
