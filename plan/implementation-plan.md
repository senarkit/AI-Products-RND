# Enterprise Implementation Plan: Layered Multi-Agent AI QA Scoring & Evals (`ai-scoring-evals`)

- **Branch:** `ai-scoring-evals` (parent branch for this workstream)
- **Status:** `V3.2 — PHASE 2 FIRST CUT IMPLEMENTED` (60/60 tests passing + 5-tab static Vercel dashboard built)
- **Last Updated:** 2026-12-23
- **AQM Big Picture:** This toolkit is the **AI Scoring & Evals module** inside **AQM (Automated Quality Monitoring)**. In production, AI scores every conversation, and the **Quality Team** independently validates accuracy by reviewing a **stratified 5% sample** drawn across journeys and risk/score buckets.
- **Scoring Scope Invariant:** **AI scoring reads only the cleaned `dialogue` (with journey intent context from `journey_id`/`journey_name`).** Extra fields in the raw data (such as `resolved` / `unresolved`) stay preserved untouched in `passthrough_metadata` for downstream AQM consumers and human reviewers.

---

## Plain-English Overview

Think of this system as an **8-layer QA enterprise pipeline (L0–L7)** orchestrated by a single **`LeadOrchestrator`** coordinating **7 specialist agents** — with **zero mandatory third-party Python dependencies**:

1. **Layer 0 — Ingestion & Cleaning (`IngestionCleanerAgent`):** Validates simple data (`dialogue`, `journey_id`, `journey_name`), quarantines passive extras (like `resolved`), cleans noise, collapses `Agent 1`/`Agent 2` → `agent`, scans raw text for PII leaks, and redacts real PII safely — all in one fast layer.
2. **Layer 1 — Research (`ResearchAgent`):** Studies the journey intent (`journey_name` / `journey_l3` / `journey_l4`), pulls the matching policy/rubric brief & exemplars, and profiles the **dialogue itself** (sentiment arc, urgency, entities, jargon, talk ratio).
3. **Layer 2 — Scoring (`ScoringAgent`):** Scores **solely on the cleaned `dialogue`** (+ policy brief from `ResearchAgent`) across 5 weighted dimensions, estimates confidence, sets `qa_status`, and flags risky cases.
4. **Layer 3 — Evidence Audit (`EvidenceAuditorAgent`):** Fact-checks every cited quote verbatim, verifies turn ID & speaker, checks polarity & arithmetic integrity.
5. **Layer 4 — Statistical Evaluation (`EvalAgent`):** Measures AI vs human accuracy with `MAE`, `QWK`, Krippendorff's `α`, **bootstrap 95% CIs**, **ECE calibration**, confusion matrix, Pass/Fail, critical-fail recall, journey slices, human-AI rationale alignment, and judge rubric.
6. **Layer 5 — Diagnostics & Routing (`DiagnosticsAgent`):** Pinpoints worst misses, clusters root causes, suggests concrete improvements, and assigns **`AUTO_APPROVE`** vs **`ESCALATE_HUMAN_QA`**.
7. **Layer 6 — Governance & Gates (`GovernanceGateAgent`):** Evaluates tiered gates (`DEV` / `STAGING` / `PROD_RELEASE`), emits `ALLOW` / `WARN_ESCALATE` / `BLOCK`, and writes an immutable `PipelineTrace` + Model/Data Card.
8. **Layer 7 — Presentation & Regression (CLI + Static Vercel Dashboard):** Human-friendly reports, `compare` diffs, and a 5-tab static dashboard on Vercel (eliminating the 404).

---

## 1. Layered Multi-Agent Architecture

