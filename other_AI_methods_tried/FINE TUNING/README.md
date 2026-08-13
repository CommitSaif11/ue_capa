# PRISM AI - UE Capability Parser (AI Layer)

This repository contains the **AI Intelligence Layer** for the Samsung PRISM UE Capability Parser project.

It includes:
- Local LLM integration using **Ollama + Qwen**
- Semantic validation
- Human-readable AI summary generation
- Streamlit Dashboard for visualization

---

## Folder Structure
```text
PRISM/
├── backend/
│   ├── api.py
│   ├── ai_processor.py
│   └── requirements.txt
├── fine_tuning/
│   ├── data/
│   ├── prepare_data.py
│   └── fine_tune_cpu.py
├── streamlit_prism.py
└── README.md
```

---

## How to Run

### 1. Backend Setup

```bash
cd backend
pip install -r requirements.txt
uvicorn api:app --reload --port 8000
```

### 2. Run Streamlit Dashboard

```bash
streamlit run streamlit_prism.py
```

## How to Connect Your Rule-Based Parser with this AI Processor

Currently, `api.py` uses a dummy parsed structure because the original parser is not included.
To connect your real parser:

1. Open `backend/api.py`
2. Replace the dummy `parsed_data` dictionary with the actual output of your parser.
3. Pass the real parsed JSON into the `enrich_output()` function from `ai_processor.py`.

Example:

```python
from your_parser_module import parse_capability_log

# Inside the /upload endpoint
parsed_data = parse_capability_log(text)   # Your real parser
enriched_data = enrich_output(parsed_data)
return enriched_data
```

The `enrich_output()` function expects a dictionary and will add:
- `ai_summary`
- `ai_confidence`
- `ai_validation`
- `ai_anomalies`


## Requirements

- Python 3.10+
- Ollama installed with qwen3.5:9b (or any similar model)
- FastAPI + Streamlit


## Note

The AI logic and dashboard are functional. The rule-based parser needs to be connected from the main repository.
