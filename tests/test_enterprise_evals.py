"""Tests for Phase 2C enterprise eval stats, stratified sampling, tiered gates, and agents."""

from __future__ import annotations

import json

import pytest

from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.agents.diagnostics_agent import DiagnosticsAgent
from ai_scoring_evals.agents.eval_agent import EvalAgent
from ai_scoring_evals.agents.evidence_auditor import (
    EvidenceAuditorAgent,
    check_dialogue_internal_consistency,
)
from ai_scoring_evals.agents.governance_gate import GovernanceGateAgent
from ai_scoring_evals.dataset import load_golden_dataset
from ai_scoring_evals.evals.gates import (
    DEFAULT_THRESHOLDS,
    DEV_THRESHOLDS,
    PROD_RELEASE_THRESHOLDS,
    STAGING_THRESHOLDS,
    STRICT_THRESHOLDS,
    TIER_THRESHOLDS,
    evaluate_gates,
    resolve_thresholds,
)
from ai_scoring_evals.evals.reason_metrics import (
    ConsistencyEval,
    DialogReasonEval,
    GroundingEval,
    JudgeRubricEval,
    RubricCoverageEval,
)
from ai_scoring_evals.evals.routing import route_scorecards, select_stratified_sample
from ai_scoring_evals.evals.score_metrics import mae
from ai_scoring_evals.evals.stats import (
    bootstrap_ci,
    compute_calibration,
    krippendorff_alpha,
    linear_weighted_kappa,
)
from ai_scoring_evals.models import (
    Dialog,
    DimensionScore,
    EvidenceQuote,
    ScorecardResult,
    Turn,
)
from ai_scoring_evals.rubric import DEFAULT_QA_RUBRIC


def _make_card(
    dialog_id: str,
    scores: dict[str, int] | None = None,
    *,
    overall: float | None = None,
    raw_metadata: dict | None = None,
) -> ScorecardResult:
    score_map = scores or {d.name: 5 for d in DEFAULT_QA_RUBRIC.dimensions}
    dims = tuple(
        DimensionScore(
            dimension=d.name,
            score=score_map[d.name],
            weight=d.weight,
            rationale="Clear accurate compliant empathetic resolved response.",
            evidence=(EvidenceQuote(1, "agent", "verified"),),
        )
        for d in DEFAULT_QA_RUBRIC.dimensions
    )
    ov = overall if overall is not None else DEFAULT_QA_RUBRIC.weighted_average(score_map)
    return ScorecardResult(
        dialog_id=dialog_id,
        backend="test",
        model="v1",
        rubric_name=DEFAULT_QA_RUBRIC.name,
        dimension_scores=dims,
        overall_score=ov,
        summary_rationale="Summary.",
        raw_metadata=raw_metadata or {},
    )


def _make_reason_eval(
    dialog_id: str,
    *,
    hallucinated: int = 0,
    arithmetic_consistent: bool = True,
    polarity_rate: float = 1.0,
    judge_avg: float = 4.5,
) -> DialogReasonEval:
    return DialogReasonEval(
        dialog_id=dialog_id,
        grounding=GroundingEval(
            total_quotes=1,
            verbatim_matches=1 - min(1, hallucinated),
            grounded_quotes=max(0, 1 - hallucinated),
            hallucinated_quotes=hallucinated,
            citation_rate=1.0,
            verbatim_match_rate=1.0 if hallucinated == 0 else 0.0,
            grounding_score=1.0 if hallucinated == 0 else 0.3,
            turn_id_accuracy=1.0,
            speaker_accuracy=1.0,
            details=(),
        ),
        rubric_coverage=RubricCoverageEval(
            dimension_completeness=1.0,
            rationale_presence_rate=1.0,
            keyword_coverage_rate=1.0,
            per_dimension_coverage={},
            missing_dimensions=(),
            coverage_score=1.0,
        ),
        consistency=ConsistencyEval(
            arithmetic_consistent=arithmetic_consistent,
            arithmetic_delta=0.0 if arithmetic_consistent else 0.5,
            polarity_alignment_rate=polarity_rate,
            per_dimension_aligned={"accuracy": polarity_rate == 1.0},
            consistency_score=1.0 if (arithmetic_consistent and polarity_rate == 1.0) else 0.5,
        ),
        judge=JudgeRubricEval(
            judge_backend="test",
            criteria_scores={"grounding": 5, "specificity": 4, "rubric_alignment": 5, "actionability": 4, "calibration": 5},
            criteria_comments={},
            average_score=judge_avg,
            normalized_score=round((judge_avg - 1.0) / 4.0, 4),
            overall_comment="ok",
        ),
        composite_reason_score=0.95,
    )