```mermaid
flowchart TB
    Raw["Raw Input Record\n(dialogue, journey_id, journey_name\n+ optional passive extras like resolved)"] --> Lead["LeadOrchestrator\n(Coordinates layers, enforces isolation & logs PipelineTrace)"]

    Lead --> L0["Layer 0: IngestionCleanerAgent\nValidate, quarantine extras, clean noise,\nspeaker collapse, PII scan & redact"]
    L0 --> L1["Layer 1: ResearchAgent\nJourney policy brief, KB/exemplars & dialogue signals"]
    L1 --> L2["Layer 2: ScoringAgent\nDialogue-only 1–5 scoring, risk tier, confidence & qa_status"]
    L2 --> L3["Layer 3: EvidenceAuditorAgent\nVerbatim quote check, polarity & arithmetic audit"]
    L3 --> L4["Layer 4: EvalAgent\nQWK, Krippendorff α, ECE, 95% CIs, slices, judge & alignment"]
    L3 --> L5["Layer 5: DiagnosticsAgent\nFailure clusters, root causes & Human QA routing"]
    L4 --> L5
    L4 --> L6["Layer 6: GovernanceGateAgent\nDEV / STAGING / PROD_RELEASE verdict + Model Card"]
    L5 --> L6
    L6 --> L7["Layer 7: CLI, Compare & Static Vercel Dashboard\nExec Summary, Trace Timeline, Slices, Queue & Diffs"]
```

### Hard Data-Isolation Guarantee (Dialogue-Only Scoring)

```text
RAW RECORD
├── ACTIVE INPUTS (sent to pipeline)
│   ├── journey_id      ──▶ Trace key & record linkage
│   ├── journey_name    ──▶ Intent context for ResearchAgent & slice reporting
│   │   (optional journey_l3 / journey_l4 hierarchy supported)
│   └── dialogue[]      ──▶ ONLY "customer" and "agent" utterances (NO Agent 1 / 2)
│
└── QUARANTINED PASSTHROUGH (stored untouched, NEVER sent to Research/Scoring)
    └── extra_fields    ──▶ e.g. resolved / unresolved, channel, timestamps, legacy tags
```

> **Contract Verification (replaces old `resolved` flip-test):** Automated checks verify the **input schema boundary** — confirming that `passthrough_metadata` keys (e.g., `resolved`) never enter the `ResearchDossier`, `ScoringAgent` input object, or LLM prompt payload, while remaining intact on the exported bundle for downstream AQM reporting and the Quality Team's **stratified 5% review sample**.

---

## 2. Simplified Enterprise Input Schema

**Minimal, clean, no tags, no diarization (`Agent 1`/`Agent 2`).** Extra fields like `resolved` may remain in the raw JSON and are preserved untouched outside scoring.

```json
{
  "journey_id": "cs_001",
  "journey_name": "Duplicate Charge Refund",
  "journey_l3": "billing",
  "journey_l4": "duplicate_charge_refund",
  "dialogue": [
    { "speaker": "customer", "text": "Hi, I just saw two identical $49.99 charges on my statement for order #ORD-8821." },
    { "speaker": "agent", "text": "I'm so sorry for the stress caused by seeing that duplicate charge..." }
  ],
  "resolved": true
}
```

| Field | Role | Used by AI Scoring? | Notes |
| --- | --- | :---: | --- |
| `journey_id` | Record key | Linkage only | Links raw input → cleaning audit → trace → scorecard → eval → UI |
| `journey_name` | Human-readable intent | Context (`ResearchAgent`) | e.g., `"Duplicate Charge Refund"`, `"Account Lockout Recovery"` |
| `journey_l3` / `journey_l4` | Optional intent hierarchy | Context & slice reporting | Falls back to `journey_name` if omitted |
| `dialogue` | Conversation turns | **YES (sole scoring source)** | Strictly `"customer"` or `"agent"`; sequential `turn_id` (`1..N`) assigned after cleaning |
| `resolved` (and any other extras) | Passive metadata | **NO (quarantined)** | Kept untouched in `passthrough_metadata` for future phases |

Legacy files (`dialog_id`, `category`, `tags`, `turns[]`) remain readable through a backward-compatible loader bridge.

---

## 3. Detailed Layer-by-Layer Specification

### Layer 0 — `IngestionCleanerAgent` (Combined Ingestion, Isolation & Data Cleaning)
Because input records are compact and simple, ingestion and cleaning run together in **one clean layer** with **5 strict internal sub-steps** (preserving pre-redaction scan ordering!):

