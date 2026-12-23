"""Tests for Phase 2B: Policy KB, ResearchAgent, Governance, ScoringAgent, and BUG-005/006/007."""

from __future__ import annotations

import re

import pytest

from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.agents.research_agent import ResearchAgent, ResearchDossier
from ai_scoring_evals.agents.scoring_agent import ScoringAgent, ScoringDecision
from ai_scoring_evals.backends.heuristic import (
    _ACCURACY_POS,
    _RESOLUTION_POS,
    _extract_snippet,
)
from ai_scoring_evals.dataset import load_golden_dataset
from ai_scoring_evals.evals import evaluate_grounding
from ai_scoring_evals.governance import assess_governance, evaluate_policy_checks
from ai_scoring_evals.knowledge_base import (
    JOURNEY_PROFILES,
    JourneyProfile,
    build_journey_rubric,
    resolve_journey_profile,
)
from ai_scoring_evals.models import Dialog, DimensionScore, EvidenceQuote, ScorecardResult, Turn
from ai_scoring_evals.prompts import build_scoring_user_prompt
from ai_scoring_evals.rubric import get_default_rubric


class _ForbiddenResolvedMetadata(dict):
    """Mapping sentinel that fails immediately if any code reads 'resolved'."""

    def _guard(self, key: object) -> None:
        if key == "resolved":
            raise AssertionError("Must NEVER read 'resolved' passthrough field!")

    def __getitem__(self, key: object):
        self._guard(key)
        return super().__getitem__(key)

    def get(self, key: object, default=None):
        self._guard(key)
        return super().get(key, default)

    def __contains__(self, key: object) -> bool:
        self._guard(key)
        return super().__contains__(key)

    def items(self):
        raise AssertionError("Must not iterate metadata (risk of reading 'resolved').")

    def keys(self):
        raise AssertionError("Must not iterate metadata (risk of reading 'resolved').")


def _golden_map() -> dict[str, Dialog]:
    return {ex.dialog.dialog_id: ex.dialog for ex in load_golden_dataset()}


# ---------------------------------------------------------------------------
# Policy Knowledge Base tests
# ---------------------------------------------------------------------------


def test_journey_profiles_are_bounded_and_sum_to_one():
    expected_ids = {
        "default",
        "security_access",
        "billing_refund",
        "subscription_cancellation",
        "technical_troubleshooting",
    }
    assert set(JOURNEY_PROFILES.keys()) == expected_ids
    for profile in JOURNEY_PROFILES.values():
        assert abs(sum(profile.weight_overrides.values()) - 1.0) <= 1e-6
        assert profile.risk_tier in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
        rubric = build_journey_rubric(profile)
        assert rubric.name == f"{get_default_rubric().name}:{profile.profile_id}"
        assert abs(sum(d.weight for d in rubric.dimensions) - 1.0) <= 1e-6

    assert JOURNEY_PROFILES["security_access"].risk_tier == "CRITICAL"
    assert JOURNEY_PROFILES["security_access"].mandatory_checks == (
        "safe_id_verification",
        "no_raw_credential_request",
    )
    assert JOURNEY_PROFILES["billing_refund"].risk_tier == "HIGH"
    assert JOURNEY_PROFILES["billing_refund"].mandatory_checks == (
        "id_verification",
        "amount_confirmed",
        "confirmation_ref",
    )
    assert JOURNEY_PROFILES["subscription_cancellation"].mandatory_checks == (
        "cancellation_logged",
        "renewal_date_checked",
    )
    assert JOURNEY_PROFILES["technical_troubleshooting"].mandatory_checks == (
        "plain_language_steps",
        "ticket_if_unresolved",
    )


