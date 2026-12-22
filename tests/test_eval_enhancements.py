import json

import pytest

from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.cli import main
from ai_scoring_evals.dataset import load_golden_dataset
from ai_scoring_evals.evals import (
    DEFAULT_THRESHOLDS,
    STRICT_THRESHOLDS,
    EvalSuite,
    EvalThresholds,
    compare_reports,
    compute_pass_fail_metrics,
    confusion_matrix_1_5,
    evaluate_gates,
    evaluate_rationale_alignment,
    extract_key_entities,
    find_top_disagreements,
    severe_error_rate,
)
from ai_scoring_evals.models import DimensionScore, EvidenceQuote, ScorecardResult
from ai_scoring_evals.rubric import DEFAULT_QA_RUBRIC


def test_confusion_matrix_and_severe_error_rate():
    y_true = [1, 2, 3, 4, 5]
    y_pred = [1, 4, 3, 4, 2]
    cm = confusion_matrix_1_5(y_true, y_pred)
    assert len(cm) == 5 and all(len(row) == 5 for row in cm)
    assert cm[0][0] == 1  # human 1 -> AI 1
    assert cm[1][3] == 1  # human 2 -> AI 4
    assert cm[4][1] == 1  # human 5 -> AI 2
    assert severe_error_rate(y_true, y_pred, threshold=2.0) == pytest.approx(0.4)


def test_pass_fail_binary_metrics():
    # cutoff = 3.5 -> true: [F, F, T, T], pred: [F, T, T, F]
    y_true = [2.0, 3.0, 4.0, 5.0]
    y_pred = [2.2, 3.8, 4.1, 3.1]
    pf = compute_pass_fail_metrics(y_true, y_pred, threshold=3.5)
    assert (pf.tp, pf.fp, pf.tn, pf.fn) == (1, 1, 1, 1)
    assert pf.accuracy == pytest.approx(0.5)
    assert pf.precision == pytest.approx(0.5)
    assert pf.recall == pytest.approx(0.5)
    assert pf.f1 == pytest.approx(0.5)
    assert pf.false_pass_rate == pytest.approx(0.5)
    assert pf.false_fail_rate == pytest.approx(0.5)


def test_extract_entities_and_human_rationale_alignment():
    text = "Verified order #ORD-8821 and issued $49.99 refund (REF-55920) within 3-5 days; no CVV requested."
    ents = extract_key_entities(text)
    assert "#ord-8821" in ents
    assert "$49.99" in ents
    assert "ref-55920" in ents
    assert "cvv" in ents

    dims = tuple(
        DimensionScore(
            dimension=d.name,
            score=5,
            weight=d.weight,
            rationale="Verified order #ORD-8821 refund $49.99 confirmation REF-55920" if d.name == "accuracy" else "Clear handling.",
            evidence=(EvidenceQuote(4, "agent", "order #ORD-8821 $49.99 REF-55920"),),
        )
        for d in DEFAULT_QA_RUBRIC.dimensions
    )
    card = ScorecardResult(
        dialog_id="cs_001",
        backend="test",
        model="v1",
        rubric_name=DEFAULT_QA_RUBRIC.name,
        dimension_scores=dims,
        overall_score=5.0,
        summary_rationale="Great.",
    )
    refs = {
        "accuracy": "Checked order #ORD-8821 and confirmed $49.99 duplicate charge.",
    }
    align = evaluate_rationale_alignment(card, refs)
    assert align is not None
    assert align.dimensions_compared == 1
    assert align.mean_token_f1 > 0.3
    assert align.mean_entity_recall == 1.0