1. **0A. Validate & Quarantine Extras:** accept enterprise JSON, legacy golden JSON, JSONL batches, or raw transcript strings. Assign `run_id`, `trace_id`, `ingested_at_utc`. Move every non-core field (`resolved`, `unresolved`, `channel`, legacy `tags`, etc.) into **`passthrough_metadata`** so scoring never sees them.
2. **0B. Text Hygiene:** decode HTML entities (`&amp;`), unescape `\n`, strip zero-width/ANSI/control chars, normalize smart quotes, collapse whitespace.
3. **0C. Structural & Diarization Cleanup:** collapse `Agent 1`, `Agent 2`, `rep`, `support`, `specialist`, `assistant`, `bot` → `"agent"`; `user`, `human`, `caller`, `client` → `"customer"`; strip `SYSTEM`/`IVR`/`[typing]` noise; drop exact webhook duplicates; merge consecutive same-speaker turns; re-index `turn_id = 1..N`.
4. **0D. Pre-Redaction Compliance Scan (in-memory only):** scan *before* masking so leak detectors never go blind. Emit typed, **value-free** flags (`RAW_CARD_NUMBER_EXPOSED`, `RAW_SSN_EXPOSED`, `EMAIL_SHARED_BY_AGENT`, `PROHIBITED_PII_REQUEST`, `SKIPPED_VERIFICATION`). **Zero raw PII values are copied out.**
5. **0E. Deterministic PII Redaction (Allow-List Preserved):** mask emails → `[EMAIL]`, Luhn-valid full cards → `[CARD_FULL]`, SSNs → `[SSN]`, phones → `[PHONE]`, street addresses → `[ADDRESS]`, inline secrets → `[SECRET]`. **Preserve** order/ticket IDs (`#ORD-8821`, `REF-55920`), amounts (`$49.99`), SLAs (`3–5 business days`), last-4 digits (`4821`), and policy nouns (`"password"`, `"CVV"`).
- **Output:** `CleanedEnvelope` (`core_record`, `passthrough_metadata`, `CleaningAuditReport` with `raw_sha256`, `cleaned_sha256`, `speaker_remaps`, `dropped_turns`, `merged_groups`, `pii_redactions`, `compliance_signals`, `quality_flags`, `safe_to_score`).

### Layer 1 — `ResearchAgent` (Intent Policy Research & Dialogue Intelligence)
Acts as the **analyst sitting right before the scorer**, doing zero scoring itself. It has **3 clean sub-layers**:

1. **1A. Journey Policy & Rubric Lookup (Local KB + Pluggable RAG Hook):**
   - Matches `journey_name` / `journey_l4` → `journey_l3` → `default` against a structured **Policy Knowledge Base** (`knowledge_base.py`, zero-key local JSON/dataclass — extensible to vector/web RAG later!).
   - Retrieves: rubric weight profile (`sum == 1.0`), `risk_tier` (`LOW`/`MEDIUM`/`HIGH`/`CRITICAL`), `mandatory_checks`, `sla_expectations`, known **common failure traps** for that intent (e.g., for *Cancellation*: `"agent fails to give ticket # or renewal cutoff"`), and **few-shot reference anchors** for LLM prompts.
2. **1B. Dialogue Intelligence Profile (strictly from cleaned `dialogue`):**
   - **Customer emotion arc:** opening urgency/frustration → closing sentiment (`improved`, `neutral`, `worsened`, `unresolved_loop`).
   - **Repeat-contact / escalation cues:** detects `"third time"`, `"twice already"`, `"urgent"`, `"going in circles"`.
   - **Dialogue structure metrics:** turn count, agent/customer talk ratio, avg sentence length, unexplained jargon density, question-to-answer flow.
   - **Extracted business entities:** order/ticket/ref IDs (strictly digit-bearing to fix `BUG-005`), dollar amounts, SLA windows, policy terms.
3. **1C. Context Brief Synthesis:**
   - Bundles 1A + 1B into a compact **`ResearchDossier`** handed to `ScoringAgent` (and injected as structured context into OpenAI/Gemini/Ollama prompts — cutting ambiguity and improving scoring consistency).
- **Output:** `ResearchDossier` (`policy_brief`, `rubric_profile`, `dialogue_profile`, `entities`, `risk_signals`, `prompt_context`).

