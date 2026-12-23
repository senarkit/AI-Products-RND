# Project Learnings & Agent Reminders

Durable rules, repo gotchas, and insights to keep top of mind across sessions.

---

## 1. Branching & PR Workflow Rules (Mandatory)
- **`main`:** NEVER write, push, or open PRs against `main`.
- **`ai-scoring-evals`:** Current parent branch for this AI scoring & evals workstream. Future standalone enhancements branch off `ai-scoring-evals` (with PRs back into `ai-scoring-evals` only when asked). Direct updates requested on `ai-scoring-evals` stay on `ai-scoring-evals`.
- **`dev`:** Default target for integration PRs — **only** when explicitly requested.
- **`prod`:** Reserved for timely milestone/release updates when projects close or reach closure — **only** when explicitly requested.
- **Closed history:** PR #1 (`ai-scoring-evals → main`) was closed on 2026-12-22 to honor the `main` rule.

---

## 2. Repository & Environment Gotchas
- **Single-branch clone refspec:** Fresh remote VMs may clone with `+refs/heads/main:refs/remotes/origin/main`, hiding `origin/dev`, `origin/prod`, `origin/ai-scoring-evals`, and `origin/web-harvester`. If other remote branches aren't visible, run:
  ```bash
  git config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*' && git fetch origin
  ```
- **Vercel GitHub App auto-deploys previews:** This repo is connected to Vercel, which automatically builds Preview deployments on push. Until a static frontend (`web/` + `vercel.json`) exists on the branch, Vercel reports deployment `success` while the URL serves a **404**.
- **Zero-dependency design:** Core runtime, statistical evals (bootstrap CIs, ECE, Krippendorff's `α`), and LLM adapters (`openai`, `gemini`, `ollama`) use Python 3.12 stdlib only, so everything runs locally with zero installs and zero API keys.

---

## 3. Architecture & Design Learnings
- **AQM Big Picture & Dialogue-Only Scoring Contract (v3.2):** This module is the AI Scoring & Evals component of **AQM (Automated Quality Monitoring)**. Downstream, the Quality Team validates AI scores on a **stratified 5% sample** drawn across journeys and risk/score buckets. Extra upstream fields (`resolved`, `unresolved`, etc.) stay preserved untouched in `passthrough_metadata` for human reviewers and AQM reporting, while AI scoring reads only the cleaned `dialogue` (plus journey intent from `journey_id`/`journey_name`). **Testing insight:** avoid a dicey outcome-flip test ("prove `resolved` doesn't affect score"); test the **input schema boundary** instead (asserting passthrough keys never appear in scorer inputs or LLM prompts).
- **Simplified enterprise input contract:** Drop unused `tags` and multi-agent diarization (`Agent 1`/`Agent 2`). Core fields are `journey_id`, `journey_name` (plus optional `journey_l3`/`journey_l4` hierarchy), and `dialogue` (`agent` | `customer` only).
- **Clean-then-redact ordering is non-negotiable:** Always scan raw text for PII leaks *before* redacting (emitting value-free `compliance_signals`), then mask real PII while preserving order/ticket IDs, amounts, SLAs, and policy nouns (`"password"`, `"CVV"`). Run both scoring and verbatim quote verification on the **cleaned** dialogue so grounding stays 100% with 0% PII leaked.
- **Separate numeric score from governance veto:** Keep `overall_score` (`1–5`) clean for statistical tracking (`MAE`, `QWK`, `ECE`), and express policy vetoes separately via `qa_status` (`PASS` / `WARN` / `FAIL` / `CRITICAL_FAIL`), `confidence`, and `needs_human_review`.
- **Layered Multi-Agent Pipeline (Lead + 7 Specialists, L0–L7):** `LeadOrchestrator` coordinates `IngestionCleanerAgent` (combined ingestion, quarantine & cleaning) → `ResearchAgent` → `ScoringAgent` → `EvidenceAuditorAgent` → `EvalAgent` → `DiagnosticsAgent` → `GovernanceGateAgent`, emitting immutable `PipelineTrace` events. Always include a dedicated `ResearchAgent` before `ScoringAgent` to assemble policy briefs, exemplars, and dialogue signals.

---

## 4. Scoring & Eval Insights
- **Aggregate metrics hide real record bugs:** On commit `c3d019d`, overall QWK was `0.952`, grounding was `1.000`, consistency was `1.000`, and `DEFAULT_THRESHOLDS` passed `10/10` — yet manually inspecting just 3 records (`cs_001`, `cs_002`, `cs_007`) immediately revealed `BUG-005` (`"ticket number"` false positive), `BUG-006` (sentence-0 quote truncation), and `BUG-007` (clarity bonus on terse deflections).
- **Negation matters everywhere:** Both compliance rules (`"never share your password"`) and rationale polarity (`"room to improve"`, `"adequate"`) broke until negation/neutral phrasing was handled explicitly.
- **Critical-failure recall + small-`n` CIs are must-haves:** Even with `100%` binary Pass/Fail F1 (`>= 3.50`), the baseline caught only `40%` of `compliance <= 2` and `20%` of `empathy <= 2` issues, and `n=12` produces wide bootstrap CIs — which is why `STAGING`/`PROD_RELEASE` gates must block it.

---

## 5. Baseline Metric Snapshots

| Snapshot | Ref | Overall MAE | RMSE | Pearson | Spearman | QWK | Macro Dim MAE | Macro Dim QWK | Within ±1 | ECE | Krippendorff α | Align F1 | Gates |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Heuristic v1 (pre-fix baseline) | `c3d019d` | `0.421` | `0.515` | `0.953` | `0.825` | `0.952` | `0.617` | `0.787` | `91.7%` | — | — | `0.110` | `10/10 PASS` (default) |
| **Enterprise v3.2 First Cut (7-agent pipeline)** | Phase 2 | **`0.288`** | **`0.330`** | **`0.971`** | **`0.935`** | `0.933`* | **`0.417`** | **`0.891`** | **`100.0%`** | **`0.020`** | **`0.910`** | **`0.138`** | `DEV: ALLOW (11/11)` / `STAGING: BLOCK (11/16)` / `PROD: BLOCK (10/17)` |

*\*`Overall QWK` under pure `EvalSuite` (uniform weights) rose `0.952 → 0.977` and `MAE` dropped to `0.258`; under the 7-agent pipeline with journey-weighted rubrics (e.g., `compliance=35%` on security), `QWK=0.933` vs human labels computed with uniform weights — logged alongside `BUG-008` for rubric-alignment consistency.*
