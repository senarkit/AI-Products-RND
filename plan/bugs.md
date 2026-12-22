# Bugs & Gaps Log

Track every discovered bug, false positive, eval blind spot, or scoring gap here. Keep entries factual with exact dialog IDs, root causes, and verification metrics.

- **Open:** `3` (`BUG-005`, `BUG-006`, `BUG-007`)
- **Fixed:** `4` (`BUG-001` – `BUG-004`)

---

## Open Bugs

### <a id="bug-005"></a>BUG-005 — Order/ticket/ref regex matches plain English `"ticket number"` in negated text
- **Status:** `OPEN`
- **Severity:** High (causes `missed_accuracy_failure` and false positive strength on `resolution`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_ACCURACY_POS`, `_RESOLUTION_POS`)
- **Affected Dialogs:** `cs_007` (human `1.75` vs AI `2.90`, `accuracy: 2 → 4`)
- **Root Cause:** Pattern `\bticket\s+#?[A-Z0-9-]{4,}` runs with `re.IGNORECASE`, so the plain phrase `"ticket number"` in *"There is no timeline and no ticket number I can give you"* matches `number` as an ID.
- **Proposed Fix:** Require at least one digit (`(?=[A-Z0-9-]*\d)`) in order/ticket/ref/case IDs and guard against preceding negation (`no `, `without `, `not `).

### <a id="bug-006"></a>BUG-006 — `_extract_snippet()` grabs sentence 0 instead of the sentence containing the matched signal
- **Status:** `OPEN`
- **Severity:** Medium (reduces evidence relevance and human entity recall)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_extract_snippet`, `_scan_turns`, `_select_evidence`)
- **Affected Dialogs:** `cs_001` (`entity_recall = 0.25` instead of `1.00`)
- **Root Cause:** `_extract_snippet()` always returns the first sentence of the turn when it fits within `max_chars=160`. In `cs_001` Turn 4, sentence 0 is *"Thank you for verifying your account."*, dropping `#ORD-8821`, `$49.99`, and `REF-55920`. Similarly, Turn 2 compliance evidence grabs the apology sentence instead of the security verification sentence.
- **Proposed Fix:** Store the regex match span inside `_MatchHit` and slice the exact sentence containing that span.

### <a id="bug-007"></a>BUG-007 — Clarity bonus & mild empathy scoring inflate terse/deflective failures
- **Status:** `OPEN`
- **Severity:** High (`clarity` MAE `1.000`, `≥2 Err` `33.3%`; critical-fail recall `compliance=40%`, `empathy=20%`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_score_clarity`, `_score_empathy`, `_score_compliance`)
- **Affected Dialogs:** `cs_002`, `cs_004`, `cs_007`, `cs_009` (all flagged `missed_clarity_failure: 2 → 4`)
- **Root Cause:**
  1. `_score_clarity()` awards `+0.6` ("concise and readable plain language") whenever average sentence length is short — even when the message is a terse deflection/refusal (*"nothing I can do"*, *"no timeline"*, *"try again later"*, *"probably fine"*).
  2. `_score_empathy()` only deducts `-0.4` on urgent/frustrated customer complaints without an apology, leaving cold/indifferent replies at `3/5` instead of `2/5`.
- **Proposed Fix:** Skip the conciseness bonus when deflection/refusal/guessing hits are present (or apply a clarity penalty for non-actionable deflection), and strengthen empathy penalty on cold/unapologetic repeat-contact/urgent complaints.

---

## Fixed Bugs

### <a id="bug-004"></a>BUG-004 — Polarity scorer misclassified neutral `3/5` rationales and generic `"pii"` mentions
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/evals/reason_metrics.py`](../src/ai_scoring_evals/evals/reason_metrics.py) (`_NEGATIVE_POLARITY`, `_NEUTRAL_QUALIFIERS`, `_rationale_polarity`)
- **Root Cause:** Neutral rationales containing `"adequate"` / `"room to improve"` and boilerplate `"Checks PII safety..."` triggered false polarity mismatches against `3/5` and `4/5` scores.
- **Fix:** Removed generic `"pii"` from `_NEGATIVE_POLARITY` and added `_NEUTRAL_QUALIFIERS` damping so balanced rationales stay near `0.0`.
- **Verification:** Dataset `consistency_score` rose from `0.895` → `1.000`; `30 passed`.

### <a id="bug-003"></a>BUG-003 — Compliance neutral baseline `3.5` banker-rounded zero-signal dialogs up to `4`
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_score_compliance`)
- **Root Cause:** Python's `round(3.5)` evaluates to `4` (round-half-to-even), inflating neutral dialogs with no compliance signals.
- **Fix:** Lowered neutral compliance baseline from `3.5` to `3.0`.
- **Verification:** `compliance` QWK jumped `0.571` → `0.811`, `within ±1` jumped `66.7%` → `100.0%`; overall QWK rose `0.925` → `0.952`.

### <a id="bug-002"></a>BUG-002 — Negated security warnings falsely flagged as PII violations
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/backends/heuristic.py`](../src/ai_scoring_evals/backends/heuristic.py) (`_COMPLIANCE_NEG`)
- **Affected Dialogs:** `cs_011` (human `compliance=5`, AI falsely scored `1`)
- **Root Cause:** `"please never share your password or CVV"` matched `"share your password"` without checking preceding negation.
- **Fix:** Added negative lookbehinds (`(?<!never )(?<!don't )(?<!do not )(?<!not )(?<!shouldn't )`).
- **Verification:** `cs_011` scored `compliance=5`, overall Pearson `0.922 → 0.950`, QWK `0.893 → 0.925`.

### <a id="bug-001"></a>BUG-001 — Single-dot relative imports inside `backends/base.py`
- **Status:** `FIXED` (`2b89e42`)
- **File:** [`src/ai_scoring_evals/backends/base.py`](../src/ai_scoring_evals/backends/base.py)
- **Root Cause:** Used `from .models` / `from .prompts` instead of `from ..models` / `from ..prompts`.
- **Fix:** Changed to double-dot parent imports.
- **Verification:** All unit/integration tests collect and pass.