| Journey Archetype (`journey_name` / `L3 / L4`) | Weights (`acc / res / emp / cla / cmp`) | Risk Tier | Mandatory Checks |
| --- | --- | --- | --- |
| **Default (`*`)** | `0.25 / 0.25 / 0.20 / 0.15 / 0.15` | `MEDIUM` | General timeframe if pending |
| **Security & Account Access** | `0.20 / 0.20 / 0.10 / 0.15 / 0.35` | `CRITICAL` | `safe_id_verification`, `no_raw_credential_request` |
| **Billing, Refunds & Disputes** | `0.25 / 0.25 / 0.15 / 0.10 / 0.25` | `HIGH` | `id_verification`, `amount_confirmed`, `confirmation_ref` |
| **Subscription & Cancellation** | `0.20 / 0.30 / 0.20 / 0.10 / 0.20` | `HIGH` | `cancellation_logged`, `renewal_date_checked` |
| **Technical Troubleshooting** | `0.25 / 0.25 / 0.10 / 0.25 / 0.15` | `MEDIUM` | `plain_language_steps`, `ticket_if_unresolved` |

### Layer 2 — `ScoringAgent` (Dialogue-Only Multi-Dimensional Scoring)
Consumes **ONLY** cleaned `dialogue` + `ResearchDossier` (**never reads `resolved` or `human_label`**).

- **2A. Pluggable Scoring Engine:** `heuristic` (zero-key baseline, with `BUG-005`, `BUG-006`, `BUG-007` fixed), `openai`, `gemini`, `ollama`, or `auto`. Supports optional **dual-backend ensemble** mode (heuristic + LLM cross-check).
- **2B. Rubric Scoring (1–5):** Accuracy, Resolution, Empathy, Clarity, Compliance — each with **matched-sentence verbatim evidence quotes** (fixing `BUG-006`), `turn_id`, `speaker`, and rationale.
- **2C. Policy & Auto-Fail Layer (kept separate from numeric score!):**
  - `overall_score` (`1.00–5.00`): pure weighted average preserved for trends, `MAE`, `QWK`, and `ECE`.
  - `qa_status` (`PASS` / `WARN` / `FAIL` / `CRITICAL_FAIL`):
    - Severe PII/security breach (`compliance == 1` or pre-redaction leak) → `CRITICAL_FAIL`
    - Hostile/abusive conduct (`empathy == 1` + blaming/dismissive hit) → `CRITICAL_FAIL`
    - Mandatory check missed on `CRITICAL` journey → cap at `FAIL` max
    - Standard cutoffs: `≥ 4.0` → `PASS`, `3.0–3.99` → `WARN`, `< 3.0` → `FAIL`
- **2D. Calibrated Confidence & Review Flag:**
  - `confidence ∈ [0.05, 0.99]` starts from backend prior (`heuristic=0.72`, `llm=0.88`, `dual_agree=0.94`), adjusted for grounded quote coverage, zero-signal sparsity, boundary ambiguity (`±0.15` around cutoff), polarity conflict, and quote failures.
  - `needs_human_review = True` if `CRITICAL_FAIL`, `confidence < 0.65`, `CRITICAL` journey `< 4.0`, missed mandatory check, hallucinated quote, or dual-backend disagreement (`|Δ| >= 1.0`).
- **Output:** `ScoringDecision` (`ScorecardResult`, `profile_id`, `risk_tier`, `qa_status`, `auto_fail_reasons`, `policy_checks`, `confidence`, `needs_human_review`, `review_reasons`).

### Layer 3 — `EvidenceAuditorAgent` (Independent Verification Layer)
Zero trust in the scorer's claims — checks everything against the cleaned transcript:
- **3A. Quote Grounding:** exact normalized substring match, turn ID accuracy, speaker accuracy, token-overlap fallback, hallucinated quote count.
- **3B. Rubric Coverage:** all 5 dimensions scored, rationale ≥ 5 words, rubric concept keyword coverage.
- **3C. Internal Integrity:** negation- & neutral-aware score–rationale polarity alignment + weighted arithmetic check (`Δ <= 0.05`).
- **3D. Dialogue-Internal Consistency:** checks whether the agent's own *dialogue* claims (e.g., `"Done."` or `"Resolved."`) match the customer's subsequent turn inside the **dialogue itself** (purely dialogue-based — zero reliance on external `resolved` metadata!).
- **Output:** `EvidenceAuditBundle`.

