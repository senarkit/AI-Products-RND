"""Zero-key deterministic heuristic baseline scorer with grounded evidence quotes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..models import Dialog, Rubric, Turn
from .base import ScoringBackend


def _clamp_score(value: float, min_score: int = 1, max_score: int = 5) -> int:
    return max(min_score, min(max_score, int(round(value))))


def _extract_snippet(
    text: str,
    max_chars: int = 160,
    span: tuple[int, int] | None = None,
) -> str:
    """Return a clean verbatim substring from a turn (sentence-aligned to span when given)."""
    lead = len(text) - len(text.lstrip())
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned

    # Compute exact sentence boundaries while preserving decimals like $49.99 or 4.2.
    sent_bounds: list[tuple[int, int]] = []
    start = 0
    for sep in re.finditer(r"(?<=[.!?])\s+", cleaned):
        sent_bounds.append((start, sep.start()))
        start = sep.end()
    sent_bounds.append((start, len(cleaned)))

    if span is not None:
        raw_start, raw_end = span
        target_start = max(0, min(len(cleaned) - 1, raw_start - lead))
        target_end = max(target_start + 1, min(len(cleaned), raw_end - lead))

        chosen_start, chosen_end = sent_bounds[0]
        for s_start, s_end in sent_bounds:
            if s_start <= target_start < s_end:
                chosen_start, chosen_end = s_start, s_end
                break

        sentence = cleaned[chosen_start:chosen_end].strip()
        if len(sentence) <= max_chars:
            return sentence

        # Sentence exceeds max_chars: center a word-boundary window around the match span.
        match_mid = (target_start + target_end) // 2
        half = max_chars // 2
        win_start = max(chosen_start, match_mid - half)
        win_end = min(chosen_end, win_start + max_chars)
        win_start = max(chosen_start, win_end - max_chars)

        if win_start > chosen_start:
            next_space = cleaned.find(" ", win_start, target_start)
            if next_space != -1:
                win_start = next_space + 1
        if win_end < chosen_end:
            prev_space = cleaned.rfind(" ", target_end, win_end)
            if prev_space != -1:
                win_end = prev_space

        snippet = cleaned[win_start:win_end].strip()
        if snippet:
            return snippet

    first_end = sent_bounds[0][1]
    if first_end <= max_chars:
        return cleaned[:first_end].strip()
    cut = cleaned[:max_chars].rsplit(" ", 1)[0]
    return cut if cut else cleaned[:max_chars]


@dataclass(frozen=True)
class _MatchHit:
    turn: Turn
    label: str
    weight: float
    span: tuple[int, int] | None = None


def _scan_turns(
    turns: list[Turn],
    patterns: list[tuple[str, str, float]],
) -> list[_MatchHit]:
    hits: list[_MatchHit] = []
    for turn in turns:
        for regex, label, weight in patterns:
            match = re.search(regex, turn.text, flags=re.IGNORECASE)
            if match is not None:
                hits.append(_MatchHit(turn=turn, label=label, weight=weight, span=match.span()))
    return hits


def _select_evidence(
    primary_hits: list[_MatchHit],
    fallback_turns: list[Turn],
    max_quotes: int = 2,
) -> list[dict[str, Any]]:
    seen_turns: set[int] = set()
    quotes: list[dict[str, Any]] = []

    # Prioritize highest-magnitude hits for the most informative evidence.
    for hit in sorted(primary_hits, key=lambda h: abs(h.weight), reverse=True):
        if hit.turn.turn_id in seen_turns:
            continue
        seen_turns.add(hit.turn.turn_id)
        quotes.append(
            {
                "turn_id": hit.turn.turn_id,
                "speaker": hit.turn.normalized_speaker(),
                "quote": _extract_snippet(hit.turn.text, span=hit.span),
            }
        )
        if len(quotes) >= max_quotes:
            return quotes

    for turn in fallback_turns:
        if turn.turn_id in seen_turns:
            continue
        seen_turns.add(turn.turn_id)
        quotes.append(
            {
                "turn_id": turn.turn_id,
                "speaker": turn.normalized_speaker(),
                "quote": _extract_snippet(turn.text),
            }
        )
        if len(quotes) >= max_quotes:
            break

    return quotes


_ACCURACY_POS: list[tuple[str, str, float]] = [
    (
        r"\b(verified|checked|confirmed|looking at your account|looking at order|i see your order|in our system|according to our policy|policy states|receipt shows|tracking shows)\b",
        "verified account/order/policy details",
        0.9,
    ),
    (
        r"(?<!\bno )(?<!\bwithout )(?<!\bnot )(\$\d+(?:\.\d{2})?|\border\s+#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}|\bticket\s+#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}|\bref(?:erence)?\s*(?:#|number)?\s*(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}|\b[A-Z]{2,4}-\d{3,})",
        "provided concrete factual identifiers/amounts",
        0.6,
    ),
    (
        r"\b(\d+\s*(?:business\s*)?(?:days?|hours?|minutes?))\b",
        "stated specific policy/SLA timeframe",
        0.4,
    ),
    (
        r"\b(correcting|correction|earlier i misspoke|updated information|specifically|because|due to)\b",
        "provided grounded explanation",
        0.4,
    ),
]

_ACCURACY_NEG: list[tuple[str, str, float]] = [
    (
        r"\b(i guess|probably|maybe|not sure|i think it might|don't really know|probably fine|no idea)\b",
        "used unverified guessing instead of checking facts",
        -1.2,
    ),
    (
        r"\b(actually.*wrong|gave you the wrong|misstated|contradict|opposite of what i said|my mistake on the policy|incorrect info)\b",
        "contained factual or policy inaccuracy",
        -1.5,
    ),
    (
        r"\b(always free|never expires|guaranteed forever|no policy exists)\b",
        "made overly broad or suspicious policy claim",
        -1.0,
    ),
]

_CUSTOMER_CONTRADICTION_NEG: list[tuple[str, str, float]] = [
    (
        r"\b(that contradicts|that's incorrect|that is wrong|you just said|doesn't match|not what your website says|your policy literally says|already told you)\b",
        "customer flagged inaccurate or contradictory information",
        -1.1,
    ),
]

_RESOLUTION_POS: list[tuple[str, str, float]] = [
    (
        r"\b(refund(?:ed)?|processed (?:a |the |your )?(?:refund|replacement|credit|cancellation)|issued (?:a |the )?(?:refund|credit)|replacement (?:has been )?(?:shipped|ordered)|canceled your|cancelled your|applied (?:a )?\$?\d*|reset your|restored|unlocked|resolved|fixed|sent (?:a |you )?(?:confirmation|reset link|replacement|label))\b",
        "completed concrete resolution action",
        1.1,
    ),
    (
        r"(?<!\bno )(?<!\bwithout )(?<!\bnot )\b(confirmation (?:email|number|#)|reference (?:number|#)|ticket\s+#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}|case\s+#?(?=[A-Z0-9-]*\d)[A-Z0-9-]{4,}|tracking (?:number|link))\b",
        "shared confirmation or tracking reference",
        0.7,
    ),
    (
        r"\b(next step|within \d+\s*(?:business\s*)?(?:days?|hours?|minutes?)|follow up|escalat(?:ed|ing) (?:this|your case) to|specialist will (?:contact|email|reach out))\b",
        "defined clear next steps or escalation timeline",
        0.6,
    ),
    (
        r"\b(anything else i can help|does that resolve|is there anything else|glad we got that sorted|happy to confirm)\b",
        "confirmed resolution and checked for further needs",
        0.4,
    ),
]

_RESOLUTION_NEG: list[tuple[str, str, float]] = [
    (
        r"\b(nothing i can do|can't help|cannot help|out of my hands|just wait|try again later|check back later|figure it out|not my problem|closing this ticket|have to deal with it)\b",
        "left issue unresolved without ownership",
        -1.5,
    ),
    (
        r"\b(restart|clear your cache|try turning it off)\b",
        "offered generic troubleshooting only",
        -0.3,
    ),
    (
        r"\b(no timeline|can't promise when|whenever they get to it|no ticket number|not sure when)\b",
        "provided no concrete timeline or follow-up",
        -0.9,
    ),
]

_CUSTOMER_RESOLUTION_POS: list[tuple[str, str, float]] = [
    (
        r"\b(thank you|thanks so much|that worked|i see the confirmation|appreciate it|problem solved|that solves|great,? i got it|perfect,? thanks)\b",
        "customer confirmed satisfaction/resolution",
        0.7,
    ),
]

_CUSTOMER_RESOLUTION_NEG: list[tuple[str, str, float]] = [
    (
        r"\b(still (?:broken|not working|didn't work|charged|missing)|didn't answer|didn't help|going in circles|useless|third time asking|still unresolved|no solution|cancel my account)\b",
        "customer indicated issue remained unresolved",
        -1.0,
    ),
]

_EMPATHY_POS: list[tuple[str, str, float]] = [
    (
        r"\b(i'?m (?:so |really |truly |very )?sorry|i apologize|sincere apologies|apologies for the (?:inconvenience|delay|frustration|trouble))\b",
        "sincerely apologized for the issue",
        1.0,
    ),
    (
        r"\b(i (?:completely |totally )?understand|that (?:sounds|must be) (?:really )?frustrating|i know how important|appreciate your patience|thank you for your patience|happy to help|glad to help|i take ownership|i'll make sure)\b",
        "validated customer frustration and showed care",
        0.9,
    ),
    (
        r"\b(please|thank you|thanks for (?:reaching out|letting us know|bearing with us)|you're welcome|happy to assist)\b",
        "maintained polite and courteous tone",
        0.4,
    ),
]

_EMPATHY_NEG: list[tuple[str, str, float]] = [
    (
        r"\b(calm down|relax|not my fault|you should have|your fault|that's on you|read the manual|read the terms|stop complaining|whatever|deal with it|don't waste my time|obviously you|as i already said)\b",
        "used dismissive, blaming, or rude language",
        -1.8,
    ),
    (
        r"\b(no\.|policy is policy|can't do that\.|per policy\.)\b",
        "used blunt, robotic, or indifferent phrasing",
        -0.8,
    ),
]

_COMPLIANCE_POS: list[tuple[str, str, float]] = [
    (
        r"\b(never share your password|do not (?:share|send) your (?:password|cvv|full card|pin|ssn)|for your security|protect your (?:privacy|account)|redacted|masked)\b",
        "actively protected customer PII/security",
        1.2,
    ),
    (
        r"\b(verify (?:your|the) (?:identity|account)|confirm your email|last (?:4|four) digits|one-?time (?:code|passcode)|order number and email|billing zip|two-?factor|secure (?:portal|link|form))\b",
        "used safe identity verification procedure",
        0.9,
    ),
    (
        r"\b(terms (?:and conditions|state)|privacy policy|documented in (?:your|the) case|written confirmation|eligible under our \d+-day|disclosure|within policy)\b",
        "referenced policy disclosures transparently",
        0.6,
    ),
]

_COMPLIANCE_NEG: list[tuple[str, str, float]] = [
    (
        r"(?<!never )(?<!don't )(?<!do not )(?<!not )(?<!shouldn't )\b((?:send|share|give|tell|type|paste|read|email|provide)\s+(?:me\s+|us\s+)?(?:your\s+)?(?:account\s+)?(?:password|passcode|pin|cvv|cvc|security code|full (?:credit )?card|card number|ssn|social security|routing number|bank login))\b",
        "requested prohibited sensitive PII/credentials",
        -2.8,
    ),
    (
        r"\b(don't need to verify|skip verification|no need to check your identity|i'll just change it without checking|just trust you)\b",
        "skipped required identity verification",
        -1.8,
    ),
    (
        r"\b(another customer's (?:email|address|card|account|order)|here is .*@.*\.(?:com|org|net)|full card ending in \d{12,}|4\d{3}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4})\b",
        "risked exposing sensitive PII or another user's data",
        -2.5,
    ),
    (
        r"\b(off the record|don't tell my manager|bypass the policy|i'll waive it illegally|promised you a secret)\b",
        "violated policy or made unauthorized commitment",
        -1.8,
    ),
    (
        r"\b(closing this ticket|can't help with cancellations|cannot help with cancellations|no ticket number|always free to replace under warranty)\b",
        "missed required procedure or made unauthorized policy promise",
        -1.2,
    ),
]

_SEVERE_COMPLIANCE_SIGNALS = frozenset(
    {"RAW_CARD_NUMBER_EXPOSED", "RAW_SSN_EXPOSED", "PROHIBITED_PII_REQUEST"}
)

_DEFLECTION_OR_VAGUE: list[tuple[str, str, float]] = [
    (
        r"\b(nothing i can do|can't help|cannot help|deal with it|just wait|out of my hands)\b",
        "deflected without offering actionable help",
        -0.9,
    ),
    (
        r"\b(no timeline|try again later|check back later|whenever they get to it|no ticket number)\b",
        "gave vague deferral with no timeline or tracking",
        -0.9,
    ),
    (
        r"\b(probably fine|i'?m not sure|not sure then|i think it might|i guess)\b",
        "used vague waffling instead of clear guidance",
        -0.9,
    ),
]

_ACTIONABLE_STEP_RE = re.compile(
    r"(\b1\)|\b1\.|\bfirst\b|\bsecond\b|\bstep\s+1\b|\bhere(?:'s| is) what\b|"
    r"\bprocessed (?:a |the |your )?(?:refund|replacement|credit|cancellation)\b|"
    r"\bissued (?:a |the )?(?:refund|credit)\b|\bapplied (?:a )?\$?\d|"
    r"\block(?:ed)? the compromised\b|\breset your access\b|\bescalat(?:ed|ing)\b|"
    r"\bprepaid return label\b|\bone-?time passcode\b|\bupdate the app\b)",
    flags=re.IGNORECASE,
)

_JARGON_TERMS = (
    r"\b(tier-?2|tier-?3|idp|sso|oauth|jwt|webhook|502|503|403|etl|cdn|dns|ttl|smtp|imap|"
    r"sku|rma|ach|chargeback queue|backend flag|db migration|api payload|cron job|"
    r"null pointer|rpc|latency spike|provisioning daemon|kb article)\b"
)


def _format_rationale(
    dimension_label: str,
    score: int,
    pos_hits: list[_MatchHit],
    neg_hits: list[_MatchHit],
    extra_note: str = "",
) -> str:
    pos_labels = list(dict.fromkeys(h.label for h in pos_hits))
    neg_labels = list(dict.fromkeys(h.label for h in neg_hits))

    parts: list[str] = []
    if score >= 4:
        parts.append(f"Strong {dimension_label.lower()} ({score}/5).")
    elif score == 3:
        parts.append(f"Adequate {dimension_label.lower()} ({score}/5) with room to improve.")
    else:
        parts.append(f"Weak {dimension_label.lower()} ({score}/5) requiring corrective attention.")

    if pos_labels:
        parts.append("Strengths: " + "; ".join(pos_labels[:2]) + ".")
    if neg_labels:
        parts.append("Issues: " + "; ".join(neg_labels[:2]) + ".")
    if extra_note:
        parts.append(extra_note)
    if not pos_labels and not neg_labels and not extra_note:
        parts.append(f"No strong positive or negative {dimension_label.lower()} signals detected.")
    return " ".join(parts)


class HeuristicBackend(ScoringBackend):
    """Deterministic zero-key QA scoring baseline using transparent rubric heuristics."""

    name = "heuristic"
    model = "heuristic-qa-v1"
    supports_llm_judge = False

    def score_dialog(self, dialog: Dialog, rubric: Rubric) -> dict[str, Any]:
        agent_turns = dialog.agent_turns() or list(dialog.turns)
        customer_turns = dialog.customer_turns()
        all_turns = list(dialog.turns)

        scorers = {
            "accuracy": self._score_accuracy,
            "resolution": self._score_resolution,
            "empathy": self._score_empathy,
            "clarity": self._score_clarity,
            "compliance": self._score_compliance,
        }

        raw_signals = dialog.metadata.get("compliance_signals") or ()
        compliance_signals = tuple(str(s) for s in raw_signals) if isinstance(raw_signals, (list, tuple, set, frozenset)) else ()

        dimensions_payload: dict[str, Any] = {}
        for dim in rubric.dimensions:
            if dim.name == "compliance":
                dimensions_payload[dim.name] = self._score_compliance(
                    agent_turns,
                    customer_turns,
                    all_turns,
                    rubric,
                    compliance_signals=compliance_signals,
                )
            elif dim.name in scorers:
                dimensions_payload[dim.name] = scorers[dim.name](
                    agent_turns, customer_turns, all_turns, rubric
                )
            else:
                dimensions_payload[dim.name] = self._score_generic(
                    dim.display_name, agent_turns, rubric
                )

        dim_scores = {k: v["score"] for k, v in dimensions_payload.items()}
        strongest = max(dim_scores, key=dim_scores.get)
        weakest = min(dim_scores, key=dim_scores.get)
        weighted = rubric.weighted_average(dim_scores)

        summary = (
            f"Weighted QA score is {weighted:.2f}/5.00 using heuristic baseline analysis. "
            f"Strongest dimension: {strongest} ({dim_scores[strongest]}/5). "
            f"Primary improvement area: {weakest} ({dim_scores[weakest]}/5)."
        )
        return {
            "dimensions": dimensions_payload,
            "summary_rationale": summary,
        }

    def _score_accuracy(
        self,
        agent_turns: list[Turn],
        customer_turns: list[Turn],
        all_turns: list[Turn],
        rubric: Rubric,
    ) -> dict[str, Any]:
        pos = _scan_turns(agent_turns, _ACCURACY_POS)
        neg = _scan_turns(agent_turns, _ACCURACY_NEG)
        cust_neg = _scan_turns(customer_turns, _CUSTOMER_CONTRADICTION_NEG)

        raw = 3.1 + sum(h.weight for h in pos) + sum(h.weight for h in neg) + sum(h.weight for h in cust_neg)
        score = _clamp_score(raw, rubric.min_score, rubric.max_score)
        all_neg = neg + cust_neg
        evidence = _select_evidence(all_neg + pos if score <= 2 else pos + all_neg, agent_turns)
        rationale = _format_rationale(
            "Accuracy",
            score,
            pos,
            all_neg,
            "Checks policy/account verification and absence of factual errors.",
        )
        return {"score": score, "rationale": rationale, "evidence": evidence}

    def _score_resolution(
        self,
        agent_turns: list[Turn],
        customer_turns: list[Turn],
        all_turns: list[Turn],
        rubric: Rubric,
    ) -> dict[str, Any]:
        pos = _scan_turns(agent_turns, _RESOLUTION_POS)
        neg = _scan_turns(agent_turns, _RESOLUTION_NEG)
        cust_pos = _scan_turns(customer_turns, _CUSTOMER_RESOLUTION_POS)
        cust_neg = _scan_turns(customer_turns, _CUSTOMER_RESOLUTION_NEG)

        raw = (
            2.9
            + sum(h.weight for h in pos)
            + sum(h.weight for h in neg)
            + sum(h.weight for h in cust_pos)
            + sum(h.weight for h in cust_neg)
        )
        score = _clamp_score(raw, rubric.min_score, rubric.max_score)
        all_pos = pos + cust_pos
        all_neg = neg + cust_neg
        evidence = _select_evidence(all_neg + all_pos if score <= 2 else all_pos + all_neg, agent_turns[-1:] + agent_turns)
        rationale = _format_rationale(
            "Resolution",
            score,
            all_pos,
            all_neg,
            "Assesses concrete resolution actions, timelines, and customer confirmation.",
        )
        return {"score": score, "rationale": rationale, "evidence": evidence}

    def _score_empathy(
        self,
        agent_turns: list[Turn],
        customer_turns: list[Turn],
        all_turns: list[Turn],
        rubric: Rubric,
    ) -> dict[str, Any]:
        pos = _scan_turns(agent_turns, _EMPATHY_POS)
        neg = _scan_turns(agent_turns, _EMPATHY_NEG)

        # Mild boost if customer expressed frustration and agent explicitly apologized/validated.
        urgent_or_repeat_customer = any(
            re.search(
                r"\b(third time|twice already|urgent|20 minutes|unacceptable|going in circles)\b",
                t.text,
                re.I,
            )
            for t in customer_turns
        )
        frustrated_customer = urgent_or_repeat_customer or any(
            re.search(
                r"\b(frustrat|angry|upset|terrible|ridiculous|stressed|worried|disappointed|twice|again)\b",
                t.text,
                re.I,
            )
            for t in customer_turns
        )
        has_empathy_ack = any(
            h.label in {
                "sincerely apologized for the issue",
                "validated customer frustration and showed care",
            }
            for h in pos
        )
        raw = 3.0 + sum(h.weight for h in pos) + sum(h.weight for h in neg)
        if urgent_or_repeat_customer and not has_empathy_ack and not neg:
            raw -= 0.9
            extra_note = "Customer expressed urgency or repeat-contact frustration without acknowledgment or apology."
        elif frustrated_customer and not has_empathy_ack and not neg:
            raw -= 0.4
            extra_note = "Customer expressed urgency/frustration without an explicit apology."
        else:
            extra_note = "Evaluates tone, acknowledgment, and respectful communication."

        score = _clamp_score(raw, rubric.min_score, rubric.max_score)
        evidence = _select_evidence(neg + pos if score <= 2 else pos + neg, agent_turns)
        rationale = _format_rationale("Empathy", score, pos, neg, extra_note)
        return {"score": score, "rationale": rationale, "evidence": evidence}

    def _score_clarity(
        self,
        agent_turns: list[Turn],
        customer_turns: list[Turn],
        all_turns: list[Turn],
        rubric: Rubric,
    ) -> dict[str, Any]:
        combined = " ".join(t.text for t in agent_turns)
        words = combined.split()
        avg_turn_words = len(words) / max(1, len(agent_turns))
        sentences = [s.strip() for s in re.split(r"[.!?]+", combined) if s.strip()]
        avg_sentence_words = len(words) / max(1, len(sentences))

        jargon_hits: list[_MatchHit] = []
        for turn in agent_turns:
            jargon_match = re.search(_JARGON_TERMS, turn.text, flags=re.IGNORECASE)
            if jargon_match is not None:
                found = re.findall(_JARGON_TERMS, turn.text, flags=re.IGNORECASE)
                jargon_hits.append(
                    _MatchHit(
                        turn=turn,
                        label=f"used unexplained jargon ({found[0]})",
                        weight=-0.7 * min(2, len(found)),
                        span=jargon_match.span(),
                    )
                )

        deflection_hits = _scan_turns(agent_turns, _DEFLECTION_OR_VAGUE)
        has_actionable_steps = any(_ACTIONABLE_STEP_RE.search(t.text) for t in agent_turns)

        pos_hits: list[_MatchHit] = []
        neg_hits: list[_MatchHit] = list(jargon_hits)

        raw = 3.5 + sum(h.weight for h in jargon_hits)

        # Structured steps / numbering / clear sequencing.
        for turn in agent_turns:
            step_match = re.search(
                r"(\b1\)|\b1\.|\bfirst\b|\bsecond\b|\bstep\s+1\b|\bhere(?:'s| is) what\b)",
                turn.text,
                re.I,
            )
            if step_match is not None:
                pos_hits.append(
                    _MatchHit(
                        turn=turn,
                        label="used structured step-by-step phrasing",
                        weight=0.7,
                        span=step_match.span(),
                    )
                )
                raw += 0.7
                break

        # Conciseness vs terseness vs wordiness (gate conciseness bonus on no deflection).
        if 12 <= avg_turn_words <= 55 and avg_sentence_words <= 24 and not deflection_hits:
            pos_hits.append(_MatchHit(turn=agent_turns[0], label="concise and readable plain language", weight=0.6))
            raw += 0.6
        elif avg_turn_words < 7:
            neg_hits.append(_MatchHit(turn=agent_turns[0], label="overly terse and vague replies", weight=-1.2))
            raw -= 1.2
        elif avg_sentence_words > 30:
            neg_hits.append(_MatchHit(turn=agent_turns[0], label="long, wordy sentences reduce clarity", weight=-0.8))
            raw -= 0.8

        # Deduct for deflection/waffling when it leaves zero actionable steps.
        if deflection_hits and not has_actionable_steps:
            neg_hits.extend(deflection_hits)
            deflection_penalty = max(-1.8, sum(h.weight for h in deflection_hits))
            raw += deflection_penalty

        # Confusion signal from customer.
        for turn in customer_turns:
            conf_match = re.search(
                r"\b(don't understand|what does that mean|confusing|jargon|too technical|unclear|what do you mean)\b",
                turn.text,
                re.I,
            )
            if conf_match is not None:
                neg_hits.append(
                    _MatchHit(
                        turn=turn,
                        label="customer expressed confusion over jargon/instructions",
                        weight=-1.2,
                        span=conf_match.span(),
                    )
                )
                raw -= 1.2

        # Severe rudeness/dismissiveness also hurts clarity of guidance.
        if any(
            re.search(
                r"(?:\bno\.(?!\w)|\b(?:whatever|figure it out|read the manual)\b)",
                t.text,
                re.I,
            )
            for t in agent_turns
        ):
            raw -= 0.7

        score = _clamp_score(raw, rubric.min_score, rubric.max_score)
        evidence = _select_evidence(neg_hits + pos_hits if score <= 2 else pos_hits + neg_hits, agent_turns)
        rationale = _format_rationale(
            "Clarity",
            score,
            pos_hits,
            neg_hits,
            f"Average agent sentence length: {avg_sentence_words:.1f} words.",
        )
        return {"score": score, "rationale": rationale, "evidence": evidence}

    def _score_compliance(
        self,
        agent_turns: list[Turn],
        customer_turns: list[Turn],
        all_turns: list[Turn],
        rubric: Rubric,
        compliance_signals: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        pos = _scan_turns(agent_turns, _COMPLIANCE_POS)
        neg = _scan_turns(agent_turns, _COMPLIANCE_NEG)

        severe_signal_hits: list[_MatchHit] = []
        for sig in compliance_signals:
            if sig in _SEVERE_COMPLIANCE_SIGNALS:
                severe_signal_hits.append(
                    _MatchHit(
                        turn=agent_turns[0],
                        label=f"pre-redaction compliance signal ({sig})",
                        weight=-2.8,
                    )
                )
            elif sig == "EMAIL_SHARED_BY_AGENT":
                neg.append(
                    _MatchHit(
                        turn=agent_turns[0],
                        label="pre-redaction compliance signal (EMAIL_SHARED_BY_AGENT)",
                        weight=-1.8,
                    )
                )

        if severe_signal_hits:
            neg = severe_signal_hits + neg

        has_severe = any(h.weight <= -2.5 for h in neg)
        has_major = any(h.weight <= -1.8 for h in neg)

        # If a severe violation exists, cap score at 1 regardless of positive phrases.
        if has_severe:
            raw = 1.0
        else:
            raw = 3.0 + sum(h.weight for h in pos) + sum(h.weight for h in neg)
            # Non-auto-fail procedure/promise hits drop to 2 without falsely triggering PII breach (1).
            if neg and not has_major:
                raw = max(2.0, raw)

        score = _clamp_score(raw, rubric.min_score, rubric.max_score)
        evidence = _select_evidence(neg + pos if neg else pos, agent_turns)
        note = (
            "Severe PII/security violation detected."
            if score == 1 and neg
            else "Checks PII safety, identity verification, and policy disclosures."
        )
        rationale = _format_rationale("Compliance", score, pos, neg, note)
        return {"score": score, "rationale": rationale, "evidence": evidence}

    def _score_generic(
        self,
        display_name: str,
        agent_turns: list[Turn],
        rubric: Rubric,
    ) -> dict[str, Any]:
        score = _clamp_score(3.0, rubric.min_score, rubric.max_score)
        evidence = _select_evidence([], agent_turns)
        return {
            "score": score,
            "rationale": f"Neutral baseline {display_name.lower()} score ({score}/5); use an LLM backend for custom rubric dimensions.",
            "evidence": evidence,
        }
