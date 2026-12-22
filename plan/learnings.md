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
- **Zero-dependency design:** Core runtime and LLM adapters (`openai`, `gemini`, `ollama`) use Python 3.12 stdlib only (`urllib.request`, `dataclasses`, `json`), so everything runs locally with zero installs and zero API keys.

---

## 3. Scoring & Eval Insights
- **Aggregate metrics hide real record bugs:** On commit `c3d019d`, overall QWK was `0.952`, grounding was `1.000`, consistency was `1.000`, and `DEFAULT_THRESHOLDS` passed `10/10` — yet manually inspecting just 3 records (`cs_001`, `cs_002`, `cs_007`) immediately revealed `BUG-005` (`"ticket number"` false positive), `BUG-006` (sentence-0 quote truncation), and `BUG-007` (clarity bonus on terse deflections).
- **Negation matters everywhere:** Both compliance rules (`"never share your password"`) and rationale polarity (`"room to improve"`, `"adequate"`) broke until negation/neutral phrasing was handled explicitly.
- **Critical-failure recall is a must-have QA metric:** Even with `100%` binary Pass/Fail F1 (`>= 3.50`), the baseline caught only `40%` of `compliance <= 2` and `20%` of `empathy <= 2` issues.
- **Plan before coding & persist decisions:** Save plans, bugs, and learnings inside `plan/` so the repository itself documents evolution over time.

---

## 4. Baseline Metric Snapshots

| Snapshot | Commit | Overall MAE | Overall QWK | Pearson | Spearman | Clarity MAE | Critical Recall (comp / emp) | Entity Recall | Reason Composite | Gates |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- |
| Heuristic v1 (enhanced evals) | `c3d019d` | `0.421` | `0.952` | `0.953` | `0.825` | `1.000` | `40.0% / 20.0%` | `64.6%` | `0.982` | `10/10 PASS` |