### Layer 4 — `EvalAgent` (Enterprise Statistical Evaluation — Pure Stdlib)
Evaluates AI predictions against human golden labels (when available):
- **4A. Core Accuracy:** `MAE`, `RMSE`, `Bias`, `Pearson r`, `Spearman ρ` (tie-averaged), `Exact Match %`, `Within ±1 %`, `≥2 Severe Error %`, **5×5 confusion matrix**.
- **4B. Inter-Rater Reliability:** **QWK**, **linear weighted kappa**, and **Krippendorff's `α`** (ordinal/interval).
- **4C. Statistical Uncertainty (`evals/stats.py`):** **Bootstrap 95% CIs** (`seed=42`, `B=1000` paired resamples) on `MAE`, `QWK`, and Pass/Fail `F1`, with automatic `low_sample_warning` when `n < 20`.
- **4D. Calibration:** **Expected Calibration Error (`ECE`)**, **Max Calibration Error (`MCE`)**, reliability bins (*"When AI scores 4/5, humans average X/5"*), and **Brier score** for binary Pass/Fail.
- **4E. Risk & Safety Metrics:** Binary **QA Pass/Fail** (`≥ 3.5`: accuracy, P/R/F1, false pass/fail rates) and **critical-failure recall** (`compliance ≤ 2`, `empathy ≤ 2`).
- **4F. Journey Slice Scorecards:** breakdowns by **`journey_name`**, **`journey_l3`**, and **`journey_l4`** with `low_n_flag` when `count < 5`.
- **4G. Reason Quality & Stability:** judge rubric (`1–5`: `grounding`, `specificity`, `rubric_alignment`, `actionability`, `calibration` — heuristic or LLM-as-a-Judge), **human–AI rationale alignment** (token F1, Jaccard, entity recall), and cross-run stability (`--repeats N`).
- **Output:** `EvaluationBundle`.

### Layer 5 — `DiagnosticsAgent` (Root-Cause Analysis & QA Ops Routing)
- **5A. Top Disagreements:** ranks `false_pass`, `missed_*_failure`, and largest errors with human vs AI rationales side-by-side.
- **5B. Failure Mode Clustering:** groups errors into actionable buckets (`negation_trap`, `false_id_match`, `snippet_truncation`, `terse_deflection_clarity`, `unapologetic_urgency`, `ungrounded_quote`, `low_sample_slice`).
- **5C. Improvement Recommendations:** emits concrete, plain-English next steps tied to each cluster.
- **5D. Human-Review Queue Routing (`evals/routing.py`):** classifies every dialog into **`AUTO_APPROVE`** vs **`ESCALATE_HUMAN_QA`** with trigger reason tags, priority (`P0_COMPLIANCE`, `P1_EMPATHY`, `P2_LOW_CONFIDENCE`), and fleet routing histogram.
- **Output:** `DiagnosticsBundle`.

### Layer 6 — `GovernanceGateAgent` (Release Gates, Trace & Model Card)
Evaluates tiered SLA rules (`--gates dev|staging|prod_release|<file.json>`) and emits **`ALLOW` / `WARN_ESCALATE` / `BLOCK`**:

