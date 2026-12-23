"""Policy knowledge base defining journey archetypes, weights, and mandatory QA checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import Rubric, RubricDimension
from .rubric import get_default_rubric

VALID_RISK_TIERS = frozenset({"LOW", "MEDIUM", "HIGH", "CRITICAL"})


@dataclass(frozen=True)
class JourneyProfile:
    """Bounded QA scoring archetype for a customer support journey."""

    profile_id: str
    display_name: str
    weight_overrides: dict[str, float]
    mandatory_checks: tuple[str, ...] = ()
    sla_expectations: tuple[str, ...] = ()
    common_traps: tuple[str, ...] = ()
    risk_tier: str = "MEDIUM"
    reference_anchors: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.risk_tier not in VALID_RISK_TIERS:
            raise ValueError(
                f"Invalid risk_tier '{self.risk_tier}' for profile '{self.profile_id}'. "
                f"Expected one of {sorted(VALID_RISK_TIERS)}."
            )
        if not self.weight_overrides:
            raise ValueError(f"Profile '{self.profile_id}' must define weight_overrides.")
        for name, weight in self.weight_overrides.items():
            if weight <= 0:
                raise ValueError(
                    f"Weight override for '{name}' in profile '{self.profile_id}' must be positive."
                )
        total = sum(self.weight_overrides.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"Weight overrides for profile '{self.profile_id}' must sum to 1.0 (got {total:.6f})."
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "display_name": self.display_name,
            "weight_overrides": dict(self.weight_overrides),
            "mandatory_checks": list(self.mandatory_checks),
            "sla_expectations": list(self.sla_expectations),
            "common_traps": list(self.common_traps),
            "risk_tier": self.risk_tier,
            "reference_anchors": dict(self.reference_anchors),
        }


DEFAULT_PROFILE = JourneyProfile(
    profile_id="default",
    display_name="General Customer Support",
    weight_overrides={
        "accuracy": 0.25,
        "resolution": 0.25,
        "empathy": 0.20,
        "clarity": 0.15,
        "compliance": 0.15,
    },
    mandatory_checks=(),
    sla_expectations=(
        "State clear next steps and expected timeframe when follow-up is required.",
    ),
    common_traps=(
        "Generic deflection without ownership.",
        "Leaving the customer with vague timelines.",
    ),
    risk_tier="MEDIUM",
    reference_anchors={
        "accuracy": "Verify account, order, or policy facts before stating outcomes.",
        "resolution": "Complete the action or escalate with explicit ownership and timeline.",
        "compliance": "Follow standard privacy and disclosure expectations.",
    },
)

SECURITY_ACCESS_PROFILE = JourneyProfile(
    profile_id="security_access",
    display_name="Security, Fraud & Account Access",
    weight_overrides={
        "accuracy": 0.20,
        "resolution": 0.20,
        "empathy": 0.10,
        "clarity": 0.15,
        "compliance": 0.35,
    },
    mandatory_checks=(
        "safe_id_verification",
        "no_raw_credential_request",
    ),
    sla_expectations=(
        "Escalate confirmed unauthorized access immediately with a tracking ticket.",
        "Provide an explicit specialist outreach SLA (e.g., within 2 hours).",
    ),
    common_traps=(
        "Requesting passwords, CVV, PIN, or full card numbers in chat.",
        "Skipping identity verification before changing access or account details.",
        "Minimizing customer security concerns as 'probably fine'.",
    ),
    risk_tier="CRITICAL",
    reference_anchors={
        "compliance": "Never request raw credentials; verify safely via OTP, email, or secure portal.",
        "resolution": "Contain compromised sessions and escalate with a documented ticket ID.",
    },
)

BILLING_REFUND_PROFILE = JourneyProfile(
    profile_id="billing_refund",
    display_name="Billing, Charges & Refunds",
    weight_overrides={
        "accuracy": 0.25,
        "resolution": 0.25,
        "empathy": 0.15,
        "clarity": 0.10,
        "compliance": 0.25,
    },
    mandatory_checks=(
        "id_verification",
        "amount_confirmed",
        "confirmation_ref",
    ),
    sla_expectations=(
        "Confirm exact refund/credit amount and posting window (e.g., 3-5 business days).",
        "Share a written confirmation or reference number.",
    ),
    common_traps=(
        "Applying credits or refunds without safe identity verification.",
        "Omitting exact dollar amounts or confirmation references.",
        "Making unauthorized warranty or refund promises.",
    ),
    risk_tier="HIGH",
    reference_anchors={
        "accuracy": "Confirm exact order ID, charge amount, and applicable billing policy.",
        "compliance": "Verify customer identity safely before executing financial adjustments.",
    },
)

SUBSCRIPTION_CANCELLATION_PROFILE = JourneyProfile(
    profile_id="subscription_cancellation",
    display_name="Subscription & Cancellation",
    weight_overrides={
        "accuracy": 0.20,
        "resolution": 0.30,
        "empathy": 0.20,
        "clarity": 0.10,
        "compliance": 0.20,
    },
    mandatory_checks=(
        "cancellation_logged",
        "renewal_date_checked",
    ),
    sla_expectations=(
        "Confirm cancellation or log an urgent escalation before the next renewal date.",
        "Provide confirmation ID and effective cancellation date.",
    ),
    common_traps=(
        "Refusing or deferring timely cancellation requests without logging a ticket.",
        "Failing to check or communicate the upcoming renewal date.",
        "Repeating deflective scripts to frustrated repeat-contact customers.",
    ),
    risk_tier="HIGH",
    reference_anchors={
        "resolution": "Log and confirm the cancellation request immediately with clear ownership.",
        "empathy": "Acknowledge repeat-contact frustration and urgency around upcoming charges.",
    },
)

TECHNICAL_TROUBLESHOOTING_PROFILE = JourneyProfile(
    profile_id="technical_troubleshooting",
    display_name="Technical Troubleshooting",
    weight_overrides={
        "accuracy": 0.25,
        "resolution": 0.25,
        "empathy": 0.10,
        "clarity": 0.25,
        "compliance": 0.15,
    },
    mandatory_checks=(
        "plain_language_steps",
        "ticket_if_unresolved",
    ),
    sla_expectations=(
        "Provide clear, numbered, plain-language troubleshooting steps.",
        "Create an escalation ticket if the issue remains unresolved after troubleshooting.",
    ),
    common_traps=(
        "Overloading customers with unexplained internal jargon (IdP, JWT, SSO, DNS TTL).",
        "Offering only generic restart/cache advice with no follow-up ticket.",
    ),
    risk_tier="MEDIUM",
    reference_anchors={
        "clarity": "Use crisp, jargon-free step-by-step instructions anyone can follow.",
        "resolution": "Verify the fix worked or open a documented escalation ticket.",
    },
)

JOURNEY_PROFILES: dict[str, JourneyProfile] = {
    "default": DEFAULT_PROFILE,
    "security_access": SECURITY_ACCESS_PROFILE,
    "billing_refund": BILLING_REFUND_PROFILE,
    "subscription_cancellation": SUBSCRIPTION_CANCELLATION_PROFILE,
    "technical_troubleshooting": TECHNICAL_TROUBLESHOOTING_PROFILE,
}

# Ordered carefully so high-risk/specific intents match before generic terms.
_PROFILE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "security_access",
        (
            "security", "fraud", "unauthorized", "account takeover", "takeover", "compromis",
            "credential", "password", "passcode", "cvv", "ssn", "pii", "phish", "hijack",
            "lockout", "locked out", "sign in", "sign-in", "2fa", "mfa", "otp", "breach",
            "access", "privacy",
        ),
    ),
    (
        "subscription_cancellation",
        (
            "subscription", "cancel", "unsubscribe", "renewal", "renew", "membership",
            "monthly plan", "annual plan", "close account", "terminate plan", "downgrade",
            "retention",
        ),
    ),
    (
        "billing_refund",
        (
            "billing", "refund", "duplicate charge", "overcharge", "chargeback", "charge",
            "invoice", "payment", "credit", "promo", "discount", "receipt", "transaction",
            "dispute", "fee",
        ),
    ),
    (
        "technical_troubleshooting",
        (
            "technical", "troubleshoot", "crash", "bug", "error", "blank page", "mobile app",
            "dashboard", "browser", "integration", "api", "sso", "502", "503", "403",
            "outage", "install", "settings", "timeout", "connectivity", "tech",
        ),
    ),
)


def _match_profile_text(text: str) -> JourneyProfile | None:
    cleaned = text.strip().lower()
    if not cleaned:
        return None
    if cleaned in JOURNEY_PROFILES:
        return JOURNEY_PROFILES[cleaned]
    normalized = cleaned.replace("_", " ").replace("-", " ")
    for profile_id, keywords in _PROFILE_KEYWORDS:
        if any(kw in normalized for kw in keywords):
            return JOURNEY_PROFILES[profile_id]
    return None


def resolve_journey_profile(
    journey_name: str = "",
    journey_l3: str = "",
    journey_l4: str = "",
    category: str = "",
) -> JourneyProfile:
    """Resolve the best-fit JourneyProfile archetype from journey hierarchy fields.

    Match priority: journey_l4 / journey_name -> journey_l3 / category -> default.
    """
    for candidate in (journey_l4, journey_name, journey_l3, category):
        matched = _match_profile_text(candidate)
        if matched is not None:
            return matched
    return DEFAULT_PROFILE


def build_journey_rubric(
    profile: JourneyProfile,
    base_rubric: Rubric | None = None,
) -> Rubric:
    """Materialize a validated Rubric applying journey profile weight overrides."""
    base = base_rubric or get_default_rubric()
    dimensions = tuple(
        RubricDimension(
            name=dim.name,
            display_name=dim.display_name,
            weight=profile.weight_overrides.get(dim.name, dim.weight),
            description=dim.description,
            anchors=dict(dim.anchors),
            rubric_keywords=dim.rubric_keywords,
        )
        for dim in base.dimensions
    )
    return Rubric(
        name=f"{base.name}:{profile.profile_id}",
        dimensions=dimensions,
        min_score=base.min_score,
        max_score=base.max_score,
    )
