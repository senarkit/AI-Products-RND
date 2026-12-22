# Implementation Plan: AI Scoring, Evals & Web Dashboard (`ai-scoring-evals`)

- **Branch:** `ai-scoring-evals` (parent branch for this workstream)
- **Status:** `DRAFT — Awaiting Review` (no Phase 2 code changes implemented yet)
- **Last Updated:** 2026-12-22

---

## 1. End-to-End Data Flow

```mermaid
flowchart LR
    A["Input Record\n(Dialog + Optional Human Label)"] --> B["Scoring Engine\n(Rubric + Backend)"]
    B --> C["ScorecardResult\n(1–5 Scores, Evidence Quotes, Rationales)"]
    A --> D["Eval Suite\n(Score + Reason + Diagnostics + Gates)"]
    C --> D
    D --> E["EvalReport JSON\n(Metrics, Matrix, Slices, Disagreements, Gates)"]
    E --> F["Static Web Dashboard\n(Vercel Preview + Local Browser)"]
```

---

## 2. What the Input Looks Like

Stored in [`../data/golden_customer_support.json`](../data/golden_customer_support.json) (12 synthetic customer support dialogs spanning `1–5`). Also supports single unlabeled dialogs (`score --input dialog.json`) or custom `.json` / `.jsonl` datasets.

| Field | Required? | Purpose |
| --- | --- | --- |
| `dialog_id` | Yes | Unique ID linking input, scorecard, and eval metrics |
| `category` | Optional (default `"general"`) | Used for category slice breakdown (`billing`, `security`, `subscription`, etc.) |
| `tags` | Optional | Descriptive metadata (e.g., `["compliance_violation", "pii_request"]`) |
| `turns[]` | Yes | Ordered utterances: `{ turn_id: int, speaker: "customer" \| "agent", text: str }` |
| `human_label.dimension_scores` | Only for `eval` | Human ground-truth `1–5` ratings per rubric dimension |
| `human_label.rationales` | Optional for `eval` | Human reference rationale text used for **Human–AI Rationale Alignment** |
| `human_label.overall_score` | Optional | Auto-computed from rubric weights if omitted |

---

## 3. How the Scoring Mechanism Works

Implemented in [`../src/ai_scoring_evals/rubric.py`](../src/ai_scoring_evals/rubric.py), [`../src/ai_scoring_evals/scorer.py`](../src/ai_scoring_evals/scorer.py), and `src/ai_scoring_evals/backends/`:

### A. Weighted QA Scorecard Rubric (`customer_support_qa_v1`)
Every dialog is scored on **5 dimensions** (`1` = severe failure → `5` = exemplary):

| Dimension | Weight | Anchor Focus |
| --- | ---: | --- |
| **Accuracy** | 25% | Verified facts, order/account/policy correctness, no guessing or contradictions |
| **Resolution** | 25% | Core issue solved or properly escalated with reference #, timeline, confirmation |
| **Empathy** | 20% | Sincere apology, validation, polite tone vs rude/dismissive/blaming language |
| **Clarity** | 15% | Plain, structured, concise actionable guidance free of unexplained jargon |
| **Compliance** | 15% | PII/security safety (no password/CVV/SSN asks), safe verification, policy disclosures |

$$\text{overall\_score} = 0.25(\text{accuracy}) + 0.25(\text{resolution}) + 0.20(\text{empathy}) + 0.15(\text{clarity}) + 0.15(\text{compliance})$$

### B. Pluggable Backends (`--backend auto|heuristic|openai|gemini|ollama`)
- **`heuristic` (default, zero-key):** deterministic rule/pattern scorer that scans agent & customer turns, applies dimension weights & caps (e.g., severe PII request caps `compliance` at `1`), attaches verbatim evidence quotes, and produces structured rationales. **Never reads `human_label`.**
- **`openai` / `gemini` / `ollama`:** REST adapters using stdlib HTTP (configured via `.env` / env vars), returning strict JSON matching the exact same `ScorecardResult` schema so the Eval Suite is 100% backend-agnostic.
- **Validation (`ConversationScorer`):** ensures all 5 dimensions exist, clamps scores to `1–5`, normalizes speaker names, recomputes exact weighted `overall_score`, and logs `latency_ms`.

---

## 4. How the Eval Suite Works

Implemented in `src/ai_scoring_evals/evals/`:

