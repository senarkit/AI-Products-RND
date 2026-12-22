"""Formatters for scorecards, evaluation reports, and run comparisons (text, Markdown, JSON)."""

from __future__ import annotations

import json

from .evals.compare import ReportComparison
from .evals.runner import EvalReport
from .models import ScorecardResult


def _fmt_opt(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _fmt_pct_opt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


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
        "| Target | n | MAE | RMSE | Bias | Pearson r | Spearman ρ | QWK | Exact | ±1 | ≥2 Err |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for m in [se.overall, *se.per_dimension.values()]:
        label = "**overall**" if m.name == "overall" else m.name
        lines.append(
            f"| {label} | {m.count} | {m.mae:.3f} | {m.rmse:.3f} | {m.bias:+.3f} | "
            f"{_fmt_opt(m.pearson)} | {_fmt_opt(m.spearman)} | {_fmt_opt(m.qwk)} | "
            f"{m.exact_match:.1%} | {m.within_one:.1%} | {m.severe_error_rate:.1%} |"
        )

    lines.extend(
        [
            "",
            f"- **Macro Dimension MAE:** {se.macro_dimension_mae:.3f}",
            f"- **Macro Dimension QWK:** {_fmt_opt(se.macro_dimension_qwk)}",
        ]
    )

    if se.pass_fail is not None:
        pf = se.pass_fail
        lines.extend(
            [
                "",
                f"### QA Pass/Fail Classification (cutoff ≥ {pf.threshold:.2f})",
                "",
                "| Accuracy | Precision | Recall | F1 | False Pass Rate | False Fail Rate | TP/FP/TN/FN |",
                "| ---: | ---: | ---: | ---: | ---: | ---: | --- |",
                f"| {pf.accuracy:.1%} | {_fmt_opt(pf.precision)} | {_fmt_opt(pf.recall)} | {_fmt_opt(pf.f1)} | "
                f"{_fmt_pct_opt(pf.false_pass_rate)} | {_fmt_pct_opt(pf.false_fail_rate)} | "
                f"{pf.tp}/{pf.fp}/{pf.tn}/{pf.fn} |",
            ]
        )

    if se.critical_failures:
        lines.extend(
            [
                "",
                "### Critical Failure Recall (human score ≤ 2)",
                "",
                "| Dimension | Human Critical | Caught | Recall | Missed Dialogs |",
                "| --- | ---: | ---: | ---: | --- |",
            ]
        )
        for cf in se.critical_failures.values():
            missed = ", ".join(cf.missed_dialog_ids) if cf.missed_dialog_ids else "—"
            lines.append(
                f"| {cf.dimension} | {cf.human_critical_count} | {cf.caught_count} | "
                f"{_fmt_pct_opt(cf.recall)} | {missed} |"
            )

    if se.overall.confusion_matrix:
        lines.extend(
            [
                "",
                "### Overall Confusion Matrix (rows = Human, cols = AI)",
                "",
                "| Human \\ AI | 1 | 2 | 3 | 4 | 5 |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for idx, row in enumerate(se.overall.confusion_matrix, start=1):
            lines.append(f"| **{idx}** | " + " | ".join(str(v) for v in row) + " |")

    lines.extend(
        [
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
        ]
    )
    if re_.mean_human_alignment_f1 is not None:
        lines.extend(
            [
                f"| Human Rationale Alignment F1 | {re_.mean_human_alignment_f1:.3f} |",
                f"| Human Rationale Alignment Jaccard | {_fmt_opt(re_.mean_human_alignment_jaccard)} |",
                f"| Human Key-Entity Recall | {_fmt_pct_opt(re_.mean_human_entity_recall)} |",
            ]
        )

    lines.extend(
        [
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

    if se.by_category:
        lines.extend(
            [
                "",
                "## 3. Category Slice Breakdown",
                "",
                "| Category | n | MAE | RMSE | Bias | Exact | ±1 |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for sl in se.by_category.values():
            lines.append(
                f"| {sl.slice_name} | {sl.count} | {sl.mae:.3f} | {sl.rmse:.3f} | "
                f"{sl.bias:+.3f} | {sl.exact_match:.1%} | {sl.within_one:.1%} |"
            )

    lines.extend(
        [
            "",
            "## 4. Per-Dialog Breakdown",
            "",
            "| Dialog | Category | Human | AI | |Err| | Ground | Coverage | Consist | Judge | Align F1 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for b in report.breakdowns:
        lines.append(
            f"| {b.dialog_id} | {b.category} | {b.human_overall:.2f} | {b.ai_overall:.2f} | "
            f"{b.abs_error:.2f} | {b.grounding_score:.2f} | {b.rubric_coverage:.2f} | "
            f"{b.consistency_score:.2f} | {b.judge_score:.2f} | {_fmt_opt(b.human_alignment_f1)} |"
        )

    if report.top_disagreements:
        lines.extend(
            [
                "",
                "## 5. Top Disagreements (Failure Analysis)",
                "",
                "| Dialog | Category | Human | AI | Signed Err | Flags | Worst Dimensions |",
                "| --- | --- | ---: | ---: | ---: | --- | --- |",
            ]
        )
        for d in report.top_disagreements:
            flags = ", ".join(d.flags) if d.flags else "—"
            worst = ", ".join(
                f"{wd.dimension}({wd.human_score}→{wd.ai_score})" for wd in d.worst_dimensions
            )
            lines.append(
                f"| {d.dialog_id} | {d.category} | {d.human_overall:.2f} | {d.ai_overall:.2f} | "
                f"{d.signed_error:+.2f} | {flags} | {worst or '—'} |"
            )

    if report.gates is not None:
        g = report.gates
        status_label = "PASSED" if g.passed else "FAILED"
        lines.extend(
            [
                "",
                f"## 6. Quality Gates: **{status_label}** ({g.passed_count}/{g.total_count})",
                "",
                "| Gate | Actual | Rule | Status |",
                "| --- | ---: | --- | --- |",
            ]
        )
        for c in g.checks:
            lines.append(
                f"| {c.name} | {c.actual if c.actual is not None else 'n/a'} | "
                f"{c.operator} {c.threshold} | {'PASS' if c.passed else 'FAIL'} |"
            )
    return "\n".join(lines)


def format_eval_report_text(report: EvalReport) -> str:
    """Format a concise ASCII table report for terminal inspection."""
    se = report.score_eval
    re_ = report.reason_eval
    lines = [
        "=" * 94,
        f"AI SCORING & EVAL REPORT | Backend: {report.backend} ({report.model})",
        f"Rubric: {report.rubric_name} | Dialogs: {report.num_dialogs} | Judge: {re_.judge_backend}",
        "=" * 94,
        "",
        "1. SCORE ACCURACY VS HUMAN LABELS",
        f"  {'Target':<12} {'n':>3} {'MAE':>6} {'RMSE':>6} {'Bias':>7} {'Pearson':>8} {'Spearman':>9} {'QWK':>7} {'Exact':>7} {'±1':>7} {'≥2Err':>7}",
        "  " + "-" * 88,
    ]
    for m in [se.overall, *se.per_dimension.values()]:
        lines.append(
            f"  {m.name:<12} {m.count:>3} {m.mae:>6.3f} {m.rmse:>6.3f} {m.bias:>+7.3f} "
            f"{_fmt_opt(m.pearson):>8} {_fmt_opt(m.spearman):>9} {_fmt_opt(m.qwk):>7} "
            f"{m.exact_match:>6.1%} {m.within_one:>6.1%} {m.severe_error_rate:>6.1%}"
        )
    lines.append(
        f"  Macro dim MAE: {se.macro_dimension_mae:.3f} | Macro dim QWK: {_fmt_opt(se.macro_dimension_qwk)}"
    )

    if se.pass_fail is not None:
        pf = se.pass_fail
        lines.append(
            f"  QA Pass/Fail (≥{pf.threshold:.2f}): acc={pf.accuracy:.1%} P={_fmt_opt(pf.precision)} "
            f"R={_fmt_opt(pf.recall)} F1={_fmt_opt(pf.f1)} "
            f"false_pass={_fmt_pct_opt(pf.false_pass_rate)} false_fail={_fmt_pct_opt(pf.false_fail_rate)} "
            f"(TP={pf.tp} FP={pf.fp} TN={pf.tn} FN={pf.fn})"
        )
    if se.critical_failures:
        cf_parts = [
            f"{cf.dimension}={_fmt_pct_opt(cf.recall)} ({cf.caught_count}/{cf.human_critical_count})"
            for cf in se.critical_failures.values()
        ]
        lines.append("  Critical-Fail Recall (≤2): " + ", ".join(cf_parts))

    if se.overall.confusion_matrix:
        lines.append("  Confusion Matrix (rows=Human 1..5, cols=AI 1..5):")
        lines.append("        1   2   3   4   5")
        for idx, row in enumerate(se.overall.confusion_matrix, start=1):
            lines.append(f"    {idx}: " + " ".join(f"{v:>3}" for v in row))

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
    if re_.mean_human_alignment_f1 is not None:
        lines.append(
            f"  Human Rationale Alignment: F1={re_.mean_human_alignment_f1:.3f}, "
            f"Jaccard={_fmt_opt(re_.mean_human_alignment_jaccard)}, "
            f"Entity Recall={_fmt_pct_opt(re_.mean_human_entity_recall)}"
        )
    if re_.cross_run_stability is not None:
        st = re_.cross_run_stability
        lines.append(
            f"  Cross-Run Stability      : {st.stability_score:.3f} "
            f"(runs={st.runs}, std={st.mean_overall_std:.4f}, turn_jacc={st.evidence_turn_jaccard:.3f})"
        )

    if se.by_category:
        lines.extend(
            [
                "",
                "3. CATEGORY SLICE BREAKDOWN",
                f"  {'Category':<16} {'n':>3} {'MAE':>6} {'RMSE':>6} {'Bias':>7} {'Exact':>7} {'±1':>7}",
                "  " + "-" * 58,
            ]
        )
        for sl in se.by_category.values():
            lines.append(
                f"  {sl.slice_name:<16} {sl.count:>3} {sl.mae:>6.3f} {sl.rmse:>6.3f} "
                f"{sl.bias:>+7.3f} {sl.exact_match:>6.1%} {sl.within_one:>6.1%}"
            )

    lines.extend(
        [
            "",
            "4. PER-DIALOG BREAKDOWN",
            f"  {'Dialog':<8} {'Category':<15} {'Human':>6} {'AI':>6} {'|Err|':>6} {'Ground':>7} {'Cover':>6} {'Cons':>6} {'Judge':>6} {'AlignF1':>7}",
            "  " + "-" * 80,
        ]
    )
    for b in report.breakdowns:
        lines.append(
            f"  {b.dialog_id:<8} {b.category:<15} {b.human_overall:>6.2f} {b.ai_overall:>6.2f} "
            f"{b.abs_error:>6.2f} {b.grounding_score:>7.2f} {b.rubric_coverage:>6.2f} "
            f"{b.consistency_score:>6.2f} {b.judge_score:>6.2f} {_fmt_opt(b.human_alignment_f1):>7}"
        )

    if report.top_disagreements:
        lines.extend(["", "5. TOP DISAGREEMENTS (FAILURE ANALYSIS)"])
        for d in report.top_disagreements:
            flags = f" [{', '.join(d.flags)}]" if d.flags else ""
            worst = ", ".join(
                f"{wd.dimension}({wd.human_score}→{wd.ai_score})" for wd in d.worst_dimensions
            )
            lines.append(
                f"  - {d.dialog_id} ({d.category}): human={d.human_overall:.2f} ai={d.ai_overall:.2f} "
                f"err={d.signed_error:+.2f}{flags} | {worst}"
            )

    if report.gates is not None:
        g = report.gates
        lines.extend(
            [
                "",
                f"6. QUALITY GATES: {'PASSED' if g.passed else 'FAILED'} ({g.passed_count}/{g.total_count})",
            ]
        )
        for c in g.checks:
            mark = "PASS" if c.passed else "FAIL"
            lines.append(f"  [{mark}] {c.name:<24} actual={c.actual!s:<8} rule={c.operator} {c.threshold}")

    lines.append("=" * 94)
    return "\n".join(lines)


def format_comparison_text(comp: ReportComparison) -> str:
    """Format a ReportComparison diff for terminal inspection."""
    lines = [
        "=" * 84,
        f"EVAL COMPARISON | Baseline: {comp.baseline_label}  →  Candidate: {comp.candidate_label}",
        f"Dialogs: improved={comp.improved_dialogs}, regressed={comp.regressed_dialogs}, unchanged={comp.unchanged_dialogs}",
        "=" * 84,
        f"  {'Metric':<24} {'Baseline':>10} {'Candidate':>10} {'Delta':>9}  Status",
        "  " + "-" * 74,
    ]
    for m in comp.metrics:
        b_str = _fmt_opt(m.baseline, 4)
        c_str = _fmt_opt(m.candidate, 4)
        d_str = "n/a" if m.delta is None else f"{m.delta:+.4f}"
        lines.append(f"  {m.name:<24} {b_str:>10} {c_str:>10} {d_str:>9}  {m.status.upper()}")
    lines.append("=" * 84)
    return "\n".join(lines)


def format_comparison_markdown(comp: ReportComparison) -> str:
    """Format a ReportComparison diff as GitHub-flavored Markdown."""
    lines = [
        "# Eval Comparison Report",
        "",
        f"- **Baseline:** `{comp.baseline_label}`",
        f"- **Candidate:** `{comp.candidate_label}`",
        f"- **Dialogs:** {comp.improved_dialogs} improved, {comp.regressed_dialogs} regressed, {comp.unchanged_dialogs} unchanged",
        "",
        "| Metric | Baseline | Candidate | Delta | Status |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for m in comp.metrics:
        d_str = "n/a" if m.delta is None else f"{m.delta:+.4f}"
        lines.append(
            f"| {m.name} | {_fmt_opt(m.baseline, 4)} | {_fmt_opt(m.candidate, 4)} | {d_str} | {m.status.upper()} |"
        )
    return "\n".join(lines)


def format_report_json(report: EvalReport) -> str:
    """Serialize an EvalReport to formatted JSON."""
    return json.dumps(report.to_dict(), indent=2)
