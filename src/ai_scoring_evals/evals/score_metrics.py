"""Statistical accuracy metrics comparing AI QA scores against human golden labels."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Sequence

from ..models import GoldenExample, Rubric, ScorecardResult


def _average_ranks(values: Sequence[float]) -> list[float]:
    """Compute 1-based average ranks with proper fractional tie handling."""
    indexed = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def mae(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """Mean Absolute Error."""
    _check_pairs(y_true, y_pred)
    return sum(abs(p - t) for t, p in zip(y_true, y_pred)) / len(y_true)


def rmse(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """Root Mean Squared Error."""
    _check_pairs(y_true, y_pred)
    mse = sum((p - t) ** 2 for t, p in zip(y_true, y_pred)) / len(y_true)
    return math.sqrt(mse)


def mean_bias(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """Signed mean error (predicted - human). Positive means AI scores higher than human."""
    _check_pairs(y_true, y_pred)
    return sum(p - t for t, p in zip(y_true, y_pred)) / len(y_true)


def pearson_r(y_true: Sequence[float], y_pred: Sequence[float]) -> float | None:
    """Sample Pearson correlation coefficient; None if undefined (<2 points or zero variance)."""
    _check_pairs(y_true, y_pred)
    n = len(y_true)
    if n < 2:
        return None
    mean_t = sum(y_true) / n
    mean_p = sum(y_pred) / n
    num = sum((t - mean_t) * (p - mean_p) for t, p in zip(y_true, y_pred))
    den_t = math.sqrt(sum((t - mean_t) ** 2 for t in y_true))
    den_p = math.sqrt(sum((p - mean_p) ** 2 for p in y_pred))
    if den_t == 0.0 or den_p == 0.0:
        return None
    return num / (den_t * den_p)


def spearman_rho(y_true: Sequence[float], y_pred: Sequence[float]) -> float | None:
    """Spearman rank correlation coefficient with tie-averaged ranks."""
    _check_pairs(y_true, y_pred)
    if len(y_true) < 2:
        return None
    return pearson_r(_average_ranks(y_true), _average_ranks(y_pred))


def quadratic_weighted_kappa(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    min_rating: int = 1,
    max_rating: int = 5,
) -> float | None:
    """Quadratic Weighted Kappa (QWK) on ordinal integer ratings [min_rating, max_rating]."""
    _check_pairs(y_true, y_pred)
    n = len(y_true)
    if n == 0:
        return None

    def _to_bin(val: float) -> int:
        return max(min_rating, min(max_rating, int(round(val)))) - min_rating

    num_classes = max_rating - min_rating + 1
    if num_classes < 2:
        return 1.0

    observed = [[0.0] * num_classes for _ in range(num_classes)]
    hist_true = [0.0] * num_classes
    hist_pred = [0.0] * num_classes

    for t, p in zip(y_true, y_pred):
        ti = _to_bin(t)
        pi = _to_bin(p)
        observed[ti][pi] += 1.0
        hist_true[ti] += 1.0
        hist_pred[pi] += 1.0

    denom_scale = float((num_classes - 1) ** 2)
    weighted_obs = 0.0
    weighted_exp = 0.0
    for i in range(num_classes):
        for j in range(num_classes):
            weight = ((i - j) ** 2) / denom_scale
            expected = (hist_true[i] * hist_pred[j]) / float(n)
            weighted_obs += weight * observed[i][j]
            weighted_exp += weight * expected

    if weighted_exp == 0.0:
        return 1.0 if weighted_obs == 0.0 else 0.0
    return 1.0 - (weighted_obs / weighted_exp)


def exact_match_rate(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """Fraction of pairs whose rounded integer ratings match exactly."""
    _check_pairs(y_true, y_pred)
    matches = sum(1 for t, p in zip(y_true, y_pred) if int(round(t)) == int(round(p)))
    return matches / len(y_true)


def within_one_rate(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    """Fraction of pairs within ±1.0 point of the human label."""
    _check_pairs(y_true, y_pred)
    hits = sum(1 for t, p in zip(y_true, y_pred) if abs(p - t) <= 1.0 + 1e-9)
    return hits / len(y_true)


def _check_pairs(y_true: Sequence[float], y_pred: Sequence[float]) -> None:
    if not y_true or not y_pred:
        raise ValueError("Cannot compute metrics on empty sequences.")
    if len(y_true) != len(y_pred):
        raise ValueError(
            f"Length mismatch: y_true has {len(y_true)} items, y_pred has {len(y_pred)}."
        )


def _round_opt(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


@dataclass(frozen=True)
class SeriesScoreMetrics:
    """Full suite of accuracy metrics for a single rating series."""

    name: str
    count: int
    mae: float
    rmse: float
    bias: float
    pearson: float | None
    spearman: float | None
    qwk: float | None
    exact_match: float
    within_one: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ScoreEvalSummary:
    """Aggregated score accuracy across overall score and every rubric dimension."""

    overall: SeriesScoreMetrics
    per_dimension: dict[str, SeriesScoreMetrics]
    macro_dimension_mae: float
    macro_dimension_qwk: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall": self.overall.to_dict(),
            "per_dimension": {k: v.to_dict() for k, v in self.per_dimension.items()},
            "macro_dimension_mae": self.macro_dimension_mae,
            "macro_dimension_qwk": self.macro_dimension_qwk,
        }


def compute_series_metrics(
    name: str,
    y_true: Sequence[float],
    y_pred: Sequence[float],
    min_rating: int = 1,
    max_rating: int = 5,
) -> SeriesScoreMetrics:
    """Compute MAE, RMSE, bias, Pearson, Spearman, QWK, exact & within-±1."""
    return SeriesScoreMetrics(
        name=name,
        count=len(y_true),
        mae=round(mae(y_true, y_pred), 4),
        rmse=round(rmse(y_true, y_pred), 4),
        bias=round(mean_bias(y_true, y_pred), 4),
        pearson=_round_opt(pearson_r(y_true, y_pred)),
        spearman=_round_opt(spearman_rho(y_true, y_pred)),
        qwk=_round_opt(quadratic_weighted_kappa(y_true, y_pred, min_rating, max_rating)),
        exact_match=round(exact_match_rate(y_true, y_pred), 4),
        within_one=round(within_one_rate(y_true, y_pred), 4),
    )


def evaluate_score_accuracy(
    examples: Sequence[GoldenExample],
    predictions: Sequence[ScorecardResult],
    rubric: Rubric,
) -> ScoreEvalSummary:
    """Align predicted scorecards to golden human labels by dialog_id and evaluate."""
    pred_by_id = {p.dialog_id: p for p in predictions}
    paired: list[tuple[GoldenExample, ScorecardResult]] = []
    for ex in examples:
        pred = pred_by_id.get(ex.dialog.dialog_id)
        if pred is not None:
            paired.append((ex, pred))

    if not paired:
        raise ValueError("No overlapping dialog_ids found between golden examples and predictions.")

    overall_true = [ex.label.overall_score for ex, _ in paired]
    overall_pred = [pred.overall_score for _, pred in paired]
    overall_metrics = compute_series_metrics(
        "overall", overall_true, overall_pred, rubric.min_score, rubric.max_score
    )

    per_dimension: dict[str, SeriesScoreMetrics] = {}
    for dim in rubric.dimensions:
        d_true: list[float] = []
        d_pred: list[float] = []
        for ex, pred in paired:
            ds = pred.get_dimension(dim.name)
            if dim.name in ex.label.dimension_scores and ds is not None:
                d_true.append(float(ex.label.dimension_scores[dim.name]))
                d_pred.append(float(ds.score))
        if d_true:
            per_dimension[dim.name] = compute_series_metrics(
                dim.name, d_true, d_pred, rubric.min_score, rubric.max_score
            )

    macro_mae = round(
        sum(m.mae for m in per_dimension.values()) / max(1, len(per_dimension)), 4
    )
    qwk_vals = [m.qwk for m in per_dimension.values() if m.qwk is not None]
    macro_qwk = round(sum(qwk_vals) / len(qwk_vals), 4) if qwk_vals else None

    return ScoreEvalSummary(
        overall=overall_metrics,
        per_dimension=per_dimension,
        macro_dimension_mae=macro_mae,
        macro_dimension_qwk=macro_qwk,
    )
