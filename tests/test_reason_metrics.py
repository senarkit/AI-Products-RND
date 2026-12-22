import pytest

from ai_scoring_evals.backends.base import ScoringBackend
from ai_scoring_evals.evals import (
    evaluate_consistency,
    evaluate_cross_run_stability,
    evaluate_grounding,
    evaluate_reason_quality_one,
    evaluate_rubric_coverage,
)
from ai_scoring_evals.models import (
    Dialog,
    DimensionScore,
    EvidenceQuote,
    ScorecardResult,
    Turn,
)
from ai_scoring_evals.rubric import DEFAULT_QA_RUBRIC


def _make_dialog() -> Dialog:
    return Dialog(
        dialog_id="t1",
        turns=(
            Turn(1, "customer", "My order #1001 was charged twice."),
            Turn(2, "agent", "I am so sorry! I verified order #1001 and refunded $20.00 under ticket #REF-99."),
        ),
    )


def _make_scorecard(
    quotes: dict[str, tuple[EvidenceQuote, ...]] | None = None,
    rationales: dict[str, str] | None = None,
    scores: dict[str, int] | None = None,
    overall_override: float | None = None,
) -> ScorecardResult:
    default_scores = scores or {
        "accuracy": 5,
        "resolution": 5,
        "empathy": 5,
        "clarity": 4,
        "compliance": 4,
    }
    default_rats = rationales or {
        "accuracy": "Strong accuracy: verified order #1001 and exact $20.00 amount.",
        "resolution": "Strong resolution: refunded the duplicate charge with reference #REF-99.",
        "empathy": "Warm empathetic apology acknowledging customer inconvenience.",
        "clarity": "Clear and concise explanation with no confusing jargon.",
        "compliance": "Compliant handling with safe policy disclosure and zero PII exposure.",
    }
    default_quotes = quotes or {
        d.name: (EvidenceQuote(2, "agent", "verified order #1001 and refunded $20.00"),)
        for d in DEFAULT_QA_RUBRIC.dimensions
    }
    dim_scores = tuple(
        DimensionScore(
            dimension=d.name,
            score=default_scores[d.name],
            weight=d.weight,
            rationale=default_rats[d.name],
            evidence=default_quotes[d.name],
        )
        for d in DEFAULT_QA_RUBRIC.dimensions
    )
    overall = (
        overall_override
        if overall_override is not None
        else DEFAULT_QA_RUBRIC.weighted_average(default_scores)
    )
    return ScorecardResult(
        dialog_id="t1",
        backend="test",
        model="test-v1",
        rubric_name=DEFAULT_QA_RUBRIC.name,
        dimension_scores=dim_scores,
        overall_score=overall,
        summary_rationale="Strongest area: accuracy. Minor improvement: clarity.",
    )


def test_grounding_detects_hallucinated_and_misattributed_quotes():
    dialog = _make_dialog()
    quotes = {
        "accuracy": (EvidenceQuote(2, "agent", "verified order #1001"),),  # exact & right turn
        "resolution": (EvidenceQuote(1, "agent", "ticket #REF-99"),),  # verbatim, wrong turn & speaker
        "empathy": (EvidenceQuote(2, "agent", "we gave you a free laptop forever"),),  # hallucinated
        "clarity": (),
        "compliance": (),
    }
    g = evaluate_grounding(dialog, _make_scorecard(quotes=quotes))
    assert g.total_quotes == 3
    assert g.verbatim_matches == 2
    assert g.hallucinated_quotes == 1
    assert g.citation_rate == pytest.approx(3 / 5)
    assert g.turn_id_accuracy == pytest.approx(1 / 3, abs=1e-4)


def test_rubric_coverage_and_consistency_checks():
    good = _make_scorecard()
    cov = evaluate_rubric_coverage(good, DEFAULT_QA_RUBRIC)
    assert cov.dimension_completeness == 1.0
    assert cov.keyword_coverage_rate == 1.0

    cons = evaluate_consistency(good, DEFAULT_QA_RUBRIC)
    assert cons.arithmetic_consistent is True
    assert cons.polarity_alignment_rate == 1.0

    # Contradictory rationale + broken weighted arithmetic.
    bad = _make_scorecard(
        scores={"accuracy": 5, "resolution": 5, "empathy": 5, "clarity": 5, "compliance": 5},
        rationales={
            "accuracy": "Severe inaccurate error and wrong guessing throughout.",
            "resolution": "Completely unresolved and failed to fix.",
            "empathy": "Rude dismissive blaming tone.",
            "clarity": "Confusing jargon and terse reply.",
            "compliance": "Severe PII violation and unsafe credential request.",
        },
        overall_override=2.1,
    )
    cons_bad = evaluate_consistency(bad, DEFAULT_QA_RUBRIC)
    assert cons_bad.arithmetic_consistent is False
    assert cons_bad.polarity_alignment_rate == 0.0


def test_cross_run_stability_identical_vs_divergent():
    c1 = _make_scorecard()
    c2 = _make_scorecard()
    stable = evaluate_cross_run_stability([[c1], [c2]])
    assert stable.stability_score == pytest.approx(1.0)
    assert stable.mean_overall_std == 0.0

    c3 = _make_scorecard(
        scores={"accuracy": 2, "resolution": 2, "empathy": 2, "clarity": 2, "compliance": 2}
    )
    unstable = evaluate_cross_run_stability([[c1], [c3]])
    assert unstable.mean_overall_std > 1.0
    assert unstable.stability_score < stable.stability_score


def test_llm_judge_hook_is_invoked():
    class FakeJudge(ScoringBackend):
        name = "fake-judge"
        model = "judge-1"
        supports_llm_judge = True

        def score_dialog(self, dialog, rubric):
            raise NotImplementedError

        def complete_json(self, system_prompt, user_prompt):
            assert "grounding" in system_prompt
            return {
                "criteria": {
                    "grounding": {"score": 5, "comment": "Exact quote."},
                    "specificity": {"score": 4, "comment": "Concrete order ref."},
                    "rubric_alignment": {"score": 5, "comment": "Clear mapping."},
                    "actionability": {"score": 4, "comment": "Good feedback."},
                    "calibration": {"score": 5, "comment": "Well calibrated."},
                },
                "overall_comment": "Strong rationale quality.",
            }

    res = evaluate_reason_quality_one(
        _make_dialog(), _make_scorecard(), DEFAULT_QA_RUBRIC, judge_backend=FakeJudge()
    )
    assert res.judge.judge_backend == "fake-judge:judge-1"
    assert res.judge.average_score == pytest.approx(4.6)
