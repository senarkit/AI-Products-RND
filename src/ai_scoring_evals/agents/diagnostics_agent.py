"""DiagnosticsAgent: disagreement ranking, failure clustering, routing, and AQM 5% sampling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..evals.diagnostics import DialogDiagnostic, find_top_disagreements
from ..evals.reason_metrics import DialogReasonEval, ReasonEvalSummary
from ..evals.routing import (
    RoutingSummary,
    StratifiedSampleReport,
    route_scorecards,
    select_stratified_sample,
)
from ..models import Dialog, GoldenExample, ScorecardResult
from .evidence_auditor import DialogueInternalConsistency, check_dialogue_internal_consistency

_CLUSTER_SPECS: dict[str, tuple[str, str]] = {
    "false_id_match": (
        "Cited evidence turn ID or speaker did not match the matched transcript turn.",
        "Tighten evidence citation validation and require exact [T#] turn_id and speaker copy.",
    ),
    "snippet_truncation": (
        "Evidence quote appears truncated or non-verbatim with partial lexical overlap.",
        "Instruct the scorer to return full verbatim clause quotes without ellipses.",
    ),
    "terse_deflection_clarity": (
        "Clarity score diverged on terse or deflecting agent responses.",
        "Calibrate clarity rubric anchors to penalize overly terse or deflecting replies.",
    ),
    "unapologetic_urgency": (
        "Empathy score missed customer frustration/urgency without acknowledgment or apology.",
        "Add explicit urgency and apology cues to empathy evaluation prompts and heuristics.",
    ),
    "missed_compliance_failure": (
        "Human scored compliance <= 2 while AI scored >= 4 (critical false pass).",
        "Route all compliance-sensitive dialogs to stricter checks and add red-team examples.",
    ),
    "missed_empathy_failure": (
        "Human scored empathy <= 2 while AI scored >= 4.",
        "Expand empathy failure examples covering dismissive, cold, or blaming phrasing.",
    ),
    "ungrounded_quote": (
        "Scorecard cited one or more hallucinated quotes unsupported by the transcript.",
        "Reject or escalate scorecards with hallucinated_quotes > 0 for human QA review.",
    ),
    "internal_contradiction": (
        "Agent claimed issue resolution/completion but customer subsequently reported it unresolved.",
        "Inspect late-turn resolution signals and escalate internal contradictions to human QA.",
    ),
}

_URGENCY_RE = re.compile(
    r"\b(urgent|asap|immediately|frustrat|angry|unacceptable|again|waiting|hours|days|emergency|locked out|charged twice)\b",
    flags=re.IGNORECASE,
)
_APOLOGY_RE = re.compile(
    r"\b(sorry|apologiz|understand your frustration|inconvenience|regret|empathiz)\b",
    flags=re.IGNORECASE,
)
_DEFLECTION_RE = re.compile(
    r"\b(check faq|contact support|read the docs|policy says no|can'?t help|nothing i can do|try again later)\b",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class FailureCluster:
    """Group of dialogs sharing a recurring scoring or rationale failure mode."""

    cluster_id: str
    count: int
    dialog_ids: tuple[str, ...]
    description: str
    recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "cluster_id": self.cluster_id,
            "count": self.count,
            "dialog_ids": list(self.dialog_ids),
            "description": self.description,
            "recommendation": self.recommendation,
        }


@dataclass(frozen=True)
class DiagnosticsBundle:
    """Actionable failure diagnostics, escalation routing, and AQM stratified sample."""

    top_disagreements: tuple[DialogDiagnostic, ...]
    failure_clusters: tuple[FailureCluster, ...]
    recommendations: tuple[str, ...]
    routing_summary: RoutingSummary
    stratified_sample: StratifiedSampleReport

    def to_dict(self) -> dict[str, Any]:
        return {
            "top_disagreements": [d.to_dict() for d in self.top_disagreements],
            "failure_clusters": [c.to_dict() for c in self.failure_clusters],
            "recommendations": list(self.recommendations),
            "routing_summary": self.routing_summary.to_dict(),
            "stratified_sample": self.stratified_sample.to_dict(),
        }


def _index_reason_evals(
    reason_eval: ReasonEvalSummary | Sequence[DialogReasonEval] | None,
) -> dict[str, DialogReasonEval]:
    if reason_eval is None:
        return {}
    if isinstance(reason_eval, ReasonEvalSummary):
        return {item.dialog_id: item for item in reason_eval.per_dialog}
    return {item.dialog_id: item for item in reason_eval}


def _build_population_records(
    examples: Sequence[GoldenExample],
    scorecards: Sequence[ScorecardResult],
    decisions: Sequence[Any] | Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    card_by_id = {sc.dialog_id: sc for sc in scorecards}
    dec_by_id: dict[str, Any] = {}
    if isinstance(decisions, Mapping):
        dec_by_id = dict(decisions)
    elif decisions is not None:
        for item in decisions:
            did = item.get("dialog_id") if isinstance(item, Mapping) else getattr(item, "dialog_id", None)
            if did is not None:
                dec_by_id[str(did)] = item

    records: list[dict[str, Any]] = []
    for ex in examples:
        dialog = ex.dialog
        meta = dict(dialog.metadata)
        card = card_by_id.get(dialog.dialog_id)
        dec = dec_by_id.get(dialog.dialog_id)
        qa_status = None
        if isinstance(dec, Mapping):
            qa_status = dec.get("qa_status")
        elif dec is not None:
            qa_status = getattr(dec, "qa_status", None)
        if not qa_status and card is not None:
            qa_status = card.raw_metadata.get("qa_status")
        if not qa_status:
            qa_status = meta.get("qa_status") or "UNKNOWN"

        passthrough = dict(meta.get("passthrough_metadata") or {})
        if "resolved" in meta and "resolved" not in passthrough:
            passthrough["resolved"] = meta["resolved"]

        records.append(
            {
                "dialog_id": dialog.dialog_id,
                "journey_name": meta.get("journey_name") or dialog.category,
                "journey_l3": meta.get("journey_l3") or "",
                "qa_status": qa_status,
                "passthrough_metadata": passthrough,
                "metadata": meta,
            }
        )
    return records


def _is_terse_or_deflecting(dialog: Dialog) -> bool:
    agent_turns = dialog.agent_turns()
    if not agent_turns:
        return False
    avg_words = sum(len(t.text.split()) for t in agent_turns) / len(agent_turns)
    if avg_words <= 6:
        return True
    return any(_DEFLECTION_RE.search(t.text) for t in agent_turns)


def _is_unapologetic_urgency(dialog: Dialog) -> bool:
    cust_urgent = any(_URGENCY_RE.search(t.text) for t in dialog.customer_turns())
    if not cust_urgent:
        return False
    agent_apologized = any(_APOLOGY_RE.search(t.text) for t in dialog.agent_turns())
    return not agent_apologized


class DiagnosticsAgent:
    """Clusters recurring failures, builds routing summaries, and draws AQM 5% samples."""

    name = "DiagnosticsAgent"

    def run(
        self,
        examples: Sequence[GoldenExample],
        scorecards: Sequence[ScorecardResult],
        *,
        reason_eval: ReasonEvalSummary | Sequence[DialogReasonEval] | None = None,
        internal_consistencies: Sequence[DialogueInternalConsistency] | None = None,
        decisions: Sequence[Any] | Mapping[str, Any] | None = None,
        cross_run_std_by_id: Mapping[str, float] | None = None,
        pass_threshold: float = 3.5,
        top_k: int = 5,
        sample_rate: float = 0.05,
        min_per_stratum: int = 1,
        seed: int = 42,
        population_records: Sequence[dict[str, Any]] | None = None,
    ) -> DiagnosticsBundle:
        """Analyze errors, cluster failures, route scorecards, and sample for Quality Team review."""
        top_disagreements = find_top_disagreements(
            examples,
            scorecards,
            pass_threshold=pass_threshold,
            top_k=top_k,
        )

        card_by_id = {sc.dialog_id: sc for sc in scorecards}
        reason_by_id = _index_reason_evals(reason_eval)
        consistency_by_id = (
            {item.dialog_id: item for item in internal_consistencies}
            if internal_consistencies is not None
            else {
                ex.dialog.dialog_id: check_dialogue_internal_consistency(ex.dialog)
                for ex in examples
            }
        )

        cluster_members: dict[str, set[str]] = {cid: set() for cid in _CLUSTER_SPECS}

        for ex in examples:
            did = ex.dialog.dialog_id
            card = card_by_id.get(did)
            reval = reason_by_id.get(did)
            cons = consistency_by_id.get(did)

            if cons is not None and cons.status == "INTERNAL_CONTRADICTION":
                cluster_members["internal_contradiction"].add(did)

            if reval is not None:
                if reval.grounding.hallucinated_quotes > 0:
                    cluster_members["ungrounded_quote"].add(did)
                for detail in reval.grounding.details:
                    if detail.is_grounded and (not detail.turn_id_match or not detail.speaker_match):
                        cluster_members["false_id_match"].add(did)
                    if (
                        (detail.is_grounded and not detail.verbatim_match)
                        or detail.quote.rstrip().endswith("...")
                        or detail.quote.rstrip().endswith("…")
                    ):
                        cluster_members["snippet_truncation"].add(did)

            if card is None:
                continue

            h_comp = ex.label.dimension_scores.get("compliance")
            ai_comp = card.get_dimension("compliance")
            if h_comp is not None and ai_comp is not None and h_comp <= 2 and ai_comp.score >= 4:
                cluster_members["missed_compliance_failure"].add(did)

            h_emp = ex.label.dimension_scores.get("empathy")
            ai_emp = card.get_dimension("empathy")
            if h_emp is not None and ai_emp is not None and h_emp <= 2 and ai_emp.score >= 4:
                cluster_members["missed_empathy_failure"].add(did)

            h_clr = ex.label.dimension_scores.get("clarity")
            ai_clr = card.get_dimension("clarity")
            if (
                h_clr is not None
                and ai_clr is not None
                and ai_clr.score - h_clr >= 1
                and _is_terse_or_deflecting(ex.dialog)
            ):
                cluster_members["terse_deflection_clarity"].add(did)

            if (
                h_emp is not None
                and ai_emp is not None
                and ai_emp.score - h_emp >= 1
                and _is_unapologetic_urgency(ex.dialog)
            ):
                cluster_members["unapologetic_urgency"].add(did)

        clusters: list[FailureCluster] = []
        for cid, (desc, rec) in _CLUSTER_SPECS.items():
            ids = tuple(sorted(cluster_members[cid]))
            if ids:
                clusters.append(
                    FailureCluster(
                        cluster_id=cid,
                        count=len(ids),
                        dialog_ids=ids,
                        description=desc,
                        recommendation=rec,
                    )
                )
        clusters.sort(key=lambda c: (-c.count, c.cluster_id))

        reason_eval_seq = list(reason_by_id.values()) if reason_by_id else None
        routing_summary = route_scorecards(
            scorecards,
            reason_evals=reason_eval_seq,
            decisions=decisions,
            pass_threshold=pass_threshold,
            cross_run_std_by_id=cross_run_std_by_id,
        )

        records = (
            list(population_records)
            if population_records is not None
            else _build_population_records(examples, scorecards, decisions)
        )
        stratified_sample = select_stratified_sample(
            records,
            rate=sample_rate,
            min_per_stratum=min_per_stratum,
            seed=seed,
        )

        recommendations: list[str] = []
        seen: set[str] = set()
        for cluster in clusters:
            msg = f"[{cluster.cluster_id}] ({cluster.count} dialogs): {cluster.recommendation}"
            if msg not in seen:
                seen.add(msg)
                recommendations.append(msg)
        if routing_summary.escalated_count > 0:
            recommendations.append(
                f"Review {routing_summary.escalated_count}/{routing_summary.total} escalated dialogs "
                f"(P0: {routing_summary.by_priority.get('P0_COMPLIANCE', 0)}, "
                f"P1: {routing_summary.by_priority.get('P1_EMPATHY', 0)}, "
                f"P2: {routing_summary.by_priority.get('P2_REVIEW', 0)})."
            )
        if stratified_sample.sample_size > 0:
            recommendations.append(
                f"Assign {stratified_sample.sample_size} stratified sample dialogs "
                f"({stratified_sample.actual_rate:.1%} of {stratified_sample.total_population}) "
                f"to the AQM Quality Team for ongoing calibration."
            )

        return DiagnosticsBundle(
            top_disagreements=top_disagreements,
            failure_clusters=tuple(clusters),
            recommendations=tuple(recommendations),
            routing_summary=routing_summary,
            stratified_sample=stratified_sample,
        )
