"""
Mode B — LLM QC (advisory only): plausibility checks via Groq LLM.
Self-contained — no imports from src/.

WARNING: Output is LLM ADVISORY — may hallucinate, NOT authoritative.
This never overrides Mode A deterministic QC.
"""

import json
import os
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent.parent

GROQ_MODEL = os.environ.get('GROQ_MODEL', 'openai/gpt-oss-120b')

BATCH_SECTIONS = [
    'nrBands', 'nrca', 'lteBands', 'lteca', 'endc',
    'ratCapabilities', 'ueCapFilters', 'metadata',
]

SYSTEM_PROMPT = """You are a QC reviewer for parsed UE Capability JSON (3GPP ASN.1).
Review the provided section for plausibility issues:
- Values out of expected range (e.g. band numbers, MIMO layers, modulation types)
- Structurally odd entries (missing expected fields, unexpected nulls)
- Suspicious-looking data (duplicate entries, impossible combinations)

Return a JSON array of findings. Each finding:
{"field": "<path>", "issue": "<description>", "severity": "low|medium|high"}

If everything looks plausible, return an empty array [].
Be concise. Do NOT fabricate issues — if unsure, skip it."""


def load_final(sample_name):
    path = PROJECT / 'data' / 'work' / f'final_{sample_name}.json'
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def get_section_data(output, section_name):
    caps = output.get('capabilitiesList', [{}])
    if not caps:
        return None
    return caps[0].get(section_name)


def truncate_for_llm(data, max_chars=12000):
    text = json.dumps(data, indent=1)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n... (truncated)"


def query_llm(client, section_name, section_json):
    user_msg = f"Section: {section_name}\n\n```json\n{section_json}\n```"
    try:
        resp = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.1,
            max_tokens=1500,
        )
        text = resp.choices[0].message.content.strip()
        start = text.find('[')
        end = text.rfind(']')
        if start != -1 and end != -1:
            return json.loads(text[start:end+1])
        return [{"field": "parse_error", "issue": f"Could not parse LLM response: {text[:200]}", "severity": "low"}]
    except Exception as e:
        return [{"field": "api_error", "issue": str(e), "severity": "low"}]


def validate(sample_name):
    output = load_final(sample_name)
    if output is None:
        return {'sample': sample_name, 'error': f'Final output not found for {sample_name}'}

    env_path = PROJECT / '.env'
    if env_path.exists():
        try:
            from dotenv import load_dotenv
            load_dotenv(env_path, override=True)
        except ImportError:
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ[k.strip()] = v.strip()

    api_key = os.environ.get('GROQ_API_KEY')
    if not api_key:
        return {
            'sample': sample_name,
            'error': 'LLM QC unavailable — GROQ_API_KEY not set',
            'advisories': [],
        }

    try:
        from groq import Groq
        client = Groq(api_key=api_key)
    except ImportError:
        return {
            'sample': sample_name,
            'error': 'LLM QC unavailable — groq package not installed',
            'advisories': [],
        }
    except Exception as e:
        return {
            'sample': sample_name,
            'error': f'LLM QC unavailable — {e}',
            'advisories': [],
        }

    all_advisories = {}
    for sec_name in BATCH_SECTIONS:
        data = get_section_data(output, sec_name)
        if data is None:
            continue
        section_json = truncate_for_llm(data)
        findings = query_llm(client, sec_name, section_json)
        if findings:
            all_advisories[sec_name] = findings

    return {
        'sample': sample_name,
        'advisories': all_advisories,
        'sections_checked': len([s for s in BATCH_SECTIONS if get_section_data(output, s) is not None]),
        'total_findings': sum(len(v) for v in all_advisories.values()),
    }


def print_report(report):
    print(f"\n{'='*70}")
    print(f"  LLM QC (ADVISORY) — {report['sample']}")
    print(f"  *** LLM ADVISORY — may hallucinate, NOT authoritative ***")
    print(f"{'='*70}")

    if 'error' in report:
        print(f"  Status: {report['error']}")
        return

    print(f"  Sections checked:   {report['sections_checked']}")
    print(f"  Total findings:     {report['total_findings']}")

    advisories = report.get('advisories', {})
    if not advisories:
        print("  No plausibility issues flagged.")
    else:
        for sec, findings in advisories.items():
            print(f"\n  [{sec}]")
            for f in findings[:5]:
                sev = f.get('severity', '?')
                print(f"    [{sev.upper()}] {f.get('field', '?')}: {f.get('issue', '?')}")
            if len(findings) > 5:
                print(f"    ... and {len(findings) - 5} more")
    print()


if __name__ == '__main__':
    name = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    r = validate(name)
    print_report(r)
