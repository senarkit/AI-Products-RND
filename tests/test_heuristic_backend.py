from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.dataset import load_golden_dataset
from ai_scoring_evals.evals import evaluate_grounding


def test_heuristic_scores_exemplary_high_and_violation_low():
    examples = {ex.dialog.dialog_id: ex for ex in load_golden_dataset()}
    scorer = ConversationScorer("heuristic")

    good = scorer.score(examples["cs_001"].dialog)
    assert good.overall_score >= 4.4
    assert good.get_dimension("compliance").score >= 4
    assert good.get_dimension("resolution").score >= 4

    pii_bad = scorer.score(examples["cs_002"].dialog)
    assert pii_bad.get_dimension("compliance").score == 1
    assert pii_bad.overall_score <= 2.3

    rude_bad = scorer.score(examples["cs_004"].dialog)
    assert rude_bad.get_dimension("empathy").score == 1
    assert rude_bad.get_dimension("resolution").score == 1

    jargon_bad = scorer.score(examples["cs_005"].dialog)
    assert jargon_bad.get_dimension("clarity").score <= 2

    fraud_good = scorer.score(examples["cs_011"].dialog)
    assert fraud_good.get_dimension("compliance").score == 5
    assert fraud_good.overall_score >= 4.4


def test_heuristic_quotes_are_verbatim_grounded():
    examples = load_golden_dataset()
    scorer = ConversationScorer("heuristic")
    for ex in examples:
        card = scorer.score(ex.dialog)
        grounding = evaluate_grounding(ex.dialog, card)
        assert grounding.total_quotes >= 5
        assert grounding.hallucinated_quotes == 0
        assert grounding.verbatim_match_rate == 1.0
        assert grounding.citation_rate == 1.0
