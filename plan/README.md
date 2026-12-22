# Planning & Engineering Log (`plan/`)

This folder is the living source of truth and persistent memory for `ai-scoring-evals`. It stays inside the repository so both humans and AI agents can track the current design, open gaps, and project rules at any time.

| File | Purpose |
| --- | --- |
| [`implementation-plan.md`](implementation-plan.md) | Current architecture, data schemas, real end-to-end examples, and phased implementation plan |
| [`bugs.md`](bugs.md) | Tracked bugs and gaps (both `OPEN` and `FIXED`) with root causes, affected dialogs/files, and verification notes |
| [`learnings.md`](learnings.md) | Durable engineering learnings, repo/branching rules, Vercel preview notes, and baseline metric snapshots |

## Maintenance Convention (For AI Agents & Contributors)
1. **Read first:** Check `implementation-plan.md`, `bugs.md`, and `learnings.md` before starting a new task or branch change.
2. **Log gaps immediately:** Whenever testing, evals, or record inspection uncovers a bug or gap, add an entry to `bugs.md`.
3. **Update on completion:** Mark fixed bugs as `FIXED` with the commit SHA and before/after metric impact; update `implementation-plan.md` statuses and changelog as phases ship.
4. **Capture durable rules:** Record workflow decisions, deployment gotchas, and key insights in `learnings.md`.