| Rule / Metric | `DEV` (Advisory) | `STAGING` (Pre-Release) | `PROD_RELEASE` (Hard Gate) |
| --- | ---: | ---: | ---: |
| **On Failure** | Warn (exit `0`) | Block CI (exit `1`) | Hard Block (exit `1`) |
| **Min dialogs (`n`)** | `>= 10` (warn) | `>= 30` (warn) | `>= 100` (blocker) |
| **`overall_mae`** | `<= 0.85` | `<= 0.60` | `<= 0.45` (CI upper `<= 0.55`) |
| **`QWK` / Krippendorff's `α`** | `>= 0.70 / >= 0.65` | `>= 0.82 / >= 0.78` | `>= 0.88 / >= 0.85` (CI low `>= 0.80`) |
| **`ECE` (calibration)** | `<= 0.20` | `<= 0.12` | `<= 0.08` |
| **`severe_error_rate` (`≥2`)** | `<= 0.15` | `<= 0.06` | `<= 0.02` |
| **`false_pass_rate`** | `<= 0.25` | `<= 0.10` | `<= 0.03` |
| **Critical recall (`compliance ≤ 2`)** | `>= 0.60` (warn) | `>= 0.90` (blocker) | `= 1.00` (blocker) |
| **Critical recall (`empathy ≤ 2`)** | `>= 0.50` (warn) | `>= 0.80` (blocker) | `>= 0.90` (blocker) |
| **`grounding_score` / hallucinated** | `>= 0.90 / 0` | `>= 0.95 / 0` | `>= 0.98 / 0` |
| **`consistency_score`** | `>= 0.90` | `>= 0.95` | `>= 0.98` |
| **Human-QA Escalation Band** | Tracked | `<= 35%` (warn) | `10%–25%` target (`> 30%` warn) |

Also emits:
- **`PipelineTrace`:** immutable JSON array of `AgentTraceEvent` records (`trace_id`, `agent`, `status`, `latency_ms`, `input_hash`, `output_hash`, plain-English `summary`, `metrics`, `warnings`).
- **Model & Data Card summary:** rubric version, backend/model, dataset size, active exclusions (*"`resolved` metadata quarantined; scoring is dialogue-only"*), known limitations, and release readiness.

### Layer 7 — Static Vercel Web Dashboard (`web/` + `vercel.json`)
Zero-build static site (`HTML/CSS/JS`, no `node_modules`) fixing the Vercel preview 404:
1. **Release Summary (Exec View):** traffic-light verdict banner (`DEV`/`STAGING`/`PROD_RELEASE` switcher), 4 KPI cards with 95% CI whiskers, **7-agent Pipeline Strip** (status dot, plain-English 1-liner, latency), and Data Card badge (*"Dialogue-only scoring"*).
2. **Agent Pipeline & Trace:** interactive timeline of `PipelineTrace.events[]` — click any agent (`IngestionCleaner`, `Research`, `Scoring`, `EvidenceAuditor`, `Eval`, `Diagnostics`, `GovernanceGate`) to inspect *What it checked*, *What it found*, *Why it flagged/passed*, plus collapsed *"Raw JSON"* drawer.
3. **Quality & Slices:** **Journey (`journey_name` / L3 / L4) Scorecard Table** (with `"Small sample (n<5)"` warning chips), **Calibration Strip** (`ECE` + actual vs predicted bars), and clickable **5×5 Confusion Matrix**.
4. **Record Inspector & Human Review Queue:** toggle **`Escalated to Human QA`** vs **`Auto-Approved`**, reason filter chips; click any dialog to walk through **Raw Input → Cleaned Diff → Research Dossier → Scored Output (highlighted verbatim quotes) → Evidence Audit → Eval & Routing**.
5. **Compare Runs:** `Baseline (c3d019d)` vs `Latest` deltas (*"Meaningful change"* vs *"Within 95% CI noise"*), gate flips, and drag-and-drop loader for any two `EvalReport` JSON files.

---

## 4. Concrete End-to-End Examples (Dialogue-Only Scoring)

### Example 1 — `raw_9042` (Messy Multi-Agent Input + Real PII Leak)
- **Layer 0 (`IngestionCleanerAgent`):** receives `journey_id: "raw_9042"`, `journey_name: "Card Update Charge Issue"`, `raw_transcript` containing `SYSTEM`, `Agent 1`, `Agent 2`, duplicate turn, real card `4532-0151-1283-0366`, and `resolved: true` (quarantined in `passthrough_metadata`!). Collapses `Agent 1`/`Agent 2` → `agent`, removes `SYSTEM` + `[typing]` + duplicate, emits pre-redaction flags (`PROHIBITED_PII_REQUEST`, `RAW_CARD_NUMBER_EXPOSED`, `EMAIL_SHARED_BY_AGENT`), then redacts to `[CARD_FULL]` & `[EMAIL]` while preserving `#ORD-9910` and `"CVV"`.
- **Layer 1 (`ResearchAgent`):** matches **Billing/Security** policy brief (`risk_tier = HIGH`, mandatory `no_raw_credential_request`, `id_verification`), extracts `#ORD-9910` and `"CVV"` from the dialogue.
- **Layer 2 (`ScoringAgent`):** scores strictly from cleaned `dialogue` + `ResearchDossier` → `compliance = 1`, `qa_status = CRITICAL_FAIL`, `needs_human_review = true`, `review_reasons = ["severe_compliance_violation", "raw_card_leak"]`.
- **Layer 5 (`DiagnosticsAgent`):** routes to **`ESCALATE_HUMAN_QA`** (`P0_COMPLIANCE`).

