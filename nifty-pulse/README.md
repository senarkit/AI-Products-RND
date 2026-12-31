# Nifty Pulse — methodology

Valuation dashboard answering one question: is today a good day to put money into Indian equities, and where?

## Learning behind it

- P/E shows how much the market pays per ₹1 of profit: lower = cheaper, higher = more expensive.
- Nifty 50 zones (5-year pattern): 18–19 cheap, 20–21 neutral, 24+ expensive.
- Cheap zone: lumpsum carries less timing risk. Neutral: invest in parts. Expensive: patience.
- P/E is a guide, not a guarantee — recheck every 3 months.

## Scoring

Each index is scored against **its own** historical median P/E, because a bank index and a smallcap index naturally trade at different multiples:

`score = clamp(50 - 2.5 * ((P/E / median P/E - 1) * 100), 0, 100)`

Zones: ≥10% below median = Cheap (BUY), within ±10% = Neutral (HOLD / SIP), ≥10% above = Expensive (SELL / WAIT).

Composite = weighted score (Nifty 50 35%, Midcap 150 20%, Next 50 15%, Smallcap 250 15%, Bank 15%). Combined P/E is the same weighting applied to P/E. Confidence rises with distance from the neutral 50.

## Snapshot 2026-12-29

| Index | P/E | Median | vs median | Score | Marker |
|---|---|---|---|---|---|
| Nifty 50 | 20.59 | 21.83 | -5.7% | 64 | HOLD / SIP |
| Nifty Next 50 | 17.34 | 22.94 | -24.4% | 100 | BUY |
| Nifty Midcap 150 | 27.73 | 29.9 | -7.3% | 68 | BUY |
| Nifty Smallcap 250 | 32.12 | 29.1 | 10.4% | 24 | SELL / WAIT |
| Nifty Bank | 13.89 | 16.07 | -13.6% | 84 | BUY |

**Composite 67/100 · Combined P/E 22.25 · BUY · Confidence 67%**

Update `data.json` with fresh NSE figures and regenerate `index.html` to refresh.

*Educational tool, not investment advice. Mutual fund / equity investments are subject to market risks.*

[^1]: Source video: https://www.instagram.com/reel/DhiFLkQhPy5/

## Extended indices (same scoring, not in composite)

| Group | Index | P/E | Median | Score | Marker |
|---|---|---|---|---|---|
| Broad / multi-cap | Nifty 500 | 22.1 | 20.01 | 24 | SELL / WAIT |
| Broad / multi-cap | Nifty500 Multicap 50:25:25 | 23.69 | 25.4 | 67 | BUY |
| Broad / multi-cap | Nifty Total Market | 22.16 | 23.67 | 66 | BUY |
| Mid / small / micro | Nifty Midcap 100 | 27.37 | 22.59 | 0 | SELL / WAIT |
| Mid / small / micro | Nifty Smallcap 100 | 35.0 | 31.52 | 22 | SELL / WAIT |
| Mid / small / micro | Nifty Smallcap 500 | 29.6 | 30.16 | 55 | HOLD / SIP |
| Mid / small / micro | Nifty Microcap 250 | 23.99 | 29.02 | 93 | BUY |
| Factor / quality | Nifty200 Quality 30 | 25.56 | 28.51 | 76 | BUY |
| Factor / quality | Nifty500 Quality 50 | 25.71 | 27.33 | 65 | BUY |
| Factor / quality | Nifty Smallcap250 Quality 50 | 25.26 | — | — | — |
| Sector | Nifty IT | 19.38 | 26.92 | 100 | BUY |
| Sector | Nifty FMCG | 33.39 | 41.22 | 97 | BUY |
| Sector | Nifty Pharma | 50.99 | 34.92 | 0 | SELL / WAIT |
