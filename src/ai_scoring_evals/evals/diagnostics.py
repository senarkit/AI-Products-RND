"""Failure analysis and top-disagreement diagnostics for AI QA scorecards."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from ..models import GoldenExample, ScorecardResult


@dataclass(frozen=True)
class DimensionDisagreement:
    """Single dimension where AI score diverged from human label."""

    dimension: str
    human_score: int
    ai_score: int
    signed_error: int
    human_rationale: str
    ai_rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "human_score": self.human_score,
            "ai_score": self.ai_score,
            "signed_error": self.signed_error,
            "human_rationale": self.human_rationale,
            "ai_rationale": self.ai_rationale,
        }


@dataclass(frozen=True)
class DialogDiagnostic:
    """Actionable failure diagnostic for a high-error or false-pass dialog."""

    dialog_id: str
    category: str
    human_overall: float
    ai_overall: float
    signed_error: float
    abs_error: float
    flags: tuple[str, ...]
    worst_dimensions: tuple[DimensionDisagreement, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "category": self.category,
            "human_overall": self.human_overall,
            "ai_overall": self.ai_overall,
            "signed_error": self.signed_error,
            "abs_error": self.abs_error,
            "flags": list(self.flags),
            "worst_dimensions": [d.to_dict() for d in self.worst_dimensions],
        }


def find_top_disagreements(
    examples: Sequence[GoldenExample],
    predictions: Sequence[ScorecardResult],
    *,
    pass_threshold: float = 3.5,
    top_k: int = 5,
    min_abs_error: float = 0.0,
) -> tuple[DialogDiagnostic, ...]:
    """Rank dialogs by severity of error / critical QA flags for targeted debugging."""
    pred_by_id = {p.dialog_id: p for p in predictions}
    diagnostics: list[DialogDiagnostic] = []

    for ex in examples:
        pred = pred_by_id.get(ex.dialog.dialog_id)
        if pred is None:
            continue

        signed = pred.overall_score - ex.label.overall_score
        abs_err = abs(signed)

        flags: list[str] = []
        if ex.label.overall_score < pass_threshold <= pred.overall_score:
            flags.append("false_pass")
        elif pred.overall_score < pass_threshold <= ex.label.overall_score:
            flags.append("false_fail")
        if abs_err >= 1.5:
            flags.append("large_overall_error")

        dim_diffs: list[DimensionDisagreement] = []
        for dim_name, h_score in ex.label.dimension_scores.items():
            ds = pred.get_dimension(dim_name)
            if ds is None:
                continue
            d_signed = ds.score - h_score
            if abs(d_signed) >= 1:
                dim_diffs.append(
                    DimensionDisagreement(
                        dimension=dim_name,
                        human_score=h_score,
                        ai_score=ds.score,
                        signed_error=d_signed,
                        human_rationale=ex.label.rationales.get(dim_name, ""),
                        ai_rationale=ds.rationale,
                    )
                )
            if h_score <= 2 and ds.score >= 4:
                flags.append(f"missed_{dim_name}_failure")

        dim_diffs.sort(key=lambda d: abs(d.signed_error), reverse=True)
        if abs_err < min_abs_error and not flags:
            continue

        diagnostics.append(
            DialogDiagnostic(
                dialog_id=ex.dialog.dialog_id,
                category=ex.dialog.category,
                human_overall=round(ex.label.overall_score, 4),
                ai_overall=round(pred.overall_score, 4),
                signed_error=round(signed, 4),
                abs_error=round(abs_err, 4),
                flags=tuple(flags),
                worst_dimensions=tuple(dim_diffs[:3]),
            )
        )

    # Prioritize false passes / missed critical failures, then largest absolute error.
    def _sort_key(d: DialogDiagnostic) -> tuple[int, float]:
        has_critical = any(
            f == "false_pass" or f.startswith("missed_") for f in d.flags
        )
        return (1 if has_critical else 0, d.abs_error)

    diagnostics.sort(key=_sort_key, reverse=True)
    return tuple(diagnostics[:top_k])
