"""Layer 2 ScoringAgent: journey-aware QA scoring coupled with governance assessment."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..backends import ScoringBackend, create_backend
from ..governance import assess_governance
from ..knowledge_base import build_journey_rubric
from ..models import Dialog, Rubric, ScorecardResult
from ..scorer import ConversationScorer
from .research_agent import ResearchDossier


@dataclass(frozen=True)
class ScoringDecision:
    """Combined scorecard and governance decision produced by Layer 2 ScoringAgent."""

    dialog_id: str
    scorecard: ScorecardResult
    profile_id: str
    risk_tier: str
    qa_status: str
    auto_fail_reasons: tuple[str, ...]
    policy_checks: dict[str, bool]
    confidence: float
    needs_human_review: bool
    review_reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "scorecard": self.scorecard.to_dict(),
            "profile_id": self.profile_id,
            "risk_tier": self.risk_tier,
            "qa_status": self.qa_status,
            "auto_fail_reasons": list(self.auto_fail_reasons),
            "policy_checks": dict(self.policy_checks),
            "confidence": self.confidence,
            "needs_human_review": self.needs_human_review,
            "review_reasons": list(self.review_reasons),
        }


class ScoringAgent:
    """Layer 2 agent applying journey-weighted rubrics and governance rules."""

    name = "ScoringAgent"

    def __init__(
        self,
        backend: ScoringBackend | str = "heuristic",
        *,
        model: str | None = None,
        base_rubric: Rubric | None = None,
    ) -> None:
        self.backend: ScoringBackend = (
            create_backend(backend, model=model) if isinstance(backend, str) else backend
        )
        self.base_rubric = base_rubric

    def score(self, dialog: Dialog, dossier: ResearchDossier) -> ScoringDecision:
        """Score a dialog using its journey profile rubric and attach governance."""
        rubric = build_journey_rubric(dossier.profile, base_rubric=self.base_rubric)
        scorer = ConversationScorer(backend=self.backend, rubric=rubric)
        scorecard = scorer.score(dialog)
        gov = assess_governance(
            dialog,
            scorecard,
            dossier.profile,
            dialogue_profile=dossier.dialogue_profile,
        )
        return ScoringDecision(
            dialog_id=dialog.dialog_id,
            scorecard=scorecard,
            profile_id=dossier.profile.profile_id,
            risk_tier=gov.risk_tier,
            qa_status=gov.qa_status,
            auto_fail_reasons=gov.auto_fail_reasons,
            policy_checks=gov.policy_checks,
            confidence=gov.confidence,
            needs_human_review=gov.needs_human_review,
            review_reasons=gov.review_reasons,
        )

    def score_batch(
        self,
        dialogs: Sequence[Dialog],
        dossiers: Sequence[ResearchDossier],
    ) -> list[ScoringDecision]:
        """Score multiple (dialog, dossier) pairs sequentially."""
        if len(dialogs) != len(dossiers):
            raise ValueError(
                f"dialogs and dossiers must have the same length (got {len(dialogs)} vs {len(dossiers)})."
            )
        return [
            self.score(dialog, dossier)
            for dialog, dossier in zip(dialogs, dossiers)
        ]
