"""Compare two EvalReport runs to detect improvements and regressions."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MetricDelta:
    """Comparison of one metric between a baseline and candidate eval report."""

    name: str
    baseline: float | None
    candidate: float | None
    delta: float | None
    higher_is_better: bool
    status: str  # "improved" | "regressed" | "unchanged" | "n/a"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DialogDelta:
    """Per-dialog absolute error comparison between baseline and candidate."""

    dialog_id: str
    category: str
    human_overall: float
    baseline_ai: float
    candidate_ai: float
    baseline_abs_error: float
    candidate_abs_error: float
    error_delta: float  # negative means improved
    status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReportComparison:
    """Summary diff between two evaluation runs."""

    baseline_label: str
    candidate_label: str
    metrics: tuple[MetricDelta, ...]
    dialog_deltas: tuple[DialogDelta, ...]
    improved_dialogs: int
    regressed_dialogs: int
    unchanged_dialogs: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "baseline_label": self.baseline_label,
            "candidate_label": self.candidate_label,
            "metrics": [m.to_dict() for m in self.metrics],
            "dialog_deltas": [d.to_dict() for d in self.dialog_deltas],
            "improved_dialogs": self.improved_dialogs,
            "regressed_dialogs": self.regressed_dialogs,
            "unchanged_dialogs": self.unchanged_dialogs,
        }


def _build_delta(
    name: str,
    base: float | None,
    cand: float | None,
    *,
    higher_is_better: bool,
    tol: float = 1e-4,
) -> MetricDelta:
    if base is None or cand is None:
        return MetricDelta(
            name=name,
            baseline=base,
            candidate=cand,
            delta=None,
            higher_is_better=higher_is_better,
            status="n/a",
        )
    diff = round(cand - base, 4)
    if abs(diff) <= tol:
        status = "unchanged"
    elif (diff > 0 and higher_is_better) or (diff < 0 and not higher_is_better):
        status = "improved"
    else:
        status = "regressed"
    return MetricDelta(
        name=name,
        baseline=round(float(base), 4),
        candidate=round(float(cand), 4),
        delta=diff,
        higher_is_better=higher_is_better,
        status=status,
    )


def _as_dict(report: Any) -> dict[str, Any]:
    if hasattr(report, "to_dict"):
        return report.to_dict()
    if isinstance(report, (str, Path)):
        return json.loads(Path(report).read_text(encoding="utf-8"))
    if isinstance(report, dict):
        return report
    raise TypeError(f"Unsupported report type: {type(report).__name__}")


def compare_reports(baseline: Any, candidate: Any) -> ReportComparison:
    """Compare two EvalReports (objects, dicts, or JSON file paths)."""
    b = _as_dict(baseline)
    c = _as_dict(candidate)

    b_overall = b["score_eval"]["overall"]
    c_overall = c["score_eval"]["overall"]
    b_pf = b["score_eval"].get("pass_fail") or {}
    c_pf = c["score_eval"].get("pass_fail") or {}
    b_re = b["reason_eval"]
    c_re = c["reason_eval"]

    metric_specs = [
        ("overall_mae", b_overall.get("mae"), c_overall.get("mae"), False),
        ("overall_rmse", b_overall.get("rmse"), c_overall.get("rmse"), False),
        ("overall_pearson", b_overall.get("pearson"), c_overall.get("pearson"), True),
        ("overall_spearman", b_overall.get("spearman"), c_overall.get("spearman"), True),
        ("overall_qwk", b_overall.get("qwk"), c_overall.get("qwk"), True),
        ("overall_exact_match", b_overall.get("exact_match"), c_overall.get("exact_match"), True),
        ("overall_within_one", b_overall.get("within_one"), c_overall.get("within_one"), True),
        ("severe_error_rate", b_overall.get("severe_error_rate"), c_overall.get("severe_error_rate"), False),
        ("macro_dim_mae", b["score_eval"].get("macro_dimension_mae"), c["score_eval"].get("macro_dimension_mae"), False),
        ("macro_dim_qwk", b["score_eval"].get("macro_dimension_qwk"), c["score_eval"].get("macro_dimension_qwk"), True),
        ("pass_fail_f1", b_pf.get("f1"), c_pf.get("f1"), True),
        ("false_pass_rate", b_pf.get("false_pass_rate"), c_pf.get("false_pass_rate"), False),
        ("grounding_score", b_re.get("mean_grounding_score"), c_re.get("mean_grounding_score"), True),
        ("hallucinated_quotes", b_re.get("total_hallucinated_quotes"), c_re.get("total_hallucinated_quotes"), False),
        ("rubric_coverage_score", b_re.get("mean_rubric_coverage_score"), c_re.get("mean_rubric_coverage_score"), True),
        ("consistency_score", b_re.get("mean_consistency_score"), c_re.get("mean_consistency_score"), True),
        ("judge_score", b_re.get("mean_judge_score"), c_re.get("mean_judge_score"), True),
        ("composite_reason_score", b_re.get("composite_reason_score"), c_re.get("composite_reason_score"), True),
        ("human_alignment_f1", b_re.get("mean_human_alignment_f1"), c_re.get("mean_human_alignment_f1"), True),
    ]
    metrics = tuple(
        _build_delta(name, bv, cv, higher_is_better=hib)
        for name, bv, cv, hib in metric_specs
    )

    b_rows = {row["dialog_id"]: row for row in (b.get("breakdowns") or [])}
    c_rows = {row["dialog_id"]: row for row in (c.get("breakdowns") or [])}
    common_ids = sorted(set(b_rows.keys()) & set(c_rows.keys()))

    dialog_deltas: list[DialogDelta] = []
    improved = regressed = unchanged = 0
    for did in common_ids:
        br = b_rows[did]
        cr = c_rows[did]
        err_delta = round(cr["abs_error"] - br["abs_error"], 4)
        if err_delta < -1e-4:
            status = "improved"
            improved += 1
        elif err_delta > 1e-4:
            status = "regressed"
            regressed += 1
        else:
            status = "unchanged"
            unchanged += 1
        dialog_deltas.append(
            DialogDelta(
                dialog_id=did,
                category=cr.get("category", br.get("category", "")),
                human_overall=cr["human_overall"],
                baseline_ai=br["ai_overall"],
                candidate_ai=cr["ai_overall"],
                baseline_abs_error=br["abs_error"],
                candidate_abs_error=cr["abs_error"],
                error_delta=err_delta,
                status=status,
            )
        )

    return ReportComparison(
        baseline_label=f"{b.get('backend', 'unknown')}:{b.get('model', 'unknown')}",
        candidate_label=f"{c.get('backend', 'unknown')}:{c.get('model', 'unknown')}",
        metrics=metrics,
        dialog_deltas=tuple(dialog_deltas),
        improved_dialogs=improved,
        regressed_dialogs=regressed,
        unchanged_dialogs=unchanged,
    )