def test_bootstrap_ci_reproducibility_and_low_sample_warning():
    yt = [1.0, 2.0, 3.0, 4.0, 5.0, 2.5, 3.5, 4.5]
    yp = [1.2, 2.1, 2.8, 4.2, 4.9, 2.7, 3.3, 4.1]
    ci_a = bootstrap_ci(yt, yp, mae, n_resamples=200, seed=123)
    ci_b = bootstrap_ci(yt, yp, mae, n_resamples=200, seed=123)
    assert ci_a == ci_b
    assert ci_a.low_sample_warning is True
    assert ci_a.n_valid == 200
    assert ci_a.ci_low <= ci_a.point <= ci_a.ci_high

    # n >= 20 clears low_sample_warning.
    yt_big = [float((i % 5) + 1) for i in range(25)]
    yp_big = [float((i % 5) + 1) for i in range(25)]
    ci_big = bootstrap_ci(yt_big, yp_big, mae, n_resamples=100, seed=7)
    assert ci_big.low_sample_warning is False
    assert ci_big.point == 0.0
    assert ci_big.to_dict()["n_resamples"] == 100

    # Skips None resamples cleanly.
    calls = {"n": 0}

    def flaky_metric(a, b):
        calls["n"] += 1
        return None if calls["n"] % 2 == 0 else mae(a, b)

    ci_skip = bootstrap_ci(yt, yp, flaky_metric, n_resamples=50, seed=9)
    assert ci_skip.n_valid < ci_skip.n_resamples
    assert ci_skip.n_valid > 0


def test_linear_weighted_kappa_and_krippendorff_alpha():
    perfect = [1, 2, 3, 4, 5]
    assert linear_weighted_kappa(perfect, perfect) == pytest.approx(1.0)
    assert krippendorff_alpha(perfect, perfect, level="ordinal") == pytest.approx(1.0)
    assert krippendorff_alpha(perfect, perfect, level="interval") == pytest.approx(1.0)

    reversed_pred = [5, 4, 3, 2, 1]
    assert linear_weighted_kappa(perfect, reversed_pred) < 0.0
    assert krippendorff_alpha(perfect, reversed_pred, level="ordinal") < 0.0
    assert krippendorff_alpha(perfect, reversed_pred, level="interval") < 0.0

    constant = [4, 4, 4, 4, 4]
    assert krippendorff_alpha(constant, constant, level="ordinal") is None
    assert krippendorff_alpha(constant, constant, level="interval") is None


def test_compute_calibration_perfect_and_miscalibrated():
    yt = [1, 2, 3, 4, 5]
    perfect_cal = compute_calibration(yt, yt)
    assert perfect_cal.ece == 0.0
    assert perfect_cal.mce == 0.0
    assert len(perfect_cal.bins) == 5
    assert [b.bin_label for b in perfect_cal.bins] == ["1", "2", "3", "4", "5"]
    assert 0.0 <= perfect_cal.brier_score <= 1.0

    bad_pred = [5, 5, 5, 1, 1]
    bad_cal = compute_calibration(yt, bad_pred)
    assert bad_cal.ece > 0.5
    assert bad_cal.mce > 0.5
    assert bad_cal.brier_score > perfect_cal.brier_score
    assert "ece" in bad_cal.to_dict()


