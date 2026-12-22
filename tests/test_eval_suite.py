from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.dataset import load_golden_dataset
from ai_scoring_evals.evals import EvalSuite


def test_full_eval_suite_on_golden_dataset():
    examples = load_golden_dataset()
    assert len(examples) == 12

    scorer = ConversationScorer("heuristic")
    report = EvalSuite(scorer).run(examples, repeats=2)

    assert report.num_dialogs == 12
    assert report.backend == "heuristic"
    assert len(report.breakdowns) == 12
    assert len(report.scorecards) == 12

    # Score accuracy should show strong correlation with synthetic human labels.
    overall = report.score_eval.overall
    assert overall.mae < 0.75
    assert overall.pearson is not None and overall.pearson > 0.85
    assert overall.spearman is not None and overall.spearman > 0.80
    assert overall.qwk is not None and overall.qwk > 0.75

    # Reason quality: deterministic heuristic should have 100% verbatim grounding & arithmetic pass.
    re_ = report.reason_eval
    assert re_.mean_verbatim_match_rate == 1.0
    assert re_.total_hallucinated_quotes == 0
    assert re_.arithmetic_pass_rate == 1.0
    assert re_.mean_rubric_coverage_score >= 0.9
    assert re_.cross_run_stability is not None
    assert re_.cross_run_stability.stability_score == 1.0

    payload = report.to_dict()
    assert payload["num_dialogs"] == 12
    assert "score_eval" in payload and "reason_eval" in payload
