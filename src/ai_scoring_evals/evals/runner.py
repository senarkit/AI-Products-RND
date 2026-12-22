"""End-to-end EvalSuite runner combining score accuracy and reason quality evaluations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from ..backends.base import ScoringBackend
from ..models import GoldenExample, Rubric, ScorecardResult
from ..rubric import get_default_rubric
from ..scorer import ConversationScorer
from .reason_metrics import ReasonEvalSummary, evaluate_reason_quality
from .score_metrics import ScoreEvalSummary, evaluate_score_accuracy


@dataclass(frozen=True)
class DialogEvalBreakdown:
    """Compact side-by-side comparison of human label, AI score, and reason quality."""

    dialog_id: str
    category: str
    human_overall: float
    ai_overall: float
    abs_error: float
    human_dimensions: dict[str, int]
    ai_dimensions: dict[str, int]
    grounding_score: float
    rubric_coverage: float
    consistency_score: float
    judge_score: float
    composite_reason_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "category": self.category,
            "human_overall": self.human_overall,
            "ai_overall": self.ai_overall,
            "abs_error": self.abs_error,
            "human_dimensions": dict(self.human_dimensions),
            "ai_dimensions": dict(self.ai_dimensions),
            "grounding_score": self.grounding_score,
            "rubric_coverage": self.rubric_coverage,
            "consistency_score": self.consistency_score,
            "judge_score": self.judge_score,
            "composite_reason_score": self.composite_reason_score,
        }


@dataclass(frozen=True)
class EvalReport:
    """Complete evaluation report for a scoring backend on a golden dataset."""

    backend: str
    model: str
    rubric_name: str
    num_dialogs: int
    score_eval: ScoreEvalSummary
    reason_eval: ReasonEvalSummary
    breakdowns: tuple[DialogEvalBreakdown, ...]
    scorecards: tuple[ScorecardResult, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "model": self.model,
            "rubric_name": self.rubric_name,
            "num_dialogs": self.num_dialogs,
            "score_eval": self.score_eval.to_dict(),
            "reason_eval": self.reason_eval.to_dict(),
            "breakdowns": [b.to_dict() for b in self.breakdowns],
            "scorecards": [sc.to_dict() for sc in self.scorecards],
        }


class EvalSuite:
    """Runs AI scoring + full Score & Reason quality evaluation on a golden dataset."""

    def __init__(
        self,
        scorer: ConversationScorer,
        *,
        judge_backend: ScoringBackend | None = None,
    ) -> None:
        self.scorer = scorer
        self.rubric: Rubric = scorer.rubric
        self.judge_backend = judge_backend

    def run(
        self,
        examples: Sequence[GoldenExample],
        *,
        repeats: int = 1,
    ) -> EvalReport:
        """Score every example (optionally multiple passes for stability) and evaluate."""
        if not examples:
            raise ValueError("Cannot evaluate an empty dataset.")
        if repeats < 1:
            raise ValueError("repeats must be >= 1.")

        dialogs = [ex.dialog for ex in examples]
        run_batches: list[list[ScorecardResult]] = [
            self.scorer.score_batch(dialogs) for _ in range(repeats)
        ]
        primary_scorecards = run_batches[0]

        score_eval = evaluate_score_accuracy(examples, primary_scorecards, self.rubric)
        reason_eval = evaluate_reason_quality(
            dialogs,
            primary_scorecards,
            self.rubric,
            judge_backend=self.judge_backend,
            cross_run_batches=run_batches if repeats >= 2 else None,
        )

        card_by_id = {sc.dialog_id: sc for sc in primary_scorecards}
        reason_by_id = {r.dialog_id: r for r in reason_eval.per_dialog}

        breakdowns: list[DialogEvalBreakdown] = []
        for ex in examples:
            did = ex.dialog.dialog_id
            card = card_by_id[did]
            rs = reason_by_id[did]
            breakdowns.append(
                DialogEvalBreakdown(
                    dialog_id=did,
                    category=ex.dialog.category,
                    human_overall=round(ex.label.overall_score, 4),
                    ai_overall=round(card.overall_score, 4),
                    abs_error=round(abs(card.overall_score - ex.label.overall_score), 4),
                    human_dimensions=dict(ex.label.dimension_scores),
                    ai_dimensions=card.score_map(),
                    grounding_score=rs.grounding.grounding_score,
                    rubric_coverage=rs.rubric_coverage.coverage_score,
                    consistency_score=rs.consistency.consistency_score,
                    judge_score=rs.judge.average_score,
                    composite_reason_score=rs.composite_reason_score,
                )
            )

        return EvalReport(
            backend=self.scorer.backend.name,
            model=self.scorer.backend.model,
            rubric_name=self.rubric.name,
            num_dialogs=len(examples),
            score_eval=score_eval,
            reason_eval=reason_eval,
            breakdowns=tuple(breakdowns),
            scorecards=tuple(primary_scorecards),
        )


def evaluate_predictions(
    examples: Sequence[GoldenExample],
    predictions: Sequence[ScorecardResult],
    *,
    rubric: Rubric | None = None,
    judge_backend: ScoringBackend | None = None,
    cross_run_batches: Sequence[Sequence[ScorecardResult]] | None = None,
) -> EvalReport:
    """Evaluate pre-computed ScorecardResult outputs against a golden dataset."""
    resolved_rubric = rubric or get_default_rubric()
    dialogs = [ex.dialog for ex in examples]
    score_eval = evaluate_score_accuracy(examples, predictions, resolved_rubric)
    reason_eval = evaluate_reason_quality(
        dialogs,
        predictions,
        resolved_rubric,
        judge_backend=judge_backend,
        cross_run_batches=cross_run_batches,
    )

    card_by_id = {sc.dialog_id: sc for sc in predictions}
    reason_by_id = {r.dialog_id: r for r in reason_eval.per_dialog}
    breakdowns: list[DialogEvalBreakdown] = []
    for ex in examples:
        did = ex.dialog.dialog_id
        card = card_by_id.get(did)
        rs = reason_by_id.get(did)
        if card is None or rs is None:
            continue
        breakdowns.append(
            DialogEvalBreakdown(
                dialog_id=did,
                category=ex.dialog.category,
                human_overall=round(ex.label.overall_score, 4),
                ai_overall=round(card.overall_score, 4),
                abs_error=round(abs(card.overall_score - ex.label.overall_score), 4),
                human_dimensions=dict(ex.label.dimension_scores),
                ai_dimensions=card.score_map(),
                grounding_score=rs.grounding.grounding_score,
                rubric_coverage=rs.rubric_coverage.coverage_score,
                consistency_score=rs.consistency.consistency_score,
                judge_score=rs.judge.average_score,
                composite_reason_score=rs.composite_reason_score,
            )
        )

    first = predictions[0] if predictions else None
    return EvalReport(
        backend=first.backend if first else "unknown",
        model=first.model if first else "unknown",
        rubric_name=resolved_rubric.name,
        num_dialogs=len(breakdowns),
        score_eval=score_eval,
        reason_eval=reason_eval,
        breakdowns=tuple(breakdowns),
        scorecards=tuple(predictions),
    )
