"""Layer 0 combined ingestion, hygiene, compliance scan, and PII redaction agent."""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from ..models import Dialog, GoldenLabel, Turn, normalize_speaker
from ..rubric import get_default_rubric


_ENTERPRISE_CORE_KEYS = frozenset(
    {"journey_id", "journey_name", "journey_l3", "journey_l4", "dialogue", "human_label"}
)
_LEGACY_CORE_KEYS = frozenset({"dialog_id", "category", "turns", "metadata", "human_label"})

_TIMESTAMP_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"\[\d{1,4}[:/-]\d{2}(?:[:/-]\d{2,4})?(?:[ T]\d{2}:\d{2}(?::\d{2})?)?(?:\s*[APap][Mm])?\]"
    r"|\(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap][Mm])?\)"
    r"|\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap][Mm])?\s*[-–—]?"
    r")\s*"
)
_SPEAKER_LINE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 _#-]{0,28}?)\s*:\s*(.*)$")

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SMART_QUOTE_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2033": '"',
        "\u00a0": " ",
    }
)

_NOISE_WORD_PATTERN = (
    r"(?:typing|hold(?:\s+music)?|silence|music|pause|inaudible|crosstalk|"
    r"beep|chime|background\s+noise|static|on\s+hold|laughter|sigh)"
)
_INLINE_NOISE_RE = re.compile(
    rf"(?:\[\s*{_NOISE_WORD_PATTERN}\s*\]|\(\s*{_NOISE_WORD_PATTERN}\s*\)|\*\s*{_NOISE_WORD_PATTERN}\s*\*)",
    re.IGNORECASE,
)
_ONLY_NOISE_RE = re.compile(
    r"^(?:\.{2,}|…+|[-–—_*\s.]+)$",
)

# PII & compliance patterns
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CARD_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9#-])(?:\d[ -]?){12,18}\d(?![A-Za-z0-9-])")
_SSN_RE = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_PHONE_NA_RE = re.compile(
    r"(?<![A-Za-z0-9#-])(?:\+?1[-.\s]?)?(?:\(\d{3}\)[-.\s]?\d{3}[-.\s]?\d{4}|\d{3}[-.\s]\d{3}[-.\s]\d{4})(?![A-Za-z0-9-])"
)
_PHONE_INTL_RE = re.compile(
    r"(?<![A-Za-z0-9#-])\+\d{1,3}[-.\s]?\d{1,4}[-.\s]?\d{3,4}[-.\s]?\d{3,4}(?![A-Za-z0-9-])"
)
_ADDRESS_RE = re.compile(
    r"\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){1,4}"
    r"(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Lane|Ln|Court|Ct|"
    r"Way|Parkway|Pkwy|Circle|Cir|Place|Pl|Terrace|Ter|Square|Sq|Trail|Trl)\b\.?"
    r"(?:\s+(?:N|S|E|W|NE|NW|SE|SW)\b)?"
    r"(?:,?\s*(?:Apt|Apartment|Suite|Ste|Unit|#)\s*[A-Za-z0-9-]+)?",
    re.IGNORECASE,
)
_CVV_INLINE_RE = re.compile(
    r"(?i)\b(cvv2?|cvc2?|security\s+code)(\s*(?:is|=|:|number\s+is|#)\s*)(\d{3,4})\b"
)
_SECRET_INLINE_RE = re.compile(
    r"(?i)\b(password|passphrase|passcode|pin|api[_\s-]?key|secret(?:\s+key)?)(\s*(?:is|=|:)\s*)([^\s,;'\"!?]+)"
)
_SECRET_STOP_VALUES = frozenset(
    {
        "not",
        "required",
        "optional",
        "safe",
        "secure",
        "expired",
        "locked",
        "invalid",
        "incorrect",
        "wrong",
        "forgotten",
        "reset",
        "needed",
        "the",
        "your",
        "a",
        "an",
        "never",
        "changed",
        "updated",
        "shared",
        "protected",
        "encrypted",
        "[secret]",
        "[cvv]",
    }
)

