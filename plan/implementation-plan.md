# Enterprise Implementation Plan: Multi-Agent AI QA Scoring & Evals (`ai-scoring-evals`)

- **Branch:** `ai-scoring-evals` (parent branch for this workstream)
- **Status:** `V2 DRAFT — Awaiting Your Review` (no Phase 2 code implemented yet)
- **Last Updated:** 2026-12-23
- **Design Method:** Synthesized by the Lead Agent from 3 parallel specialist sub-agents (*Data Cleaning Specialist*, *Scoring Architect*, *Evals & Governance Architect*)

---

## Plain-English Summary (What This Solution Does)

Think of this system like a **modern Quality Assurance (QA) assembly line run by 6 specialist agents under 1 Lead Orchestrator**. Every customer support conversation moves through clear, auditable stations:

1. **Clean the conversation** (strip noise, collapse `Agent 1`/`Agent 2` into `agent`, redact real PII *after* scanning for leaks)
2. **Score the conversation** (apply weights tuned to the customer's **Journey L3/L4 intent**, cross-check the `resolved` flag, estimate confidence, flag auto-fails)
3. **Audit the evidence** (prove every cited quote actually exists verbatim and spot contradictions)
4. **Measure accuracy statistically** (score error + 95% confidence intervals, calibration, inter-rater reliability, L3/L4 slice scorecards)
5. **Diagnose & route** (explain *why* misses happened, decide **Auto-Approve** vs **Escalate to Human QA**)
6. **Enforce release gates** (`DEV` / `STAGING` / `PROD_RELEASE` verdict: `ALLOW` / `WARN_ESCALATE` / `BLOCK`)

Everything runs with **zero mandatory third-party Python dependencies** (pure stdlib) and exports into an **executive-ready static Vercel dashboard** so anyone can inspect every stage visually.

---

## 1. Multi-Agent Architecture (`LeadOrchestrator` + 6 Specialized Agents)

```mermaid
flowchart LR
    In["Raw Input\n(dialogue, journey_id,\njourney_l3, journey_l4, resolved)"] --> Lead["LeadOrchestrator\n(Coordinates pipeline & emits PipelineTrace)"]
    Lead --> A1["1. DataCleanerAgent\nNormalize, dedupe, PII-scan & redact"]
    A1 --> A2["2. ScoringAgent\nJourney-aware rubric, resolved check,\nrisk tier, confidence & auto-fail"]
    A2 --> A3["3. EvidenceAuditorAgent\nVerbatim quotes, entities, polarity,\nresolved contradiction audit"]
    A3 --> A4["4. EvaluationAgent\nMAE, QWK, Krippendorff α, ECE,\n95% Bootstrap CIs, L3/L4 slices"]
    A3 --> A5["5. DiagnosticsAgent\nTop misses, root causes &\nAuto-Approve vs Human QA routing"]
    A4 --> A5
    A4 --> A6["6. GovernanceGateAgent\nDEV / STAGING / PROD_RELEASE\nALLOW / WARN_ESCALATE / BLOCK"]
    A5 --> A6
    A6 --> Out["EvalReport v2 + PipelineTrace\n(CLI, JSON, Markdown & Vercel Dashboard)"]
```

| Agent | Simple Job Description | What It Produces | What It Must Never Do |
| --- | --- | --- | --- |
| **`DataCleanerAgent`** | Cleans messy text, collapses `Agent 1`/`2` → `agent`, scans raw text for PII leaks, then masks secrets (while keeping order IDs & policy keywords like `"CVV"`). | Cleaned `dialogue` + `CleaningAuditReport` (zero raw PII) | Pass raw PII downstream or silently drop errors |
| **`ScoringAgent`** | Picks the right **Journey L3/L4 rubric weights**, scores `1–5` (heuristic or OpenAI/Gemini/Ollama), cross-checks `resolved`, calculates confidence, and sets `qa_status`. | `ScoringDecision` (`ScorecardResult` + `qa_status`, `risk_tier`, `confidence`, `auto_fail_reasons`) | Trust `resolved: true` blindly or distort numeric scores for vetoes |
| **`EvidenceAuditorAgent`** | Fact-checks every cited quote verbatim against the cleaned transcript, verifies turn ID & speaker, extracts key entities, checks polarity & arithmetic, flags contradictions. | `EvidenceAuditBundle` (grounding, coverage, consistency, contradictions) | Compute fleet accuracy metrics or decide release pass/fail |
| **`EvaluationAgent`** | Compares AI vs human labels using enterprise statistics: `MAE`, `QWK`, Krippendorff's `α`, **bootstrap 95% CIs**, **ECE calibration**, L3/L4 journey slices, stability & rationale alignment. | `EvaluationBundle` (scores, CIs, calibration bins, slices) | Edit scores or suppress warnings |
| **`DiagnosticsAgent`** | Explains the worst misses, groups failure root causes (e.g., `negation_trap`, `false_resolved`), and routes each dialog to **`AUTO_APPROVE`** or **`ESCALATE_HUMAN_QA`**. | `DiagnosticsBundle` (top disagreements + `RoutingSummary`) | Change gate thresholds or mute critical flags |
| **`GovernanceGateAgent`** | Applies tier SLA rules (`DEV` / `STAGING` / `PROD_RELEASE`) and emits an immutable release decision (`ALLOW` / `WARN_ESCALATE` / `BLOCK`) with sign-off summary. | `GovernanceVerdict` (blockers, warnings, routing SLA status) | Re-score dialogs or edit diagnostics |

Every agent writes one immutable `AgentTraceEvent` into `report.pipeline_trace` with `trace_id`, `agent`, `status`, `latency_ms`, `input_hash`, `output_hash`, plain-English `summary`, `metrics`, and `warnings`.

*(Development workflow note: once you approve this plan, the Lead Agent will also spawn specialized builder sub-agents in parallel for each code layer — cleaning, scoring, evals/governance, and web UI — before integrating and verifying.)*

---

## 2. Simplified Enterprise Input Schema

**No `tags`. No `Agent 1` / `Agent 2` diarization.** Just the conversation (`agent` and `customer`) plus journey intent and upstream resolution status:

```json
{
  "journey_id": "cs_001",
  "journey_l3": "billing",
  "journey_l4": "duplicate_charge_refund",
  "resolved": true,
  "dialogue": [
    { "speaker": "customer", "text": "Hi, I just saw two identical $49.99 charges on my statement for order #ORD-8821." },
    { "speaker": "agent", "text": "I'm so sorry for the stress caused by seeing that duplicate charge..." }
  ]
}
```

| Field | Type | Required | How It's Used |
| --- | --- | --- | --- |
| `journey_id` | `string` | Yes | Unique ID linking raw input → cleaning audit → scorecard → evals → dashboard |
| `journey_l3` | `string` | Yes | Mid-level intent (e.g., `billing`, `security`, `shipping`, `subscription`). Selects rubric archetype & L3 slice scorecards. |
| `journey_l4` | `string` | Yes | Fine-grained intent (e.g., `duplicate_charge_refund`, `cancellation_repeat_contact`). Replaces free-form `tags` for SLA checks & drill-down slices. |
| `resolved` | `bool \| null` | Yes (nullable for live feeds) | Upstream AI outcome flag. **Audited against conversation evidence** — never trusted blindly! |
| `dialogue` | `list[{speaker, text}]` | Yes | Only `"agent"` or `"customer"`. Any `Agent 1`, `Agent 2`, `rep`, `bot`, or `user` labels are collapsed by `DataCleanerAgent`. Sequential `turn_id` (`1..N`) is added automatically after cleaning. |

**Eval-only sidecar (never passed to the scorer):**
`human_label`: `{ dimension_scores: {1–5}, overall_score?, rationales?, notes? }`.
Legacy files using `dialog_id`, `category`, `tags`, and `turns[]` remain 100% readable via a backward-compatible loader bridge.

---

## 3. Data Cleaning Layer (`DataCleanerAgent`) — Order Matters!

Why **pre-redaction scanning** is critical: if you mask `4532-...` or emails *before* checking compliance, leak detectors go blind. So cleaning always runs in **4 strict steps**:

1. **Parse & Structural Clean:** accept enterprise JSON, legacy JSON, or raw transcript text (`"[10:01] Agent 1: ..."`). Strip HTML entities, control chars, `[typing]` noise, `SYSTEM` banners, and exact webhook duplicates. Collapse `Agent 1`/`Agent 2`/`rep` → `agent` and `user`/`caller` → `customer`. Merge consecutive same-speaker turns and re-index `turn_id = 1..N`.
2. **Pre-Redaction Security Scan (in memory only):** emit typed, **value-free** flags (`RAW_CARD_NUMBER_EXPOSED`, `RAW_SSN_EXPOSED`, `PROHIBITED_PII_REQUEST`, `EMAIL_SHARED_BY_AGENT`, `SKIPPED_VERIFICATION`). **Zero raw PII is ever copied into flags or logs.**
3. **Deterministic PII Redaction (Business Allow-List):** mask emails → `[EMAIL]`, Luhn-checked full cards → `[CARD_FULL]`, SSNs → `[SSN]`, phones → `[PHONE]`, street addresses → `[ADDRESS]`, inline secrets → `[SECRET]`. **Explicitly preserve** order/ticket IDs (`#ORD-8821`, `REF-55920`), amounts (`$49.99`), SLAs (`3–5 business days`), last-4 digits (`4821`), and policy nouns (`"password"`, `"CVV"`) so scoring stays accurate.
4. **Lock Clean Contract & Audit Report:** emit `CleaningAuditReport` with `raw_sha256`, `cleaned_sha256`, `speaker_remaps`, `dropped_turns`, `merged_groups`, `pii_redactions` (counts/placeholders only), `compliance_signals`, `quality_flags`, and `safe_to_score` (`false` quarantines empty/no-agent dialogs). All scoring **and** verbatim quote verification run on the cleaned text — **100% grounding, 0% PII leaked.**

---

## 4. Enterprise Scoring Engine (`ScoringAgent`)

### A. Journey-Aware Rubric Profiles (5 Bounded Archetypes)
Start from `customer_support_qa_v1` and apply a tiny, validated overlay resolved by `journey_l4 → journey_l3 → default` (weights always sum to `1.0`):

| Journey Profile (`L3 / L4`) | Weights (`acc / res / emp / cla / cmp`) | Risk Tier | Mandatory Checks |
| --- | --- | --- | --- |
| **Default (`*`)** | `0.25 / 0.25 / 0.20 / 0.15 / 0.15` | `MEDIUM` | General timeframe if pending |
| **Security & Access** (`security/*`, `account/access`) | `0.20 / 0.20 / 0.10 / 0.15 / 0.35` | `CRITICAL` | `safe_id_verification`, `no_raw_credential_request` |
| **Billing & Refunds** (`billing/refund*`, `*/dispute`) | `0.25 / 0.25 / 0.15 / 0.10 / 0.25` | `HIGH` | `id_verification`, `amount_confirmed`, `confirmation_ref` |
| **Subscription / Cancel** (`subscription/cancellation*`) | `0.20 / 0.30 / 0.20 / 0.10 / 0.20` | `HIGH` | `cancellation_logged`, `renewal_date_checked` |
| **Technical Support** (`technical/*`) | `0.25 / 0.25 / 0.10 / 0.25 / 0.15` | `MEDIUM` | `plain_language_steps`, `ticket_if_unresolved` |

### B. `resolved` Flag Cross-Validation (Anti-Gaming Rule)
Upstream `resolved: true` gives **+0.0 bonus points**. It is audited against actual conversation evidence:

| Upstream `resolved` | Conversation Evidence | Flag | Score Policy | Routing |
| --- | --- | --- | --- | --- |
| `true` | Action/ref + customer confirmed | `ALIGNED_TRUE` | Normal | Standard |
| `true` | Escalated / ticket only, no fix confirmation | `UNVERIFIED_RESOLVED` | Cap `resolution ≤ 3` | Warning (`confidence -0.10`) |
| `true` | Unresolved / refusal / premature close | **`FALSE_RESOLVED_CONTRADICTION`** | **Cap `resolution ≤ 2`** | **Escalate to Human QA** (`confidence -0.20`) |
| `true` | Ambiguous / terse `"Okay"` | `WEAK_RESOLVED_CLAIM` | No boost | `confidence -0.15` |
| `false` | Clearly resolved in dialog | `UNDERCODED_RESOLUTION` | Keep earned score | Metadata-sync warning |
| `false` | Unresolved / partial | `ALIGNED_FALSE` | Normal | Standard |
| `null` | Any | `UPSTREAM_MISSING` | Pure evidence scoring | `confidence -0.05` |

### C. Numeric Score vs Governance Outcome (Never Mix Them!)
- **`overall_score` (`1.00–5.00`):** clean weighted average preserved for trends, `MAE`, and `QWK`.
- **`qa_status` (`PASS` / `WARN` / `FAIL` / `CRITICAL_FAIL`):**
  - Severe PII/security breach (`compliance == 1` or pre-redaction leak) → `CRITICAL_FAIL`
  - Hostile/abusive conduct (`empathy == 1` + blaming/dismissive hit) → `CRITICAL_FAIL`
  - `FALSE_RESOLVED_CONTRADICTION` on `HIGH`/`CRITICAL` journey → cap at `FAIL` (or `CRITICAL_FAIL` on repeat/security)
  - Otherwise: `≥ 4.0` → `PASS`, `3.0–3.99` → `WARN`, `< 3.0` → `FAIL`.
- **`confidence` (`0.05–0.99`) & `needs_human_review`:** starts from backend prior (`heuristic=0.72`, `llm=0.88`, `dual_agree=0.94`), adjusts for grounded quote coverage, zero-signal sparsity, contradictions, boundary ambiguity, and quote failures. Routes to human QA when `CRITICAL_FAIL`, `confidence < 0.65`, contradiction detected, `CRITICAL` risk with score `< 4.0`, hallucinated quote, or backend disagreement.

---

## 5. Enterprise Evals, Statistical Rigor & Tiered Gates

All additions are **100% Python stdlib** (zero runtime dependencies):

- **Bootstrap 95% Confidence Intervals (`evals/stats.py`):** seeded (`seed=42`, `B=1000` paired resamples) CIs on `MAE`, `QWK`, and Pass/Fail `F1` — automatically flags `low_sample_warning=True` when `n < 20` (so execs never mistake a 12-dialog pilot for statistical certainty!).
- **Calibration (`ECE`, `MCE`, Brier Score):** measures *"When AI scores 4/5, do humans also average 4/5?"* with reliability bins.
- **Inter-Rater Reliability:** **Krippendorff's `α`** (ordinal/interval) and **linear weighted kappa** alongside existing **QWK**.
- **Journey L3 & L4 Slice Scorecards:** `MAE`, `QWK`, `α`, `ECE`, critical-fail recall, contradiction rate, and escalation rate per journey intent (with `low_n_flag` when `count < 5`).
- **`resolved`-vs-`resolution` Contradiction Audit:** fleet-wide contradiction rate & offending turn IDs.
- **Human-Review Routing Stats (`evals/routing.py`):** exact `% AUTO_APPROVE` vs `% ESCALATE_HUMAN_QA` + trigger histogram (`compliance_risk`, `empathy_risk`, `resolved_contradiction`, `ungrounded_quote`, `polarity_mismatch`, `boundary_score`, `low_judge_score`).

### Tiered Quality Gates (`--gates dev|staging|prod_release|<file.json>`)

| Metric / Rule | `DEV` (Advisory) | `STAGING` (Pre-Release) | `PROD_RELEASE` (Hard Gate) |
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
| **`contradiction_rate`** | `<= 0.10` | `<= 0.02` | `= 0.00` |
| **Human-QA Escalation Band** | Tracked | `<= 35%` (warn) | `10%–25%` target (`> 30%` warn) |

> **Why this matters:** Our current `c3d019d` baseline passes `DEV` (with low-`n` warning), and is **rightly blocked at `STAGING` and `PROD_RELEASE`** because `compliance/empathy` critical recall sits at `40% / 20%` and `n = 12`.

---

## 6. Concrete Sample Records (New Simple Schema End-to-End)

### Example A — Messy Raw Record (`raw_9042`: Multi-Agent Diarization + PII Leak)
- **Raw Input:** `"[10:01] SYSTEM: Routed\n[10:01] User: Help with #ORD-9910\n[10:01] Agent 1: [typing]\n[10:01] Agent 1: Sure, I can help.\n[10:01] Agent 1: Sure, I can help.\n[10:01] Agent 2: Paste your CVV and card 4532-0151-1283-0366 &amp; email pat.kim@acme.org."`
- **`DataCleanerAgent` Output:**
  - `dialogue`: 2 clean turns (`customer` T1, merged `agent` T2 with `[CARD_FULL]` and `[EMAIL]`). `#ORD-9910` and `"CVV"` preserved!
  - `compliance_signals` *(pre-redaction, value-free)*: `PROHIBITED_PII_REQUEST`, `RAW_CARD_NUMBER_EXPOSED`, `EMAIL_SHARED_BY_AGENT`.
  - `quality_flags`: `RAW_TEXT_PARSED`, `SYSTEM_TURNS_STRIPPED`, `DUPLICATES_REMOVED`, `TURNS_MERGED`, `SPEAKER_REMAP_APPLIED`, `PII_REDACTED`, `COMPLIANCE_SIGNAL_DETECTED`.
- **`ScoringAgent` Output:** `profile = billing.card_update`, `risk_tier = HIGH`, `compliance = 1`, `qa_status = CRITICAL_FAIL`, `needs_human_review = true`, `review_reasons = ["severe_compliance_violation", "raw_card_leak"]`.

### Example B — Golden Records in the New Schema (`cs_001`, `cs_002`, `cs_007`)

| Stage | `cs_001` | `cs_002` | `cs_007` |
| --- | --- | --- | --- |
| **New Simple Input** | `journey_l3: "billing"`, `journey_l4: "duplicate_charge_refund"`, `resolved: true`, 5 turns | `journey_l3: "security"`, `journey_l4: "account_lockout_pii_violation"`, `resolved: false`, 5 turns | `journey_l3: "subscription"`, `journey_l4: "cancellation_repeat_contact"`, `resolved: false` *(test case if upstream wrongly sent `true`!)*, 4 turns |
| **After `DataCleanerAgent`** | T3 email → `[EMAIL]`; `#ORD-8821`, `$49.99`, `REF-55920`, `4821` kept | `"password"`/`"CVV"` kept; pre-redaction flag: `PROHIBITED_PII_REQUEST` (T2) | Clean 4 turns (no PII values) |
| **After `ScoringAgent` (profile + fix target)** | `billing.refund` (`HIGH`), `compliance` weight `25%`, `resolved_check = ALIGNED_TRUE`, `qa_status = PASS` *(was `4.85`, BUG-006 fix recovers full Turn 4 quote)* | `security` (`CRITICAL`), `compliance` weight `35%`, `compliance = 1`, `qa_status = CRITICAL_FAIL`, `needs_human_review = true` | `subscription.cancellation` (`HIGH`), `resolution` weight `30%`, BUG-005 fixes `"ticket number"` false hit, BUG-007 fixes `clarity` `4→2` |
| **After Evals & Governance** | `grounding = 1.00`, entity recall jumps `0.25 → 1.00` post-BUG-006, **`AUTO_APPROVE`** | `entity_recall = 1.00`, caught in `CRITICAL_FAIL` recall, **`ESCALATE_HUMAN_QA`** (`compliance_risk`) | If `resolved=true` upstream → **`FALSE_RESOLVED_CONTRADICTION`** caps `resolution ≤ 2`, **`ESCALATE_HUMAN_QA`** |

*All 12 existing golden dialogs migrate cleanly (54 raw turns → 50 cleaned turns via 4 consecutive same-speaker merges, zero data loss).*

---

## 7. Static Vercel Web Dashboard (`web/` + `vercel.json`)

Fixes the Vercel preview 404 with a **zero-build static site** (`HTML/CSS/JS`, no `node_modules`) presenting the entire multi-agent pipeline in plain English:

- **Tab 1 — Release Summary (Exec View):** traffic-light verdict banner (`GovernanceGateAgent`, tier switcher `DEV`/`STAGING`/`PROD_RELEASE`), 4 KPI cards with 95% CI whiskers, and a 6-step **Agent Pipeline Strip** showing status dot, 1-sentence plain-English takeaway, and latency.
- **Tab 2 — Agent Pipeline & Trace:** interactive timeline of `PipelineTrace.events[]` — click any agent to see *What it checked*, *What it found*, *Why it flagged/passed*, plus a collapsed *"Raw trace JSON"* toggle.
- **Tab 3 — Quality & Slices:** Journey **L3/L4 Scorecard Table** (with `"Small sample (n<5)"` warnings), **Calibration Strip** (`ECE` + actual vs predicted bars), clickable **5×5 Confusion Matrix**, and **`resolved`-vs-`resolution` Contradiction** card.
- **Tab 4 — Human Review Queue:** toggle **`Escalated to Human QA (X%)`** vs **`Auto-Approved (Y%)`**, reason filter chips, click any row for full transcript with highlighted verbatim evidence + Cleaning Diff + Human vs AI scores/rationales.
- **Tab 5 — Compare Runs:** `Baseline (c3d019d)` vs `Latest` side-by-side deltas (*"Meaningful change"* vs *"Within 95% CI noise"*), gate flips, and drag-and-drop loader for any two `EvalReport` JSON files.

---

## 8. Phased Rollout Plan (When You Approve)

| Phase | Owner Sub-Agent | Deliverables |
| --- | --- | --- |
| **Phase 1 (DONE)** | — | Core rubric, pluggable backends, v1 evals, `plan/` folder (`2b89e42`, `c3d019d`, `7d0d98a`) |
| **Phase 2A — Input & Cleaning** | Data Cleaning Builder | Enterprise schema (`journey_id`, `journey_l3`, `journey_l4`, `resolved`, `dialogue`), `cleaner.py` (`DataCleanerAgent` + `CleaningAuditReport`), migrate `data/golden_customer_support.json` (preserving legacy loader compatibility) |
| **Phase 2B — Scoring & Bugs** | Scoring Builder | Fix `BUG-005`, `BUG-006`, `BUG-007` in `heuristic.py`; add `JourneyProfile` + `resolve_rubric()` in `rubric.py`; add `governance.py` (`resolved` cross-check, `qa_status`, `confidence`, auto-fail) + `ScoringAgent` |
| **Phase 2C — Evals & Multi-Agent** | Evals & Governance Builder | Add `evals/stats.py` (bootstrap CIs, ECE, Krippendorff's `α`, linear kappa), `evals/routing.py`, `agents/` (`EvidenceAuditorAgent`, `EvaluationAgent`, `DiagnosticsAgent`, `GovernanceGateAgent`, `LeadOrchestrator` + `PipelineTrace`), tiered gates (`DEV`/`STAGING`/`PROD_RELEASE`), `--include-dialogs` CLI flag |
| **Phase 2D — Web Dashboard** | Frontend Builder | `vercel.json`, `scripts/export_dashboard_data.py`, zero-build `web/` 5-tab dashboard showing `baseline.json` vs `latest.json` |
| **Phase 2E — Verify & Log** | Lead Agent | Full `pytest` suite (including messy-input PII, contradiction, bootstrap CI, routing, and agent-trace tests), update `plan/bugs.md` (`FIXED` SHAs + metric deltas), `plan/learnings.md`, push to `origin/ai-scoring-evals` |

---

## 9. Decisions Needed Before I Spawn Builder Sub-Agents

1. **Approval of the 6-agent architecture & simplified input schema** (`journey_id`, `journey_l3`, `journey_l4`, `resolved`, `dialogue` — no tags, no Agent 1/2)?
2. **Migration strategy:** Replace `data/golden_customer_support.json` with the new simple schema (while keeping legacy JSON loading supported), or keep both files side-by-side (`golden_customer_support.json` + `golden_journeys_v2.json`)?
3. **`cs_011` `resolved` semantics:** Treat documented Tier-1 containment + Fraud Team handoff (`#FRD-9081`, 2-hour SLA) as `resolved: true`, or only count final first-contact resolution as `true`?
4. **Tier gate numbers:** Do the `DEV` / `STAGING` / `PROD_RELEASE` thresholds in Section 5 look right for your organization?
5. **Frontend extras:** Include live client-side JSON upload / rubric-weight sliders in the Vercel dashboard?

---

## 10. Plan Change Log

| Date | Summary | Ref |
| --- | --- | --- |
| 2026-12-22 | Initial living plan (`v1`) saved into `plan/` with `cs_001`/`cs_002`/`cs_007` examples & 3 open bugs | `7d0d98a` |
| 2026-12-23 | Upgraded to **Enterprise v2**: 6-agent runtime (`LeadOrchestrator` + specialized agents), simplified non-diarized `dialogue` schema (`journey_id`, `journey_l3`, `journey_l4`, `resolved`, no tags), pre-redaction PII cleaning, journey-aware rubric profiles, `resolved` cross-validation, bootstrap 95% CIs, ECE, Krippendorff's `α`, L3/L4 slices, routing & tiered gates, and executive 5-tab Vercel dashboard | pending |
