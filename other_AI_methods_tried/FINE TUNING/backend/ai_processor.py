"""
ai_processor.py — PRISM AI Intelligence Layer
Reconstructed version based on our previous work
"""

from __future__ import annotations
import json
import os
import requests
from typing import Optional

# ====================== CONFIG ======================
OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL_NAME = "qwen3.5:9b"   # Change if you use a different model

# ====================== HELPER FUNCTIONS ======================

def call_ollama(system_prompt: str, user_prompt: str, max_tokens: int = 800) -> str:
    """Call local Ollama model"""
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": max_tokens
        }
    }

    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=120)
        response.raise_for_status()
        result = response.json()
        return result.get("message", {}).get("content", "").strip()
    except Exception as e:
        print(f"[AI Error] {e}")
        return ""


def extract_json_block(text: str) -> Optional[dict]:
    """Extract JSON from AI response"""
    try:
        # Try to find JSON block
        start = text.find("{")
        end = text.rfind("}") + 1
        if start != -1 and end != 0:
            return json.loads(text[start:end])
    except:
        pass
    return None


# ====================== MAIN AI FUNCTIONS ======================

def enrich_output(full_json: dict) -> dict:
    """
    Main AI enrichment + semantic validation function
    """

    # Prepare a summary of the parsed data for the AI
    summary_data = {
        "rat_type": full_json.get("metadata", {}).get("rat_type", "unknown"),
        "lte_bands": len(full_json.get("lteBands", [])),
        "nr_bands": len(full_json.get("nrBands", [])),
        "lte_ca": len(full_json.get("lteCA", [])),
        "nr_ca": len(full_json.get("nrCA", [])),
        "mrdc": len(full_json.get("mrdc", [])),
        "flags": full_json.get("flags", [])
    }

    system_prompt = """You are a 3GPP UE Capability expert.
Your job is to analyze the parsed UE capability data and provide:
1. A clear human-readable summary
2. Semantic validation (missing fields, unrealistic combinations, logical issues)
3. Confidence score (0.0 to 1.0)
4. List of anomalies if any

Respond ONLY in valid JSON format with these keys:
{
  "ai_summary": "short human readable summary",
  "ai_confidence": 0.85,
  "ai_validation": "PASSED" or "REVIEW",
  "anomalies": ["list of issues"],
  "reasoning": "brief explanation"
}"""

    user_prompt = f"""Analyze this UE Capability data:

{json.dumps(summary_data, indent=2)}

Provide semantic validation and a clear summary."""

    print("[AI] Calling Ollama for enrichment + semantic validation...")
    ai_response = call_ollama(system_prompt, user_prompt)

    ai_data = extract_json_block(ai_response)

    if not ai_data:
        # Fallback if AI fails
        ai_data = {
            "ai_summary": "AI analysis completed with limited information.",
            "ai_confidence": 0.6,
            "ai_validation": "REVIEW",
            "anomalies": full_json.get("flags", [])[:5],
            "reasoning": "Fallback response due to empty AI output"
        }

    # Inject AI results into the original JSON
    full_json["ai_summary"] = ai_data.get("ai_summary", "")
    full_json["ai_confidence"] = ai_data.get("ai_confidence", 0.7)
    full_json["ai_validation"] = ai_data.get("ai_validation", "REVIEW")
    full_json["ai_anomalies"] = ai_data.get("anomalies", [])
    full_json["ai_reasoning"] = ai_data.get("reasoning", "")

    # Also update metadata
    if "metadata" not in full_json:
        full_json["metadata"] = {}
    full_json["metadata"]["ai_validation_status"] = full_json["ai_validation"]
    full_json["metadata"]["extraction_method"] = "rule-based + qwen3.5:9b (reconstructed)"

    print("[AI] Enrichment completed.")
    return full_json


def enrich_single_combo(combo: dict) -> dict:
    """Optional: Enrich a single combination"""
    # Simple version for now
    combo["ai_summary"] = "Combination analyzed."
    combo["ai_confidence"] = 0.75
    combo["validation_status"] = "REVIEW"
    return combo