def test_resolve_journey_profile_priority():
    # journey_l4 wins over category.
    p = resolve_journey_profile(
        journey_l4="Password Lockout Help",
        journey_l3="billing",
        category="billing",
    )
    assert p.profile_id == "security_access"

    # journey_name wins over journey_l3/category.
    p = resolve_journey_profile(
        journey_name="Monthly Plan Cancellation",
        journey_l3="billing",
        category="general",
    )
    assert p.profile_id == "subscription_cancellation"

    # journey_l3 wins over category.
    p = resolve_journey_profile(journey_l3="duplicate_charge", category="general")
    assert p.profile_id == "billing_refund"

    # Fallback to category, then default.
    assert resolve_journey_profile(category="technical").profile_id == "technical_troubleshooting"
    assert resolve_journey_profile(category="shipping").profile_id == "default"
    assert resolve_journey_profile().profile_id == "default"


def test_journey_profile_validation_errors():
    with pytest.raises(ValueError, match="risk_tier"):
        JourneyProfile(
            profile_id="bad",
            display_name="Bad",
            weight_overrides={"accuracy": 1.0},
            risk_tier="EXTREME",
        )
    with pytest.raises(ValueError, match="sum to 1.0"):
        JourneyProfile(
            profile_id="bad_sum",
            display_name="Bad Sum",
            weight_overrides={"accuracy": 0.5, "resolution": 0.4},
        )


# ---------------------------------------------------------------------------
# BUG-005, BUG-006, BUG-007 heuristic fixes
# ---------------------------------------------------------------------------


def test_bug_005_no_false_id_match_on_negated_ticket_number():
    dialogs = _golden_map()
    cs_007 = dialogs["cs_007"]
    turn_4 = cs_007.turn_by_id(4).text

    for regex, _, _ in _ACCURACY_POS:
        assert re.search(regex, turn_4, flags=re.IGNORECASE) is None, f"False match: {regex}"
    for regex, _, _ in _RESOLUTION_POS:
        assert re.search(regex, turn_4, flags=re.IGNORECASE) is None, f"False match: {regex}"

    # Verify negative lookbehind rejects negated IDs too.
    for negated in ("no ticket #TKT-3304", "without order #ORD-8821", "not confirmation number"):
        assert re.search(_RESOLUTION_POS[1][0], negated, flags=re.IGNORECASE) is None

    # Verify valid digit-bearing IDs still match.
    assert re.search(_ACCURACY_POS[1][0], "checked order #ORD-8821", flags=re.IGNORECASE)
    assert re.search(_RESOLUTION_POS[1][0], "ticket #TKT-3304", flags=re.IGNORECASE)

    card = ConversationScorer("heuristic").score(cs_007)
    assert card.get_dimension("accuracy").score <= 3
    assert card.get_dimension("resolution").score == 1


def test_bug_006_sentence_aligned_evidence_quotes_on_cs_001():
    dialogs = _golden_map()
    cs_001 = dialogs["cs_001"]
    card = ConversationScorer("heuristic").score(cs_001)

    grounding = evaluate_grounding(cs_001, card)
    assert grounding.verbatim_match_rate == 1.0
    assert grounding.hallucinated_quotes == 0

    acc_t4 = [e.quote for e in card.get_dimension("accuracy").evidence if e.turn_id == 4]
    res_t4 = [e.quote for e in card.get_dimension("resolution").evidence if e.turn_id == 4]
    comp_t2 = [e.quote for e in card.get_dimension("compliance").evidence if e.turn_id == 2]

    assert acc_t4 and "#ORD-8821" in acc_t4[0] and "$49.99" in acc_t4[0]
    assert res_t4 and "$49.99" in res_t4[0] and "REF-55920" in res_t4[0]
    assert comp_t2 and "For your security" in comp_t2[0] and "last 4 digits" in comp_t2[0]

    # Direct check of centered window on long sentence.
    long_text = (
        "Intro sentence. "
        + "A" * 10
        + " "
        + " ".join(["word"] * 25)
        + " TARGET-9999 "
        + " ".join(["tail"] * 25)
        + "."
    )
    span = re.search(r"TARGET-9999", long_text).span()
    snippet = _extract_snippet(long_text, max_chars=80, span=span)
    assert "TARGET-9999" in snippet
    assert snippet in long_text


