import pytest

from ai_scoring_evals.evals import (
    exact_match_rate,
    mae,
    mean_bias,
    pearson_r,
    quadratic_weighted_kappa,
    rmse,
    spearman_rho,
    within_one_rate,
)


def test_perfect_agreement_metrics():
    y = [1, 2, 3, 4, 5]
    assert mae(y, y) == 0.0
    assert rmse(y, y) == 0.0
    assert mean_bias(y, y) == 0.0
    assert pearson_r(y, y) == pytest.approx(1.0)
    assert spearman_rho(y, y) == pytest.approx(1.0)
    assert quadratic_weighted_kappa(y, y) == pytest.approx(1.0)
    assert exact_match_rate(y, y) == 1.0
    assert within_one_rate(y, y) == 1.0


def test_known_errors_and_correlations():
    y_true = [1, 2, 3, 4, 5]
    y_pred = [2, 3, 4, 5, 5]
    assert mae(y_true, y_pred) == pytest.approx(0.8)
    assert rmse(y_true, y_pred) == pytest.approx((4 / 5) ** 0.5)
    assert mean_bias(y_true, y_pred) == pytest.approx(0.8)
    assert exact_match_rate(y_true, y_pred) == pytest.approx(0.2)
    assert within_one_rate(y_true, y_pred) == pytest.approx(1.0)
    assert spearman_rho(y_true, y_pred) > 0.9
    assert 0.5 < quadratic_weighted_kappa(y_true, y_pred) < 1.0


def test_negative_and_zero_variance_edge_cases():
    y_true = [1, 2, 3, 4, 5]
    y_rev = [5, 4, 3, 2, 1]
    assert pearson_r(y_true, y_rev) == pytest.approx(-1.0)
    assert spearman_rho(y_true, y_rev) == pytest.approx(-1.0)
    assert quadratic_weighted_kappa(y_true, y_rev) < 0.0

    # Zero variance series yields None for correlations.
    assert pearson_r([3, 3, 3], [1, 2, 3]) is None
    assert spearman_rho([3, 3, 3], [1, 2, 3]) is None


def test_qwk_and_mismatch_validation():
    assert quadratic_weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 4]) > 0.9
    with pytest.raises(ValueError, match="Length mismatch"):
        mae([1, 2], [1])
    with pytest.raises(ValueError, match="empty"):
        rmse([], [])
