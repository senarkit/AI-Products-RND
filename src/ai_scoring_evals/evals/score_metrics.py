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


def severe_error_rate(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    threshold: float = 2.0,
) -> float:
    """Fraction of pairs where |predicted - human| >= threshold (major miss)."""
    _check_pairs(y_true, y_pred)
    hits = sum(1 for t, p in zip(y_true, y_pred) if abs(p - t) >= threshold - 1e-9)
    return hits / len(y_true)


def confusion_matrix_1_5(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    min_rating: int = 1,
    max_rating: int = 5,
) -> list[list[int]]:
    """Build ordinal confusion matrix (rows = human rating, cols = AI rating)."""
    _check_pairs(y_true, y_pred)
    size = max_rating - min_rating + 1
    matrix = [[0 for _ in range(size)] for _ in range(size)]
    for t, p in zip(y_true, y_pred):
        ti = max(min_rating, min(max_rating, int(round(t)))) - min_rating
        pi = max(min_rating, min(max_rating, int(round(p)))) - min_rating
        matrix[ti][pi] += 1
    return matrix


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
class PassFailMetrics:
    """Binary QA pass/fail classification metrics at a chosen score cutoff."""

    threshold: float
    count: int
    tp: int  # human pass, AI pass
    fp: int  # human fail, AI pass (false pass / missed failure)
    tn: int  # human fail, AI fail
    fn: int  # human pass, AI fail (false fail / over-flagged)
    accuracy: float
    precision: float | None
    recall: float | None
    f1: float | None
    false_pass_rate: float | None  # FP / (FP + TN): missed failures among true failures
    false_fail_rate: float | None  # FN / (FN + TP): false alarms among true passes

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_pass_fail_metrics(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    threshold: float = 3.5,
) -> PassFailMetrics:
    """Evaluate binary QA Pass (>= threshold) vs Fail (< threshold) agreement."""
    _check_pairs(y_true, y_pred)
    tp = fp = tn = fn = 0
    for t, p in zip(y_true, y_pred):
        t_pass = t >= threshold
        p_pass = p >= threshold
        if t_pass and p_pass:
            tp += 1
        elif (not t_pass) and p_pass:
            fp += 1
        elif (not t_pass) and (not p_pass):
            tn += 1
        else:
            fn += 1

    total = len(y_true)
    accuracy = (tp + tn) / total
    precision = (tp / (tp + fp)) if (tp + fp) > 0 else None
    recall = (tp / (tp + fn)) if (tp + fn) > 0 else None
    f1 = (
        (2 * precision * recall / (precision + recall))
        if (precision is not None and recall is not None and (precision + recall) > 0)
        else None
    )
    false_pass_rate = (fp / (fp + tn)) if (fp + tn) > 0 else None
    false_fail_rate = (fn / (fn + tp)) if (fn + tp) > 0 else None

    return PassFailMetrics(
        threshold=threshold,
        count=total,
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        accuracy=round(accuracy, 4),
        precision=_round_opt(precision),
        recall=_round_opt(recall),
        f1=_round_opt(f1),
        false_pass_rate=_round_opt(false_pass_rate),
        false_fail_rate=_round_opt(false_fail_rate),
    )


@dataclass(frozen=True)
class CriticalFailureMetrics:
    """Recall on catching critical low-score QA failures (e.g., compliance <= 2)."""

    dimension: str
    max_score_cutoff: int
    human_critical_count: int
    caught_count: int
    missed_dialog_ids: tuple[str, ...]
    recall: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "max_score_cutoff": self.max_score_cutoff,
            "human_critical_count": self.human_critical_count,
            "caught_count": self.caught_count,
            "missed_dialog_ids": list(self.missed_dialog_ids),
            "recall": self.recall,
        }


def compute_critical_failure_recall(
    paired: Sequence[tuple[GoldenExample, ScorecardResult]],
    dimension: str = "compliance",
    max_score_cutoff: int = 2,
) -> CriticalFailureMetrics:
    """Measure how reliably the AI flags dialogs whose human score <= max_score_cutoff."""
    human_crit = 0
    caught = 0
    missed: list[str] = []
    for ex, pred in paired:
        h_val = ex.label.dimension_scores.get(dimension)
        ds = pred.get_dimension(dimension)
        if h_val is None or ds is None:
            continue
        if h_val <= max_score_cutoff:
            human_crit += 1
            if ds.score <= max_score_cutoff:
                caught += 1
            else:
                missed.append(ex.dialog.dialog_id)

    recall = (caught / human_crit) if human_crit > 0 else None
    return CriticalFailureMetrics(
        dimension=dimension,
        max_score_cutoff=max_score_cutoff,
        human_critical_count=human_crit,
        caught_count=caught,
        missed_dialog_ids=tuple(missed),
        recall=_round_opt(recall),
    )