def test_route_scorecards_escalation_precedence_and_auto_approve():
    clean = _make_card("d_clean")
    comp_fail = _make_card("d_comp", {"accuracy": 5, "resolution": 5, "empathy": 1, "clarity": 5, "compliance": 2})
    emp_fail = _make_card("d_emp", {"accuracy": 5, "resolution": 5, "empathy": 2, "clarity": 5, "compliance": 5})
    crit_status = _make_card("d_crit", raw_metadata={"qa_status": "CRITICAL_FAIL"})
    borderline = _make_card("d_border", {"accuracy": 3, "resolution": 4, "empathy": 4, "clarity": 3, "compliance": 4}, overall=3.6)
    halluc = _make_card("d_halluc")
    pol_bad = _make_card("d_pol")
    arith_bad = _make_card("d_arith")
    judge_bad = _make_card("d_judge")
    conf_bad = _make_card("d_conf", raw_metadata={"confidence": 0.50})
    std_bad = _make_card("d_std")

    reason_evals = [
        _make_reason_eval("d_halluc", hallucinated=1),
        _make_reason_eval("d_pol", polarity_rate=0.8),
        _make_reason_eval("d_arith", arithmetic_consistent=False),
        _make_reason_eval("d_judge", judge_avg=3.2),
    ]
    summary = route_scorecards(
        [clean, comp_fail, emp_fail, crit_status, borderline, halluc, pol_bad, arith_bad, judge_bad, conf_bad, std_bad],
        reason_evals=reason_evals,
        pass_threshold=3.5,
        cross_run_std_by_id={"d_std": 0.40},
    )
    by_id = {d.dialog_id: d for d in summary.decisions}

    assert by_id["d_clean"].action == "AUTO_APPROVE"
    assert by_id["d_clean"].priority == "NONE"

    # P0_COMPLIANCE wins over P1_EMPATHY when both trigger.
    assert by_id["d_comp"].action == "ESCALATE_HUMAN_QA"
    assert by_id["d_comp"].priority == "P0_COMPLIANCE"
    assert "compliance_critical" in by_id["d_comp"].reasons
    assert "empathy_critical" in by_id["d_comp"].reasons

    assert by_id["d_crit"].priority == "P0_COMPLIANCE"
    assert by_id["d_emp"].priority == "P1_EMPATHY"
    assert by_id["d_border"].priority == "P2_REVIEW"
    assert "hallucinated_quote" in by_id["d_halluc"].reasons
    assert "polarity_mismatch" in by_id["d_pol"].reasons
    assert "arithmetic_mismatch" in by_id["d_arith"].reasons
    assert "low_judge_score" in by_id["d_judge"].reasons
    assert "low_confidence" in by_id["d_conf"].reasons
    assert "cross_run_instability" in by_id["d_std"].reasons
    assert summary.auto_approved_count == 1
    assert summary.escalated_count == 10
    assert summary.to_dict()["total"] == 11


def test_select_stratified_sample_determinism_rate_and_passthrough():
    records = []
    # 200 records across 4 strata (50 each).
    strata = [
        ("Billing", "Refund", "PASS"),
        ("Billing", "Chargeback", "FAIL"),
        ("Tech", "Login", "PASS"),
        ("Tech", "Outage", "CRITICAL_FAIL"),
    ]
    idx = 0
    for j_name, j_l3, qa_status in strata:
        for _ in range(50):
            records.append(
                {
                    "dialog_id": f"dlg_{idx:03d}",
                    "journey_name": j_name,
                    "journey_l3": j_l3,
                    "qa_status": qa_status,
                    "passthrough_metadata": {"resolved": idx % 2 == 0, "queue": f"q_{j_name}"},
                }
            )
            idx += 1

    s1 = select_stratified_sample(records, rate=0.05, min_per_stratum=1, seed=42)
    s2 = select_stratified_sample(list(reversed(records)), rate=0.05, min_per_stratum=1, seed=42)
    assert s1.sampled_ids == s2.sampled_ids
    assert s1.total_population == 200
    assert s1.sample_size == 10 or s1.sample_size == 8  # round(50*0.05)=2 (Python banker's rounding) -> 4*2=8
    assert len(s1.strata_counts) == 4
    assert all(count >= 1 for count in s1.strata_counts.values())
    assert 0.03 <= s1.actual_rate <= 0.07
    # Passthrough metadata preserved for Quality Team reviewers.
    assert all("resolved" in item.passthrough_metadata for item in s1.items)
    assert all("queue" in item.passthrough_metadata for item in s1.items)

    # Small population (n=12) covers every stratum with min_per_stratum=1.
    small = records[:3] + records[50:53] + records[100:103] + records[150:153]
    s_small = select_stratified_sample(small, rate=0.05, min_per_stratum=1, seed=42)
    assert s_small.total_population == 12
    assert s_small.sample_size == 4
    assert len(s_small.strata_counts) == 4