# Compliance detection patterns (pre-redaction, value-free output only)
_SENTENCE_SPLIT_RE = re.compile(r"[.!?;\n]+")
_REQUEST_VERB_RE = re.compile(
    r"\b(?P<verb>share|send|paste|give|provide|tell|enter|type|reply(?:\s+with)?|"
    r"email|text|dm|confirm|read(?:\s+out)?|verify|need|require|ask\s+for|"
    r"what\s+is|what['’]s|drop|post|write)\b",
    re.IGNORECASE,
)
_PROHIBITED_NOUN_RE = re.compile(
    r"\b(?:account\s+)?(?:password|passphrase|cvv2?(?:\s+security\s+code)?|cvc2?|"
    r"security\s+code|pin|ssn|social\s+security(?:\s+number)?|"
    r"full\s+(?:credit\s+)?card(?:\s+number)?|credit\s+card\s+number|card\s+number|"
    r"routing\s+number|bank\s+account\s+number)\b",
    re.IGNORECASE,
)
_NEGATION_GUARD_RE = re.compile(
    r"(?:\b(?:never|not|don['’]t|do\s+not|cannot|can['’]t|won['’]t|will\s+not|"
    r"shouldn['’]t|should\s+not|avoid|refuse\s+to|no\s+need\s+to|stop|"
    r"didn['’]t|did\s+not|without)\b)",
    re.IGNORECASE,
)
_SKIPPED_VERIFICATION_PATTERNS = (
    re.compile(r"\b(?:don['’]t|do\s+not|no)\s+need\s+to\s+(?:verify|check)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:skip|bypass)\s+(?:the\s+|your\s+|account\s+|identity\s+)?(?:verif\w+|checking)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:change|update|process|refund|reset)\b[^.!?;]{0,40}\bwithout\s+(?:verif\w+|checking)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bno\s+verification\s+(?:needed|required)\b", re.IGNORECASE),
)


