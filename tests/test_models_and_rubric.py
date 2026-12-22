import pytest

from ai_scoring_evals.models import Dialog, Rubric, RubricDimension, Turn, normalize_speaker
from ai_scoring_evals.rubric import DEFAULT_QA_RUBRIC


def test_default_rubric_weights_and_anchors():
    assert len(DEFAULT_QA_RUBRIC.dimensions) == 5
    assert DEFAULT_QA_RUBRIC.dimension_names == (
        "accuracy",
        "resolution",
        "empathy",
        "clarity",
        "compliance",
    )
    assert abs(sum(d.weight for d in DEFAULT_QA_RUBRIC.dimensions) - 1.0) < 1e-9
    scores = {
        "accuracy": 5,
        "resolution": 4,
        "empathy": 3,
        "clarity": 4,
        "compliance": 5,
    }
    expected = 0.25 * 5 + 0.25 * 4 + 0.20 * 3 + 0.15 * 4 + 0.15 * 5
    assert DEFAULT_QA_RUBRIC.weighted_average(scores) == pytest.approx(expected)


def test_rubric_rejects_bad_weights():
    dim = RubricDimension(
        name="accuracy",
        display_name="Accuracy",
        weight=0.5,
        description="Test",
        anchors={1: "a", 2: "b", 3: "c", 4: "d", 5: "e"},
    )
    with pytest.raises(ValueError, match="sum to 1.0"):
        Rubric(name="bad", dimensions=(dim,))


def test_dialog_speaker_normalization_and_lookup():
    dialog = Dialog(
        dialog_id="d1",
        turns=(
            Turn(1, "human", "Hello"),
            Turn(2, "assistant", "Hi there"),
        ),
    )
    assert normalize_speaker("User") == "customer"
    assert normalize_speaker("Support") == "agent"
    assert len(dialog.customer_turns()) == 1
    assert len(dialog.agent_turns()) == 1
    assert dialog.turn_by_id(2).text == "Hi there"
    assert "[T1] Customer: Hello" in dialog.format_transcript()


def test_dialog_roundtrip_dict():
    dialog = Dialog(
        dialog_id="d2",
        category="billing",
        turns=(Turn(1, "customer", "Charged twice"), Turn(2, "agent", "Checking now.")),
    )
    assert Dialog.from_dict(dialog.to_dict()) == dialog
