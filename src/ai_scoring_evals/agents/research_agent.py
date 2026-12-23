"""Layer 1 ResearchAgent: extracts dialogue profile, entities, emotion arc, and journey policy context."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..knowledge_base import JourneyProfile, build_journey_rubric, resolve_journey_profile
from ..models import Dialog

# Technical jargon terms aligned with the heuristic baseline.
_JARGON_RE = re.compile(
    r"\b(tier-?2|tier-?3|idp|sso|oauth|jwt|webhook|502|503|403|etl|cdn|dns|ttl|smtp|imap|"
    r"sku|rma|ach|chargeback queue|backend flag|db migration|api payload|cron job|"
    r"null pointer|rpc|latency spike|provisioning daemon|kb article)\b",
    flags=re.IGNORECASE,
)

# Digit-bearing identifiers only (e.g. #ORD-8821, REF-55920, #TKT-3304, #FRD-9081).
_ID_RE = re.compile(
    r"(?:#?[A-Z]{2,5}-(?=[A-Z0-9-]*\d)[A-Z0-9-]{3,}|#(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,})",
    flags=re.IGNORECASE,
)
_AMOUNT_RE = re.compile(r"\$\d+(?:,\d{3})*(?:\.\d{2})?")
_SLA_RE = re.compile(
    r"\b\d+(?:-\d+)?\s*(?:business\s+)?(?:days?|hours?|minutes?)\b",
    flags=re.IGNORECASE,
)
_POLICY_RE = re.compile(
    r"\b(?:\d+-day\s+\w+\s+policy|billing policy|privacy policy|adjustment policy|return policy|"
    r"terms and conditions|warranty|one-?time passcode|two-?factor|secure portal|"
    r"prepaid return label|fraud team)\b",
    flags=re.IGNORECASE,
)

_URGENCY_RE = re.compile(
    r"\b(urgent|asap|immediately|20 minutes|right now|deadline|emergency|"
    r"renews tomorrow|before it renews|without permission|birthday)\b",
    flags=re.IGNORECASE,
)
_REPEAT_CONTACT_RE = re.compile(
    r"\b(third time|second time|twice already|emailed twice|already told you|"
    r"still active|going in circles|multiple times|called before|contacted before|no response)\b",
    flags=re.IGNORECASE,
)

_CLAIMS_RESOLVED_RE = re.compile(
    r"\b(processed (?:a |the |your )?(?:refund|replacement|credit|cancellation)|"
    r"refunded|issued (?:a |the )?(?:refund|credit)|applied (?:a )?\$?\d|"
    r"canceled your|cancelled your|reset your|locked the compromised|resolved|fixed|"
    r"done\.|sent you a prepaid return label)\b",
    flags=re.IGNORECASE,
)
_ISSUE_PERSISTS_RE = re.compile(
    r"\b(still (?:broken|not working|didn't work|charged|missing|locked|active|unresolved|get the blank)|"
    r"didn't answer|didn't help|going in circles|useless|unacceptable|no solution)\b",
    flags=re.IGNORECASE,
)

_PROHIBITED_CREDENTIAL_REQ_RE = re.compile(
    r"(?<!never )(?<!don't )(?<!do not )(?<!not )(?<!shouldn't )"
    r"\b((?:send|share|give|tell|type|paste|read|email|provide)\s+(?:me\s+|us\s+)?"
    r"(?:your\s+)?(?:account\s+)?(?:password|passcode|pin|cvv|cvc|security code|"
    r"full (?:credit )?card|card number|ssn|social security|routing number|bank login))\b",
    flags=re.IGNORECASE,
)
_VERIFICATION_SKIP_RE = re.compile(
    r"\b(don't need to verify|skip verification|no need to check your identity|"
    r"i'll just change it without checking|just trust you)\b",
    flags=re.IGNORECASE,
)
_HOSTILE_RE = re.compile(
    r"\b(calm down|relax|not my fault|your fault|stop complaining|deal with it|"
    r"don't waste my time|read the manual)\b",
    flags=re.IGNORECASE,
)
_CONTRADICTION_RE = re.compile(
    r"\b(that contradicts|that's incorrect|that is wrong|doesn't match|policy literally says)\b",
    flags=re.IGNORECASE,
)
_UNAUTH_ACCESS_RE = re.compile(
    r"\b(without permission|unauthorized login|compromised session|hacked|fraud)\b",
    flags=re.IGNORECASE,
)
_UNRESOLVED_LOOP_RE = re.compile(
    r"\b(going in circles|no timeline|no ticket number|nothing i can do|can't help with cancellations)\b",
    flags=re.IGNORECASE,
)


def _dedupe_preserve_order(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        norm = item.strip()
        key = norm.lower()
        if norm and key not in seen:
            seen.add(key)
            out.append(norm)
    return out


def _classify_sentiment(text: str, *, is_closing: bool = False) -> str:
    lower = text.lower()
    if is_closing:
        if re.search(
            r"\b(problem solved|that worked|did the trick|worked immediately|"
            r"i see the confirmation|got it in my inbox|sorted|so quickly and safely)\b",
            lower,
        ):
            return "relieved"
        if re.search(
            r"\b(unacceptable|didn't help|still locked|still not working|going in circles|"
            r"useless|are you going to help|still broken|still active|shouldn't you verify)\b",
            lower,
        ):
            return "frustrated"
        if re.search(r"\b(thank you|thanks|appreciate|great|perfect|okay,? thanks)\b", lower):
            return "satisfied"
        if re.search(r"\b(don't understand|confusing|too technical|unclear)\b", lower):
            return "confused"
        return "neutral"

    # Opening sentiment priority.
    if re.search(r"\b(without permission|unauthorized|hacked|fraud|alarming|stolen)\b", lower):
        return "alarmed"
    if re.search(r"\b(urgent|20 minutes|asap|immediately|right now|emergency)\b", lower):
        return "urgent"
    if re.search(r"\b(stressed|stress|worried|anxious|panic)\b", lower):
        return "stressed"
    if re.search(
        r"\b(frustrated|angry|upset|unacceptable|useless|third time|twice already|"
        r"no response|damaged|ridiculous|terrible)\b",
        lower,
    ):
        return "frustrated"
    if re.search(r"\b(don't understand|confusing|too technical|unclear)\b", lower):
        return "confused"
    return "neutral"


def _extract_entities(dialog: Dialog) -> dict[str, list[str]]:
    full_text = " ".join(t.text for t in dialog.turns)
    ids = _dedupe_preserve_order(_ID_RE.findall(full_text))
    amounts = _dedupe_preserve_order(_AMOUNT_RE.findall(full_text))
    slas = _dedupe_preserve_order(_SLA_RE.findall(full_text))
    policy_terms = _dedupe_preserve_order(_POLICY_RE.findall(full_text))
    return {
        "ids": ids,
        "amounts": amounts,
        "slas": slas,
        "policy_terms": policy_terms,
    }


def _detect_risk_signals(
    dialog: Dialog,
    *,
    urgency_detected: bool,
    repeat_contact_detected: bool,
    jargon_count: int,
) -> tuple[str, ...]:
    agent_text = " ".join(t.text for t in dialog.agent_turns())
    cust_text = " ".join(t.text for t in dialog.customer_turns())
    all_text = " ".join(t.text for t in dialog.turns)

    signals: list[str] = []
    if _PROHIBITED_CREDENTIAL_REQ_RE.search(agent_text):
        signals.append("raw_credential_request_detected")
    if _VERIFICATION_SKIP_RE.search(agent_text):
        signals.append("verification_skipped_detected")
    if _HOSTILE_RE.search(agent_text):
        signals.append("hostile_language_detected")
    if _CONTRADICTION_RE.search(cust_text):
        signals.append("policy_contradiction_detected")
    if _UNAUTH_ACCESS_RE.search(all_text):
        signals.append("unauthorized_access_report")
    if _UNRESOLVED_LOOP_RE.search(all_text):
        signals.append("unresolved_loop")
    if repeat_contact_detected:
        signals.append("repeat_contact_escalation")
    if urgency_detected:
        signals.append("urgency_high")
    if jargon_count >= 3:
        signals.append("jargon_overload")
    return tuple(signals)


@dataclass(frozen=True)
class DialogueProfile:
    """Objective conversational signals extracted strictly from the cleaned dialog."""

    turn_count: int
    agent_turns: int
    customer_turns: int
    agent_word_count: int
    customer_word_count: int
    talk_ratio_agent: float
    avg_agent_sentence_words: float
    opening_sentiment: str
    closing_sentiment: str
    emotion_arc: str
    urgency_detected: bool
    repeat_contact_detected: bool
    jargon_count: int
    entities: dict[str, list[str]]
    dialogue_claims_resolved: bool
    customer_confirms_issue_persists: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_count": self.turn_count,
            "agent_turns": self.agent_turns,
            "customer_turns": self.customer_turns,
            "agent_word_count": self.agent_word_count,
            "customer_word_count": self.customer_word_count,
            "talk_ratio_agent": self.talk_ratio_agent,
            "avg_agent_sentence_words": self.avg_agent_sentence_words,
            "opening_sentiment": self.opening_sentiment,
            "closing_sentiment": self.closing_sentiment,
            "emotion_arc": self.emotion_arc,
            "urgency_detected": self.urgency_detected,
            "repeat_contact_detected": self.repeat_contact_detected,
            "jargon_count": self.jargon_count,
            "entities": {k: list(v) for k, v in self.entities.items()},
            "dialogue_claims_resolved": self.dialogue_claims_resolved,
            "customer_confirms_issue_persists": self.customer_confirms_issue_persists,
        }


@dataclass(frozen=True)
class ResearchDossier:
    """Policy and dialogue research context produced by Layer 1 ResearchAgent."""

    journey_id: str
    journey_name: str
    journey_l3: str
    journey_l4: str
    profile: JourneyProfile
    rubric_name: str
    dialogue_profile: DialogueProfile
    risk_signals: tuple[str, ...]
    prompt_context: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "journey_id": self.journey_id,
            "journey_name": self.journey_name,
            "journey_l3": self.journey_l3,
            "journey_l4": self.journey_l4,
            "profile": self.profile.to_dict(),
            "rubric_name": self.rubric_name,
            "dialogue_profile": self.dialogue_profile.to_dict(),
            "risk_signals": list(self.risk_signals),
            "prompt_context": self.prompt_context,
        }


def _build_prompt_context(
    profile: JourneyProfile,
    dialogue_profile: DialogueProfile,
    risk_signals: tuple[str, ...],
) -> str:
    lines = [
        f"Journey Profile: {profile.display_name} ({profile.profile_id}) | Risk Tier: {profile.risk_tier}",
    ]
    if profile.mandatory_checks:
        lines.append("Mandatory Checks: " + ", ".join(profile.mandatory_checks))
    if profile.sla_expectations:
        lines.append("SLA Expectations: " + "; ".join(profile.sla_expectations))
    if profile.common_traps:
        lines.append("Common Traps: " + "; ".join(profile.common_traps))

    lines.append(
        f"Emotion Arc: {dialogue_profile.emotion_arc} | "
        f"Urgency: {dialogue_profile.urgency_detected} | "
        f"Repeat Contact: {dialogue_profile.repeat_contact_detected} | "
        f"Jargon Terms: {dialogue_profile.jargon_count}"
    )

    entity_parts = []
    for key in ("ids", "amounts", "slas", "policy_terms"):
        vals = dialogue_profile.entities.get(key) or []
        if vals:
            entity_parts.append(f"{key}={vals}")
    if entity_parts:
        lines.append("Extracted Entities: " + "; ".join(entity_parts))

    if risk_signals:
        lines.append("Risk Signals: " + ", ".join(risk_signals))
    return "\n".join(lines)


class ResearchAgent:
    """Layer 1 agent analyzing cleaned dialog content and journey intent only.

    Never reads `resolved` or any passthrough metadata fields.
    """

    name = "ResearchAgent"

    def research(
        self,
        dialog: Dialog,
        *,
        journey_name: str = "",
        journey_l3: str = "",
        journey_l4: str = "",
    ) -> ResearchDossier:
        """Build a ResearchDossier solely from the cleaned dialog and journey intent."""
        # Resolve journey profile strictly from explicit journey hierarchy + category.
        # Intentionally never accesses `dialog.metadata` passthrough fields like `resolved`.
        profile = resolve_journey_profile(
            journey_name=journey_name,
            journey_l3=journey_l3,
            journey_l4=journey_l4,
            category=dialog.category,
        )
        rubric_name = build_journey_rubric(profile).name

        agent_turns = dialog.agent_turns()
        customer_turns = dialog.customer_turns()

        agent_text = " ".join(t.text for t in agent_turns)
        customer_text = " ".join(t.text for t in customer_turns)

        agent_words = agent_text.split()
        customer_words = customer_text.split()
        agent_word_count = len(agent_words)
        customer_word_count = len(customer_words)
        total_words = agent_word_count + customer_word_count
        talk_ratio_agent = round(agent_word_count / total_words, 4) if total_words > 0 else 0.0

        sentences = [s.strip() for s in re.split(r"[.!?]+", agent_text) if s.strip()]
        avg_agent_sentence_words = (
            round(agent_word_count / len(sentences), 2) if sentences else 0.0
        )

        opening_sentiment = (
            _classify_sentiment(customer_turns[0].text, is_closing=False)
            if customer_turns
            else "neutral"
        )
        closing_sentiment = (
            _classify_sentiment(customer_turns[-1].text, is_closing=True)
            if customer_turns
            else "neutral"
        )
        emotion_arc = f"{opening_sentiment} -> {closing_sentiment}"

        urgency_detected = bool(_URGENCY_RE.search(customer_text))
        repeat_contact_detected = bool(_REPEAT_CONTACT_RE.search(customer_text))
        jargon_count = len(_JARGON_RE.findall(agent_text))
        entities = _extract_entities(dialog)

        dialogue_claims_resolved = bool(_CLAIMS_RESOLVED_RE.search(agent_text))
        customer_confirms_issue_persists = bool(_ISSUE_PERSISTS_RE.search(customer_text))

        dialogue_profile = DialogueProfile(
            turn_count=len(dialog.turns),
            agent_turns=len(agent_turns),
            customer_turns=len(customer_turns),
            agent_word_count=agent_word_count,
            customer_word_count=customer_word_count,
            talk_ratio_agent=talk_ratio_agent,
            avg_agent_sentence_words=avg_agent_sentence_words,
            opening_sentiment=opening_sentiment,
            closing_sentiment=closing_sentiment,
            emotion_arc=emotion_arc,
            urgency_detected=urgency_detected,
            repeat_contact_detected=repeat_contact_detected,
            jargon_count=jargon_count,
            entities=entities,
            dialogue_claims_resolved=dialogue_claims_resolved,
            customer_confirms_issue_persists=customer_confirms_issue_persists,
        )

        risk_signals = _detect_risk_signals(
            dialog,
            urgency_detected=urgency_detected,
            repeat_contact_detected=repeat_contact_detected,
            jargon_count=jargon_count,
        )
        prompt_context = _build_prompt_context(profile, dialogue_profile, risk_signals)

        return ResearchDossier(
            journey_id=dialog.dialog_id,
            journey_name=journey_name,
            journey_l3=journey_l3,
            journey_l4=journey_l4,
            profile=profile,
            rubric_name=rubric_name,
            dialogue_profile=dialogue_profile,
            risk_signals=risk_signals,
            prompt_context=prompt_context,
        )

    def research_batch(
        self,
        dialogs: Sequence[Dialog],
        *,
        journey_names: Sequence[str] | None = None,
        journey_l3s: Sequence[str] | None = None,
        journey_l4s: Sequence[str] | None = None,
    ) -> list[ResearchDossier]:
        """Build ResearchDossiers for a batch of dialogs."""
        dossiers: list[ResearchDossier] = []
        for idx, dialog in enumerate(dialogs):
            j_name = journey_names[idx] if journey_names is not None and idx < len(journey_names) else ""
            j_l3 = journey_l3s[idx] if journey_l3s is not None and idx < len(journey_l3s) else ""
            j_l4 = journey_l4s[idx] if journey_l4s is not None and idx < len(journey_l4s) else ""
            dossiers.append(
                self.research(
                    dialog,
                    journey_name=j_name,
                    journey_l3=j_l3,
                    journey_l4=j_l4,
                )
            )
        return dossiers