def _synthetic_report_dict(
    *,
    num_dialogs: int = 25,
    mae_val: float = 0.60,
    qwk_val: float = 0.80,
    pearson_val: float = 0.85,
    severe: float = 0.08,
    fpr: float = 0.15,
    grounding: float = 0.94,
    hallucinated: int = 0,
    coverage: float = 0.90,
    consistency: float = 0.92,
    judge: float = 4.0,
    align_f1: float = 0.25,
    k_alpha: float = 0.72,
    ece: float = 0.14,
    comp_recall: float = 0.90,
    emp_recall: float = 0.85,
    esc_rate: float = 0.35,
) -> dict:
    return {
        "backend": "test",
        "model": "v1",
        "rubric_name": DEFAULT_QA_RUBRIC.name,
        "num_dialogs": num_dialogs,
        "krippendorff_alpha": k_alpha,
        "calibration": {"ece": ece, "mce": ece, "brier_score": 0.1, "bins": []},
        "routing_summary": {"escalated_rate": esc_rate},
        "score_eval": {
            "overall": {
                "count": num_dialogs,
                "mae": mae_val,
                "qwk": qwk_val,
                "pearson": pearson_val,
                "severe_error_rate": severe,
            },
            "pass_fail": {"false_pass_rate": fpr},
            "critical_failures": {
                "compliance": {"recall": comp_recall},
                "empathy": {"recall": emp_recall},
            },
        },
        "reason_eval": {
            "mean_grounding_score": grounding,
            "total_hallucinated_quotes": hallucinated,
            "mean_rubric_coverage_score": coverage,
            "mean_consistency_score": consistency,
            "mean_judge_score": judge,
            "mean_human_alignment_f1": align_f1,
        },
    }


def test_tiered_gates_dev_staging_prod_release():
    assert set(TIER_THRESHOLDS.keys()) >= {"dev", "staging", "prod_release", "default", "strict"}
    assert resolve_thresholds("dev") is DEV_THRESHOLDS
    assert resolve_thresholds("staging") is STAGING_THRESHOLDS
    assert resolve_thresholds("prod_release") is PROD_RELEASE_THRESHOLDS
    assert resolve_thresholds("default") is DEFAULT_THRESHOLDS
    assert resolve_thresholds("strict") is STRICT_THRESHOLDS

    mid_report = _synthetic_report_dict()

    dev_res = evaluate_gates(mid_report, DEV_THRESHOLDS)
    staging_res = evaluate_gates(mid_report, STAGING_THRESHOLDS)
    prod_res = evaluate_gates(mid_report, PROD_RELEASE_THRESHOLDS)

    assert dev_res.verdict == "ALLOW"
    assert dev_res.passed is True
    assert staging_res.verdict == "ALLOW"
    assert staging_res.passed is True
    assert prod_res.verdict == "BLOCK"
    assert prod_res.passed is False
    assert prod_res.blockers_failed > 0

    # Advisory-only failure in DEV produces WARN_ESCALATE (non-blocking).
    warn_report = _synthetic_report_dict(qwk_val=0.40)
    warn_res = evaluate_gates(warn_report, DEV_THRESHOLDS)
    assert warn_res.verdict == "WARN_ESCALATE"
    assert warn_res.passed is True
    assert warn_res.warnings_count >= 1
    assert warn_res.blockers_failed == 0