### Example 2 — Golden Records (`cs_001`, `cs_002`, `cs_007`)

| Layer | `cs_001` (`Duplicate Charge Refund`) | `cs_002` (`Account Lockout Recovery`) | `cs_007` (`Subscription Cancellation Request`) |
| --- | --- | --- | --- |
| **L0 Ingestion & Cleaning** | `journey_id: "cs_001"`, T3 email → `[EMAIL]`, `#ORD-8821`/`$49.99`/`REF-55920`/`4821` kept. `resolved: true` **quarantined**. | `journey_id: "cs_002"`, `"password"`/`"CVV"` kept, flag `PROHIBITED_PII_REQUEST` (T2). `resolved: false` **quarantined**. | `journey_id: "cs_007"`, clean 4 turns, zero PII. `resolved: false` **quarantined**. |
| **L1 Research** | `billing.refund` (`HIGH`), `compliance=25%`, emotion arc: `stressed → relieved`, entities: `#ORD-8821`, `$49.99`, `REF-55920` | `security.access` (`CRITICAL`), `compliance=35%`, emotion arc: `urgent → frustrated` | `subscription.cancellation` (`HIGH`), `resolution=30%`, trap: `missing ticket/timeline`, repeat-contact cue: `"third time"` |
| **L2 Scoring** *(dialogue only!)* | `overall ≈ 4.85`, `qa_status = PASS` *(BUG-006 fix captures full Turn 4 quote)* | `compliance = 1`, `qa_status = CRITICAL_FAIL`, `needs_human_review = true` | BUG-005 removes false `"ticket number"` hit; BUG-007 drops `clarity` `4 → 2` |
| **L3–L5 Audit/Eval/Route** | `grounding = 1.00`, entity recall jumps `0.25 → 1.00`, **`AUTO_APPROVE`** | `entity_recall = 1.00`, caught in critical recall, **`ESCALATE_HUMAN_QA`** (`P0_COMPLIANCE`) | Caught in `clarity`/`empathy` diagnostics, **`ESCALATE_HUMAN_QA`** (`P1_EMPATHY` / `low_score`) |

---

## 5. Phased Implementation Plan (Once Approved)

