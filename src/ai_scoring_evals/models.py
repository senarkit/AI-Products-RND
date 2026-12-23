"""Core data models for dialog scoring, QA scorecards, and evaluation reports."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any


_AGENT_ALIASES = frozenset(
    {"agent", "rep", "support", "specialist", "advisor", "assistant", "bot"}
)
_CUSTOMER_ALIASES = frozenset(
    {"customer", "human", "user", "caller", "client", "member"}
)
_SYSTEM_ALIASES = frozenset({"system", "ivr", "auto", "banner"})

_DIARIZED_AGENT_RE = re.compile(
    r"^(?:agent|rep|support|specialist|advisor|assistant|bot)(?:[\s_#-]+(?:\d+|#|[a-z]\d*))?$"
)
_DIARIZED_CUSTOMER_RE = re.compile(
    r"^(?:customer|human|user|caller|client|member)(?:[\s_#-]+(?:\d+|#|[a-z]\d*))?$"
)
_DIARIZED_SYSTEM_RE = re.compile(
    r"^(?:system|ivr|auto|banner)(?:[\s_#-]+(?:\d+|#|[a-z]\d*))?$"
)

VALID_SPEAKERS = frozenset(_AGENT_ALIASES | _CUSTOMER_ALIASES | _SYSTEM_ALIASES)


def normalize_speaker(speaker: str) -> str:
    """Normalize speaker role and diarization aliases to 'customer', 'agent', or 'system'."""
    s = re.sub(r"\s+", " ", speaker.strip().lower()).rstrip(":").strip()
    if s in _CUSTOMER_ALIASES or _DIARIZED_CUSTOMER_RE.fullmatch(s):
        return "customer"
    if s in _AGENT_ALIASES or _DIARIZED_AGENT_RE.fullmatch(s):
        return "agent"
    if s in _SYSTEM_ALIASES or _DIARIZED_SYSTEM_RE.fullmatch(s):
        return "system"
    return s


@dataclass(frozen=True)
class Turn:
    """A single utterance in a human–agent dialog."""

    turn_id: int
    speaker: str
    text: str
    timestamp: str | None = None

    def normalized_speaker(self) -> str:
        return normalize_speaker(self.speaker)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], default_turn_id: int | None = None) -> Turn:
        turn_id = data.get("turn_id", default_turn_id)
        if turn_id is None:
            raise ValueError("Turn requires 'turn_id'.")
        return cls(
            turn_id=int(turn_id),
            speaker=str(data["speaker"]),
            text=str(data["text"]),
            timestamp=data.get("timestamp"),
        )


@dataclass(frozen=True)
class Dialog:
    """A complete conversation between a customer (human) and support agent."""

    dialog_id: str
    turns: tuple[Turn, ...]
    category: str = "general"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.turns:
            raise ValueError(f"Dialog '{self.dialog_id}' must contain at least one turn.")

    def turn_by_id(self, turn_id: int) -> Turn | None:
        for turn in self.turns:
            if turn.turn_id == turn_id:
                return turn
        return None

    def agent_turns(self) -> list[Turn]:
        return [t for t in self.turns if t.normalized_speaker() == "agent"]

    def customer_turns(self) -> list[Turn]:
        return [t for t in self.turns if t.normalized_speaker() == "customer"]

    def format_transcript(self) -> str:
        lines = []
        for turn in self.turns:
            role = turn.normalized_speaker().capitalize()
            lines.append(f"[T{turn.turn_id}] {role}: {turn.text}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "category": self.category,
            "metadata": dict(self.metadata),
            "turns": [t.to_dict() for t in self.turns],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Dialog:
        turns = tuple(
            Turn.from_dict(t, default_turn_id=idx + 1)
            for idx, t in enumerate(data["turns"])
        )
        return cls(
            dialog_id=str(data["dialog_id"]),
            turns=turns,
            category=str(data.get("category", "general")),
            metadata=dict(data.get("metadata") or {}),
        )

    def to_enterprise_dict(self) -> dict[str, Any]:
        """Serialize using the minimal enterprise journey schema."""
        payload: dict[str, Any] = {
            "journey_id": str(self.metadata.get("journey_id", self.dialog_id)),
            "journey_name": str(self.metadata.get("journey_name", self.category)),
        }
        if self.metadata.get("journey_l3") is not None:
            payload["journey_l3"] = str(self.metadata["journey_l3"])
        if self.metadata.get("journey_l4") is not None:
            payload["journey_l4"] = str(self.metadata["journey_l4"])
        payload["dialogue"] = [
            {"speaker": t.normalized_speaker(), "text": t.text}
            for t in self.turns
        ]
        return payload

    @classmethod
    def from_enterprise_dict(cls, data: dict[str, Any]) -> Dialog:
        """Construct a Dialog from the enterprise journey schema.

        Only core journey fields (journey_id, journey_name, optional journey_l3,
        optional journey_l4) are copied into ``metadata``. Non-core fields such as
        ``resolved`` or ``tags`` are strictly excluded.
        """
        journey_id = str(data["journey_id"])
        journey_name = str(data.get("journey_name") or "")
        dialogue = data.get("dialogue")
        if not isinstance(dialogue, list) or not dialogue:
            raise ValueError(f"Dialog '{journey_id}' must contain a non-empty 'dialogue' list.")
        turns = tuple(
            Turn(
                turn_id=idx + 1,
                speaker=normalize_speaker(str(entry["speaker"])),
                text=str(entry["text"]),
                timestamp=entry.get("timestamp"),
            )
            for idx, entry in enumerate(dialogue)
        )
        metadata: dict[str, Any] = {
            "journey_id": journey_id,
            "journey_name": journey_name,
        }
        if data.get("journey_l3") is not None:
            metadata["journey_l3"] = str(data["journey_l3"])
        if data.get("journey_l4") is not None:
            metadata["journey_l4"] = str(data["journey_l4"])
        return cls(
            dialog_id=journey_id,
            turns=turns,
            category=journey_name or "general",
            metadata=metadata,
        )


@dataclass(frozen=True)
class RubricDimension:
    """Definition of a single weighted QA scoring dimension (1–5 scale)."""

    name: str
    display_name: str
    weight: float
    description: str
    anchors: dict[int, str]
    rubric_keywords: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.weight <= 0:
            raise ValueError(f"Weight for dimension '{self.name}' must be positive.")
        expected = {1, 2, 3, 4, 5}
        if set(self.anchors.keys()) != expected:
            raise ValueError(
                f"Dimension '{self.name}' must define anchor descriptions for scores 1..5."
            )


@dataclass(frozen=True)
class Rubric:
    """Weighted multi-dimensional QA scorecard rubric."""

    name: str
    dimensions: tuple[RubricDimension, ...]
    min_score: int = 1
    max_score: int = 5

    def __post_init__(self) -> None:
        if not self.dimensions:
            raise ValueError("Rubric must define at least one dimension.")
        total = sum(d.weight for d in self.dimensions)
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Rubric weights must sum to 1.0 (got {total:.6f}).")
        names = [d.name for d in self.dimensions]
        if len(names) != len(set(names)):
            raise ValueError("Rubric dimension names must be unique.")

    @property
    def dimension_names(self) -> tuple[str, ...]:
        return tuple(d.name for d in self.dimensions)

    def get_dimension(self, name: str) -> RubricDimension:
        for dim in self.dimensions:
            if dim.name == name:
                return dim
        raise KeyError(f"Unknown rubric dimension: {name}")

    def weighted_average(self, scores: dict[str, int | float]) -> float:
        total = 0.0
        for dim in self.dimensions:
            total += dim.weight * float(scores[dim.name])
        return round(total, 4)


@dataclass(frozen=True)
class EvidenceQuote:
    """A verbatim quote from the dialog supporting a dimension score."""

    turn_id: int
    speaker: str
    quote: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvidenceQuote:
        return cls(
            turn_id=int(data.get("turn_id", 0)),
            speaker=normalize_speaker(str(data.get("speaker", ""))),
            quote=str(data.get("quote", "")).strip(),
        )


@dataclass(frozen=True)
class DimensionScore:
    """Score, rationale, and supporting evidence for a single QA dimension."""

    dimension: str
    score: int
    weight: float
    rationale: str
    evidence: tuple[EvidenceQuote, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "score": self.score,
            "weight": self.weight,
            "rationale": self.rationale,
            "evidence": [e.to_dict() for e in self.evidence],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DimensionScore:
        evidence = tuple(EvidenceQuote.from_dict(e) for e in (data.get("evidence") or []))
        return cls(
            dimension=str(data["dimension"]),
            score=int(data["score"]),
            weight=float(data.get("weight", 0.0)),
            rationale=str(data.get("rationale", "")).strip(),
            evidence=evidence,
        )


@dataclass(frozen=True)
class ScorecardResult:
    """Full weighted QA scorecard output for a single dialog."""

    dialog_id: str
    backend: str
    model: str
    rubric_name: str
    dimension_scores: tuple[DimensionScore, ...]
    overall_score: float
    summary_rationale: str
    latency_ms: float = 0.0
    raw_metadata: dict[str, Any] = field(default_factory=dict)

    def score_map(self) -> dict[str, int]:
        return {ds.dimension: ds.score for ds in self.dimension_scores}

    def get_dimension(self, name: str) -> DimensionScore | None:
        for ds in self.dimension_scores:
            if ds.dimension == name:
                return ds
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "backend": self.backend,
            "model": self.model,
            "rubric_name": self.rubric_name,
            "overall_score": self.overall_score,
            "summary_rationale": self.summary_rationale,
            "latency_ms": round(self.latency_ms, 2),
            "dimension_scores": [ds.to_dict() for ds in self.dimension_scores],
            "raw_metadata": dict(self.raw_metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScorecardResult:
        return cls(
            dialog_id=str(data["dialog_id"]),
            backend=str(data.get("backend", "unknown")),
            model=str(data.get("model", "unknown")),
            rubric_name=str(data.get("rubric_name", "customer_support_qa_v1")),
            dimension_scores=tuple(DimensionScore.from_dict(d) for d in data["dimension_scores"]),
            overall_score=float(data["overall_score"]),
            summary_rationale=str(data.get("summary_rationale", "")),
            latency_ms=float(data.get("latency_ms", 0.0)),
            raw_metadata=dict(data.get("raw_metadata") or {}),
        )


@dataclass(frozen=True)
class GoldenLabel:
    """Human-annotated reference QA scores and rationales for a dialog."""

    dimension_scores: dict[str, int]
    overall_score: float
    rationales: dict[str, str] = field(default_factory=dict)
    notes: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any], rubric: Rubric | None = None) -> GoldenLabel:
        dim_scores = {str(k): int(v) for k, v in data["dimension_scores"].items()}
        overall = data.get("overall_score")
        if overall is None:
            if rubric is not None:
                overall = rubric.weighted_average(dim_scores)
            else:
                overall = round(sum(dim_scores.values()) / len(dim_scores), 4)
        return cls(
            dimension_scores=dim_scores,
            overall_score=float(overall),
            rationales={str(k): str(v) for k, v in (data.get("rationales") or {}).items()},
            notes=str(data.get("notes", "")),
        )


@dataclass(frozen=True)
class GoldenExample:
    """A dialog paired with its human-annotated golden QA label."""

    dialog: Dialog
    label: GoldenLabel
    tags: tuple[str, ...] = ()
    passthrough_metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any], rubric: Rubric | None = None) -> GoldenExample:
        if "dialogue" in data and "turns" not in data:
            dialog = Dialog.from_enterprise_dict(data)
            core_keys = {
                "journey_id",
                "journey_name",
                "journey_l3",
                "journey_l4",
                "dialogue",
                "human_label",
                "tags",
            }
            passthrough = {k: v for k, v in data.items() if k not in core_keys}
        else:
            dialog = Dialog.from_dict(data)
            core_keys = {
                "dialog_id",
                "category",
                "metadata",
                "turns",
                "human_label",
                "tags",
            }
            passthrough = {k: v for k, v in data.items() if k not in core_keys}
        label = GoldenLabel.from_dict(data["human_label"], rubric=rubric)
        return cls(
            dialog=dialog,
            label=label,
            tags=tuple(str(t) for t in (data.get("tags") or ())),
            passthrough_metadata=passthrough,
        )