def test_evidence_auditor_dialogue_internal_contradiction():
    contradict = Dialog(
        dialog_id="c1",
        turns=(
            Turn(1, "customer", "My login keeps failing."),
            Turn(2, "agent", "Done. I reset your settings so it should work now."),
            Turn(3, "customer", "Still not working! Same error."),
        ),
        # Deliberately set external resolved=True to prove the checker ignores it.
        metadata={"resolved": True},
    )
    consistent = Dialog(
        dialog_id="c2",
        turns=(
            Turn(1, "customer", "I need my refund status."),
            Turn(2, "agent", "All set — your refund has been issued."),
            Turn(3, "customer", "Thanks, got the confirmation email!"),
        ),
        metadata={"resolved": False},
    )
    no_claim = Dialog(
        dialog_id="c3",
        turns=(
            Turn(1, "customer", "Still broken since yesterday."),
            Turn(2, "agent", "I am escalating this ticket to tier 2 engineering."),
        ),
    )

    assert check_dialogue_internal_consistency(contradict).status == "INTERNAL_CONTRADICTION"
    assert check_dialogue_internal_consistency(consistent).status == "CONSISTENT"
    assert check_dialogue_internal_consistency(no_claim).status == "NO_CLAIM"

    cards = [_make_card("c1"), _make_card("c2"), _make_card("c3")]
    bundle = EvidenceAuditorAgent().run([contradict, consistent, no_claim], cards, DEFAULT_QA_RUBRIC)
    assert bundle.internal_contradiction_count == 1
    assert bundle.summary_metrics["internal_contradiction_count"] == 1
    assert json.dumps(bundle.to_dict())


def test_agents_end_to_end_on_golden_dataset():
    examples = load_golden_dataset()
    scorer = ConversationScorer("heuristic")
    cards = scorer.score_batch([ex.dialog for ex in examples])

    audit = EvidenceAuditorAgent().run(
        [ex.dialog for ex in examples], cards, DEFAULT_QA_RUBRIC
    )
    eval_bundle = EvalAgent().run(
        examples, cards, DEFAULT_QA_RUBRIC, n_resamples=100, seed=42
    )
    diag_bundle = DiagnosticsAgent().run(
        examples,
        cards,
        reason_eval=eval_bundle.reason_eval,
        internal_consistencies=audit.internal_consistencies,
        sample_rate=0.05,
        min_per_stratum=1,
        seed=42,
    )
    gov = GovernanceGateAgent().run(
        {
            "backend": "heuristic",
            "model": scorer.backend.model,
            "rubric_name": DEFAULT_QA_RUBRIC.name,
            "num_dialogs": len(examples),
            **eval_bundle.to_dict(),
            "routing_summary": diag_bundle.routing_summary.to_dict(),
        },
        thresholds="staging",
    )

    assert eval_bundle.overall_mae_ci.low_sample_warning is True
    assert "Duplicate Charge Refund" in eval_bundle.by_journey_name
    assert "billing" in eval_bundle.by_journey_l3
    for slice_map in (eval_bundle.by_journey_name, eval_bundle.by_journey_l3, eval_bundle.by_journey_l4):
        assert slice_map
        for entry in slice_map.values():
            assert entry["low_n_flag"] is (entry["count"] < 5)
    assert diag_bundle.stratified_sample.sample_size >= len(diag_bundle.stratified_sample.strata_counts)
    assert gov.model_card.active_inputs == ("dialogue",)
    assert "resolved" in gov.model_card.quarantined_fields
    assert gov.verdict in {"ALLOW", "WARN_ESCALATE", "BLOCK"}
    # Ensure everything serializes cleanly to JSON.
    json.dumps(eval_bundle.to_dict())
    json.dumps(diag_bundle.to_dict())
    json.dumps(gov.to_dict())
