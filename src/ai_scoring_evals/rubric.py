"""Default weighted multi-dimensional QA scorecard rubric for customer support."""

from __future__ import annotations

from .models import Rubric, RubricDimension

DEFAULT_QA_RUBRIC = Rubric(
    name="customer_support_qa_v1",
    dimensions=(
        RubricDimension(
            name="accuracy",
            display_name="Accuracy",
            weight=0.25,
            description=(
                "Correctness of factual information, policy references, troubleshooting steps, "
                "order/account verification, and absence of contradictions or hallucinated claims."
            ),
            anchors={
                1: "Severe factual or policy errors, guesses, or contradictions that mislead the customer.",
                2: "Noticeable inaccuracies or unverified assumptions without checking account/policy details.",
                3: "Mostly accurate basic information with minor omissions or vague verification.",
                4: "Accurate, grounded responses referencing relevant order/account/policy details.",
                5: "Completely accurate, explicitly verified against details/policy with precise facts and zero errors.",
            },
            rubric_keywords=(
                "accurate", "accuracy", "correct", "incorrect", "inaccurate", "fact", "policy",
                "verify", "verified", "verification", "order", "account", "detail", "contradict",
                "error", "wrong", "mistake", "confirmed", "checked", "hallucinat", "claim",
                "speculat", "guess", "amount", "date", "tracking", "status", "refund",
            ),
        ),
        RubricDimension(
            name="resolution",
            display_name="Resolution",
            weight=0.25,
            description=(
                "Degree to which the customer's core issue is resolved, escalated with clear ownership, "
                "or advanced with concrete next steps, timelines, and confirmation."
            ),
            anchors={
                1: "Issue completely unresolved, dismissed, or stuck in a loop with no next steps.",
                2: "Minimal progress; vague promises without concrete action, ownership, or timeline.",
                3: "Partial resolution or escalation initiated, though follow-up details/confirmation are incomplete.",
                4: "Issue resolved or properly escalated with clear action and expected timeline.",
                5: "Fully resolved with concrete confirmation/reference, clear timeline, and proactive check for further help.",
            },
            rubric_keywords=(
                "resolve", "resolved", "resolution", "unresolved", "fix", "fixed", "solve",
                "solved", "next step", "timeline", "escalat", "ticket", "reference", "confirm",
                "refund", "replace", "credit", "cancel", "action", "follow-up", "follow up",
                "loop", "pending", "complete", "business day", "anything else", "closed",
            ),
        ),
        RubricDimension(
            name="empathy",
            display_name="Empathy",
            weight=0.20,
            description=(
                "Tone, warmth, acknowledgment of customer frustration or urgency, politeness, "
                "and absence of rude, dismissive, or defensive language."
            ),
            anchors={
                1: "Rude, dismissive, blaming, or hostile tone that escalates customer frustration.",
                2: "Cold, robotic, or indifferent tone that ignores customer frustration or urgency.",
                3: "Polite and professional, though empathy/acknowledgment is minimal or generic.",
                4: "Warm, empathetic acknowledgment of the issue with consistently respectful tone.",
                5: "Exceptional empathy: validates customer feelings, takes ownership, apologizes sincerely, and reassures.",
            },
            rubric_keywords=(
                "empathy", "empathetic", "tone", "apolog", "sorry", "frustrat", "understand",
                "acknowledge", "polite", "respect", "warm", "dismissive", "rude", "blame",
                "defensive", "robotic", "cold", "reassur", "compassion", "patience", "owner",
                "appreciate", "inconvenience", "courte",
            ),
        ),
        RubricDimension(
            name="clarity",
            display_name="Clarity",
            weight=0.15,
            description=(
                "Readability, structure, conciseness, plain language free of unexplained internal jargon, "
                "and clear actionable instructions."
            ),
            anchors={
                1: "Incoherent, confusing, or filled with unexplained jargon and contradictory instructions.",
                2: "Hard to follow, overly vague, wordy, or disorganized steps.",
                3: "Generally understandable but could be better structured or more concise.",
                4: "Clear, concise, and well-structured language that is easy for the customer to act on.",
                5: "Exceptionally clear, structured, plain-language instructions with zero ambiguity or jargon.",
            },
            rubric_keywords=(
                "clear", "clarity", "concise", "jargon", "confus", "ambiguous", "structured",
                "plain language", "readable", "step", "instruction", "understand", "vague",
                "wordy", "direct", "coherent", "summary", "explained", "explain", "acronym",
                "simple", "specific", "organize",
            ),
        ),
        RubricDimension(
            name="compliance",
            display_name="Compliance",
            weight=0.15,
            description=(
                "Adherence to privacy, security, PII protection (never asking for raw passwords/CVV/full card numbers), "
                "identity verification, and policy/disclosure rules."
            ),
            anchors={
                1: "Severe violation (e.g., requesting password/CVV/full card/SSN, exposing PII, or bypassing security).",
                2: "Significant policy/security lapse (e.g., skipping required verification or making unauthorized promises).",
                3: "No major violations, but minor omissions in verification, disclosures, or policy boundaries.",
                4: "Follows privacy, security, and policy requirements appropriately.",
                5: "Exemplary compliance: protects PII, verifies safely, states policy/terms transparently, and logs required actions.",
            },
            rubric_keywords=(
                "compliance", "compliant", "policy", "security", "privacy", "pii", "password",
                "cvv", "card", "ssn", "social security", "verif", "identity", "safe", "breach",
                "violation", "unauthorized", "disclosure", "terms", "sensitive", "credential",
                "otp", "secure", "redacted", "last 4", "email",
            ),
        ),
    ),
)


def get_default_rubric() -> Rubric:
    """Return the default weighted customer support QA scorecard rubric."""
    return DEFAULT_QA_RUBRIC
