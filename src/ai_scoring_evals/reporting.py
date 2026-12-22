"""Formatters for scorecards and evaluation reports (text, Markdown, JSON)."""

from __future__ import annotations

import json

from .evals.runner import EvalReport
from .models import ScorecardResult


def _fmt_opt(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def format_scorecard_text(scorecard: ScorecardResult) -> str:
    """Format a single QA scorecard for human-readable terminal output."""
    lines = [
        f"Dialog: {scorecard.dialog_id} | Backend: {scorecard.backend} ({scorecard.model})",
        f"Rubric: {scorecard.rubric_name} | Overall Weighted Score: {scorecard.overall_score:.2f} / 5.00",
        "-" * 78,
    ]
    for ds in scorecard.dimension_scores:
        lines.append(f"  {ds.dimension.capitalize():<12} {ds.score}/5  (weight {ds.weight:.0%})")
        lines.append(f"    Rationale: {ds.rationale}")
        for ev in ds.evidence:
            lines.append(f"    Evidence [T{ev.turn_id} {ev.speaker}]: \"{ev.quote}\"")
    lines.append("-" * 78)
    lines.append(f"Summary: {scorecard.summary_rationale}")
    return "\n".join(lines)


def format_eval_report_markdown(report: EvalReport) -> str:
    """Format a complete EvalReport as clean GitHub-flavored Markdown."""
    se = report.score_eval
    re_ = report.reason_eval
    lines = [
        "# AI Scoring & Evaluation Report",
        "",
        f"- **Backend:** `{report.backend}` (`{report.model}`)",
        f"- **Rubric:** `{report.rubric_name}`",
        f"- **Dialogs Evaluated:** {report.num_dialogs}",
        f"- **Judge Backend:** `{re_.judge_backend}`",
        "",
        "## 1. Score Accuracy vs Human Labels",
        "",
        "| Target | n | MAE | RMSE | Bias | Pearson r | Spearman ρ | QWK | Exact | ±1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for m in [se.overall, *se.per_dimension.values()]:
        label = "**overall**" if m.name == "overall" else m.name
        lines.append(
            f"| {label} | {m.count} | {m.mae:.3f} | {m.rmse:.3f} | {m.bias:+.3f} | "
            f"{_fmt_opt(m.pearson)} | {_fmt_opt(m.spearman)} | {_fmt_opt(m.qwk)} | "
            f"{m.exact_match:.1%} | {m.within_one:.1%} |"
        )

    lines.extend(
        [
            "",
            f"- **Macro Dimension MAE:** {se.macro_dimension_mae:.3f}",
            f"- **Macro Dimension QWK:** {_fmt_opt(se.macro_dimension_qwk)}",
            "",
            "## 2. Reason Quality Evaluation",
            "",
            "| Metric | Value |",
            "| --- | ---: |",
            f"| Evidence Grounding Score | {re_.mean_grounding_score:.3f} |",
            f"| Verbatim Quote Match Rate | {re_.mean_verbatim_match_rate:.1%} |",
            f"| Dimension Citation Rate | {re_.mean_citation_rate:.1%} |",
            f"| Hallucinated Quotes | {re_.total_hallucinated_quotes} |",
            f"| Rubric Coverage Score | {re_.mean_rubric_coverage_score:.3f} |",
            f"| Consistency Score | {re_.mean_consistency_score:.3f} |",
            f"| Weighted Arithmetic Pass Rate | {re_.arithmetic_pass_rate:.1%} |",
            f"| Judge Rubric Average (1–5) | {re_.mean_judge_score:.2f} / 5.00 |",
            f"| **Composite Reason Score** | **{re_.composite_reason_score:.3f}** |",
            "",
            "### Judge Rubric Criteria Breakdown (1–5)",
            "",
            "| Criterion | Mean Score |",
            "| --- | ---: |",
        ]
    )
    for key, val in re_.judge_criteria_means.items():
        lines.append(f"| {key} | {val:.2f} |")

    if re_.cross_run_stability is not None:
        st = re_.cross_run_stability
        lines.extend(
            [
                "",
                "### Cross-Run Stability",
                "",
                f"- **Runs:** {st.runs} | **Dialogs Compared:** {st.dialogs_compared}",
                f"- **Mean Overall Std:** {st.mean_overall_std:.4f}",
                f"- **Mean Dimension Range:** {st.mean_dimension_range:.4f}",
                f"- **Evidence Turn Jaccard:** {st.evidence_turn_jaccard:.3f}",
                f"- **Rationale Token Jaccard:** {st.rationale_token_jaccard:.3f}",
                f"- **Stability Score:** {st.stability_score:.3f}",
            ]
        )

    lines.extend(
        [
            "",
            "## 3. Per-Dialog Breakdown",
            "",
            "| Dialog | Category | Human | AI | |Err| | Ground | Coverage | Consist | Judge |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for b in report.breakdowns:
        lines.append(
            f"| {b.dialog_id} | {b.category} | {b.human_overall:.2f} | {b.ai_overall:.2f} | "
            f"{b.abs_error:.2f} | {b.grounding_score:.2f} | {b.rubric_coverage:.2f} | "
            f"{b.consistency_score:.2f} | {b.judge_score:.2f} |"
        )
    return "\n".join(lines)


def format_eval_report_text(report: EvalReport) -> str:
    """Format a concise ASCII table report for terminal inspection."""
    se = report.score_eval
    re_ = report.reason_eval
    lines = [
        "=" * 86,
        f"AI SCORING & EVAL REPORT | Backend: {report.backend} ({report.model})",
        f"Rubric: {report.rubric_name} | Dialogs: {report.num_dialogs} | Judge: {re_.judge_backend}",
        "=" * 86,
        "",
        "1. SCORE ACCURACY VS HUMAN LABELS",
        f"  {'Target':<12} {'n':>3} {'MAE':>6} {'RMSE':>6} {'Bias':>7} {'Pearson':>8} {'Spearman':>9} {'QWK':>7} {'Exact':>7} {'±1':>7}",
        "  " + "-" * 80,
    ]
    for m in [se.overall, *se.per_dimension.values()]:
        lines.append(
            f"  {m.name:<12} {m.count:>3} {m.mae:>6.3f} {m.rmse:>6.3f} {m.bias:>+7.3f} "
            f"{_fmt_opt(m.pearson):>8} {_fmt_opt(m.spearman):>9} {_fmt_opt(m.qwk):>7} "
            f"{m.exact_match:>6.1%} {m.within_one:>6.1%}"
        )
    lines.append(
        f"  Macro dim MAE: {se.macro_dimension_mae:.3f} | Macro dim QWK: {_fmt_opt(se.macro_dimension_qwk)}"
    )

    lines.extend(
        [
            "",
            "2. REASON QUALITY METRICS",
            f"  Evidence Grounding Score : {re_.mean_grounding_score:.3f} "
            f"(verbatim {re_.mean_verbatim_match_rate:.1%}, citations {re_.mean_citation_rate:.1%}, "
            f"hallucinated {re_.total_hallucinated_quotes})",
            f"  Rubric Coverage Score    : {re_.mean_rubric_coverage_score:.3f}",
            f"  Consistency Score        : {re_.mean_consistency_score:.3f} "
            f"(arithmetic pass {re_.arithmetic_pass_rate:.1%})",
            f"  Judge Rubric Average     : {re_.mean_judge_score:.2f} / 5.00 "
            + "("
            + ", ".join(f"{k}={v:.2f}" for k, v in re_.judge_criteria_means.items())
            + ")",
            f"  Composite Reason Score   : {re_.composite_reason_score:.3f}",
        ]
    )
    if re_.cross_run_stability is not None:
        st = re_.cross_run_stability
        lines.append(
            f"  Cross-Run Stability      : {st.stability_score:.3f} "
            f"(runs={st.runs}, std={st.mean_overall_std:.4f}, turn_jacc={st.evidence_turn_jaccard:.3f})"
        )

    lines.extend(
        [
            "",
            "3. PER-DIALOG BREAKDOWN",
            f"  {'Dialog':<8} {'Category':<15} {'Human':>6} {'AI':>6} {'|Err|':>6} {'Ground':>7} {'Cover':>6} {'Cons':>6} {'Judge':>6}",
            "  " + "-" * 72,
        ]
    )
    for b in report.breakdowns:
        lines.append(
            f"  {b.dialog_id:<8} {b.category:<15} {b.human_overall:>6.2f} {b.ai_overall:>6.2f} "
            f"{b.abs_error:>6.2f} {b.grounding_score:>7.2f} {b.rubric_coverage:>6.2f} "
            f"{b.consistency_score:>6.2f} {b.judge_score:>6.2f}"
        )
    lines.append("=" * 86)
    return "\n".join(lines)


def format_report_json(report: EvalReport) -> str:
    """Serialize an EvalReport to formatted JSON."""
    return json.dumps(report.to_dict(), indent=2)
