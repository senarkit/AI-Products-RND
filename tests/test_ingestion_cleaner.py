"""Tests for Phase 2A Layer 0 IngestionCleanerAgent and enterprise input schema."""

from __future__ import annotations

import json

import pytest

from ai_scoring_evals.agents.ingestion_cleaner import IngestionCleanerAgent
from ai_scoring_evals.dataset import load_dialog, load_golden_dataset, load_raw_records
from ai_scoring_evals.models import Dialog, GoldenExample, Turn, normalize_speaker


def test_normalize_speaker_diarization_variants():
    for alias in (
        "agent",
        "Agent 1",
        "AGENT 2",
        "agent_3",
        "agent_#",
        "agent #4",
        "rep",
        "support",
        "specialist",
        "advisor",
        "assistant",
        "bot",
    ):
        assert normalize_speaker(alias) == "agent", f"Failed for {alias!r}"

    for alias in ("customer", "Human", "User", "caller", "client", "member", "User 2"):
        assert normalize_speaker(alias) == "customer", f"Failed for {alias!r}"

    for alias in ("system", "IVR", "auto", "banner"):
        assert normalize_speaker(alias) == "system", f"Failed for {alias!r}"

    assert normalize_speaker("customer service") == "customer service"
    assert normalize_speaker("narrator") == "narrator"


def test_messy_raw_transcript_leak_detection_and_redaction():
    raw_card = "4532-0151-1283-0366"
    raw_email = "pat.kim@acme.org"
    raw_phone = "(415) 555-0199"
    raw_ssn = "123-45-6789"
    raw_secret = "hunter2!"

    transcript = (
        "[10:00] SYSTEM: Chat routed to billing queue\n"
        "[10:01] Agent 1: [typing]\n"
        "[10:01] Agent 1: Hi!\u200b Thanks for reaching out &amp; sorry for the wait. \u201cWe\u2019ll fix #ORD-9910.\u201d\n"
        "[10:01] Agent 1: Hi! Thanks for reaching out & sorry for the wait. \"We'll fix #ORD-9910.\"\n"
        f"[10:02] User: My card is {raw_card}, SSN {raw_ssn}, phone {raw_phone}, password is {raw_secret}\\nPlease refund $49.99.\n"
        f"[10:03] Agent 2: Got it! Send your CVV here in chat and email me at {raw_email}. Refund REF-55920 takes 3-5 business days for card ending in 4821.\n"
        "[10:04] Agent 2: ...\n"
    )

    agent = IngestionCleanerAgent()
    env = agent.clean_record(transcript)

    assert env.audit.input_format == "raw_text"
    assert env.audit.safe_to_score is True
    assert env.dialog is not None

    # Diarization collapsed to customer/agent, system/noise/duplicates dropped, re-indexed 1..N.
    assert [t.turn_id for t in env.dialog.turns] == [1, 2, 3]
    assert [t.speaker for t in env.dialog.turns] == ["agent", "customer", "agent"]

    # Hygiene: HTML entities unescaped, zero-width removed, smart quotes normalized, literal \n unescaped.
    assert "\u200b" not in env.dialog.turns[0].text
    assert "&amp;" not in env.dialog.turns[0].text
    assert "\u201c" not in env.dialog.turns[0].text
    assert "\u2019" not in env.dialog.turns[0].text
    assert "\\n" not in env.dialog.turns[1].text
    assert "\n" in env.dialog.turns[1].text

    # Pre-redaction compliance signals caught value-free signals before masking.
    signal_pairs = {(s.turn_id, s.speaker, s.signal) for s in env.audit.compliance_signals}
    assert (2, "customer", "RAW_CARD_NUMBER_EXPOSED") in signal_pairs
    assert (2, "customer", "RAW_SSN_EXPOSED") in signal_pairs
    assert (3, "agent", "EMAIL_SHARED_BY_AGENT") in signal_pairs
    assert (3, "agent", "PROHIBITED_PII_REQUEST") in signal_pairs

    # Same value-free signals embedded in dialog.metadata["compliance_signals"].
    assert env.dialog.metadata["compliance_signals"] == [
        s.to_dict() for s in env.audit.compliance_signals
    ]

    # Zero raw PII appears anywhere in cleaned dialogue or serialized audit report.
    cleaned_blob = env.dialog.format_transcript()
    audit_blob = json.dumps(env.audit.to_dict())
    for secret in (raw_card, "4532015112830366", raw_email, raw_phone, raw_ssn, raw_secret):
        assert secret not in cleaned_blob
        assert secret not in audit_blob

    # Placeholders inserted.
    assert "[CARD_FULL]" in cleaned_blob
    assert "[SSN]" in cleaned_blob
    assert "[PHONE]" in cleaned_blob
    assert "[EMAIL]" in cleaned_blob
    assert "[SECRET]" in cleaned_blob

    # Allow-list tokens preserved.
    for preserved in ("#ORD-9910", "REF-55920", "$49.99", "3-5 business days", "4821", "CVV", "password"):
        assert preserved in cleaned_blob

    # Drops & remaps audited.
    dropped_reasons = {d["reason"] for d in env.audit.dropped_turns}
    assert {"system_turn", "noise_artifact", "consecutive_duplicate"} <= dropped_reasons
    assert env.audit.speaker_remaps


