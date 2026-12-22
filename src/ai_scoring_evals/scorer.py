"""ConversationScorer orchestrating rubric validation, backends, and weighted aggregation."""

from __future__ import annotations

import time
from typing import Any

from .backends import ScoringBackend, create_backend
from .models import (
    Dialog,
    DimensionScore,
    EvidenceQuote,
    Rubric,
    ScorecardResult,
    normalize_speaker,
)
from .rubric import get_default_rubric


class ConversationScorer:
    """Scores human–agent dialogs against a weighted multi-dimensional QA rubric."""

    def __init__(
        self,
        backend: ScoringBackend | str = "auto",
        rubric: Rubric | None = None,
        *,
        model: str | None = None,
    ) -> None:
        self.rubric = rubric or get_default_rubric()
        self.backend = (
            create_backend(backend, model=model) if isinstance(backend, str) else backend
        )

    def score(self, dialog: Dialog) -> ScorecardResult:
        """Score a single dialog and return a validated ScorecardResult."""
        t0 = time.perf_counter()
        raw = self.backend.score_dialog(dialog, self.rubric)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return self._normalize_result(dialog, raw, latency_ms)

    def score_batch(self, dialogs: list[Dialog]) -> list[ScorecardResult]:
        """Score multiple dialogs sequentially using the configured backend."""
        return [self.score(dialog) for dialog in dialogs]

    def _normalize_result(
        self,
        dialog: Dialog,
        raw: dict[str, Any],
        latency_ms: float,
    ) -> ScorecardResult:
        raw_dims = raw.get("dimensions")
        if not isinstance(raw_dims, dict):
            raise ValueError("Backend response must include a 'dimensions' dictionary.")

        dimension_scores: list[DimensionScore] = []
        score_map: dict[str, int] = {}

        for dim in self.rubric.dimensions:
            entry = raw_dims.get(dim.name)
            if not isinstance(entry, dict):
                raise ValueError(
                    f"Backend '{self.backend.name}' omitted required dimension '{dim.name}'."
                )

            raw_score = entry.get("score")
            if raw_score is None:
                raise ValueError(f"Dimension '{dim.name}' is missing 'score'.")

            numeric = float(raw_score)
            clamped = max(self.rubric.min_score, min(self.rubric.max_score, int(round(numeric))))
            rationale = str(entry.get("rationale", "")).strip()

            quotes: list[EvidenceQuote] = []
            for item in entry.get("evidence") or []:
                if not isinstance(item, dict):
                    continue
                quote_text = str(item.get("quote", "")).strip()
                if not quote_text:
                    continue
                turn_id = int(item.get("turn_id", 0))
                speaker = normalize_speaker(str(item.get("speaker", "")))
                quotes.append(EvidenceQuote(turn_id=turn_id, speaker=speaker, quote=quote_text))

            dimension_scores.append(
                DimensionScore(
                    dimension=dim.name,
                    score=clamped,
                    weight=dim.weight,
                    rationale=rationale,
                    evidence=tuple(quotes),
                )
            )
            score_map[dim.name] = clamped

        overall = self.rubric.weighted_average(score_map)
        summary = str(raw.get("summary_rationale", "")).strip()
        if not summary:
            summary = f"Overall weighted QA score: {overall:.2f}/{self.rubric.max_score}."

        return ScorecardResult(
            dialog_id=dialog.dialog_id,
            backend=self.backend.name,
            model=self.backend.model,
            rubric_name=self.rubric.name,
            dimension_scores=tuple(dimension_scores),
            overall_score=overall,
            summary_rationale=summary,
            latency_ms=latency_ms,
        )
