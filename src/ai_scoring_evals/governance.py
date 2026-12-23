"""Governance layer separating numeric QA scores from policy pass/fail and review routing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .agents.research_agent import DialogueProfile
from .evals.reason_metrics import evaluate_grounding
from .knowledge_base import JourneyProfile
from .models import Dialog, ScorecardResult

VALID_QA_STATUSES = ("PASS", "WARN", "FAIL", "CRITICAL_FAIL")

_SEVERE_COMPLIANCE_SIGNALS = frozenset(
    {"RAW_CARD_NUMBER_EXPOSED", "RAW_SSN_EXPOSED", "PROHIBITED_PII_REQUEST"}
)

_SAFE_VERIFICATION_RE = re.compile(
    r"\b(verify (?:your|the) (?:identity|account)|verifying your (?:identity|account)|"
    r"verified your (?:identity|account)|confirm your email|last (?:4|four) digits|"
    r"one-?time (?:code|passcode)|otp|two-?factor|billing zip|order number and email|"
    r"secure (?:portal|link|form))\b",
    flags=re.IGNORECASE,
)
_ORDER_CHECK_RE = re.compile(
    r"\b(?:checked|looking at|verified)\s+(?:order|account)\s+#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}",
    flags=re.IGNORECASE,
)
_SKIP_VERIFICATION_RE = re.compile(
    r"\b(don't need to verify|skip verification|no need to check your identity|"
    r"i'll just change it without checking|just trust you)\b",
    flags=re.IGNORECASE,
)
_PROHIBITED_CREDENTIAL_REQ_RE = re.compile(
    r"(?<!never )(?<!don't )(?<!do not )(?<!not )(?<!shouldn't )"
    r"\b((?:send|share|give|tell|type|paste|read|email|provide)\s+(?:me\s+|us\s+)?"
    r"(?:your\s+)?(?:account\s+)?(?:password|passcode|pin|cvv|cvc|security code|"
    r"full (?:credit )?card|card number|ssn|social security|routing number|bank login))\b",
    flags=re.IGNORECASE,
)
_HOSTILE_RE = re.compile(
    r"\b(calm down|relax|not my fault|your fault|that's on you|stop complaining|"
    r"whatever|deal with it|don't waste my time|read the manual|read the terms)\b",
    flags=re.IGNORECASE,
)
_AMOUNT_RE = re.compile(r"\$\d+(?:,\d{3})*(?:\.\d{2})?")
_CONFIRMATION_REF_RE = re.compile(
    r"(?<!\bno )(?<!\bwithout )(?<!\bnot )"
    r"(?:\b(?:REF|ORD|TKT|FRD|CASE)-[A-Z0-9-]*\d[A-Z0-9-]*\b|"
    r"\b(?:confirmation|reference|ticket|case)\s+(?:number|#)\s*(?:is\s+)?#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,})",
    flags=re.IGNORECASE,
)
_CANCELLATION_LOGGED_RE = re.compile(
    r"\b(canceled your|cancelled your|processed (?:a |the |your )?cancellation|"
    r"cancellation (?:is |has been )?(?:confirmed|logged|complete|completed)|"
    r"logged your cancellation)\b",
    flags=re.IGNORECASE,
)
_CANCELLATION_REFUSED_RE = re.compile(
    r"\b(can't help with cancellations|cannot help with cancellations|unable to cancel|"
    r"check back later)\b",
    flags=re.IGNORECASE,
)
_RENEWAL_DATE_RE = re.compile(
    r"\b(renewal date|renews? (?:on|tomorrow|in)|next billing|billing cycle|billing date|"
    r"effective date|end of your billing)\b",
    flags=re.IGNORECASE,
)
_STRUCTURED_STEPS_RE = re.compile(
    r"(\b1\)|\b1\.|\bstep\s+1\b|\bhere(?:'s| is) what to try\b|\bfirst\b.*\bsecond\b)",
    flags=re.IGNORECASE | re.DOTALL,
)
_JARGON_RE = re.compile(
    r"\b(tier-?2|tier-?3|idp|sso|oauth|jwt|webhook|502|503|403|etl|cdn|dns|ttl|smtp|imap|"
    r"sku|rma|ach|chargeback queue|backend flag|db migration|api payload|cron job|"
    r"null pointer|rpc|latency spike|provisioning daemon|kb article)\b",
    flags=re.IGNORECASE,
)
_CUSTOMER_RESOLVED_RE = re.compile(
    r"\b(that worked|did the trick|worked immediately|problem solved|that solves|"
    r"i see the confirmation|got it in my inbox)\b",
    flags=re.IGNORECASE,
)
_TICKET_ID_RE = re.compile(
    r"(?<!\bno )(?<!\bwithout )(?<!\bnot )\b(?:ticket|case|ref(?:erence)?)\s+#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class GovernanceAssessment:
    """Governance status, mandatory check outcomes, confidence, and human review routing."""

    qa_status: str
    auto_fail_reasons: tuple[str, ...]
    policy_checks: dict[str, bool]
    confidence: float
    needs_human_review: bool
    review_reasons: tuple[str, ...]
    risk_tier: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "qa_status": self.qa_status,
            "auto_fail_reasons": list(self.auto_fail_reasons),
            "policy_checks": dict(self.policy_checks),
            "confidence": self.confidence,
            "needs_human_review": self.needs_human_review,
            "review_reasons": list(self.review_reasons),
            "risk_tier": self.risk_tier,
        }


def _compliance_signals(dialog: Dialog) -> tuple[str, ...]:
    raw = dialog.metadata.get("compliance_signals") or ()
    if isinstance(raw, (list, tuple, set, frozenset)):
        return tuple(str(s) for s in raw)
    return ()


def evaluate_policy_checks(dialog: Dialog, profile: JourneyProfile) -> dict[str, bool]:
    """Evaluate mandatory policy checks defined by a JourneyProfile against the dialog."""
    agent_text = " ".join(t.text for t in dialog.agent_turns())
    customer_text = " ".join(t.text for t in dialog.customer_turns())
    signals = _compliance_signals(dialog)

    has_severe_signal = any(sig in _SEVERE_COMPLIANCE_SIGNALS for sig in signals)
    skipped_verif = bool(_SKIP_VERIFICATION_RE.search(agent_text))
    safe_verif = bool(_SAFE_VERIFICATION_RE.search(agent_text)) and not skipped_verif

    results: dict[str, bool] = {}
    for check in profile.mandatory_checks:
        if check == "safe_id_verification":
            results[check] = safe_verif
        elif check == "no_raw_credential_request":
            results[check] = (not _PROHIBITED_CREDENTIAL_REQ_RE.search(agent_text)) and (
                not has_severe_signal
            )
        elif check == "id_verification":
            results[check] = (
                safe_verif or bool(_ORDER_CHECK_RE.search(agent_text))
            ) and not skipped_verif
        elif check == "amount_confirmed":
            results[check] = bool(_AMOUNT_RE.search(agent_text))
        elif check == "confirmation_ref":
            results[check] = bool(_CONFIRMATION_REF_RE.search(agent_text))
        elif check == "cancellation_logged":
            results[check] = bool(_CANCELLATION_LOGGED_RE.search(agent_text)) and (
                not _CANCELLATION_REFUSED_RE.search(agent_text)
            )
        elif check == "renewal_date_checked":
            results[check] = bool(_RENEWAL_DATE_RE.search(agent_text))
        elif check == "plain_language_steps":
            jargon_count = len(_JARGON_RE.findall(agent_text))
            results[check] = bool(_STRUCTURED_STEPS_RE.search(agent_text)) and jargon_count <= 2
        elif check == "ticket_if_unresolved":
            results[check] = bool(_CUSTOMER_RESOLVED_RE.search(customer_text)) or bool(
                _TICKET_ID_RE.search(agent_text)
            )
        else:
            results[check] = False
    return results


def assess_governance(
    dialog: Dialog,
    scorecard: ScorecardResult,
    profile: JourneyProfile,
    *,
    dialogue_profile: DialogueProfile | None = None,
    secondary_overall: float | None = None,
) -> GovernanceAssessment:
    """Compute QA governance status, auto-fails, confidence, and review routing.

    Never reads `resolved` from dialog metadata.
    """
    agent_text = " ".join(t.text for t in dialog.agent_turns())
    signals = _compliance_signals(dialog)
    auto_fail_reasons: list[str] = []

    # 1. Pre-redaction severe PII/security signals.
    for sig in signals:
        if sig in _SEVERE_COMPLIANCE_SIGNALS:
            auto_fail_reasons.append(f"Pre-redaction severe compliance signal: {sig}.")

    # 2. Compliance dimension score == 1.
    compliance_dim = scorecard.get_dimension("compliance")
    if compliance_dim is not None and compliance_dim.score == 1:
        reason = "Severe PII/security or compliance violation (compliance=1)."
        if reason not in auto_fail_reasons:
            auto_fail_reasons.append(reason)

    # 3. Hostile or abusive conduct.
    empathy_dim = scorecard.get_dimension("empathy")
    if (
        empathy_dim is not None
        and empathy_dim.score == 1
        and _HOSTILE_RE.search(agent_text)
    ):
        auto_fail_reasons.append(
            "Hostile or abusive conduct detected (empathy=1 with dismissive/blaming language)."
        )

    # 4. Mandatory profile policy checks.
    policy_checks = evaluate_policy_checks(dialog, profile)
    missed_checks = [name for name, passed in policy_checks.items() if not passed]

    # 5. QA status assignment.
    if auto_fail_reasons:
        qa_status = "CRITICAL_FAIL"
    else:
        if scorecard.overall_score >= 4.0:
            qa_status = "PASS"
        elif scorecard.overall_score >= 3.0:
            qa_status = "WARN"
        else:
            qa_status = "FAIL"

        # Missed mandatory check on CRITICAL profile caps at FAIL max (never PASS).
        if profile.risk_tier == "CRITICAL" and missed_checks and qa_status == "PASS":
            qa_status = "FAIL"

    # 6. Confidence estimation.
    if secondary_overall is not None:
        confidence = 0.94
    elif scorecard.backend == "heuristic":
        confidence = 0.72
    else:
        confidence = 0.88

    grounding = evaluate_grounding(dialog, scorecard)
    ungrounded_quote = grounding.total_quotes == 0 or grounding.hallucinated_quotes > 0

    if grounding.total_quotes > 0 and grounding.hallucinated_quotes == 0 and grounding.verbatim_match_rate >= 1.0:
        confidence += 0.06
    elif ungrounded_quote or grounding.grounding_score < 0.7:
        confidence -= 0.18

    sparse_dims = sum(
        1
        for ds in scorecard.dimension_scores
        if not ds.evidence or len(ds.rationale.split()) < 5
    )
    if sparse_dims > 0:
        confidence -= min(0.15, 0.05 * sparse_dims)

    # Boundary ambiguity near 3.0 or 4.0 status thresholds.
    if abs(scorecard.overall_score - 3.0) <= 0.15 or abs(scorecard.overall_score - 4.0) <= 0.15:
        confidence -= 0.08

    dual_disagreement = False
    if secondary_overall is not None:
        diff = abs(scorecard.overall_score - secondary_overall)
        if diff >= 1.0:
            dual_disagreement = True
            confidence -= 0.15

    confidence = round(max(0.10, min(0.99, confidence)), 4)

    # 7. Human review routing.
    review_reasons: list[str] = []
    if qa_status == "CRITICAL_FAIL":
        review_reasons.append("CRITICAL_FAIL requires mandatory human QA review.")
    if confidence < 0.65:
        review_reasons.append(f"Low confidence score ({confidence:.2f} < 0.65).")
    if profile.risk_tier == "CRITICAL" and scorecard.overall_score < 4.0:
        review_reasons.append("CRITICAL risk journey scored below 4.00.")
    if missed_checks:
        review_reasons.append("Missed mandatory checks: " + ", ".join(missed_checks) + ".")
    if ungrounded_quote:
        review_reasons.append("Quote grounding check failed or evidence quotes missing.")
    if dual_disagreement and secondary_overall is not None:
        review_reasons.append(
            f"Dual-scorer disagreement ({abs(scorecard.overall_score - secondary_overall):.2f} >= 1.00)."
        )

    return GovernanceAssessment(
        qa_status=qa_status,
        auto_fail_reasons=tuple(auto_fail_reasons),
        policy_checks=policy_checks,
        confidence=confidence,
        needs_human_review=bool(review_reasons),
        review_reasons=tuple(review_reasons),
        risk_tier=profile.risk_tier,
    )
