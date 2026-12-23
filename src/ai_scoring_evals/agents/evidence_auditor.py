"""EvidenceAuditorAgent: quote grounding, reason quality, and dialogue-internal consistency."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Sequence

from ..backends.base import ScoringBackend
from ..evals.reason_metrics import DialogReasonEval, evaluate_reason_quality
from ..models import Dialog, Rubric, ScorecardResult

_AGENT_CLAIM_DONE_RE = re.compile(
    r"\b("
    r"done|"
    r"all set|"
    r"good to go|"
    r"taken care of|"
    r"fixed|"
    r"resolved|"
    r"completed|"
    r"should work now|"
    r"working now|"
    r"issue is solved|"
    r"problem is solved|"
    r"refund (?:has been |is )?(?:processed|issued|submitted)|"
    r"cancel(?:l)?ed your|"
    r"updated your"
    r")\b",
    flags=re.IGNORECASE,
)

_NEGATED_CLAIM_RE = re.compile(
    r"\b(not|isn't|isnt|wasn't|wasnt|cannot|can't|cant|unable to|haven't|havent|never|won't|wont|yet to be)\s+(?:been\s+|fully\s+|completely\s+)?$",
    flags=re.IGNORECASE,
)

_CUSTOMER_UNRESOLVED_RE = re.compile(
    r"\b("
    r"still not|"
    r"still broken|"
    r"still failing|"
    r"still doesn'?t|"
    r"still isn'?t|"
    r"still won'?t|"
    r"still can'?t|"
    r"not working|"
    r"doesn'?t work|"
    r"didn'?t work|"
    r"won'?t work|"
    r"not fixed|"
    r"didn'?t fix|"
    r"not resolved|"
    r"same error|"
    r"same issue|"
    r"same problem|"
    r"nothing changed|"
    r"no change|"
    r"still charged|"
    r"still locked|"
    r"still getting|"
    r"still seeing"
    r")\b",
    flags=re.IGNORECASE,
)


def _agent_claims_completion(text: str) -> bool:
    for match in _AGENT_CLAIM_DONE_RE.finditer(text):
        prefix = text[max(0, match.start() - 32) : match.start()]
        if _NEGATED_CLAIM_RE.search(prefix):
            continue
        return True
    return False


def _customer_reports_still_broken(text: str) -> bool:
    return bool(_CUSTOMER_UNRESOLVED_RE.search(text))


@dataclass(frozen=True)
class DialogueInternalConsistency:
    """Dialogue-only consistency check between agent completion claims and follow-up turns.

    Uses strictly cleaned dialog turns and never inspects external ``resolved`` labels.
    """

    dialog_id: str
    agent_claims_done: bool
    customer_reports_unresolved: bool
    status: str  # "CONSISTENT" | "INTERNAL_CONTRADICTION" | "NO_CLAIM"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_dialogue_internal_consistency(dialog: Dialog) -> DialogueInternalConsistency:
    """Detect internal contradiction when an agent claims done and customer reports unresolved."""
    first_claim_idx: int | None = None
    any_customer_unresolved = False
    customer_unresolved_after_claim = False

    for idx, turn in enumerate(dialog.turns):
        role = turn.normalized_speaker()
        if role == "agent" and first_claim_idx is None:
            if _agent_claims_completion(turn.text):
                first_claim_idx = idx
        elif role == "customer":
            if _customer_reports_still_broken(turn.text):
                any_customer_unresolved = True
                if first_claim_idx is not None and idx > first_claim_idx:
                    customer_unresolved_after_claim = True

    agent_done = first_claim_idx is not None
    if agent_done and customer_unresolved_after_claim:
        status = "INTERNAL_CONTRADICTION"
        cust_flag = True
    elif agent_done:
        status = "CONSISTENT"
        cust_flag = False
    else:
        status = "NO_CLAIM"
        cust_flag = any_customer_unresolved

    return DialogueInternalConsistency(
        dialog_id=dialog.dialog_id,
        agent_claims_done=agent_done,
        customer_reports_unresolved=cust_flag,
        status=status,
    )


@dataclass(frozen=True)
class EvidenceAuditBundle:
    """Combined rationale grounding audit and dialogue-internal consistency checks."""

    per_dialog_reason: tuple[DialogReasonEval, ...]
    internal_consistencies: tuple[DialogueInternalConsistency, ...]
    internal_contradiction_count: int
    summary_metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "per_dialog_reason": [item.to_dict() for item in self.per_dialog_reason],
            "internal_consistencies": [item.to_dict() for item in self.internal_consistencies],
            "internal_contradiction_count": self.internal_contradiction_count,
            "summary_metrics": dict(self.summary_metrics),
        }


class EvidenceAuditorAgent:
    """Audits evidence grounding, rationale quality, and dialogue-internal consistency."""

    name = "EvidenceAuditorAgent"

    def run(
        self,
        dialogs: Sequence[Dialog],
        scorecards: Sequence[ScorecardResult],
        rubric: Rubric,
        *,
        judge_backend: ScoringBackend | None = None,
        cross_run_batches: Sequence[Sequence[ScorecardResult]] | None = None,
        reference_rationales_by_id: dict[str, dict[str, str]] | None = None,
    ) -> EvidenceAuditBundle:
        """Evaluate reason quality and internal turn consistency across all dialogs."""
        reason_summary = evaluate_reason_quality(
            dialogs,
            scorecards,
            rubric,
            judge_backend=judge_backend,
            cross_run_batches=cross_run_batches,
            reference_rationales_by_id=reference_rationales_by_id,
        )
        consistencies = tuple(check_dialogue_internal_consistency(dialog) for dialog in dialogs)
        contradiction_count = sum(
            1 for item in consistencies if item.status == "INTERNAL_CONTRADICTION"
        )
        total_dialogs = max(1, len(consistencies))

        summary_metrics: dict[str, Any] = {
            "count": reason_summary.count,
            "mean_grounding_score": reason_summary.mean_grounding_score,
            "mean_verbatim_match_rate": reason_summary.mean_verbatim_match_rate,
            "mean_citation_rate": reason_summary.mean_citation_rate,
            "total_hallucinated_quotes": reason_summary.total_hallucinated_quotes,
            "mean_rubric_coverage_score": reason_summary.mean_rubric_coverage_score,
            "mean_consistency_score": reason_summary.mean_consistency_score,
            "arithmetic_pass_rate": reason_summary.arithmetic_pass_rate,
            "mean_judge_score": reason_summary.mean_judge_score,
            "judge_criteria_means": dict(reason_summary.judge_criteria_means),
            "judge_backend": reason_summary.judge_backend,
            "composite_reason_score": reason_summary.composite_reason_score,
            "mean_human_alignment_f1": reason_summary.mean_human_alignment_f1,
            "mean_human_alignment_jaccard": reason_summary.mean_human_alignment_jaccard,
            "mean_human_entity_recall": reason_summary.mean_human_entity_recall,
            "cross_run_stability": (
                reason_summary.cross_run_stability.to_dict()
                if reason_summary.cross_run_stability
                else None
            ),
            "internal_contradiction_count": contradiction_count,
            "internal_contradiction_rate": round(contradiction_count / total_dialogs, 4),
        }

        return EvidenceAuditBundle(
            per_dialog_reason=reason_summary.per_dialog,
            internal_consistencies=consistencies,
            internal_contradiction_count=contradiction_count,
            summary_metrics=summary_metrics,
        )