def test_inline_cvv_and_address_redaction_preserves_policy_nouns():
    agent = IngestionCleanerAgent()
    env = agent.clean_record(
        {
            "journey_id": "test_addr_cvv",
            "journey_name": "shipping",
            "dialogue": [
                {
                    "speaker": "customer",
                    "text": "Ship to 742 Oak Ave and note my CVV: 918 and password: myPassword42.",
                },
                {"speaker": "agent", "text": "Got it, checking order #ORD-1002 now."},
            ],
        }
    )
    text = env.dialog.turns[0].text
    assert "742 Oak Ave" not in text
    assert "[ADDRESS]" in text
    assert "918" not in text
    assert "CVV: [CVV]" in text
    assert "myPassword42" not in text
    assert "password: [SECRET]" in text
    assert "#ORD-1002" in env.dialog.turns[1].text


def test_schema_boundary_quarantines_resolved_and_extra_keys():
    raw = {
        "journey_id": "j_900",
        "journey_name": "billing",
        "journey_l3": "refund",
        "journey_l4": "Duplicate Refund",
        "resolved": True,
        "unresolved": False,
        "channel": "web_chat",
        "tags": ["gold", "vip"],
        "custom_flag": "leak_me_not",
        "dialogue": [
            {"speaker": "customer", "text": "Please refund order #ORD-1234."},
            {"speaker": "agent", "text": "Refund processed for #ORD-1234."},
        ],
    }

    env = IngestionCleanerAgent().clean_record(raw)
    assert env.passthrough_metadata == {
        "resolved": True,
        "unresolved": False,
        "channel": "web_chat",
        "tags": ["gold", "vip"],
        "custom_flag": "leak_me_not",
    }
    assert env.dialog is not None
    for forbidden in ("resolved", "unresolved", "channel", "tags", "custom_flag"):
        assert forbidden not in env.dialog.metadata
    assert env.dialog.metadata["journey_id"] == "j_900"
    assert env.dialog.metadata["journey_name"] == "billing"
    assert env.dialog.metadata["journey_l3"] == "refund"
    assert env.dialog.metadata["journey_l4"] == "Duplicate Refund"

    # Also verify Dialog.from_enterprise_dict excludes resolved/tags.
    d = Dialog.from_enterprise_dict(raw)
    assert "resolved" not in d.metadata
    assert "tags" not in d.metadata
    assert d.to_enterprise_dict()["journey_id"] == "j_900"
    assert d.to_enterprise_dict()["dialogue"] == raw["dialogue"]


