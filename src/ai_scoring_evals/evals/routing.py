"""Human-QA escalation routing and AQM stratified 5% sampling."""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

from ..models import ScorecardResult
from .reason_metrics import DialogReasonEval, ReasonEvalSummary

_PRIORITY_RANK = {
    "NONE": 0,
    "P2_REVIEW": 1,
    "P1_EMPATHY": 2,
    "P0_COMPLIANCE": 3,
}


@dataclass(frozen=True)
class RoutingDecision:
    """Escalation routing outcome for a single AI scorecard."""

    dialog_id: str
    action: str  # "AUTO_APPROVE" | "ESCALATE_HUMAN_QA"
    priority: str  # "P0_COMPLIANCE" | "P1_EMPATHY" | "P2_REVIEW" | "NONE"
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "action": self.action,
            "priority": self.priority,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class RoutingSummary:
    """Aggregated routing decisions across a batch of scorecards."""

    total: int
    auto_approved_count: int
    auto_approved_rate: float
    escalated_count: int
    escalated_rate: float
    by_reason: dict[str, int]
    by_priority: dict[str, int]
    decisions: tuple[RoutingDecision, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "auto_approved_count": self.auto_approved_count,
            "auto_approved_rate": self.auto_approved_rate,
            "escalated_count": self.escalated_count,
            "escalated_rate": self.escalated_rate,
            "by_reason": dict(self.by_reason),
            "by_priority": dict(self.by_priority),
            "decisions": [d.to_dict() for d in self.decisions],
        }


def _index_reason_evals(
    reason_evals: Sequence[DialogReasonEval] | Mapping[str, DialogReasonEval] | ReasonEvalSummary | None,
) -> dict[str, DialogReasonEval]:
    if reason_evals is None:
        return {}
    if isinstance(reason_evals, ReasonEvalSummary):
        return {item.dialog_id: item for item in reason_evals.per_dialog}
    if isinstance(reason_evals, Mapping):
        return dict(reason_evals)
    return {item.dialog_id: item for item in reason_evals}


def _index_decisions(
    decisions: Sequence[Any] | Mapping[str, Any] | None,
) -> dict[str, Any]:
    if decisions is None:
        return {}
    if isinstance(decisions, Mapping):
        return dict(decisions)
    indexed: dict[str, Any] = {}
    for item in decisions:
        if isinstance(item, Mapping):
            did = item.get("dialog_id")
        else:
            did = getattr(item, "dialog_id", None)
        if did is not None:
            indexed[str(did)] = item
    return indexed


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _promote_priority(current: str, candidate: str) -> str:
    return candidate if _PRIORITY_RANK[candidate] > _PRIORITY_RANK[current] else current