@dataclass(frozen=True)
class SliceMetrics:
    """Score accuracy metrics for a dataset slice (e.g., dialog category or tag)."""

    slice_name: str
    count: int
    mae: float
    rmse: float
    bias: float
    exact_match: float
    within_one: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_category_slices(
    paired: Sequence[tuple[GoldenExample, ScorecardResult]],
) -> dict[str, SliceMetrics]:
    """Group overall score accuracy by dialog.category."""
    groups: dict[str, list[tuple[float, float]]] = {}
    for ex, pred in paired:
        groups.setdefault(ex.dialog.category, []).append(
            (ex.label.overall_score, pred.overall_score)
        )

    slices: dict[str, SliceMetrics] = {}
    for cat in sorted(groups.keys()):
        pairs = groups[cat]
        yt = [t for t, _ in pairs]
        yp = [p for _, p in pairs]
        slices[cat] = SliceMetrics(
            slice_name=cat,
            count=len(pairs),
            mae=round(mae(yt, yp), 4),
            rmse=round(rmse(yt, yp), 4),
            bias=round(mean_bias(yt, yp), 4),
            exact_match=round(exact_match_rate(yt, yp), 4),
            within_one=round(within_one_rate(yt, yp), 4),
        )
    return slices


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
    severe_error_rate: float = 0.0
    confusion_matrix: tuple[tuple[int, ...], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["confusion_matrix"] = [list(row) for row in self.confusion_matrix]
        return data


@dataclass(frozen=True)
class ScoreEvalSummary:
    """Aggregated score accuracy across overall score and every rubric dimension."""

    overall: SeriesScoreMetrics
    per_dimension: dict[str, SeriesScoreMetrics]
    macro_dimension_mae: float
    macro_dimension_qwk: float | None
    pass_fail: PassFailMetrics | None = None
    critical_failures: dict[str, CriticalFailureMetrics] | None = None
    by_category: dict[str, SliceMetrics] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall": self.overall.to_dict(),
            "per_dimension": {k: v.to_dict() for k, v in self.per_dimension.items()},
            "macro_dimension_mae": self.macro_dimension_mae,
            "macro_dimension_qwk": self.macro_dimension_qwk,
            "pass_fail": self.pass_fail.to_dict() if self.pass_fail else None,
            "critical_failures": (
                {k: v.to_dict() for k, v in self.critical_failures.items()}
                if self.critical_failures
                else None
            ),
            "by_category": (
                {k: v.to_dict() for k, v in self.by_category.items()}
                if self.by_category
                else None
            ),
        }


def compute_series_metrics(
    name: str,
    y_true: Sequence[float],
    y_pred: Sequence[float],
    min_rating: int = 1,
    max_rating: int = 5,
) -> SeriesScoreMetrics:
    """Compute MAE, RMSE, bias, Pearson, Spearman, QWK, exact, ±1, severe error, and confusion matrix."""
    cm = confusion_matrix_1_5(y_true, y_pred, min_rating, max_rating)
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
        severe_error_rate=round(severe_error_rate(y_true, y_pred, threshold=2.0), 4),
        confusion_matrix=tuple(tuple(row) for row in cm),
    )


def evaluate_score_accuracy(
    examples: Sequence[GoldenExample],
    predictions: Sequence[ScorecardResult],
    rubric: Rubric,
    *,
    pass_threshold: float = 3.5,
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

    pass_fail = compute_pass_fail_metrics(overall_true, overall_pred, threshold=pass_threshold)
    critical_failures = {
        dim_name: compute_critical_failure_recall(paired, dim_name, max_score_cutoff=2)
        for dim_name in ("compliance", "empathy")
        if dim_name in rubric.dimension_names
    }
    by_category = compute_category_slices(paired)

    return ScoreEvalSummary(
        overall=overall_metrics,
        per_dimension=per_dimension,
        macro_dimension_mae=macro_mae,
        macro_dimension_qwk=macro_qwk,
        pass_fail=pass_fail,
        critical_failures=critical_failures,
        by_category=by_category,
    )