def _luhn_valid(digits: str) -> bool:
    """Return True if *digits* is a 13–19 digit non-trivial Luhn-valid card number."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    if len(set(digits)) == 1:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _clean_text(text: str) -> str:
    """Apply Stage 0B text hygiene without stripping meaningful punctuation or IDs."""
    cleaned = html.unescape(text)
    cleaned = cleaned.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    cleaned = cleaned.translate(_SMART_QUOTE_TRANSLATION)
    cleaned = _INLINE_NOISE_RE.sub(" ", cleaned)

    lines: list[str] = []
    for raw_line in cleaned.splitlines():
        compact = re.sub(r"[ \t\f\v]+", " ", raw_line).strip()
        if compact:
            lines.append(compact)
    return "\n".join(lines)


def _is_noise_only(text: str) -> bool:
    if not text:
        return True
    return _ONLY_NOISE_RE.fullmatch(text.strip()) is not None


def _normalize_for_dedup(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_obj(obj: Any) -> str:
    serialized = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return _sha256_text(serialized)


def _has_prohibited_pii_request(text: str) -> bool:
    """Detect affirmative agent requests for prohibited PII with negation guards."""
    for clause in _SENTENCE_SPLIT_RE.split(text):
        clause = clause.strip()
        if not clause:
            continue
        for verb_match in _REQUEST_VERB_RE.finditer(clause):
            window_before = clause[max(0, verb_match.start() - 40) : verb_match.start()]
            if _NEGATION_GUARD_RE.search(window_before):
                continue
            window_after = clause[verb_match.end() : verb_match.end() + 70]
            noun_match = _PROHIBITED_NOUN_RE.search(window_after)
            if noun_match:
                between = window_after[: noun_match.start()]
                if _NEGATION_GUARD_RE.search(between):
                    continue
                return True
    return False


def _has_skipped_verification(text: str) -> bool:
    return any(p.search(text) for p in _SKIPPED_VERIFICATION_PATTERNS)


@dataclass(frozen=True)
class ComplianceSignal:
    """Value-free compliance signal detected during pre-redaction in-memory scan."""

    turn_id: int
    speaker: str
    signal: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PiiRedaction:
    """Summary count of deterministic PII redactions applied to a turn (no raw values)."""

    turn_id: int
    pii_type: str
    placeholder: str
    count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CleaningAuditReport:
    """Immutable, PII-free audit report emitted by ``IngestionCleanerAgent``."""

    journey_id: str
    input_format: str
    raw_turn_count: int
    cleaned_turn_count: int
    safe_to_score: bool
    raw_sha256: str
    cleaned_sha256: str
    speaker_remaps: dict[str, int]
    dropped_turns: tuple[dict[str, Any], ...]
    merged_groups: tuple[dict[str, Any], ...]
    pii_redactions: tuple[PiiRedaction, ...]
    compliance_signals: tuple[ComplianceSignal, ...]
    quality_flags: tuple[str, ...]
    ingested_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "journey_id": self.journey_id,
            "input_format": self.input_format,
            "raw_turn_count": self.raw_turn_count,
            "cleaned_turn_count": self.cleaned_turn_count,
            "safe_to_score": self.safe_to_score,
            "raw_sha256": self.raw_sha256,
            "cleaned_sha256": self.cleaned_sha256,
            "speaker_remaps": dict(self.speaker_remaps),
            "dropped_turns": [dict(d) for d in self.dropped_turns],
            "merged_groups": [dict(g) for g in self.merged_groups],
            "pii_redactions": [r.to_dict() for r in self.pii_redactions],
            "compliance_signals": [s.to_dict() for s in self.compliance_signals],
            "quality_flags": list(self.quality_flags),
            "ingested_at_utc": self.ingested_at_utc,
        }


@dataclass(frozen=True)
class CleanedEnvelope:
    """Cleaned dialog envelope with quarantined passthrough metadata and audit trail."""

    dialog: Dialog | None
    journey_id: str
    journey_name: str
    journey_l3: str | None
    journey_l4: str | None
    passthrough_metadata: dict[str, Any]
    audit: CleaningAuditReport
    human_label: GoldenLabel | None = None

    def to_dict(self) -> dict[str, Any]:
        label_dict: dict[str, Any] | None = None
        if self.human_label is not None:
            label_dict = {
                "dimension_scores": dict(self.human_label.dimension_scores),
                "overall_score": self.human_label.overall_score,
                "rationales": dict(self.human_label.rationales),
                "notes": self.human_label.notes,
            }
        return {
            "journey_id": self.journey_id,
            "journey_name": self.journey_name,
            "journey_l3": self.journey_l3,
            "journey_l4": self.journey_l4,
            "dialog": self.dialog.to_dict() if self.dialog is not None else None,
            "passthrough_metadata": dict(self.passthrough_metadata),
            "audit": self.audit.to_dict(),
            "human_label": label_dict,
        }


@dataclass
class _WorkingTurn:
    speaker: str
    text: str
    timestamp: str | None = None
    merged_count: int = 1


class IngestionCleanerAgent:
    """Layer 0 agent performing validation, hygiene, diarization cleanup, leak scan, and redaction."""

    name: str = "IngestionCleanerAgent"

    def clean_record(
        self,
        raw: dict[str, Any] | str,
        *,
        human_label: GoldenLabel | None = None,
    ) -> CleanedEnvelope:
        """Clean a single enterprise dict, legacy dict, or raw text transcript."""
        # --- Stage 0A: Validate & Quarantine ---
        quality_flags: list[str] = []
        raw_sha256: str
        input_format: str
        journey_id: str
        journey_name: str
        journey_l3: str | None = None
        journey_l4: str | None = None
        passthrough_metadata: dict[str, Any] = {}
        raw_turns: list[tuple[int, str, str, str | None]] = []
        resolved_label = human_label

        if isinstance(raw, str):
            input_format = "raw_text"
            raw_sha256 = _sha256_text(raw)
            journey_id = f"raw_{raw_sha256[:12]}"
            journey_name = "raw_transcript"
            raw_turns = self._parse_raw_transcript(raw)
        elif isinstance(raw, dict):
            raw_sha256 = _sha256_obj(raw)
            if "dialogue" in raw and "turns" not in raw:
                input_format = "enterprise"
                raw_jid = raw.get("journey_id")
                if raw_jid is None or not str(raw_jid).strip():
                    journey_id = f"ent_{raw_sha256[:12]}"
                    quality_flags.append("MISSING_JOURNEY_ID")
                else:
                    journey_id = str(raw_jid).strip()
                journey_name = str(raw.get("journey_name") or "")
                journey_l3 = str(raw["journey_l3"]) if raw.get("journey_l3") is not None else None
                journey_l4 = str(raw["journey_l4"]) if raw.get("journey_l4") is not None else None
                passthrough_metadata = {
                    k: v for k, v in raw.items() if k not in _ENTERPRISE_CORE_KEYS
                }
                dialogue = raw.get("dialogue")
                if not isinstance(dialogue, list):
                    raise ValueError(f"Enterprise record '{journey_id}' requires a 'dialogue' list.")
                for idx, entry in enumerate(dialogue, start=1):
                    if not isinstance(entry, dict):
                        raise ValueError(f"Dialogue entry {idx} must be a dict.")
                    raw_turns.append(
                        (
                            idx,
                            str(entry.get("speaker", "")),
                            str(entry.get("text", "")),
                            entry.get("timestamp"),
                        )
                    )
            elif "turns" in raw:
                input_format = "legacy"
                raw_jid = raw.get("dialog_id")
                if raw_jid is None or not str(raw_jid).strip():
                    journey_id = f"leg_{raw_sha256[:12]}"
                    quality_flags.append("MISSING_JOURNEY_ID")
                else:
                    journey_id = str(raw_jid).strip()
                journey_name = str(raw.get("category") or "")
                passthrough_metadata = {
                    k: v for k, v in raw.items() if k not in _LEGACY_CORE_KEYS
                }
                legacy_meta = raw.get("metadata")
                if isinstance(legacy_meta, dict):
                    for k, v in legacy_meta.items():
                        passthrough_metadata.setdefault(k, v)
                turns_list = raw.get("turns")
                if not isinstance(turns_list, list):
                    raise ValueError(f"Legacy record '{journey_id}' requires a 'turns' list.")
                for idx, entry in enumerate(turns_list, start=1):
                    if not isinstance(entry, dict):
                        raise ValueError(f"Turn entry {idx} must be a dict.")
                    raw_turns.append(
                        (
                            int(entry.get("turn_id", idx)),
                            str(entry.get("speaker", "")),
                            str(entry.get("text", "")),
                            entry.get("timestamp"),
                        )
                    )
            else:
                raise ValueError(
                    "Unsupported dict schema: expected enterprise ('dialogue') or legacy ('turns')."
                )

            if resolved_label is None and isinstance(raw.get("human_label"), dict):
                resolved_label = GoldenLabel.from_dict(
                    raw["human_label"], rubric=get_default_rubric()
                )
        else:
            raise ValueError(f"Unsupported record type: {type(raw).__name__}")

        if passthrough_metadata:
            quality_flags.append("QUARANTINED_PASSTHROUGH_KEYS")

        # --- Stage 0B & 0C: Text Hygiene + Structural & Diarization Cleanup ---
        speaker_remaps: Counter[str] = Counter()
        dropped_turns: list[dict[str, Any]] = []
        working_turns: list[_WorkingTurn] = []

        for raw_idx, raw_speaker, raw_text, timestamp in raw_turns:
            norm_speaker = normalize_speaker(raw_speaker)
            stripped_raw = raw_speaker.strip()
            if stripped_raw.lower() != norm_speaker:
                speaker_remaps[f"{stripped_raw} -> {norm_speaker}"] += 1

            if norm_speaker == "system":
                dropped_turns.append(
                    {"raw_index": raw_idx, "speaker": norm_speaker, "reason": "system_turn"}
                )
                continue

            cleaned = _clean_text(raw_text)
            if not cleaned:
                dropped_turns.append(
                    {"raw_index": raw_idx, "speaker": norm_speaker, "reason": "empty_turn"}
                )
                continue
            if _is_noise_only(cleaned):
                dropped_turns.append(
                    {"raw_index": raw_idx, "speaker": norm_speaker, "reason": "noise_artifact"}
                )
                continue

            if working_turns:
                prev = working_turns[-1]
                if prev.speaker == norm_speaker:
                    if _normalize_for_dedup(prev.text) == _normalize_for_dedup(cleaned):
                        dropped_turns.append(
                            {
                                "raw_index": raw_idx,
                                "speaker": norm_speaker,
                                "reason": "consecutive_duplicate",
                            }
                        )
                        continue
                    prev.text = f"{prev.text}\n{cleaned}"
                    prev.merged_count += 1
                    continue

            working_turns.append(_WorkingTurn(speaker=norm_speaker, text=cleaned, timestamp=timestamp))

        merged_groups: list[dict[str, Any]] = []
        for idx, wt in enumerate(working_turns, start=1):
            if wt.merged_count > 1:
                merged_groups.append(
                    {
                        "cleaned_turn_id": idx,
                        "speaker": wt.speaker,
                        "merged_count": wt.merged_count,
                    }
                )

        # --- Stage 0D: Pre-Redaction Compliance Scan (in-memory only!) ---
        compliance_signals = self._scan_compliance(working_turns)

        # --- Stage 0E: Deterministic PII Redaction (allow-list preserved) ---
        redacted_turns: list[Turn] = []
        pii_redactions: list[PiiRedaction] = []
        for turn_id, wt in enumerate(working_turns, start=1):
            redacted_text, turn_redactions = self._redact_pii(turn_id, wt.text)
            pii_redactions.extend(turn_redactions)
            redacted_turns.append(
                Turn(
                    turn_id=turn_id,
                    speaker=wt.speaker,
                    text=redacted_text,
                    timestamp=wt.timestamp,
                )
            )

        safe_to_score = bool(redacted_turns and any(t.speaker == "agent" for t in redacted_turns))

        if not redacted_turns:
            quality_flags.append("NO_SCORABLE_TURNS")
        else:
            if not any(t.speaker == "agent" for t in redacted_turns):
                quality_flags.append("NO_AGENT_TURNS")
            if not any(t.speaker == "customer" for t in redacted_turns):
                quality_flags.append("NO_CUSTOMER_TURNS")
        if speaker_remaps:
            quality_flags.append("SPEAKER_REMAPS_APPLIED")
        if dropped_turns:
            quality_flags.append("TURNS_DROPPED")
        if merged_groups:
            quality_flags.append("TURNS_MERGED")
        if pii_redactions:
            quality_flags.append("PII_REDACTED")
        if compliance_signals:
            quality_flags.append("COMPLIANCE_SIGNALS_DETECTED")

        cleaned_sha256 = _sha256_obj(
            [{"turn_id": t.turn_id, "speaker": t.speaker, "text": t.text} for t in redacted_turns]
        )

        # Build clean dialog metadata — strictly NO passthrough/outcome keys!
        dialog_metadata: dict[str, Any] = {
            "journey_id": journey_id,
            "journey_name": journey_name,
            "compliance_signals": [s.to_dict() for s in compliance_signals],
        }
        if journey_l3 is not None:
            dialog_metadata["journey_l3"] = journey_l3
        if journey_l4 is not None:
            dialog_metadata["journey_l4"] = journey_l4

        dialog: Dialog | None = None
        if redacted_turns:
            dialog = Dialog(
                dialog_id=journey_id,
                turns=tuple(redacted_turns),
                category=journey_name or "general",
                metadata=dialog_metadata,
            )

        audit = CleaningAuditReport(
            journey_id=journey_id,
            input_format=input_format,
            raw_turn_count=len(raw_turns),
            cleaned_turn_count=len(redacted_turns),
            safe_to_score=safe_to_score,
            raw_sha256=raw_sha256,
            cleaned_sha256=cleaned_sha256,
            speaker_remaps=dict(speaker_remaps),
            dropped_turns=tuple(dropped_turns),
            merged_groups=tuple(merged_groups),
            pii_redactions=tuple(pii_redactions),
            compliance_signals=tuple(compliance_signals),
            quality_flags=tuple(quality_flags),
            ingested_at_utc=datetime.now(timezone.utc).isoformat(),
        )

        return CleanedEnvelope(
            dialog=dialog,
            journey_id=journey_id,
            journey_name=journey_name,
            journey_l3=journey_l3,
            journey_l4=journey_l4,
            passthrough_metadata=passthrough_metadata,
            audit=audit,
            human_label=resolved_label,
        )

    def clean_batch(
        self,
        records: Sequence[dict[str, Any] | str],
    ) -> list[CleanedEnvelope]:
        """Clean a sequence of raw records in order."""
        return [self.clean_record(record) for record in records]

    def _parse_raw_transcript(self, raw: str) -> list[tuple[int, str, str, str | None]]:
        """Parse line-oriented transcript text into raw turn tuples."""
        text = raw.replace("\\r\\n", "\n").replace("\\n", "\n")
        turns: list[list[Any]] = []
        idx = 0
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            timestamp: str | None = None
            ts_match = _TIMESTAMP_PREFIX_RE.match(stripped)
            if ts_match:
                timestamp = ts_match.group(0).strip(" []()-–—")
                stripped = stripped[ts_match.end() :]
            spk_match = _SPEAKER_LINE_RE.match(stripped)
            if spk_match:
                candidate_speaker = spk_match.group(1).strip()
                norm = normalize_speaker(candidate_speaker)
                if norm in {"agent", "customer", "system"} or not turns:
                    idx += 1
                    turns.append([idx, candidate_speaker, spk_match.group(2), timestamp])
                    continue
            if turns:
                turns[-1][2] = f"{turns[-1][2]}\n{stripped}"
            else:
                idx += 1
                turns.append([idx, "unknown", stripped, timestamp])
        return [(t[0], t[1], t[2], t[3]) for t in turns]

    def _scan_compliance(self, turns: Sequence[_WorkingTurn]) -> list[ComplianceSignal]:
        """Detect value-free compliance signals in memory BEFORE PII redaction."""
        signals: list[ComplianceSignal] = []
        seen: set[tuple[int, str, str]] = set()

        def emit(turn_id: int, speaker: str, signal: str) -> None:
            key = (turn_id, speaker, signal)
            if key not in seen:
                seen.add(key)
                signals.append(ComplianceSignal(turn_id=turn_id, speaker=speaker, signal=signal))

        for turn_id, wt in enumerate(turns, start=1):
            text = wt.text
            for card_match in _CARD_CANDIDATE_RE.finditer(text):
                digits = re.sub(r"\D", "", card_match.group(0))
                if _luhn_valid(digits):
                    emit(turn_id, wt.speaker, "RAW_CARD_NUMBER_EXPOSED")
                    break

            if _SSN_RE.search(text):
                emit(turn_id, wt.speaker, "RAW_SSN_EXPOSED")

            if wt.speaker == "agent":
                if _EMAIL_RE.search(text):
                    emit(turn_id, wt.speaker, "EMAIL_SHARED_BY_AGENT")
                if _has_prohibited_pii_request(text):
                    emit(turn_id, wt.speaker, "PROHIBITED_PII_REQUEST")
                if _has_skipped_verification(text):
                    emit(turn_id, wt.speaker, "SKIPPED_VERIFICATION")

        return signals

    def _redact_pii(self, turn_id: int, text: str) -> tuple[str, list[PiiRedaction]]:
        """Deterministically redact sensitive PII while preserving allow-listed tokens."""
        redactions: list[PiiRedaction] = []

        def record(pii_type: str, placeholder: str, count: int) -> None:
            if count > 0:
                redactions.append(
                    PiiRedaction(
                        turn_id=turn_id,
                        pii_type=pii_type,
                        placeholder=placeholder,
                        count=count,
                    )
                )

        # 1. Email
        text, email_count = _EMAIL_RE.subn("[EMAIL]", text)
        record("email", "[EMAIL]", email_count)

        # 2. Luhn-valid full card number (preserves last-4 digits like 4821)
        card_count = 0

        def _replace_card(match: re.Match[str]) -> str:
            nonlocal card_count
            raw_val = match.group(0)
            digits = re.sub(r"\D", "", raw_val)
            if _luhn_valid(digits):
                card_count += 1
                return "[CARD_FULL]"
            return raw_val

        text = _CARD_CANDIDATE_RE.sub(_replace_card, text)
        record("card_full", "[CARD_FULL]", card_count)

        # 3. SSN
        text, ssn_count = _SSN_RE.subn("[SSN]", text)
        record("ssn", "[SSN]", ssn_count)

        # 4. Inline CVV value (preserves policy noun "CVV")
        text, cvv_count = _CVV_INLINE_RE.subn(r"\1\2[CVV]", text)
        record("cvv", "[CVV]", cvv_count)

        # 5. Inline secret value (preserves policy noun "password"/"pin"/etc.)
        secret_count = 0

        def _replace_secret(match: re.Match[str]) -> str:
            nonlocal secret_count
            value = match.group(3)
            if value.lower() in _SECRET_STOP_VALUES:
                return match.group(0)
            secret_count += 1
            return f"{match.group(1)}{match.group(2)}[SECRET]"

        text = _SECRET_INLINE_RE.sub(_replace_secret, text)
        record("secret", "[SECRET]", secret_count)

        # 6. Phone numbers (preserves order/ticket IDs, amounts, SLAs, last-4)
        text, phone_intl_count = _PHONE_INTL_RE.subn("[PHONE]", text)
        text, phone_na_count = _PHONE_NA_RE.subn("[PHONE]", text)
        record("phone", "[PHONE]", phone_intl_count + phone_na_count)

        # 7. Street addresses
        text, addr_count = _ADDRESS_RE.subn("[ADDRESS]", text)
        record("address", "[ADDRESS]", addr_count)

        return text, redactions