def test_top_disagreements_prioritizes_critical_false_passes():
    examples = load_golden_dataset()
    scorer = ConversationScorer("heuristic")
    preds = scorer.score_batch([ex.dialog for ex in examples])
    # Replace cs_002 (human 1.60, compliance=1) with an artificially inflated false pass.
    inflated = []
    for card in preds:
        if card.dialog_id == "cs_002":
            new_dims = tuple(
                DimensionScore(
                    dimension=d.dimension,
                    score=5,
                    weight=d.weight,
                    rationale="Inflated test score.",
                    evidence=d.evidence,
                )
                for d in card.dimension_scores
            )
            inflated.append(
                ScorecardResult(
                    dialog_id=card.dialog_id,
                    backend=card.backend,
                    model=card.model,
                    rubric_name=card.rubric_name,
                    dimension_scores=new_dims,
                    overall_score=5.0,
                    summary_rationale="Inflated.",
                )
            )
        else:
            inflated.append(card)

    top = find_top_disagreements(examples, inflated, pass_threshold=3.5, top_k=3)
    assert len(top) == 3
    assert top[0].dialog_id == "cs_002"
    assert "false_pass" in top[0].flags
    assert "missed_compliance_failure" in top[0].flags


def test_quality_gates_pass_and_fail():
    examples = load_golden_dataset()
    report = EvalSuite(ConversationScorer("heuristic")).run(
        examples, thresholds=DEFAULT_THRESHOLDS
    )
    assert report.gates is not None
    assert report.gates.passed is True
    assert report.gates.passed_count == report.gates.total_count

    impossible = EvalThresholds(max_overall_mae=0.01, min_overall_qwk=0.999)
    fail_res = evaluate_gates(report, impossible)
    assert fail_res.passed is False
    failed_names = {c.name for c in fail_res.failed_checks()}
    assert failed_names == {"overall_mae", "overall_qwk"}

    strict_res = evaluate_gates(report, STRICT_THRESHOLDS)
    assert strict_res.total_count == 11


def test_compare_reports_detects_improvement_and_regression():
    examples = load_golden_dataset()
    base = EvalSuite(ConversationScorer("heuristic")).run(examples)
    cand_dict = base.to_dict()
    cand_dict["model"] = "candidate-v2"
    cand_dict["score_eval"]["overall"]["mae"] = round(base.score_eval.overall.mae - 0.1, 4)
    cand_dict["score_eval"]["overall"]["qwk"] = round(base.score_eval.overall.qwk - 0.05, 4)
    cand_dict["breakdowns"][0]["abs_error"] = max(0.0, cand_dict["breakdowns"][0]["abs_error"] - 0.05)

    comp = compare_reports(base, cand_dict)
    by_name = {m.name: m for m in comp.metrics}
    assert by_name["overall_mae"].status == "improved"
    assert by_name["overall_qwk"].status == "regressed"
    assert comp.improved_dialogs >= 1


def test_cli_eval_gates_and_compare(tmp_path, capsys):
    base_json = tmp_path / "base.json"
    cand_json = tmp_path / "cand.json"
    rc = main(["eval", "--gates", "default", "--fail-on-gates", "--format", "json", "--output", str(base_json)])
    assert rc == 0
    payload = json.loads(base_json.read_text(encoding="utf-8"))
    assert payload["gates"]["passed"] is True
    assert payload["score_eval"]["pass_fail"] is not None
    assert payload["score_eval"]["overall"]["confusion_matrix"]
    assert payload["reason_eval"]["mean_human_alignment_f1"] is not None
    assert payload["top_disagreements"]

    # Failing gate returns non-zero exit code.
    strict_bad = tmp_path / "bad_gates.json"
    strict_bad.write_text(json.dumps({"max_overall_mae": 0.01}), encoding="utf-8")
    rc_fail = main(["eval", "--gates", str(strict_bad), "--fail-on-gates", "--format", "json", "--output", str(cand_json)])
    assert rc_fail == 1

    # Compare subcommand renders Markdown diff cleanly.
    cmp_out = tmp_path / "diff.md"
    rc_cmp = main(["compare", str(base_json), str(cand_json), "--format", "markdown", "--output", str(cmp_out)])
    assert rc_cmp == 0
    diff_md = cmp_out.read_text(encoding="utf-8")
    assert "# Eval Comparison Report" in diff_md
    assert "overall_mae" in diff_md
    capsys.readouterr()
