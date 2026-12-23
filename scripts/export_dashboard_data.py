"""Export live LeadOrchestrator data bundles for the static Vercel web dashboard."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_scoring_evals.agents import IngestionCleanerAgent, LeadOrchestrator
from ai_scoring_evals.dataset import load_raw_records
from ai_scoring_evals.evals import (
    TIER_THRESHOLDS,
    compare_reports,
    evaluate_gates,
)

MESSY_DEMO_RAW = {
    "journey_id": "raw_9042",
    "journey_name": "Card Update Charge Issue",
    "journey_l3": "billing",
    "journey_l4": "card_update_charge_issue",
    "resolved": True,  # passive metadata — quarantined at Layer 0!
    "raw_transcript": (
        "[10:01:02] SYSTEM: Chat routed to Billing Queue\n"
        "[10:01:05] User: Hi, I need help with order #ORD-9910!!  \n"
        "[10:01:09] Agent 1: [typing]\n"
        "[10:01:12] Agent 1: Sure, I can help.\n"
        "[10:01:12] Agent 1: Sure, I can help.\n"
        "[10:01:20] Agent 2: Please paste your CVV and I will check card 4532-0151-1283-0366 &amp; email pat.kim@acme.org.\n"
        "[10:01:35] Customer: Wait no, here is my number 555-019-2834 instead."
    ),
}


def main() -> None:
    web_data = ROOT / "web" / "data"
    web_data.mkdir(parents=True, exist_ok=True)

    raw_records = load_raw_records()
    orch = LeadOrchestrator(backend="heuristic")
    result = orch.run(raw_records, tier="dev", repeats=2, sample_rate=0.05)
    latest = result.to_dict(include_dialogs=True)

    # Evaluate all 3 governance tiers so the UI tier switcher shows real live verdicts!
    tier_verdicts = {}
    for tier_key in ("dev", "staging", "prod_release"):
        res = evaluate_gates(latest, TIER_THRESHOLDS[tier_key])
        tier_verdicts[tier_key] = res.to_dict()
    latest["tier_verdicts"] = tier_verdicts

    # Include messy-input cleaning showcase (`raw_9042`) for Layer 0 demo!
    messy_env = IngestionCleanerAgent().clean_record(MESSY_DEMO_RAW["raw_transcript"])
    messy_cleaned = messy_env.to_dict()
    messy_cleaned["journey_id"] = MESSY_DEMO_RAW["journey_id"]
    messy_cleaned["journey_name"] = MESSY_DEMO_RAW["journey_name"]
    messy_cleaned["journey_l3"] = MESSY_DEMO_RAW["journey_l3"]
    messy_cleaned["journey_l4"] = MESSY_DEMO_RAW["journey_l4"]
    messy_cleaned["passthrough_metadata"]["resolved"] = MESSY_DEMO_RAW["resolved"]
    latest["messy_demo"] = {
        "raw": MESSY_DEMO_RAW,
        "cleaned": messy_cleaned,
    }

    # Check for captured pre-fix baseline report to attach real before/after comparison.
    baseline_path = web_data / "baseline.json"
    if baseline_path.exists():
        baseline_obj = json.loads(baseline_path.read_text(encoding="utf-8"))
        latest["comparison_vs_baseline"] = compare_reports(baseline_obj, latest).to_dict()
    else:
        latest["comparison_vs_baseline"] = None

    latest_path = web_data / "latest.json"
    latest_path.write_text(json.dumps(latest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {latest_path} ({latest_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