def route_scorecards(
    scorecards: Sequence[ScorecardResult],
    reason_evals: Sequence[DialogReasonEval] | Mapping[str, DialogReasonEval] | ReasonEvalSummary | None = None,
    decisions: Sequence[Any] | Mapping[str, Any] | None = None,
    *,
    pass_threshold: float = 3.5,
    cross_run_std_by_id: Mapping[str, float] | None = None,
) -> RoutingSummary:
    """Route scorecards to AUTO_APPROVE or ESCALATE_HUMAN_QA using risk rules."""
    reason_by_id = _index_reason_evals(reason_evals)
    decision_by_id = _index_decisions(decisions)
    std_by_id = cross_run_std_by_id or {}

    routed: list[RoutingDecision] = []
    by_reason: dict[str, int] = {}
    by_priority: dict[str, int] = {
        "P0_COMPLIANCE": 0,
        "P1_EMPATHY": 0,
        "P2_REVIEW": 0,
        "NONE": 0,
    }

    for card in scorecards:
        reasons: list[str] = []
        priority = "NONE"
        reval = reason_by_id.get(card.dialog_id)
        ext_dec = decision_by_id.get(card.dialog_id)

        compliance = card.get_dimension("compliance")
        if compliance is not None and compliance.score <= 2:
            reasons.append("compliance_critical")
            priority = _promote_priority(priority, "P0_COMPLIANCE")

        qa_status = _get_field(ext_dec, "qa_status") or card.raw_metadata.get("qa_status")
        if str(qa_status).upper() == "CRITICAL_FAIL":
            reasons.append("critical_fail_status")
            priority = _promote_priority(priority, "P0_COMPLIANCE")

        empathy = card.get_dimension("empathy")
        if empathy is not None and empathy.score <= 2:
            reasons.append("empathy_critical")
            priority = _promote_priority(priority, "P1_EMPATHY")

        if reval is not None:
            if reval.grounding.hallucinated_quotes > 0:
                reasons.append("hallucinated_quote")
                priority = _promote_priority(priority, "P2_REVIEW")
            if reval.consistency.polarity_alignment_rate < 1.0 or not all(
                reval.consistency.per_dimension_aligned.values()
            ):
                reasons.append("polarity_mismatch")
                priority = _promote_priority(priority, "P2_REVIEW")
            if not reval.consistency.arithmetic_consistent:
                reasons.append("arithmetic_mismatch")
                priority = _promote_priority(priority, "P2_REVIEW")
            if reval.judge.average_score < 3.5:
                reasons.append("low_judge_score")
                priority = _promote_priority(priority, "P2_REVIEW")

        if abs(card.overall_score - pass_threshold) <= 0.35 + 1e-9:
            reasons.append("borderline_score")
            priority = _promote_priority(priority, "P2_REVIEW")

        confidence = _get_field(ext_dec, "confidence")
        if confidence is None:
            confidence = card.raw_metadata.get("confidence")
        if confidence is not None and float(confidence) < 0.65:
            reasons.append("low_confidence")
            priority = _promote_priority(priority, "P2_REVIEW")

        cross_std = std_by_id.get(card.dialog_id)
        if cross_std is not None and float(cross_std) > 0.25:
            reasons.append("cross_run_instability")
            priority = _promote_priority(priority, "P2_REVIEW")

        if reasons:
            action = "ESCALATE_HUMAN_QA"
        else:
            action = "AUTO_APPROVE"
            priority = "NONE"

        for r in reasons:
            by_reason[r] = by_reason.get(r, 0) + 1
        by_priority[priority] = by_priority.get(priority, 0) + 1

        routed.append(
            RoutingDecision(
                dialog_id=card.dialog_id,
                action=action,
                priority=priority,
                reasons=tuple(reasons),
            )
        )

    total = len(routed)
    escalated_count = sum(1 for d in routed if d.action == "ESCALATE_HUMAN_QA")
    auto_approved_count = total - escalated_count
    auto_rate = round(auto_approved_count / total, 4) if total > 0 else 0.0
    esc_rate = round(escalated_count / total, 4) if total > 0 else 0.0

    return RoutingSummary(
        total=total,
        auto_approved_count=auto_approved_count,
        auto_approved_rate=auto_rate,
        escalated_count=escalated_count,
        escalated_rate=esc_rate,
        by_reason=by_reason,
        by_priority=by_priority,
        decisions=tuple(routed),
    )


@dataclass(frozen=True)
class StratifiedSampleItem:
    """Single dialog selected for the AQM Quality Team stratified QA sample."""

    dialog_id: str
    journey_name: str
    journey_l3: str
    qa_status: str
    stratum: str
    passthrough_metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "journey_name": self.journey_name,
            "journey_l3": self.journey_l3,
            "qa_status": self.qa_status,
            "stratum": self.stratum,
            "passthrough_metadata": dict(self.passthrough_metadata),
        }


@dataclass(frozen=True)
class StratifiedSampleReport:
    """Deterministic stratified sample report for Quality Team human audits."""

    total_population: int
    sample_size: int
    target_rate: float
    actual_rate: float
    seed: int
    strata_counts: dict[str, int]
    sampled_ids: tuple[str, ...]
    items: tuple[StratifiedSampleItem, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_population": self.total_population,
            "sample_size": self.sample_size,
            "target_rate": self.target_rate,
            "actual_rate": self.actual_rate,
            "seed": self.seed,
            "strata_counts": dict(self.strata_counts),
            "sampled_ids": list(self.sampled_ids),
            "items": [item.to_dict() for item in self.items],
        }


