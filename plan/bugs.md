# Bugs & Gaps Log

Track every discovered bug, false positive, eval blind spot, or scoring gap here. Keep entries factual with exact dialog IDs, root causes, and verification metrics.

- **Open:** `2` (`BUG-008`, `BUG-009`)
- **Fixed:** `7` (`BUG-001` – `BUG-007`)

---

## Open Bugs

### <a id="bug-008"></a>BUG-008 — `EvidenceAuditorAgent` checks arithmetic consistency against `base_rubric` instead of journey-weighted rubric
- **Status:** `OPEN`
- **Severity:** Low–Medium (causes false arithmetic-mismatch flags when a journey profile overrides weights)
- **File:** [`src/ai_scoring_evals/agents/evidence_auditor.py`](../src/ai_scoring_evals/agents/evidence_auditor.py) & [`src/ai_scoring_evals/agents/orchestrator.py`](../src/ai_scoring_evals/agents/orchestrator.py)
- **Impact:** `consistency_score` dipped from `1.000` (baseline uniform rubric) → `0.850` (Phase 2 journey-weighted profiles) because `ScoringAgent` computes `overall_score` using `build_journey_rubric(dossier.profile)` while `EvidenceAuditorAgent` checks against `base_rubric` (`0.25/0.25/0.20/0.15/0.15`).
- **Proposed Fix:** Pass per-dialog `rubric_by_id` (from `build_journey_rubric(dossier.profile)`) into `EvidenceAuditorAgent` so arithmetic checks verify against the exact rubric that scored each dialog.

### <a id="bug-009"></a>BUG-009 — Small-population `select_stratified_sample()` picks 12/12 when every dialog is its own stratum
- **Status:** `OPEN`
- **Severity:** Low (expected on large enterprise volumes `n >= 200`, noisy on `n = 12` demo dataset)
- **File:** [`src/ai_scoring_evals/evals/routing.py`](../src/ai_scoring_evals/evals/routing.py) (`select_stratified_sample`)
- **Impact:** On `n = 12` with `min_per_stratum = 1`, 12 unique `(journey_l3, qa_status)` pairs yield `sample_size = 12/12 (100%)` even though `target_rate = 5%`. On 200 records across 4 strata, Python banker's rounding (`round(50 * 0.05) == 2`) yields `8/200 (4.0%)` rather than `10/200 (5.0%)`.
- **Proposed Fix:** Add optional `max_sample_size` cap + largest-remainder proportional allocation to hit target `rate` accurately at scale while documenting small-`n` stratum-coverage behavior.

---

## Fixed Bugs

### <a id="bug-007"></a>BUG-007 — Clarity bonus & mild empathy scoring inflated terse/deflective failures
- **Status:** `FIXED` (Phase 2B, `ai-scoring-evals`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_DEFLECTION_OR_VAGUE`, `_score_clarity`, `_score_empathy`, `_COMPLIANCE_NEG`)
- **Affected Dialogs:** `cs_002`, `cs_004`, `cs_007`, `cs_009`
- **Fix:** Gated the `+0.6` clarity conciseness bonus on `not deflection_hits`, added non-actionable deflection penalty (fixing `\b` after trailing period in `no.`), strengthened urgent/repeat-contact empathy penalty (`-0.4 → -0.9`), and added non-auto-fail procedure/unauthorized-promise compliance penalties (`-1.2`, floored at `2`).
- **Verification:** `cs_002`/`cs_004`/`cs_007`/`cs_009` all drop `clarity` from `4 → 2`; `cs_002` dropped `2.10 → 1.60` (exact match to human `1.60`); `cs_007` dropped `2.90 → 2.00`; macro dim MAE dropped `0.617 → 0.417`; macro dim QWK jumped `0.787 → 0.891`.

### <a id="bug-006"></a>BUG-006 — `_extract_snippet()` grabbed sentence 0 instead of the matched sentence
- **Status:** `FIXED` (Phase 2B, `ai-scoring-evals`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_MatchHit.span`, `_scan_turns`, `_extract_snippet`, `_select_evidence`)
- **Affected Dialogs:** `cs_001` (Turn 4 dropped `#ORD-8821`, `$49.99`, `REF-55920`; Turn 2 grabbed apology instead of security verification)
- **Fix:** Captured regex `match.span()` in `_MatchHit` and updated `_extract_snippet()` to slice the exact sentence containing `span[0]` (word-boundary centered window when over `max_chars`).
- **Verification:** Verbatim grounding stays `1.000` (0 hallucinated quotes); `human_alignment_f1` rose `0.110 → 0.138`; `cs_001` Turn 4 quotes `#ORD-8821`, `$49.99`, and `REF-55920`.

### <a id="bug-005"></a>BUG-005 — Order/ticket/ref regex matched plain English `"ticket number"` in negated text
- **Status:** `FIXED` (Phase 2B, `ai-scoring-evals`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_ACCURACY_POS`, `_RESOLUTION_POS`)
- **Affected Dialogs:** `cs_007` (*"There is no timeline and no ticket number I can give you"*)
- **Fix:** Required at least one digit (`(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}`) and added negative lookbehinds for `no `, `without `, `not `.
- **Verification:** `cs_007` has zero false ID matches; `cs_001`/`cs_003`/`cs_006`/`cs_008` continue matching all real IDs.

### <a id="bug-004"></a>BUG-004 — Polarity scorer misclassified neutral `3/5` rationales and generic `"pii"` mentions
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/evals/reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py)
- **Verification:** Baseline `consistency_score` rose `0.895 → 1.000`.

### <a id="bug-003"></a>BUG-003 — Compliance neutral baseline `3.5` banker-rounded zero-signal dialogs up to `4`
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py)
- **Verification:** `compliance` QWK jumped `0.571 → 0.811`; `within ±1` jumped `66.7% → 100.0%`.

### <a id="bug-002"></a>BUG-002 — Negated security warnings falsely flagged as PII violations
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py)
- **Verification:** `cs_011` scored `compliance=5`, overall Pearson `0.922 → 0.950`.

### <a id="bug-001"></a>BUG-001 — Single-dot relative imports inside `backends/base.py`
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/backends/base.py`](../src/ai_scoring_evals/backends/base.py)
- **Verification:** All unit/integration tests collect and pass.