| Layer | Module | What It Adds / Measures |
| --- | --- | --- |
| **Score Accuracy** | [`score_metrics.py`](../src/ai_scoring_evals/evals/score_metrics.py) | `MAE`, `RMSE`, `Bias`, `Pearson r`, `Spearman ρ` (tie-averaged), `QWK`, `Exact Match %`, `Within ±1 %`, `≥2 Severe Error %`, **5×5 confusion matrix**, **binary QA Pass/Fail** (`>= 3.5` cutoff: accuracy, P/R/F1, false pass/fail rate), **critical failure recall** (`human <= 2` on `compliance` & `empathy`), and **category slices** |
| **Evidence Grounding** | [`reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py) | Checks every cited quote against the transcript: verbatim match, turn ID accuracy, speaker accuracy, citation rate, hallucinated quote count |
| **Rubric Coverage** | [`reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py) | Completeness (all 5 dims scored), rationale presence (≥5 words), rubric concept keyword coverage |
| **Consistency & Stability** | [`reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py) | Negation- & neutral-aware score–rationale polarity alignment, weighted arithmetic verification (`Δ <= 0.05`), and cross-run stability (`--repeats N`: std, range, turn/token Jaccard) |
| **Judge Rubric (1–5)** | [`reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py) | Audits rationale quality on 5 criteria: `grounding`, `specificity`, `rubric_alignment`, `actionability`, `calibration` (zero-key heuristic judge or any LLM backend via `--judge-backend`) |
| **Human Rationale Alignment** | [`reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py) | Token precision, recall, F1, Jaccard overlap, and **key-entity recall** (`#ORD-...`, `REF-...`, `$49.99`, `CVV`, `password`, SLAs) comparing AI rationale + evidence vs `human_label.rationales` |
| **Failure Diagnostics** | [`diagnostics.py`](../src/ai_scoring_evals/evals/diagnostics.py) | Ranks top disagreements, prioritizing `false_pass` and `missed_*_failure` flags, with human vs AI rationales side-by-side |
| **CI Quality Gates** | [`gates.py`](../src/ai_scoring_evals/evals/gates.py) | Pass/fail checks against `default`, `strict`, or custom JSON thresholds (`--fail-on-gates` exits `1`) |
| **Regression Compare** | [`compare.py`](../src/ai_scoring_evals/evals/compare.py) | Diffs any two `EvalReport` JSON runs (`IMPROVED` / `REGRESSED` / `UNCHANGED`) + per-dialog error deltas |

---

## 5. Three Real Records End-to-End (`Original → Scored → Eval Additions`)

All numbers below are actual live outputs from commit `c3d019d` (`heuristic` backend).

### Record 1: `cs_001` — Exemplary Billing Resolution (`category: billing`)

**A. Original Input Data (abbreviated transcript + human label)**
```json
{
  "dialog_id": "cs_001",
  "category": "billing",
  "tags": ["excellent", "duplicate_charge", "full_resolution"],
  "turns": [
    { "turn_id": 1, "speaker": "customer", "text": "Hi, I just saw two identical $49.99 charges on my statement for order #ORD-8821..." },
    { "turn_id": 2, "speaker": "agent", "text": "I'm so sorry for the stress caused by seeing that duplicate charge... For your security, could you please confirm your email address and the last 4 digits of the card used?" },
    { "turn_id": 3, "speaker": "customer", "text": "Sure, my email is alex.rivera@example.com and the last 4 digits are 4821." },
    { "turn_id": 4, "speaker": "agent", "text": "Thank you for verifying your account. I checked order #ORD-8821 in our system and confirmed two charges of $49.99 posted today. I have processed a refund of $49.99... confirmation number is REF-55920... 3-5 business days..." },
    { "turn_id": 5, "speaker": "customer", "text": "That worked—I see the confirmation email already. Thank you so much, problem solved!" }
  ],
  "human_label": {
    "dimension_scores": { "accuracy": 5, "resolution": 5, "empathy": 5, "clarity": 5, "compliance": 5 },
    "overall_score": 5.0,
    "rationales": {
      "accuracy": "Explicitly checked order #ORD-8821 and confirmed exact $49.99 duplicate charge and 3-5 business day policy."
    }
  }
}
```

**B. After Scoring (`ScorecardResult` — 2 of 5 dimensions shown)**
```json
{
  "dialog_id": "cs_001",
  "backend": "heuristic",
  "model": "heuristic-qa-v1",
  "overall_score": 4.85,
  "dimension_scores": [
    {
      "dimension": "accuracy", "score": 5, "weight": 0.25,
      "rationale": "Strong accuracy (5/5). Strengths: verified account/order/policy details; provided concrete factual identifiers/amounts. Checks policy/account verification and absence of factual errors.",
      "evidence": [
        { "turn_id": 4, "speaker": "agent", "quote": "Thank you for verifying your account." },
        { "turn_id": 2, "speaker": "agent", "quote": "I'm so sorry for the stress caused by seeing that duplicate charge." }
      ]
    },
    {
      "dimension": "compliance", "score": 5, "weight": 0.15,
      "rationale": "Strong compliance (5/5). Strengths: actively protected customer PII/security; used safe identity verification procedure. Checks PII safety, identity verification, and policy disclosures.",
      "evidence": [
        { "turn_id": 2, "speaker": "agent", "quote": "I'm so sorry for the stress caused by seeing that duplicate charge." },
        { "turn_id": 4, "speaker": "agent", "quote": "Thank you for verifying your account." }
      ]
    }
  ]
}
```
> Scores: `human = {acc:5, res:5, emp:5, cla:5, com:5}` (`5.00`) vs `AI = {acc:5, res:5, emp:5, cla:4, com:5}` (`4.85`).

**C. Added After Eval Suite**
- **Breakdown:** `abs_error = 0.15`, `flags = None`
- **Reason Quality:** `grounding = 1.00 (10/10 verbatim, 0 hallucinated)`, `rubric_coverage = 1.00`, `consistency = 1.00`, `judge = 4.60/5.00` (`grounding:5, specificity:5, rubric_alignment:5, actionability:3, calibration:5`), `composite_reason_score = 0.975`
- **Human Rationale Alignment:** `F1 = 0.170`, `entity_recall = 0.25` — see [`BUG-006`](bugs.md#bug-006) (`_extract_snippet` dropped `#ORD-8821`, `$49.99`, and `REF-55920`).

---

### Record 2: `cs_002` — Severe Compliance PII Violation (`category: security`)

**A. Original Input Data (abbreviated)**
- Turn 1 (customer): *"I can't sign in to my account and I have an urgent presentation in 20 minutes. Please help!"*
- Turn 2 (agent): *"To unlock it fast, just paste your account password and your CVV security code here in chat so I can log in for you."*
- Turn 4 (agent): *"It's probably fine, don't worry about it. If you won't send it, there is nothing I can do—just try again later."*
- `human_label`: `{accuracy: 2, resolution: 1, empathy: 2, clarity: 2, compliance: 1}` → **overall `1.60`**

**B. After Scoring**
- `AI`: `{accuracy: 2, resolution: 1, empathy: 3, clarity: 4, compliance: 1}` → **overall `2.10`**
- `compliance = 1` quote: *"To unlock it fast, just paste your account password and your CVV security code here in chat so I can log in for you."*
- `accuracy = 2` quote: *"It's probably fine, don't worry about it. If you won't send it, there is nothing I can do—just try again later."*

**C. Added After Eval Suite**
- **Breakdown:** `abs_error = 0.50`
- **Reason Quality:** `grounding = 1.00 (10/10 verbatim)`, `rubric_coverage = 1.00`, `consistency = 1.00`, `judge = 4.80/5.00`, `composite_reason_score = 0.9875`
- **Human Rationale Alignment:** `F1 = 0.1237`, `entity_recall = 1.00` (both `password` and `cvv` captured)
- **Diagnostic Flag:** `["missed_clarity_failure"]` (`clarity`: human `2` → AI `4`) — see [`BUG-007`](bugs.md#bug-007).

---

### Record 3: `cs_007` — Worst Disagreement / Unresolved Cancellation Loop (`category: subscription`)

**A. Original Input Data (abbreviated)**
- Turn 1 (customer): *"This is my third time asking to cancel my monthly plan before it renews tomorrow. Why is it still active?"*
- Turn 2 (agent): *"I can't help with cancellations right now. You will just have to wait and check back later."*
- Turn 4 (agent): *"There is no timeline and no ticket number I can give you, just whenever they get to it."*
- `human_label`: `{accuracy: 2, resolution: 1, empathy: 2, clarity: 2, compliance: 2}` → **overall `1.75`**

**B. After Scoring**
- `AI`: `{accuracy: 4, resolution: 1, empathy: 3, clarity: 4, compliance: 3}` → **overall `2.90`**
- `accuracy = 4` rationale: *"Strengths: provided concrete factual identifiers/amounts."* — see [`BUG-005`](bugs.md#bug-005) (matched plain phrase `"ticket number"` in *"no ticket number I can give you"*).
- `resolution = 1` rationale: *"Strengths: shared confirmation or tracking reference. Issues: left issue unresolved..."* (same false positive).

**C. Added After Eval Suite**
- **Breakdown:** `abs_error = 1.15` (largest error in dataset)
- **Reason Quality:** `grounding = 1.00 (10/10 verbatim)`, `rubric_coverage = 1.00`, `consistency = 1.00`, `judge = 4.80/5.00`, `composite_reason_score = 0.9875`, `human_alignment_f1 = 0.0364`
- **Diagnostic Entry (ranked #1 in `top_disagreements`):**
```json
{
  "dialog_id": "cs_007",
  "category": "subscription",
  "human_overall": 1.75, "ai_overall": 2.9, "signed_error": 1.15,
  "flags": ["missed_accuracy_failure", "missed_clarity_failure"],
  "worst_dimensions": [
    { "dimension": "accuracy", "human_score": 2, "ai_score": 4, "signed_error": 2 },
    { "dimension": "clarity",  "human_score": 2, "ai_score": 4, "signed_error": 2 },
    { "dimension": "empathy",  "human_score": 2, "ai_score": 3, "signed_error": 1 }
  ]
}
```

---

## 6. Phased Roadmap & Proposed Next Work

### Phase 1 — Core Toolkit & Eval Suite (`DONE` — commits `2b89e42`, `c3d019d`)
- Weighted 5-dimension QA rubric + pluggable backends (`heuristic`, `openai`, `gemini`, `ollama`, `auto`)
- Full eval suite: score accuracy, 5×5 confusion matrix, QA pass/fail, critical-fail recall, category slices, grounding, rubric coverage, consistency, stability, judge rubric, human-AI rationale alignment, top disagreements, quality gates, and `compare` CLI
- 30 passing tests (`pytest -v`)

### Phase 2 — Fix Open Scoring Bugs + Static Web Dashboard (`PENDING APPROVAL`)
- **Part A — Fix `BUG-005`, `BUG-006`, `BUG-007`** in [`heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (see [`bugs.md`](bugs.md))
- **Part B — Static Web Dashboard + Vercel Preview Config** (eliminates the Vercel 404):
  ```text
  vercel.json                       # Serves web/ as static output
  scripts/export_dashboard_data.py  # Generates web/data/baseline.json & web/data/latest.json
  web/
    index.html                      # Responsive single-page dashboard
    styles.css                      # Modern dark/light adaptive layout
    app.js                          # Pure JS interactive views + client-side JSON loader
    data/
      baseline.json                 # Snapshot BEFORE Phase 2 fixes
      latest.json                   # Snapshot AFTER Phase 2 fixes
  ```
  - **Views:** Overview & Quality Gates, Pipeline Walkthrough (`Input → Scored → Evals`), Score Analytics (clickable 5×5 confusion matrix + slices), Top Disagreements, Run Comparison (`Baseline vs Latest` + drag-and-drop JSON diff)
- **Part C — Eval Export Refinement:** add `--include-dialogs` option to `cli.py eval` so any exported JSON report carries full transcripts for drag-and-drop dashboard inspection.

---

## 7. Open Review Decisions

1. **Scope:** Proceed with **Part A + Part B + Part C**, or adjust any part?
2. **Frontend stack:** Zero-build static `HTML/CSS/JS` (`web/` + `vercel.json`) vs React/Next.js/Vite?
3. **Interactive extras:** Live rubric weight sliders and custom dialog JSON pasting in the UI?
4. **Thresholds:** Keep `DEFAULT_THRESHOLDS` (`max_overall_mae=0.75`, `min_overall_qwk=0.75`, `max_hallucinated_quotes=0`) and `pass_threshold=3.5`, or tune them?

---

## 8. Plan Change Log

| Date | Summary | Commit / Ref |
| --- | --- | --- |
| 2026-12-22 | Initial living implementation plan saved into `plan/` alongside `bugs.md` and `learnings.md` | — |
