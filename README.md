# AI-Products-RND

Research & prototypes for AI product opportunities.

## AI Dialog QA Scoring & Evals (`ai-scoring-evals`)

A zero-dependency Python toolkit for scoring **human–agent customer support dialogs** with a weighted multi-dimensional QA scorecard and evaluating both **score accuracy** and **rationale quality**.

> **Living Docs:** See [`plan/`](plan/README.md) for the current [implementation plan](plan/implementation-plan.md), [bug & gap log](plan/bugs.md), and [project learnings](plan/learnings.md).

### Live Dashboard (Vercel Preview)

- **All `ai-scoring-evals` Deployments:** https://vercel.com/senarkit-2234s-projects/ai-products-rnd
- **Latest Preview (`6d26721`):** https://ai-products-1ni31u8gp-senarkit-2234s-projects.vercel.app

*(Vercel creates a unique preview URL on every push to `ai-scoring-evals`; use the Vercel project link above to open the newest build if a newer commit was pushed.)*

### Features

1. **Pluggable Scoring Backends**
   - `heuristic` (default, zero-key): deterministic local baseline with verbatim evidence quotes and grounded rationales.
   - `openai`: OpenAI (or OpenAI-compatible) Chat Completions adapter (`OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL`).
   - `gemini`: Google Gemini `generateContent` adapter (`GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_BASE_URL`).
   - `ollama`: Local Ollama HTTP API adapter (`OLLAMA_BASE_URL`, `OLLAMA_MODEL`).
   - `auto`: selects OpenAI → Gemini → Ollama if configured, else falls back cleanly to `heuristic`.

2. **Weighted Multi-Dimensional QA Scorecard (1–5)**
   | Dimension | Weight | Focus |
   | --- | ---: | --- |
   | Accuracy | 25% | Factual/policy correctness, verification, no guessing/contradictions |
   | Resolution | 25% | Core issue resolution, ownership, timelines, references |
   | Empathy | 20% | Warmth, acknowledgment of frustration, polite tone |
   | Clarity | 15% | Concise plain language, structured steps, minimal jargon |
   | Compliance | 15% | PII/security safety, identity verification, policy disclosures |

   Each dimension returns a `1–5` score, verbatim `evidence` quotes (`turn_id`, `speaker`, `quote`), and a concise `rationale`.

3. **Full Eval Suite**
   - **Score accuracy vs human labels** (overall & per-dimension): `MAE`, `RMSE`, `Bias`, `Pearson r`, `Spearman ρ`, `QWK` (Quadratic Weighted Kappa), `Exact Match %`, `Within ±1 %`, `≥2 Severe Error %`, **5×5 confusion matrix**, **binary QA Pass/Fail metrics** (precision, recall, F1, false pass/fail rates), **critical failure recall** (`compliance <= 2`, `empathy <= 2`), and **category slice breakdown**.
   - **Reason quality**:
     - **Evidence Grounding:** verbatim/normalized quote verification, turn ID & speaker accuracy, citation rate, hallucinated quote count.
     - **Rubric Coverage:** dimension completeness, rationale presence, rubric concept keyword coverage.
     - **Consistency:** negation- and neutral-aware score–rationale polarity alignment, weighted overall arithmetic check, and optional **cross-run stability** (`--repeats N`).
     - **Human–AI Rationale Alignment:** token precision/recall/F1, Jaccard overlap, and key-entity recall (order/ticket IDs, amounts, SLAs, security terms) against human reference rationales.
     - **Judge Rubric (1–5):** `grounding`, `specificity`, `rubric_alignment`, `actionability`, `calibration` (zero-key heuristic judge by default, or any LLM backend via `--judge-backend`).
   - **Diagnostics, Quality Gates & Regression Diffs:**
     - Automatic **top disagreements** ranking false passes, missed critical failures, and largest errors.
     - CI-ready **quality gates** (`--gates default|strict|<file.json> --fail-on-gates`).
     - **Run comparison** (`compare base.json candidate.json`) tracking metric deltas and per-dialog improvements/regressions.

4. **Synthetic Golden Dataset**
   - Includes [`data/golden_customer_support.json`](data/golden_customer_support.json): 12 realistic customer support dialogs covering the full 1–5 quality spectrum (exemplary billing/fraud resolutions, PII violation, rude tone, jargon overload, unresolved loop, policy guessing, terse skipped verification, etc.) with human reference scores and rationales.

### Quickstart

No third-party runtime packages or API keys are required to run locally (Python 3.10+).

```bash
# Optional: install editable so `ai-scoring-evals` is on PATH
pip install --no-build-isolation -e .

# Or run directly with PYTHONPATH=src
PYTHONPATH=src python3 -m ai_scoring_evals backends
PYTHONPATH=src python3 -m ai_scoring_evals score --dialog-id cs_001
PYTHONPATH=src python3 -m ai_scoring_evals eval --repeats 2 --gates default --fail-on-gates
PYTHONPATH=src python3 -m ai_scoring_evals eval --format json --output reports/baseline.json
PYTHONPATH=src python3 -m ai_scoring_evals compare reports/baseline.json reports/candidate.json --format markdown
```

### Using an LLM Backend

Copy [`.env.example`](.env.example) and export the relevant environment variables:

```bash
# OpenAI
export OPENAI_API_KEY="sk-..."
export OPENAI_MODEL="gpt-4o-mini"
PYTHONPATH=src python3 -m ai_scoring_evals eval --backend openai --judge-backend openai

# Gemini
export GEMINI_API_KEY="AIza..."
export GEMINI_MODEL="gemini-2.0-flash"
PYTHONPATH=src python3 -m ai_scoring_evals eval --backend gemini --judge-backend gemini

# Ollama (local)
export OLLAMA_MODEL="llama3.1:8b"
export OLLAMA_BASE_URL="http://localhost:11434"
PYTHONPATH=src python3 -m ai_scoring_evals eval --backend ollama
```

### Python API

```python
from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.dataset import load_golden_dataset
from ai_scoring_evals.evals import EvalSuite

examples = load_golden_dataset()
scorer = ConversationScorer("heuristic")  # or "openai", "gemini", "ollama", "auto"
report = EvalSuite(scorer).run(examples, repeats=2)

print(report.score_eval.overall)
print(report.reason_eval.composite_reason_score)
```

### Running Tests

```bash
pytest
```