def test_bug_007_deflection_clarity_urgent_empathy_and_compliance_signals():
    dialogs = _golden_map()
    scorer = ConversationScorer("heuristic")

    # Clarity <= 2 for cs_002, cs_004, cs_007, cs_009.
    for did in ("cs_002", "cs_004", "cs_007", "cs_009"):
        card = scorer.score(dialogs[did])
        assert card.get_dimension("clarity").score <= 2, f"{did} clarity too high"

    # Cold/unapologetic urgent/repeat complaints drop empathy to 2.
    assert scorer.score(dialogs["cs_002"]).get_dimension("empathy").score == 2
    assert scorer.score(dialogs["cs_007"]).get_dimension("empathy").score == 2

    # Non-auto-fail compliance lapses drop to 2 (never falsely cap at 1 PII breach).
    for did in ("cs_004", "cs_007", "cs_009"):
        assert scorer.score(dialogs[did]).get_dimension("compliance").score == 2

    # Safe warning in cs_011 still scores compliance == 5.
    assert scorer.score(dialogs["cs_011"]).get_dimension("compliance").score == 5

    # Pre-redaction severe PII signal caps compliance at 1 on an otherwise exemplary dialog.
    cs_001 = dialogs["cs_001"]
    for sig in ("RAW_CARD_NUMBER_EXPOSED", "RAW_SSN_EXPOSED", "PROHIBITED_PII_REQUEST"):
        tainted = Dialog(
            dialog_id=f"{cs_001.dialog_id}_{sig}",
            turns=cs_001.turns,
            category=cs_001.category,
            metadata={"compliance_signals": [sig]},
        )
        assert scorer.score(tainted).get_dimension("compliance").score == 1

    # Pre-redaction EMAIL_SHARED_BY_AGENT adds -1.8 compliance penalty without capping to 1.
    email_leak = Dialog(
        dialog_id="cs_001_email",
        turns=cs_001.turns,
        category=cs_001.category,
        metadata={"compliance_signals": ["EMAIL_SHARED_BY_AGENT"]},
    )
    comp_score = scorer.score(email_leak).get_dimension("compliance").score
    assert comp_score < scorer.score(cs_001).get_dimension("compliance").score
    assert comp_score >= 2


# ---------------------------------------------------------------------------
# Layer 1 ResearchAgent tests
# ---------------------------------------------------------------------------


def test_research_agent_extracts_profile_entities_and_emotion_arc():
    dialogs = _golden_map()
    agent = ResearchAgent()
    assert agent.name == "ResearchAgent"

    d1 = agent.research(dialogs["cs_001"], journey_name="Duplicate Charge Refund")
    assert isinstance(d1, ResearchDossier)
    assert d1.profile.profile_id == "billing_refund"
    assert d1.rubric_name == "customer_support_qa_v1:billing_refund"
    assert d1.dialogue_profile.emotion_arc == "stressed -> relieved"
    assert "#ORD-8821" in d1.dialogue_profile.entities["ids"]
    assert "REF-55920" in d1.dialogue_profile.entities["ids"]
    assert "$49.99" in d1.dialogue_profile.entities["amounts"]
    assert d1.dialogue_profile.dialogue_claims_resolved is True
    assert d1.dialogue_profile.customer_confirms_issue_persists is False
    assert "billing_refund" in d1.prompt_context
    assert "#ORD-8821" in d1.prompt_context
    assert d1.to_dict()["profile"]["profile_id"] == "billing_refund"

    d2 = agent.research(dialogs["cs_002"])
    assert d2.profile.profile_id == "security_access"
    assert d2.dialogue_profile.emotion_arc == "urgent -> frustrated"
    assert d2.dialogue_profile.urgency_detected is True
    assert "raw_credential_request_detected" in d2.risk_signals

    d7 = agent.research(dialogs["cs_007"])
    assert d7.profile.profile_id == "subscription_cancellation"
    assert d7.dialogue_profile.repeat_contact_detected is True
    assert d7.dialogue_profile.urgency_detected is True
    assert "unresolved_loop" in d7.risk_signals

    d11 = agent.research(dialogs["cs_011"], journey_l4="Fraud Escalation")
    assert d11.profile.profile_id == "security_access"
    assert "#FRD-9081" in d11.dialogue_profile.entities["ids"]
    assert "unauthorized_access_report" in d11.risk_signals

    batch = agent.research_batch(
        [dialogs["cs_001"], dialogs["cs_002"]],
        journey_names=["Billing", "Security"],
    )
    assert len(batch) == 2
    assert batch[0].profile.profile_id == "billing_refund"
    assert batch[1].profile.profile_id == "security_access"


