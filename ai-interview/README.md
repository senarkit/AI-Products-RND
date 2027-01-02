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
from this data. Categories/subcategories are being filled in from Arkit's
list; the current entry is a marked sample showing the format.

Static page, no build step, no external dependencies. Built on the
`ai-interview` branch; the `ai-interview/` folder is copied to the
`prod-hosting` branch to go live.