def _extract_passthrough(record: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve reviewer passthrough metadata (e.g., resolved) without mutating inputs."""
    passthrough: dict[str, Any] = {}
    meta = record.get("metadata")
    if isinstance(meta, Mapping):
        nested = meta.get("passthrough_metadata")
        if isinstance(nested, Mapping):
            passthrough.update(nested)
        if "resolved" in meta and "resolved" not in passthrough:
            passthrough["resolved"] = meta["resolved"]
    direct = record.get("passthrough_metadata")
    if isinstance(direct, Mapping):
        passthrough.update(direct)
    if "resolved" in record and "resolved" not in passthrough:
        passthrough["resolved"] = record["resolved"]
    return passthrough


def select_stratified_sample(
    records: Sequence[dict[str, Any]],
    *,
    rate: float = 0.05,
    min_per_stratum: int = 1,
    seed: int = 42,
) -> StratifiedSampleReport:
    """Select a deterministic stratified sample for AQM Quality Team review.

    Stratifies by ``(journey_l3 or journey_name, qa_status or "UNKNOWN")`` with
    proportional allocation ``max(min_per_stratum, round(len(group) * rate))``
    capped at ``len(group)``. Preserves ``passthrough_metadata`` on each item.
    """
    if rate < 0.0 or rate > 1.0:
        raise ValueError("rate must be between 0.0 and 1.0.")
    if min_per_stratum < 0:
        raise ValueError("min_per_stratum must be >= 0.")

    total_pop = len(records)
    if total_pop == 0:
        return StratifiedSampleReport(
            total_population=0,
            sample_size=0,
            target_rate=rate,
            actual_rate=0.0,
            seed=seed,
            strata_counts={},
            sampled_ids=(),
            items=(),
        )

    groups: dict[tuple[str, str], list[StratifiedSampleItem]] = {}
    for rec in records:
        meta = rec.get("metadata") if isinstance(rec.get("metadata"), Mapping) else {}
        dialog_id = str(rec.get("dialog_id", ""))
        journey_name = str(
            rec.get("journey_name")
            or meta.get("journey_name")
            or rec.get("category")
            or "UNKNOWN"
        )
        journey_l3 = str(rec.get("journey_l3") or meta.get("journey_l3") or "")
        qa_status = str(rec.get("qa_status") or meta.get("qa_status") or "UNKNOWN")
        key = (journey_l3 or journey_name, qa_status or "UNKNOWN")
        stratum = f"{key[0]}|{key[1]}"
        groups.setdefault(key, []).append(
            StratifiedSampleItem(
                dialog_id=dialog_id,
                journey_name=journey_name,
                journey_l3=journey_l3,
                qa_status=qa_status,
                stratum=stratum,
                passthrough_metadata=_extract_passthrough(rec),
            )
        )

    rng = random.Random(seed)
    sampled_items: list[StratifiedSampleItem] = []
    strata_counts: dict[str, int] = {}

    for key in sorted(groups.keys()):
        group = sorted(groups[key], key=lambda item: item.dialog_id)
        pool = list(group)
        rng.shuffle(pool)
        alloc = min(len(pool), max(min_per_stratum, round(len(pool) * rate)))
        chosen = sorted(pool[:alloc], key=lambda item: item.dialog_id)
        sampled_items.extend(chosen)
        strata_counts[f"{key[0]}|{key[1]}"] = len(chosen)

    sampled_ids = tuple(item.dialog_id for item in sampled_items)
    sample_size = len(sampled_items)
    actual_rate = round(sample_size / total_pop, 4)

    return StratifiedSampleReport(
        total_population=total_pop,
        sample_size=sample_size,
        target_rate=rate,
        actual_rate=actual_rate,
        seed=seed,
        strata_counts=strata_counts,
        sampled_ids=sampled_ids,
        items=tuple(sampled_items),
    )