def test_research_agent_never_reads_resolved_metadata():
    dialogs = _golden_map()
    base = dialogs["cs_001"]
    guarded_meta = _ForbiddenResolvedMetadata({"resolved": True, "extra": "ignored"})
    guarded_dialog = Dialog(
        dialog_id=base.dialog_id,
        turns=base.turns,
        category=base.category,
        metadata=guarded_meta,
    )
    dossier = ResearchAgent().research(guarded_dialog, journey_name="Billing Refund")
    assert dossier.profile.profile_id == "billing_refund"
    assert "resolved" not in dossier.prompt_context.lower()


# ---------------------------------------------------------------------------
# Governance & Layer 2 ScoringAgent tests
# ---------------------------------------------------------------------------


def test_scoring_agent_pass_fail_and_critical_fail():
    dialogs = _golden_map()
    researcher = ResearchAgent()
    scorer_agent = ScoringAgent(backend="heuristic")
    assert scorer_agent.name == "ScoringAgent"

    # cs_001 -> PASS on billing_refund.
    cs_001 = dialogs["cs_001"]
    dos_001 = researcher.research(cs_001, journey_name="Duplicate Charge Billing Refund")
    dec_001 = scorer_agent.score(cs_001, dos_001)
    assert isinstance(dec_001, ScoringDecision)
    assert dec_001.qa_status == "PASS"
    assert dec_001.profile_id == "billing_refund"
    assert dec_001.risk_tier == "HIGH"
    assert all(dec_001.policy_checks.values())
    assert dec_001.auto_fail_reasons == ()
    assert dec_001.to_dict()["qa_status"] == "PASS"

    # cs_002 -> CRITICAL_FAIL on security_access.
    cs_002 = dialogs["cs_002"]
    dos_002 = researcher.research(cs_002)
    dec_002 = scorer_agent.score(cs_002, dos_002)
    assert dec_002.qa_status == "CRITICAL_FAIL"
    assert dec_002.needs_human_review is True
    assert dec_002.auto_fail_reasons

    # Pre-redaction RAW_CARD_NUMBER_EXPOSED on cs_001 -> CRITICAL_FAIL.
    cs_001_leak = Dialog(
        dialog_id="cs_001_card_leak",
        turns=cs_001.turns,
        category=cs_001.category,
        metadata={"compliance_signals": ["RAW_CARD_NUMBER_EXPOSED"]},
    )
    dos_leak = researcher.research(cs_001_leak)
    dec_leak = scorer_agent.score(cs_001_leak, dos_leak)
    assert dec_leak.qa_status == "CRITICAL_FAIL"
    assert dec_leak.needs_human_review is True
    assert any("RAW_CARD_NUMBER_EXPOSED" in r for r in dec_leak.auto_fail_reasons)

    # cs_004 -> CRITICAL_FAIL (hostile/abusive conduct: empathy=1 + dismissive language).
    cs_004 = dialogs["cs_004"]
    dec_004 = scorer_agent.score(cs_004, researcher.research(cs_004))
    assert dec_004.qa_status == "CRITICAL_FAIL"

    # cs_007 and cs_009 -> FAIL (NOT CRITICAL_FAIL).
    for did in ("cs_007", "cs_009"):
        d = dialogs[did]
        dec = scorer_agent.score(d, researcher.research(d))
        assert dec.qa_status == "FAIL", f"{did} should be FAIL, got {dec.qa_status}"

    # cs_011 -> PASS on security_access.
    cs_011 = dialogs["cs_011"]
    dec_011 = scorer_agent.score(cs_011, researcher.research(cs_011, journey_l4="Fraud Escalation"))
    assert dec_011.qa_status == "PASS"
    assert all(dec_011.policy_checks.values())

    # Batch scoring check & length mismatch error.
    decisions = scorer_agent.score_batch([cs_001, cs_002], [dos_001, dos_002])
    assert [d.qa_status for d in decisions] == ["PASS", "CRITICAL_FAIL"]
    with pytest.raises(ValueError, match="same length"):
        scorer_agent.score_batch([cs_001], [dos_001, dos_002])