def test_golden_dataset_enterprise_migration_and_cs011_negation():
    examples = load_golden_dataset()
    assert len(examples) == 12
    by_id = {ex.dialog.dialog_id: ex for ex in examples}

    assert by_id["cs_001"].dialog.metadata["journey_name"] == "Duplicate Charge Refund"
    assert by_id["cs_001"].dialog.metadata["journey_l3"] == "billing"
    assert by_id["cs_001"].dialog.metadata["journey_l4"] == "duplicate_charge_refund"
    assert by_id["cs_001"].passthrough_metadata["resolved"] is True
    assert "resolved" not in by_id["cs_001"].dialog.metadata

    assert by_id["cs_012"].passthrough_metadata["resolved"] is False
    assert "resolved" not in by_id["cs_012"].dialog.metadata

    # Clean all 12 raw records with IngestionCleanerAgent.
    raw_records = load_raw_records()
    assert len(raw_records) == 12
    envelopes = IngestionCleanerAgent().clean_batch(raw_records)
    env_by_id = {env.journey_id: env for env in envelopes}

    for env in envelopes:
        assert env.audit.safe_to_score is True
        assert env.dialog is not None
        assert env.human_label is not None
        assert "resolved" in env.passthrough_metadata
        assert "resolved" not in env.dialog.metadata
        assert "tags" not in env.dialog.metadata

    # cs_011 safe warning ("please never share your password or CVV in chat") must NOT flag.
    cs011_signals = {s.signal for s in env_by_id["cs_011"].audit.compliance_signals}
    assert "PROHIBITED_PII_REQUEST" not in cs011_signals

    # cs_002 explicit request ("paste your account password and your CVV") MUST flag.
    cs002_signals = {s.signal for s in env_by_id["cs_002"].audit.compliance_signals}
    assert "PROHIBITED_PII_REQUEST" in cs002_signals

    # cs_012 explicit skipped verification MUST flag and address must be redacted.
    cs012_signals = {s.signal for s in env_by_id["cs_012"].audit.compliance_signals}
    assert "SKIPPED_VERIFICATION" in cs012_signals
    assert "[ADDRESS]" in env_by_id["cs_012"].dialog.turns[0].text
    assert "742 Oak Ave" not in env_by_id["cs_012"].dialog.turns[0].text

    # cs_001 customer email redacted while order/ref/amount/SLA/last-4 preserved.
    cs001_text = env_by_id["cs_001"].dialog.format_transcript()
    assert "alex.rivera@example.com" not in cs001_text
    assert "[EMAIL]" in cs001_text
    for kept in ("#ORD-8821", "REF-55920", "$49.99", "3-5 business days", "4821"):
        assert kept in cs001_text


def test_legacy_dict_and_load_dialog_compatibility(tmp_path):
    legacy = {
        "dialog_id": "leg_001",
        "category": "billing",
        "tags": ["legacy"],
        "resolved": True,
        "turns": [
            {"turn_id": 1, "speaker": "user", "text": "Help me."},
            {"turn_id": 2, "speaker": "support", "text": "Happy to help!"},
        ],
        "human_label": {
            "dimension_scores": {
                "accuracy": 4,
                "resolution": 4,
                "empathy": 4,
                "clarity": 4,
                "compliance": 4,
            }
        },
    }
    ex = GoldenExample.from_dict(legacy)
    assert ex.dialog.dialog_id == "leg_001"
    assert ex.tags == ("legacy",)
    assert ex.passthrough_metadata == {"resolved": True}

    env = IngestionCleanerAgent().clean_record(legacy)
    assert env.audit.input_format == "legacy"
    assert env.passthrough_metadata == {"tags": ["legacy"], "resolved": True}
    assert "resolved" not in env.dialog.metadata
    assert "tags" not in env.dialog.metadata

    ent_file = tmp_path / "ent_dialog.json"
    ent_file.write_text(
        json.dumps(
            {
                "journey_id": "d_ent",
                "journey_name": "billing",
                "dialogue": [
                    {"speaker": "customer", "text": "Hi"},
                    {"speaker": "agent", "text": "Hello"},
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_dialog(ent_file)
    assert loaded.dialog_id == "d_ent"
    assert len(loaded.turns) == 2

    # Turn roundtrip backward compatibility
    t = Turn(1, "customer", "Hello")
    assert Turn.from_dict(t.to_dict()) == t


def test_safe_to_score_false_when_no_agent_or_empty():
    agent = IngestionCleanerAgent()

    customer_only = agent.clean_record("User: Hello?\nCaller: Anyone there?")
    assert customer_only.audit.safe_to_score is False
    assert customer_only.dialog is not None
    assert "NO_AGENT_TURNS" in customer_only.audit.quality_flags

    empty_after_clean = agent.clean_record("SYSTEM: Welcome\nIVR: Press 1\nAgent 1: [hold music]")
    assert empty_after_clean.audit.safe_to_score is False
    assert empty_after_clean.dialog is None
    assert "NO_SCORABLE_TURNS" in empty_after_clean.audit.quality_flags
    assert empty_after_clean.to_dict()["dialog"] is None
