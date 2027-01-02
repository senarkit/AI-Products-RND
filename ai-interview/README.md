# AI Interview Questions — Concept Prep

Interview concept preparation, organised by category. Each subcategory gets a
one-paragraph explanation, then a few interview questions with reveal-able
model answers. Includes category navigation and search across concepts and
questions.

**Try it:** https://senarkit.github.io/AI-Products-RND/ai-interview/

## How content is filled in

All content lives in one clearly-marked `DATA` array at the top of the
`<script>` in [index.html](index.html) — that is the only place to edit:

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

The page renders navigation, counts, search and answer reveal automatically
from this data. Current content: 8 categories, 79 subcategories
(LLM Core; Prompting & Output; RAG & Vector DBs; AI Agents & Safety;
Fine-Tuning & Adaptation; Evals & Quality; Production AI;
Model Governance), each with a paragraph explanation and 3 questions
with model answers — 237 Q&A in total.

Static page, no build step, no external dependencies. Built on the
`ai-interview` branch; the `ai-interview/` folder is copied to the
`prod-hosting` branch to go live.
