"""Command-line interface for AI dialog QA scoring, multi-agent pipeline, evals, gates, and comparison."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agents import LeadOrchestrator
from .backends import BACKEND_NAMES, available_backends_status, create_backend
from .dataset import default_golden_dataset_path, load_dialog, load_golden_dataset, load_raw_records
from .evals import (
    DEFAULT_THRESHOLDS,
    EvalSuite,
    EvalThresholds,
    compare_reports,
    resolve_thresholds,
)
from .reporting import (
    format_comparison_markdown,
    format_comparison_text,
    format_eval_report_markdown,
    format_eval_report_text,
    format_report_json,
    format_scorecard_text,
)
from .rubric import get_default_rubric
from .scorer import ConversationScorer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-scoring-evals",
        description="Multi-agent AQM AI QA dialog scoring and evaluation suite.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # `backends`
    p_backends = sub.add_parser("backends", help="List available scoring backends and readiness.")
    p_backends.add_argument("--json", action="store_true", help="Emit JSON output.")

    # `score`
    p_score = sub.add_parser("score", help="Score a single dialog JSON file (or golden dialog id).")
    p_score.add_argument("--input", help="Path to a dialog JSON file.")
    p_score.add_argument(
        "--dialog-id",
        help="Optional journey_id / dialog_id from the bundled golden dataset to score.",
    )
    p_score.add_argument("--dataset", help="Dataset path when using --dialog-id.")
    p_score.add_argument("--backend", default="auto", choices=BACKEND_NAMES)
    p_score.add_argument("--model", help="Optional model override for LLM backends.")
    p_score.add_argument("--format", default="text", choices=("text", "json"))

    # `eval`
    p_eval = sub.add_parser("eval", help="Run full score + reason eval suite on a golden dataset.")
    p_eval.add_argument(
        "--dataset",
        default=str(default_golden_dataset_path()),
        help="Path to golden dataset JSON/JSONL file.",
    )
    p_eval.add_argument("--backend", default="auto", choices=BACKEND_NAMES)
    p_eval.add_argument("--model", help="Optional model override for scoring backend.")
    p_eval.add_argument(
        "--judge-backend",
        default="heuristic",
        choices=("heuristic", "auto", "openai", "gemini", "ollama"),
        help="Backend for meta-evaluating rationale quality (default: heuristic).",
    )
    p_eval.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="Number of scoring passes (>=2 enables cross-run stability metrics).",
    )
    p_eval.add_argument(
        "--pass-threshold",
        type=float,
        default=3.5,
        help="Overall score cutoff for binary QA Pass/Fail metrics (default: 3.5).",
    )
    p_eval.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of worst disagreements to display in failure analysis (default: 5).",
    )
    p_eval.add_argument(
        "--gates",
        help="Quality gate tier: 'dev', 'staging', 'prod_release', 'default', 'strict', or JSON file path.",
    )
    p_eval.add_argument(
        "--fail-on-gates",
        action="store_true",
        help="Exit with status 1 if any configured quality gate fails.",
    )
    p_eval.add_argument(
        "--include-dialogs",
        action="store_true",
        help="Embed full dialog transcripts in JSON output for dashboard inspection.",
    )
    p_eval.add_argument("--format", default="text", choices=("text", "markdown", "json"))
    p_eval.add_argument("--output", help="Optional file path to save the formatted report.")

    # `pipeline` (7-agent LeadOrchestrator)
    p_pipe = sub.add_parser(
        "pipeline",
        help="Run the full 7-agent AQM pipeline (L0 IngestionCleaner → L6 GovernanceGate).",
    )
    p_pipe.add_argument(
        "--dataset",
        default=str(default_golden_dataset_path()),
        help="Path to raw enterprise or legacy dataset JSON/JSONL file.",
    )
    p_pipe.add_argument("--backend", default="auto", choices=BACKEND_NAMES)
    p_pipe.add_argument("--model", help="Optional model override for scoring backend.")
    p_pipe.add_argument(
        "--judge-backend",
        default="heuristic",
        choices=("heuristic", "auto", "openai", "gemini", "ollama"),
    )
    p_pipe.add_argument("--tier", default="dev", help="Gate tier: dev, staging, prod_release, or JSON path.")
    p_pipe.add_argument("--repeats", type=int, default=1)
    p_pipe.add_argument("--pass-threshold", type=float, default=3.5)
    p_pipe.add_argument("--sample-rate", type=float, default=0.05, help="AQM stratified QA sample rate (default: 0.05).")
    p_pipe.add_argument("--top-k", type=int, default=5)
    p_pipe.add_argument("--fail-on-gates", action="store_true")
    p_pipe.add_argument("--include-dialogs", action="store_true", default=True)
    p_pipe.add_argument("--format", default="text", choices=("text", "json"))
    p_pipe.add_argument("--output", help="Optional file path to save pipeline output.")

    # `compare`
    p_cmp = sub.add_parser("compare", help="Compare two saved EvalReport JSON files.")
    p_cmp.add_argument("baseline", help="Path to baseline EvalReport JSON file.")
    p_cmp.add_argument("candidate", help="Path to candidate EvalReport JSON file.")
    p_cmp.add_argument("--format", default="text", choices=("text", "markdown", "json"))
    p_cmp.add_argument("--output", help="Optional file path to save the comparison.")
    return parser


def _resolve_thresholds(spec: str | None) -> EvalThresholds | None:
    if not spec:
        return None
    return resolve_thresholds(spec)


def _cmd_backends(args: argparse.Namespace) -> int:
    statuses = available_backends_status()
    if args.json:
        print(json.dumps(statuses, indent=2))
        return 0
    print("Available scoring backends:")
    for item in statuses:
        flag = "READY" if item["ready"] else "NOT CONFIGURED"
        judge = "yes" if item["supports_llm_judge"] else "no"
        print(
            f"  - {item['name']:<10} [{flag:<14}] model={item['model']} | "
            f"llm_judge={judge} | requires: {item['requires']}"
        )
    return 0


def _cmd_score(args: argparse.Namespace) -> int:
    rubric = get_default_rubric()
    if args.input:
        dialog = load_dialog(args.input)
    elif args.dialog_id:
        examples = load_golden_dataset(args.dataset, rubric=rubric)
        match = next((ex.dialog for ex in examples if ex.dialog.dialog_id == args.dialog_id), None)
        if match is None:
            print(f"Dialog ID '{args.dialog_id}' not found in dataset.", file=sys.stderr)
            return 2
        dialog = match
    else:
        examples = load_golden_dataset(args.dataset, rubric=rubric)
        dialog = examples[0].dialog

    scorer = ConversationScorer(args.backend, rubric=rubric, model=args.model)
    result = scorer.score(dialog)
    if args.format == "json":
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(format_scorecard_text(result))
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    rubric = get_default_rubric()
    examples = load_golden_dataset(args.dataset, rubric=rubric)
    scorer = ConversationScorer(args.backend, rubric=rubric, model=args.model)

    judge_backend = None
    if args.judge_backend != "heuristic":
        candidate = create_backend(args.judge_backend)
        if candidate.supports_llm_judge:
            judge_backend = candidate

    thresholds = _resolve_thresholds(args.gates)
    if args.fail_on_gates and thresholds is None:
        thresholds = DEFAULT_THRESHOLDS

    suite = EvalSuite(scorer, judge_backend=judge_backend)
    report = suite.run(
        examples,
        repeats=args.repeats,
        pass_threshold=args.pass_threshold,
        top_k_disagreements=args.top_k,
        thresholds=thresholds,
    )

    if args.format == "json":
        if args.include_dialogs:
            payload = report.to_dict()
            payload["dialogs"] = {
                ex.dialog.dialog_id: ex.dialog.to_dict() for ex in examples
            }
            rendered = json.dumps(payload, indent=2)
        else:
            rendered = format_report_json(report)
    elif args.format == "markdown":
        rendered = format_eval_report_markdown(report)
    else:
        rendered = format_eval_report_text(report)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Saved report to {out_path}")
    else:
        print(rendered)

    if args.fail_on_gates and report.gates is not None and not report.gates.passed:
        return 1
    return 0


def _format_pipeline_text(result) -> str:
    lines = [
        "=" * 94,
        f"AQM 7-AGENT PIPELINE | Run: {result.run_id} | Backend: {result.backend} ({result.model})",
        f"Tier: {result.tier.upper()} | Records: {result.num_scored_records}/{result.num_input_records} scored",
        "=" * 94,
        "",
        "PIPELINE TRACE (L0 → L6)",
    ]
    for ev in result.pipeline_trace.events:
        lines.append(
            f"  [{ev.layer}] {ev.agent:<24} [{ev.status:<5}] ({ev.latency_ms:>6.2f} ms)  {ev.summary}"
        )
        for w in ev.warnings:
            lines.append(f"       ! {w}")
    if result.evaluation:
        ov = result.evaluation.score_eval.overall
        lines.extend(
            [
                "",
                "ENTERPRISE STATS",
                f"  MAE: {ov.mae:.3f} (95% CI {result.evaluation.overall_mae_ci.ci_low:.3f}–{result.evaluation.overall_mae_ci.ci_high:.3f}) | "
                f"QWK: {ov.qwk:.3f} | Linear κ: {result.evaluation.linear_kappa} | "
                f"Krippendorff α: {result.evaluation.krippendorff_alpha} | ECE: {result.evaluation.calibration.ece:.3f}",
            ]
        )
    if result.diagnostics:
        rs = result.diagnostics.routing_summary
        ss = result.diagnostics.stratified_sample
        lines.extend(
            [
                "",
                "AQM ROUTING & STRATIFIED QA SAMPLE",
                f"  Routing: {rs.auto_approved_count} AUTO_APPROVE ({rs.auto_approved_rate:.1%}) | "
                f"{rs.escalated_count} ESCALATE_HUMAN_QA ({rs.escalated_rate:.1%})",
                f"  Stratified Sample (target {ss.target_rate:.0%}): {ss.sample_size}/{ss.total_population} "
                f"({ss.actual_rate:.1%}) across {len(ss.strata_counts)} strata → {list(ss.sampled_ids)}",
            ]
        )
    if result.governance:
        gv = result.governance
        lines.extend(
            [
                "",
                f"GOVERNANCE VERDICT: {gv.verdict} ({gv.gate_result.passed_count}/{gv.gate_result.total_count} checks passed)",
                f"  Summary: {gv.summary}",
                f"  Active Inputs: {', '.join(gv.model_card.active_inputs)}",
                f"  Quarantined:   {', '.join(gv.model_card.quarantined_fields)}",
            ]
        )
    lines.append("=" * 94)
    return "\n".join(lines)


def _cmd_pipeline(args: argparse.Namespace) -> int:
    raw_records = load_raw_records(args.dataset)
    judge_backend = None
    if args.judge_backend != "heuristic":
        candidate = create_backend(args.judge_backend)
        if candidate.supports_llm_judge:
            judge_backend = candidate

    orch = LeadOrchestrator(
        backend=args.backend,
        model=args.model,
        judge_backend=judge_backend,
    )
    result = orch.run(
        raw_records,
        tier=args.tier,
        repeats=args.repeats,
        pass_threshold=args.pass_threshold,
        top_k_disagreements=args.top_k,
        sample_rate=args.sample_rate,
    )
    if args.format == "json":
        rendered = json.dumps(result.to_dict(include_dialogs=args.include_dialogs), indent=2)
    else:
        rendered = _format_pipeline_text(result)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Saved pipeline output to {out_path}")
    else:
        print(rendered)

    if args.fail_on_gates and result.governance and result.governance.verdict == "BLOCK":
        return 1
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    comp = compare_reports(args.baseline, args.candidate)
    if args.format == "json":
        rendered = json.dumps(comp.to_dict(), indent=2)
    elif args.format == "markdown":
        rendered = format_comparison_markdown(comp)
    else:
        rendered = format_comparison_text(comp)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Saved comparison to {out_path}")
    else:
        print(rendered)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "backends":
        return _cmd_backends(args)
    if args.command == "score":
        return _cmd_score(args)
    if args.command == "eval":
        return _cmd_eval(args)
    if args.command == "pipeline":
        return _cmd_pipeline(args)
    if args.command == "compare":
        return _cmd_compare(args)
    parser.error(f"Unknown command: {args.command}")
    return 2
