from __future__ import annotations

import json
import os
import time
from dotenv import load_dotenv
from huggingface_hub import InferenceClient
from app.schema import ExtractResult
import re
from json import JSONDecodeError
load_dotenv()

HF_TOKEN = os.getenv("HF_TOKEN", "")
HF_CHAT_MODEL = os.getenv("HF_CHAT_MODEL", "")  # e.g. "Qwen/Qwen2.5-7B-Instruct:together"

class HFError(RuntimeError):
    pass

def _extract_first_json_object(s: str) -> str:
    # Pull the first {...} block (best-effort)
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1 and end > start:
        return s[start:end+1]
    return s

def _system_msg() -> str:
    return (
        "You are a strict information extraction engine. "
        "You must follow the JSON schema exactly and output ONLY JSON."
    )

def _user_msg(batch_text: str) -> str:
    return f"""
Return ONLY valid JSON matching this schema:

{{
  "nr_bands": int[],
  "lte_bands": int[],
  "featureSetCombinations": int[],
  "ca_combos": {{
    "items": {{
      "bands": int[],
      "supportedBandwidthCombinationSet": string|null,
      "caParameters": object,
      "raw": string|null
    }}
  }}[],
  "evidence": {{
    "items": {{
      "anchor": string|null,
      "start_line": int|null,
      "end_line": int|null
    }}
  }}[]
}}

Rules:
- Do NOT output strings inside ca_combos. Every item must be an object.
- If you cannot confidently form a ca_combos object, put it in: raw, and keep bands empty [].
- Extract ONLY what appears in TEXT. No guessing.
- If not present, use [] or null.
- Output must be strict JSON. No markdown.

TEXT:
{batch_text}
""".strip()

def call_hf_extract(batch_text: str, retries: int = 4) -> dict:
    if not HF_TOKEN:
        raise HFError("HF_TOKEN is not set")
    if not HF_CHAT_MODEL:
        raise HFError("HF_CHAT_MODEL is not set (example: Qwen/Qwen2.5-7B-Instruct:together)")

    client = InferenceClient(api_key=HF_TOKEN)

    last_err = None
    for attempt in range(retries):
        try:
            resp = client.chat.completions.create(
                model=HF_CHAT_MODEL,
                messages=[
                    {"role": "system", "content": _system_msg()},
                    {"role": "user", "content": _user_msg(batch_text)},
                ],
                temperature=0.0,
                max_tokens=600,
            )

            txt = resp.choices[0].message.content.strip()
            txt = _extract_first_json_object(txt)

            try:
                data = json.loads(txt)
            except JSONDecodeError:
                # One repair retry: ask model to output valid JSON only
                repair = client.chat.completions.create(
                    model=HF_CHAT_MODEL,
                    messages=[
                        {"role": "system", "content": "Return ONLY valid JSON. No extra text."},
                        {"role": "user", "content": f"Fix this into valid JSON matching the schema exactly. Do not change meaning.\n\nBROKEN_JSON:\n{txt}"},
                    ],
                    temperature=0.0,
                    max_tokens=700,
                )
                fixed = _extract_first_json_object(repair.choices[0].message.content.strip())
                data = json.loads(fixed)

            validated = ExtractResult.model_validate(data)
            return validated.model_dump()

        except Exception as e:
            last_err = e
            time.sleep(1 + attempt * 2)

    raise HFError(f"HF extract failed after retries: {last_err}")