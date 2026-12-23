"""Statistical inference, agreement, and calibration metrics for AI QA evaluations."""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass
from typing import Any, Callable, Sequence

from .score_metrics import _check_pairs, _round_opt


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    """Compute linear-interpolated percentile at quantile q in [0, 1]."""
    if not sorted_values:
        raise ValueError("Cannot compute percentile on empty sequence.")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_values[lo]
    weight = pos - lo
    return sorted_values[lo] * (1.0 - weight) + sorted_values[hi] * weight


@dataclass(frozen=True)
class BootstrapCI:
    """Paired bootstrap confidence interval for a scoring metric."""

    point: float | None
    ci_low: float | None
    ci_high: float | None
    n_resamples: int
    n_valid: int
    seed: int
    low_sample_warning: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def bootstrap_ci(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    metric_fn: Callable[[Sequence[float], Sequence[float]], float | None],
    *,
    n_resamples: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> BootstrapCI:
    """Compute a seeded paired bootstrap percentile confidence interval."""
    _check_pairs(y_true, y_pred)
    if n_resamples < 1:
        raise ValueError("n_resamples must be >= 1.")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be strictly between 0 and 1.")

    n = len(y_true)
    raw_point = metric_fn(y_true, y_pred)
    point = None if raw_point is None or not math.isfinite(raw_point) else float(raw_point)

    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(n_resamples):
        indices = [rng.randrange(n) for _ in range(n)]
        bt = [y_true[i] for i in indices]
        bp = [y_pred[i] for i in indices]
        val = metric_fn(bt, bp)
        if val is not None and math.isfinite(val):
            samples.append(float(val))

    if samples:
        samples.sort()
        ci_low = _percentile(samples, alpha / 2.0)
        ci_high = _percentile(samples, 1.0 - alpha / 2.0)
    else:
        ci_low = None
        ci_high = None

    return BootstrapCI(
        point=_round_opt(point),
        ci_low=_round_opt(ci_low),
        ci_high=_round_opt(ci_high),
        n_resamples=n_resamples,
        n_valid=len(samples),
        seed=seed,
        low_sample_warning=(n < 20),
    )


def linear_weighted_kappa(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    min_rating: int = 1,
    max_rating: int = 5,
) -> float | None:
    """Linear Weighted Kappa (LWK) on ordinal integer ratings [min_rating, max_rating]."""
    _check_pairs(y_true, y_pred)
    n = len(y_true)
    num_classes = max_rating - min_rating + 1
    if num_classes < 2:
        return 1.0

    def _to_bin(val: float) -> int:
        return max(min_rating, min(max_rating, int(round(val)))) - min_rating

    observed = [[0.0] * num_classes for _ in range(num_classes)]
    hist_true = [0.0] * num_classes
    hist_pred = [0.0] * num_classes

    for t, p in zip(y_true, y_pred):
        ti = _to_bin(t)
        pi = _to_bin(p)
        observed[ti][pi] += 1.0
        hist_true[ti] += 1.0
        hist_pred[pi] += 1.0

    denom = float(num_classes - 1)
    weighted_obs = 0.0
    weighted_exp = 0.0
    for i in range(num_classes):
        for j in range(num_classes):
            weight = abs(i - j) / denom
            expected = (hist_true[i] * hist_pred[j]) / float(n)
            weighted_obs += weight * observed[i][j]
            weighted_exp += weight * expected

    if weighted_exp == 0.0:
        return 1.0 if weighted_obs == 0.0 else 0.0
    return 1.0 - (weighted_obs / weighted_exp)


def krippendorff_alpha(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    level: str = "ordinal",
) -> float | None:
    """Compute Krippendorff's alpha for two raters via the coincidence matrix.

    Supports ``level="ordinal"`` and ``level="interval"``. Returns ``None``
    when the expected disagreement is zero (e.g., constant ratings).
    """
    if level not in {"ordinal", "interval"}:
        raise ValueError(f"Unsupported measurement level '{level}'; use 'ordinal' or 'interval'.")
    if not y_true or not y_pred:
        return None
    if len(y_true) != len(y_pred):
        raise ValueError(
            f"Length mismatch: y_true has {len(y_true)} items, y_pred has {len(y_pred)}."
        )

    if level == "ordinal":
        pairs = [(int(round(t)), int(round(p))) for t, p in zip(y_true, y_pred)]
    else:
        pairs = [(float(t), float(p)) for t, p in zip(y_true, y_pred)]

    categories = sorted({v for pair in pairs for v in pair})
    k_len = len(categories)
    if k_len < 2:
        return None

    idx_of = {val: idx for idx, val in enumerate(categories)}
    coincidence = [[0.0] * k_len for _ in range(k_len)]
    for t_val, p_val in pairs:
        ti = idx_of[t_val]
        pi = idx_of[p_val]
        coincidence[ti][pi] += 1.0
        coincidence[pi][ti] += 1.0

    marginals = [sum(row) for row in coincidence]
    total_n = sum(marginals)
    if total_n <= 1.0:
        return None

    def _delta_sq(i: int, j: int) -> float:
        if i == j:
            return 0.0
        lo, hi = (i, j) if i < j else (j, i)
        if level == "interval":
            diff = float(categories[hi]) - float(categories[lo])
            return diff * diff
        cumulative = sum(marginals[g] for g in range(lo, hi + 1))
        val = cumulative - 0.5 * (marginals[lo] + marginals[hi])
        return val * val

    d_obs_num = 0.0
    d_exp_num = 0.0
    for i in range(k_len):
        for j in range(k_len):
            if i == j:
                continue
            dsq = _delta_sq(i, j)
            d_obs_num += coincidence[i][j] * dsq
            d_exp_num += marginals[i] * marginals[j] * dsq

    if d_exp_num == 0.0:
        return None

    d_obs = d_obs_num / total_n
    d_exp = d_exp_num / (total_n * (total_n - 1.0))
    if d_exp == 0.0:
        return None
    return 1.0 - (d_obs / d_exp)


@dataclass(frozen=True)
class CalibrationBin:
    """Single rating-scale calibration bin comparing predicted vs actual scores."""

    bin_label: str
    count: int
    avg_pred: float | None
    avg_actual: float | None
    abs_gap: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CalibrationReport:
    """Calibration summary with ECE, MCE, Brier score, and per-rating bins."""

    ece: float
    mce: float
    brier_score: float
    bins: tuple[CalibrationBin, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ece": self.ece,
            "mce": self.mce,
            "brier_score": self.brier_score,
            "bins": [b.to_dict() for b in self.bins],
        }


def compute_calibration(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    *,
    min_rating: int = 1,
    max_rating: int = 5,
    pass_threshold: float = 3.5,
) -> CalibrationReport:
    """Compute ECE, MCE, and Brier score over normalized [0, 1] scores and rating bins."""
    _check_pairs(y_true, y_pred)
    span = float(max_rating - min_rating)
    if span <= 0.0:
        raise ValueError("max_rating must be greater than min_rating.")

    def _norm(val: float) -> float:
        return max(0.0, min(1.0, (float(val) - float(min_rating)) / span))

    buckets: dict[int, list[tuple[float, float]]] = {
        rating: [] for rating in range(min_rating, max_rating + 1)
    }
    brier_sum = 0.0
    for t, p in zip(y_true, y_pred):
        norm_t = _norm(t)
        norm_p = _norm(p)
        bucket_key = max(min_rating, min(max_rating, int(round(p))))
        buckets[bucket_key].append((norm_t, norm_p))
        binary_actual = 1.0 if float(t) >= pass_threshold else 0.0
        brier_sum += (norm_p - binary_actual) ** 2

    n = len(y_true)
    bins: list[CalibrationBin] = []
    ece = 0.0
    mce = 0.0
    for rating in range(min_rating, max_rating + 1):
        items = buckets[rating]
        count = len(items)
        if count == 0:
            bins.append(
                CalibrationBin(
                    bin_label=str(rating),
                    count=0,
                    avg_pred=None,
                    avg_actual=None,
                    abs_gap=None,
                )
            )
            continue
        avg_actual = sum(pair[0] for pair in items) / count
        avg_pred = sum(pair[1] for pair in items) / count
        gap = abs(avg_pred - avg_actual)
        ece += (count / n) * gap
        if gap > mce:
            mce = gap
        bins.append(
            CalibrationBin(
                bin_label=str(rating),
                count=count,
                avg_pred=round(avg_pred, 4),
                avg_actual=round(avg_actual, 4),
                abs_gap=round(gap, 4),
            )
        )

    return CalibrationReport(
        ece=round(ece, 4),
        mce=round(mce, 4),
        brier_score=round(brier_sum / n, 4),
        bins=tuple(bins),
    )