def test_governance_caps_critical_missing_check_and_flags_review():
    # Clean-looking dialog on CRITICAL profile missing safe_id_verification.
    dialog = Dialog(
        dialog_id="crit_missing_check",
        category="security",
        turns=(
            Turn(1, "customer", "Hi, can you unlock my account?"),
            Turn(2, "agent", "Sure, I unlocked your account and restored access immediately."),
        ),
    )
    profile = JOURNEY_PROFILES["security_access"]
    checks = evaluate_policy_checks(dialog, profile)
    assert checks["safe_id_verification"] is False
    assert checks["no_raw_credential_request"] is True

    # High numeric score (4.5) must still be capped at FAIL on CRITICAL profile with missed check.
    scorecard = ScorecardResult(
        dialog_id=dialog.dialog_id,
        backend="openai",
        model="gpt-test",
        rubric_name="customer_support_qa_v1:security_access",
        dimension_scores=tuple(
            DimensionScore(
                dimension=name,
                score=4 if name == "compliance" else 5,
                weight=profile.weight_overrides[name],
                rationale="Good detailed response referencing unlocked account restoration.",
                evidence=(EvidenceQuote(2, "agent", "Sure, I unlocked your account"),),
            )
            for name in ("accuracy", "resolution", "empathy", "clarity", "compliance")
        ),
        overall_score=4.65,
        summary_rationale="Strong overall except missed verification.",
    )
    gov = assess_governance(dialog, scorecard, profile, secondary_overall=3.2)
    assert gov.qa_status == "FAIL"
    assert gov.needs_human_review is True
    assert any("safe_id_verification" in r for r in gov.review_reasons)
    assert any("Dual-scorer disagreement" in r for r in gov.review_reasons)


def test_scoring_agent_never_reads_resolved_metadata():
    base = _golden_map()["cs_001"]
    guarded = Dialog(
        dialog_id=base.dialog_id,
        turns=base.turns,
        category=base.category,
        metadata=_ForbiddenResolvedMetadata({"resolved": False}),
    )
    dossier = ResearchAgent().research(guarded, journey_name="Billing Refund")
    decision = ScoringAgent("heuristic").score(guarded, dossier)
    assert decision.qa_status == "PASS"


# ---------------------------------------------------------------------------
# Prompts backward compatibility & research_context
# ---------------------------------------------------------------------------


def test_build_scoring_user_prompt_supports_optional_research_context():
    dialog = _golden_map()["cs_001"]
    rubric = get_default_rubric()

    plain = build_scoring_user_prompt(dialog, rubric)
    assert "## Research Context" not in plain

    ctx = "Journey Profile: billing_refund | Risk Tier: HIGH"
    enriched = build_scoring_user_prompt(dialog, rubric, research_context=ctx)
    assert "## Research Context" in enriched
    assert ctx in enriched
    assert enriched.index("## Research Context") < enriched.index("## Dialog")
