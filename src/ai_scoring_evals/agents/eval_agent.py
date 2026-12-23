"""EvalAgent: full score evaluation with bootstrap CIs, agreement, calibration, and journey slices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from ..backends.base import ScoringBackend
from ..evals.reason_metrics import ReasonEvalSummary, evaluate_reason_quality
from ..evals.score_metrics import (
    ScoreEvalSummary,
    _round_opt,
    compute_pass_fail_metrics,
    evaluate_score_accuracy,
    exact_match_rate,
    mae,
    mean_bias,
    quadratic_weighted_kappa,
    rmse,
    within_one_rate,
)
from ..evals.stats import (
    BootstrapCI,
    CalibrationReport,
    bootstrap_ci,
    compute_calibration,
    krippendorff_alpha,
    linear_weighted_kappa,
)
from ..models import GoldenExample, Rubric, ScorecardResult


def _compute_metadata_slices(
    paired: Sequence[tuple[GoldenExample, ScorecardResult]],
    metadata_key: str,
) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[tuple[float, float]]] = {}
    for ex, pred in paired:
        raw_val = ex.dialog.metadata.get(metadata_key)
        slice_name = str(raw_val).strip() if raw_val not in (None, "") else "UNKNOWN"
        groups.setdefault(slice_name, []).append(
            (ex.label.overall_score, pred.overall_score)
        )

    slices: dict[str, dict[str, Any]] = {}
    for key in sorted(groups.keys()):
        pairs = groups[key]
        yt = [t for t, _ in pairs]
        yp = [p for _, p in pairs]
        count = len(pairs)
        slices[key] = {
            "slice_name": key,
            "count": count,
            "mae": round(mae(yt, yp), 4),
            "rmse": round(rmse(yt, yp), 4),
            "bias": round(mean_bias(yt, yp), 4),
            "exact_match": round(exact_match_rate(yt, yp), 4),
            "within_one": round(within_one_rate(yt, yp), 4),
            "low_n_flag": count < 5,
        }
    return slices


@dataclass(frozen=True)
class EvaluationBundle:
    """Comprehensive statistical evaluation bundle produced by EvalAgent."""

    score_eval: ScoreEvalSummary
    reason_eval: ReasonEvalSummary
    overall_mae_ci: BootstrapCI
    overall_qwk_ci: BootstrapCI
    pass_fail_f1_ci: BootstrapCI
    linear_kappa: float | None
    krippendorff_alpha: float | None
    calibration: CalibrationReport
    by_journey_name: dict[str, dict[str, Any]]
    by_journey_l3: dict[str, dict[str, Any]]
    by_journey_l4: dict[str, dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "score_eval": self.score_eval.to_dict(),
            "reason_eval": self.reason_eval.to_dict(),
            "overall_mae_ci": self.overall_mae_ci.to_dict(),
            "overall_qwk_ci": self.overall_qwk_ci.to_dict(),
            "pass_fail_f1_ci": self.pass_fail_f1_ci.to_dict(),
            "linear_kappa": self.linear_kappa,
            "krippendorff_alpha": self.krippendorff_alpha,
            "calibration": self.calibration.to_dict(),
            "by_journey_name": {k: dict(v) for k, v in self.by_journey_name.items()},
            "by_journey_l3": {k: dict(v) for k, v in self.by_journey_l3.items()},
            "by_journey_l4": {k: dict(v) for k, v in self.by_journey_l4.items()},
        }


class EvalAgent:
    """Computes score/reason evals, bootstrap CIs, agreement, calibration, and journey slices."""

    name = "EvalAgent"

    def run(
        self,
        examples: Sequence[GoldenExample],
        scorecards: Sequence[ScorecardResult],
        rubric: Rubric,
        *,
        judge_backend: ScoringBackend | None = None,
        reason_eval: ReasonEvalSummary | None = None,
        pass_threshold: float = 3.5,
        n_resamples: int = 1000,
        seed: int = 42,
        cross_run_batches: Sequence[Sequence[ScorecardResult]] | None = None,
    ) -> EvaluationBundle:
        """Run full statistical evaluation over paired golden examples and predictions."""
        pred_by_id = {sc.dialog_id: sc for sc in scorecards}
        paired = [
            (ex, pred_by_id[ex.dialog.dialog_id])
            for ex in examples
            if ex.dialog.dialog_id in pred_by_id
        ]
        if not paired:
            raise ValueError("No overlapping dialog_ids found between examples and scorecards.")

        score_eval = evaluate_score_accuracy(
            examples, scorecards, rubric, pass_threshold=pass_threshold
        )

        if reason_eval is None:
            ref_rationales_by_id = {
                ex.dialog.dialog_id: ex.label.rationales
                for ex in examples
                if ex.label.rationales
            }
            resolved_reason_eval = evaluate_reason_quality(
                [ex.dialog for ex in examples],
                scorecards,
                rubric,
                judge_backend=judge_backend,
                cross_run_batches=cross_run_batches,
                reference_rationales_by_id=ref_rationales_by_id or None,
            )
        else:
            resolved_reason_eval = reason_eval

        y_true = [ex.label.overall_score for ex, _ in paired]
        y_pred = [sc.overall_score for _, sc in paired]

        def _qwk_fn(yt: Sequence[float], yp: Sequence[float]) -> float | None:
            return quadratic_weighted_kappa(yt, yp, rubric.min_score, rubric.max_score)

        def _f1_fn(yt: Sequence[float], yp: Sequence[float]) -> float | None:
            return compute_pass_fail_metrics(yt, yp, threshold=pass_threshold).f1

        overall_mae_ci = bootstrap_ci(
            y_true, y_pred, mae, n_resamples=n_resamples, seed=seed
        )
        overall_qwk_ci = bootstrap_ci(
            y_true, y_pred, _qwk_fn, n_resamples=n_resamples, seed=seed
        )
        pass_fail_f1_ci = bootstrap_ci(
            y_true, y_pred, _f1_fn, n_resamples=n_resamples, seed=seed
        )

        lwk = _round_opt(
            linear_weighted_kappa(y_true, y_pred, rubric.min_score, rubric.max_score)
        )
        k_alpha = _round_opt(krippendorff_alpha(y_true, y_pred, level="ordinal"))
        calibration = compute_calibration(
            y_true,
            y_pred,
            min_rating=rubric.min_score,
            max_rating=rubric.max_score,
            pass_threshold=pass_threshold,
        )

        by_journey_name = _compute_metadata_slices(paired, "journey_name")
        by_journey_l3 = _compute_metadata_slices(paired, "journey_l3")
        by_journey_l4 = _compute_metadata_slices(paired, "journey_l4")

        return EvaluationBundle(
            score_eval=score_eval,
            reason_eval=resolved_reason_eval,
            overall_mae_ci=overall_mae_ci,
            overall_qwk_ci=overall_qwk_ci,
            pass_fail_f1_ci=pass_fail_f1_ci,
            linear_kappa=lwk,
            krippendorff_alpha=k_alpha,
            calibration=calibration,
            by_journey_name=by_journey_name,
            by_journey_l3=by_journey_l3,
            by_journey_l4=by_journey_l4,
        )