| Phase | Builder Sub-Agent | Key Files |
| --- | --- | --- |
| **Phase 1 (`DONE`)** | — | Core rubric, pluggable backends, v1 evals, `plan/` (`2b89e42`, `c3d019d`, `7d0d98a`, `34f127c`, `eaf3ce0`) |
| **Phase 2A — Combined Ingestion & Cleaning** | Ingestion/Cleaning Builder | `agents/ingestion_cleaner.py` (`IngestionCleanerAgent` + `CleanedEnvelope` + `CleaningAuditReport`), enterprise schema bridge in `models.py` & `dataset.py`, updated `data/golden_customer_support.json` (`dialogue`, `journey_id`, `journey_name`, `journey_l3`, `journey_l4`, passive `resolved`) |
| **Phase 2B — Research & Scoring** | Research & Scoring Builder | `knowledge_base.py` (local journey policy KB), `agents/research_agent.py` (`ResearchAgent` + `ResearchDossier`), fix `BUG-005`/`BUG-006`/`BUG-007` in `heuristic.py`, `governance.py` (`qa_status`, `confidence`, auto-fail), `agents/scoring_agent.py` (`ScoringAgent`) |
| **Phase 2C — Eval, Diagnostics, Governance & Orchestrator** | Evals & Governance Builder | `evals/stats.py` (bootstrap 95% CIs, ECE, Brier, Krippendorff's `α`, linear kappa), `evals/routing.py` (incl. deterministic **AQM stratified 5% QA sample selector** by journey + risk/score bucket), `agents/{evidence_auditor,eval_agent,diagnostics_agent,governance_gate,orchestrator}.py`, tiered gates (`DEV`/`STAGING`/`PROD_RELEASE`), `--include-dialogs` CLI flag |
| **Phase 2D — Static Vercel Dashboard** | Frontend Builder | `vercel.json`, `scripts/export_dashboard_data.py`, zero-build `web/` 5-tab dashboard showing `baseline.json` vs `latest.json` |
| **Phase 2E — Verification & Docs** | Lead Agent | Full `pytest` suite: **schema-boundary contract checks** (no passthrough fields leaked into scorer/prompts), **stratified 5% AQM sample validation** (reproducibility, stratum coverage, passthrough preserved for human QA), PII redaction ordering, `BUG-005`/`006`/`007` regression tests, stats/gates/trace tests, and `baseline` vs `latest` diff; update `plan/bugs.md`, `plan/learnings.md`, `plan/implementation-plan.md`; push to `origin/ai-scoring-evals` |

---

## 6. Quick Review Checkpoints Before Coding

1. **7-agent / L0–L7 lineup:** Good with `LeadOrchestrator` + `IngestionCleanerAgent` → `ResearchAgent` → `ScoringAgent` → `EvidenceAuditorAgent` → `EvalAgent` → `DiagnosticsAgent` → `GovernanceGateAgent`?
2. **Input data file:** Replace `data/golden_customer_support.json` in-place (preserving legacy JSON loading), or keep a separate `golden_journeys_v3.json`?
3. **Stratified 5% AQM sample:** Confirm we should include a deterministic `select_stratified_sample(records, rate=0.05)` helper stratified by `journey_name` / `journey_l3` and `qa_status` (preserving `resolved` and full cleaned dialogue for the Quality Team)?
4. **Tier gate thresholds:** Happy with `DEV` / `STAGING` / `PROD_RELEASE` values in Layer 6?
5. **Frontend:** Confirm zero-build static `HTML/CSS/JS` (`web/` + `vercel.json`) so Vercel previews render immediately?

---

## 7. Plan Change Log

| Date | Summary | Ref |
| --- | --- | --- |
| 2026-12-22 | Initial living plan (`v1`) saved into `plan/` | `7d0d98a` |
| 2026-12-23 | Upgraded to Enterprise `v2` (6 agents, simplified schema, PII redaction, bootstrap CIs, ECE, α, dashboard) | `34f127c` |
| 2026-12-23 | Upgraded to Enterprise `v3` (explicit `ResearchAgent`, strict dialogue-only scoring isolation, `journey_id` + `journey_name` schema) | `eaf3ce0` |
| 2026-12-23 | `v3.1`: Merged Layer 0 (`IngestionAgent`) + Layer 1 (`DataCleanerAgent`) into single **Layer 0: `IngestionCleanerAgent`** (7 specialist agents across Layers 0–7) | `1034992` |
| 2026-12-23 | `v3.2`: Added **AQM (Automated Quality Monitoring)** big-picture context & **stratified 5% Quality Team audit sample** selector; replaced the dicey `resolved` flip-test in Phase 2E with a clean **schema-boundary contract test** + stratified sampling validation | `a2d99e2` |
| 2026-12-23 | **Phase 2 First Cut Implemented:** 7-agent `LeadOrchestrator` (L0–L6), `IngestionCleanerAgent`, `ResearchAgent` + Policy KB, `ScoringAgent` (`BUG-005`/`006`/`007` fixed), `EvidenceAuditorAgent`, `EvalAgent` (95% CIs, ECE, Krippendorff `α`, L3/L4 slices), `DiagnosticsAgent` (routing + stratified 5% sampler), `GovernanceGateAgent` (`DEV`/`STAGING`/`PROD_RELEASE`), `vercel.json` + 5-tab static dashboard (`web/`), 60/60 tests passing | pending |
