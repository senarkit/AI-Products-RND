# AI-Products-RND
to RND and find product oppurtunity

## 📈 Nifty Pulse — should you invest today?

**Dashboard (live): https://senarkit.github.io/AI-Products-RND/nifty-pulse/** · Source: [nifty-pulse/index.html](nifty-pulse/index.html) · Data: [nifty-pulse/data.json](nifty-pulse/data.json) · Method: [nifty-pulse/README.md](nifty-pulse/README.md)

As of 2026-12-30 (NSE close): composite score **69/100**, combined weighted P/E **22.04**, verdict **BUY** (confidence 69%). Large-cap/Bank cheap vs their own medians, midcap neutral, smallcap expensive.

```mermaid
flowchart LR
    PE["Index P/E vs own median"] --> S["Score 0-100 per index"]
    S --> C["Weighted composite"]
    C --> V{"Verdict"}
    V -->|"65+"| B["BUY"]
    V -->|"40-64"| H["HOLD / invest in parts"]
    V -->|"<40"| W["SELL / WAIT"]
```

*Educational tool, not investment advice.*

## Interview Questions — concept prep

**Live: https://senarkit.github.io/AI-Products-RND/ai-interview/** · Source: [ai-interview/index.html](ai-interview/index.html) · Method: [ai-interview/README.md](ai-interview/README.md)

Concept preparation by track. **AI Engineering** is live across 8 categories (LLM Core; Prompting & Output; RAG & Vector DBs; AI Agents & Safety; Fine-Tuning & Adaptation; Evals & Quality; Production AI; Model Governance): 79 subcategories, each explained in a paragraph and followed by 3 interview questions with reveal-able answers (237 Q&A), plus search and a 🎧 Voice Drills tab of short audio drills (Drill 1: Evals, Production and Governance). **Data Scientist** and **FDE** (Forward Deployed Engineer) are coming-soon tracks with their planned categories listed. Built on the `ai-interview` branch (URL and branch name unchanged after the rename from "AI Interview Questions"); content is data-driven from the `TRACKS`/`DATA`/`DRILLS` arrays in the page.

## Enable GitHub Pages

Repo **Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `nifty-pulse`, folder: `/ (root)` → Save.** After a minute the dashboard is live at https://senarkit.github.io/AI-Products-RND/nifty-pulse/

## Hosting

This `prod-hosting` branch is the GitHub Pages source for AI-Products-RND. Each project lives in its own folder and gets its own URL under https://senarkit.github.io/AI-Products-RND/ — e.g. `nifty-pulse/` → https://senarkit.github.io/AI-Products-RND/nifty-pulse/. New projects are built on their own branches, then their folder is added here to go live.
