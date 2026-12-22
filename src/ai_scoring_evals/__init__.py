"""Multi-dimensional AI QA scoring and evaluation suite for human–agent dialogs."""

from .models import (
    Dialog,
    DimensionScore,
    EvidenceQuote,
    GoldenExample,
    GoldenLabel,
    Rubric,
    RubricDimension,
    ScorecardResult,
    Turn,
)
from .rubric import DEFAULT_QA_RUBRIC, get_default_rubric
from .scorer import ConversationScorer

__all__ = [
    "DEFAULT_QA_RUBRIC",
    "ConversationScorer",
    "Dialog",
    "DimensionScore",
    "EvidenceQuote",
    "GoldenExample",
    "GoldenLabel",
    "Rubric",
    "RubricDimension",
    "ScorecardResult",
    "Turn",
    "get_default_rubric",
]
