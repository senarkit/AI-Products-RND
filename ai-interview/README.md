# Interview Questions — Concept Prep

Interview concept preparation, organised by **track**, then category. Each
subcategory gets a one-paragraph explanation, then a few interview questions
with reveal-able model answers. Includes track tabs, category navigation
(sidebar on desktop, slide-in drawer on mobile), search, and voice drills.

**Try it:** https://senarkit.github.io/AI-Products-RND/ai-interview/

> Renamed from "AI Interview Questions" to "Interview Questions" on
> 2027-01-02 when tracks were added. The URL (`ai-interview/`) and branch
> name (`ai-interview`) intentionally stay unchanged so existing links keep
> working.

## Tracks

- **AI Engineering** — live: 8 categories, 79 subcategories (LLM Core;
  Prompting & Output; RAG & Vector DBs; AI Agents & Safety; Fine-Tuning &
  Adaptation; Evals & Quality; Production AI; Model Governance), each with
  a paragraph explanation and 3 questions with model answers — 237 Q&A —
  plus 🎧 voice drills.
- **Data Scientist** — coming soon (`#data-scientist` deep link). Planned
  categories: Statistics & Probability, SQL, Python & Pandas, Machine
  Learning, Experimentation & A/B Testing, Data Visualisation &
  Storytelling, Product & Business Cases. The page shows a coming-soon
  panel with that plan; there is no placeholder Q&A.
- **FDE** (Forward Deployed Engineer) — coming soon (`#fde` deep link),
  the next upcoming track. Planned categories: Customer Discovery,
  Scoping & POCs, Pilot & Deployment, Handoff & Monitoring, Field
  Feedback Loops, Solution Architecture, Stakeholder Communication,
  FDE Interview Scenarios. Same coming-soon treatment, no placeholder Q&A.

## How content is filled in

All content lives in the `<script>` in [index.html](index.html). A track is
`{ id, name, shortName, tagline, categories, drills, planned? }` (`shortName` is the compact track-tab label shown on mobile) in the `TRACKS`
array; `DATA` holds the AI Engineering categories and `DRILLS` its voice
drills:

```js
const DATA = [
  {
    category: "Category name",
    description: "Optional one-line description.",
    subcategories: [
      {
        title: "Subcategory name",
        explanation: "One paragraph explaining the concept.",
        questions: [
          { q: "Interview question?", a: "Model answer." }
        ]
      }
    ]
  }
];
```

To fill in a coming-soon track (Data Scientist, FDE) later, give its `TRACKS` entry a
`categories` array in exactly that shape (and a `drills` array if wanted),
then remove `comingSoon` and `planned`. Navigation, counts, search scope
and the drawer all follow the active track automatically — no other code
changes needed.

Static page, no build step, no external dependencies. Built on the
`ai-interview` branch; the `ai-interview/` folder is copied to the
`prod-hosting` branch to go live.

## Voice drills

The **🎧 Voice Drills** tab (sidebar on desktop, slide-in menu on mobile,
`#voice-drills` deep link) plays short audio drills built from the AI
Engineering categories. Drills are data-driven from the `DRILLS` array in
[index.html](index.html) — one entry per drill (title, date, duration,
description, question topics, audio file).

Audio hosting: the GitHub push route accepts UTF-8 text only, so each drill
ships as a base64 text file under `drills/` and the page decodes it in the
browser into a playable blob — stable and self-hosted, no expiring links.
To add a drill:

```bash
ffmpeg -i in.mp3 -ac 1 -ar 24000 -b:a 64k drill-N.mp3   # speech-sized
base64 -w 76 drill-N.mp3 > drills/drill-N-<slug>.mp3.b64.txt
```

Then add a `DRILLS` entry pointing at that file, copy both to the
`prod-hosting` folder, and push both branches.

Current drills: **Drill 1 — Evals, Production and Governance** (2 Jan 2027,
5:45, 5 questions).
