"""Reason quality evaluation: evidence grounding, rubric coverage, consistency, and judge rubric."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Sequence

from ..backends.base import ScoringBackend
from ..models import Dialog, DimensionScore, EvidenceQuote, Rubric, ScorecardResult
from ..prompts import build_reason_judge_system_prompt, build_reason_judge_user_prompt

JUDGE_CRITERIA = (
    "grounding",
    "specificity",
    "rubric_alignment",
    "actionability",
    "calibration",
)

_STOPWORDS = frozenset(
    {
        "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with", "at", "by",
        "is", "are", "was", "were", "be", "been", "being", "it", "this", "that", "as",
        "from", "your", "our", "you", "i", "we", "they", "my", "me", "have", "has", "had",
        "will", "would", "can", "could", "should", "do", "does", "did", "not", "no", "but",
    }
)

_POSITIVE_POLARITY = (
    "strong", "excellent", "exemplary", "clear", "concise", "accurate", "verified",
    "resolved", "completed", "empathetic", "sincerely", "polite", "warm", "protected",
    "compliant", "strengths:", "well-structured", "exceptional", "good", "solid",
    "proactive", "transparent", "safe", "thanked", "confirmed",
)

_NEGATIVE_POLARITY = (
    "weak", "poor", "severe", "violation", "failed", "unresolved", "inaccurate", "wrong",
    "contradict", "rude", "dismissive", "blaming", "jargon", "confusing", "terse",
    "skipped", "prohibited", "guess", "guessing", "error", "lacking", "missing",
    "unacceptable", "corrective", "issues:", "risked", "unsafe", "hostile", "cold",
)

_NEUTRAL_QUALIFIERS = ("adequate", "room to improve", "mixed", "moderate", "partial")


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s$%#@/-]", "", text.lower())).strip()


def _content_tokens(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]{2,}", text.lower())
    return {t for t in tokens if t not in _STOPWORDS}


def _jaccard(a: set[Any], b: set[Any]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class QuoteVerification:
    """Verification outcome for a single cited evidence quote."""

    dimension: str
    turn_id: int
    speaker: str
    quote: str
    matched_turn_id: int | None
    verbatim_match: bool
    turn_id_match: bool
    speaker_match: bool
    token_overlap: float
    is_grounded: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GroundingEval:
    """Evidence grounding audit for one scorecard."""

    total_quotes: int
    verbatim_matches: int
    grounded_quotes: int
    hallucinated_quotes: int
    citation_rate: float
    verbatim_match_rate: float
    grounding_score: float
    turn_id_accuracy: float
    speaker_accuracy: float
    details: tuple[QuoteVerification, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_quotes": self.total_quotes,
            "verbatim_matches": self.verbatim_matches,
            "grounded_quotes": self.grounded_quotes,
            "hallucinated_quotes": self.hallucinated_quotes,
            "citation_rate": self.citation_rate,
            "verbatim_match_rate": self.verbatim_match_rate,
            "grounding_score": self.grounding_score,
            "turn_id_accuracy": self.turn_id_accuracy,
            "speaker_accuracy": self.speaker_accuracy,
            "details": [d.to_dict() for d in self.details],
        }


def verify_quote(dialog: Dialog, dimension: str, evidence: EvidenceQuote) -> QuoteVerification:
    """Verify whether a cited quote genuinely appears in the dialog."""
    norm_quote = _normalize_text(evidence.quote)
    quote_tokens = _content_tokens(evidence.quote)

    # First check the cited turn_id directly.
    target_turn = dialog.turn_by_id(evidence.turn_id) if evidence.turn_id else None
    if target_turn is not None:
        norm_turn = _normalize_text(target_turn.text)
        if norm_quote and norm_quote in norm_turn:
            speaker_ok = (not evidence.speaker) or (
                evidence.speaker == target_turn.normalized_speaker()
            )
            return QuoteVerification(
                dimension=dimension,
                turn_id=evidence.turn_id,
                speaker=evidence.speaker,
                quote=evidence.quote,
                matched_turn_id=target_turn.turn_id,
                verbatim_match=True,
                turn_id_match=True,
                speaker_match=speaker_ok,
                token_overlap=1.0,
                is_grounded=True,
            )

    # Search across all turns for verbatim match (maybe turn_id was off by 1).
    for turn in dialog.turns:
        if norm_quote and norm_quote in _normalize_text(turn.text):
            speaker_ok = (not evidence.speaker) or (evidence.speaker == turn.normalized_speaker())
            return QuoteVerification(
                dimension=dimension,
                turn_id=evidence.turn_id,
                speaker=evidence.speaker,
                quote=evidence.quote,
                matched_turn_id=turn.turn_id,
                verbatim_match=True,
                turn_id_match=(evidence.turn_id == turn.turn_id),
                speaker_match=speaker_ok,
                token_overlap=1.0,
                is_grounded=True,
            )

    # Fallback: measure lexical containment against best-matching turn.
    best_overlap = 0.0
    best_turn = None
    if quote_tokens:
        for turn in dialog.turns:
            turn_tokens = _content_tokens(turn.text)
            overlap = len(quote_tokens & turn_tokens) / len(quote_tokens)
            if overlap > best_overlap:
                best_overlap = overlap
                best_turn = turn

    is_grounded = best_overlap >= 0.75 and best_turn is not None
    return QuoteVerification(
        dimension=dimension,
        turn_id=evidence.turn_id,
        speaker=evidence.speaker,
        quote=evidence.quote,
        matched_turn_id=best_turn.turn_id if is_grounded and best_turn else None,
        verbatim_match=False,
        turn_id_match=bool(is_grounded and best_turn and best_turn.turn_id == evidence.turn_id),
        speaker_match=bool(
            is_grounded
            and best_turn
            and ((not evidence.speaker) or best_turn.normalized_speaker() == evidence.speaker)
        ),
        token_overlap=round(best_overlap, 4),
        is_grounded=is_grounded,
    )


def evaluate_grounding(dialog: Dialog, scorecard: ScorecardResult) -> GroundingEval:
    """Audit all cited evidence quotes across a scorecard against the dialog transcript."""
    verifications: list[QuoteVerification] = []
    dims_with_quotes = 0
    for ds in scorecard.dimension_scores:
        if ds.evidence:
            dims_with_quotes += 1
        for ev in ds.evidence:
            verifications.append(verify_quote(dialog, ds.dimension, ev))

    total_dims = max(1, len(scorecard.dimension_scores))
    citation_rate = dims_with_quotes / total_dims
    total_quotes = len(verifications)

    if total_quotes == 0:
        return GroundingEval(
            total_quotes=0,
            verbatim_matches=0,
            grounded_quotes=0,
            hallucinated_quotes=0,
            citation_rate=0.0,
            verbatim_match_rate=0.0,
            grounding_score=0.0,
            turn_id_accuracy=0.0,
            speaker_accuracy=0.0,
            details=(),
        )

    verbatim = sum(1 for v in verifications if v.verbatim_match)
    grounded = sum(1 for v in verifications if v.is_grounded)
    turn_ok = sum(1 for v in verifications if v.turn_id_match)
    speaker_ok = sum(1 for v in verifications if v.speaker_match)
    hallucinated = total_quotes - grounded

    # Weighted grounding score blends quote verification (0.7) and citation coverage (0.3).
    grounding_score = 0.7 * (grounded / total_quotes) + 0.3 * citation_rate

    return GroundingEval(
        total_quotes=total_quotes,
        verbatim_matches=verbatim,
        grounded_quotes=grounded,
        hallucinated_quotes=hallucinated,
        citation_rate=round(citation_rate, 4),
        verbatim_match_rate=round(verbatim / total_quotes, 4),
        grounding_score=round(grounding_score, 4),
        turn_id_accuracy=round(turn_ok / total_quotes, 4),
        speaker_accuracy=round(speaker_ok / total_quotes, 4),
        details=tuple(verifications),
    )


@dataclass(frozen=True)
class RubricCoverageEval:
    """Checks whether all rubric dimensions are scored and explained using rubric concepts."""

    dimension_completeness: float
    rationale_presence_rate: float
    keyword_coverage_rate: float
    per_dimension_coverage: dict[str, float]
    missing_dimensions: tuple[str, ...]
    coverage_score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension_completeness": self.dimension_completeness,
            "rationale_presence_rate": self.rationale_presence_rate,
            "keyword_coverage_rate": self.keyword_coverage_rate,
            "per_dimension_coverage": dict(self.per_dimension_coverage),
            "missing_dimensions": list(self.missing_dimensions),
            "coverage_score": self.coverage_score,
        }


def evaluate_rubric_coverage(scorecard: ScorecardResult, rubric: Rubric) -> RubricCoverageEval:
    """Measure completeness and rubric concept coverage of dimension rationales."""
    missing: list[str] = []
    per_dim: dict[str, float] = {}
    rationale_present = 0

    for dim in rubric.dimensions:
        ds = scorecard.get_dimension(dim.name)
        if ds is None:
            missing.append(dim.name)
            per_dim[dim.name] = 0.0
            continue

        rationale_lower = ds.rationale.lower()
        if len(ds.rationale.split()) >= 5:
            rationale_present += 1

        if dim.rubric_keywords:
            hits = sum(1 for kw in dim.rubric_keywords if kw in rationale_lower)
            # Reaching >= 2 distinct rubric concept keywords achieves full credit (1.0).
            per_dim[dim.name] = round(min(1.0, hits / 2.0), 4)
        else:
            per_dim[dim.name] = 1.0 if ds.rationale else 0.0

    total = max(1, len(rubric.dimensions))
    completeness = (total - len(missing)) / total
    presence = rationale_present / total
    kw_rate = sum(per_dim.values()) / total
    score = 0.35 * completeness + 0.25 * presence + 0.40 * kw_rate

    return RubricCoverageEval(
        dimension_completeness=round(completeness, 4),
        rationale_presence_rate=round(presence, 4),
        keyword_coverage_rate=round(kw_rate, 4),
        per_dimension_coverage=per_dim,
        missing_dimensions=tuple(missing),
        coverage_score=round(score, 4),
    )


def _rationale_polarity(text: str) -> float:
    """Return sentiment polarity score in [-1, 1] aware of basic negation cues."""
    lower = text.lower()
    # Focus on the lead assessment sentence + explicit Strengths/Issues markers when present.
    pos = 0.0
    neg = 0.0
    for term in _POSITIVE_POLARITY:
        for match in re.finditer(r"(?<!\w)" + re.escape(term), lower):
            prefix = lower[max(0, match.start() - 18) : match.start()]
            if re.search(r"\b(no|not|without|lack of|absence of|never)\s+$", prefix):
                neg += 0.6
            else:
                pos += 1.0
    for term in _NEGATIVE_POLARITY:
        for match in re.finditer(r"(?<!\w)" + re.escape(term), lower):
            prefix = lower[max(0, match.start() - 20) : match.start()]
            if re.search(r"\b(no|not|without|absence of|zero|free of)\s+$", prefix):
                pos += 0.4
            else:
                neg += 1.0

    neutral_hits = sum(1.0 for q in _NEUTRAL_QUALIFIERS if q in lower)
    total = pos + neg + neutral_hits
    if total == 0.0:
        return 0.0
    return (pos - neg) / total


@dataclass(frozen=True)
class ConsistencyEval:
    """Internal consistency checks on scores, rationales, and weighted arithmetic."""

    arithmetic_consistent: bool
    arithmetic_delta: float
    polarity_alignment_rate: float
    per_dimension_aligned: dict[str, bool]
    consistency_score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_consistency(scorecard: ScorecardResult, rubric: Rubric) -> ConsistencyEval:
    """Check score-rationale polarity alignment and weighted overall arithmetic."""
    score_map = scorecard.score_map()
    if all(dim.name in score_map for dim in rubric.dimensions):
        expected_overall = rubric.weighted_average(score_map)
        delta = abs(scorecard.overall_score - expected_overall)
        arith_ok = delta <= 0.05
    else:
        delta = 1.0
        arith_ok = False

    aligned_map: dict[str, bool] = {}
    for ds in scorecard.dimension_scores:
        pol = _rationale_polarity(ds.rationale)
        if ds.score >= 4:
            aligned_map[ds.dimension] = pol >= -0.15
        elif ds.score <= 2:
            aligned_map[ds.dimension] = pol <= 0.15
        else:
            # Neutral score (3/5) allows balanced positive/negative rationale.
            aligned_map[ds.dimension] = -0.85 <= pol <= 0.85

    polarity_rate = sum(1 for ok in aligned_map.values() if ok) / max(1, len(aligned_map))
    score = 0.7 * polarity_rate + 0.3 * (1.0 if arith_ok else 0.0)

    return ConsistencyEval(
        arithmetic_consistent=arith_ok,
        arithmetic_delta=round(delta, 4),
        polarity_alignment_rate=round(polarity_rate, 4),
        per_dimension_aligned=aligned_map,
        consistency_score=round(score, 4),
    )


@dataclass(frozen=True)
class CrossRunStabilityEval:
    """Measures stability across multiple scoring passes of the same dialogs."""

    runs: int
    dialogs_compared: int
    mean_overall_std: float
    mean_dimension_range: float
    evidence_turn_jaccard: float
    rationale_token_jaccard: float
    stability_score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_cross_run_stability(run_batches: Sequence[Sequence[ScorecardResult]]) -> CrossRunStabilityEval:
    """Compare repeated scoring runs (each item is a batch of scorecards for the same dialogs)."""
    if len(run_batches) < 2:
        raise ValueError("Cross-run stability requires at least 2 scoring runs.")

    by_run = [{sc.dialog_id: sc for sc in batch} for batch in run_batches]
    common_ids = sorted(set.intersection(*(set(m.keys()) for m in by_run)))
    if not common_ids:
        raise ValueError("No common dialog_ids across scoring runs.")

    overall_stds: list[float] = []
    dim_ranges: list[float] = []
    turn_jaccards: list[float] = []
    token_jaccards: list[float] = []

    for did in common_ids:
        cards = [m[did] for m in by_run]
        overalls = [c.overall_score for c in cards]
        mean_o = sum(overalls) / len(overalls)
        std_o = (sum((v - mean_o) ** 2 for v in overalls) / len(overalls)) ** 0.5
        overall_stds.append(std_o)

        all_dims = sorted({ds.dimension for c in cards for ds in c.dimension_scores})
        for dname in all_dims:
            scores = [c.get_dimension(dname).score for c in cards if c.get_dimension(dname) is not None]
            if len(scores) >= 2:
                dim_ranges.append(float(max(scores) - min(scores)))

        # Pairwise Jaccard between run 0 and subsequent runs.
        base_turns = {ev.turn_id for ds in cards[0].dimension_scores for ev in ds.evidence}
        base_tokens = _content_tokens(" ".join(ds.rationale for ds in cards[0].dimension_scores))
        for other in cards[1:]:
            other_turns = {ev.turn_id for ds in other.dimension_scores for ev in ds.evidence}
            other_tokens = _content_tokens(" ".join(ds.rationale for ds in other.dimension_scores))
            turn_jaccards.append(_jaccard(base_turns, other_turns))
            token_jaccards.append(_jaccard(base_tokens, other_tokens))

    mean_std = sum(overall_stds) / len(overall_stds)
    mean_range = sum(dim_ranges) / max(1, len(dim_ranges))
    t_jac = sum(turn_jaccards) / max(1, len(turn_jaccards))
    r_jac = sum(token_jaccards) / max(1, len(token_jaccards))
    # Map std=0->1.0, std>=1.0->0.0 and blend with evidence/rationale overlap.
    score_stability = max(0.0, 1.0 - mean_std)
    stability = 0.5 * score_stability + 0.25 * t_jac + 0.25 * r_jac

    return CrossRunStabilityEval(
        runs=len(run_batches),
        dialogs_compared=len(common_ids),
        mean_overall_std=round(mean_std, 4),
        mean_dimension_range=round(mean_range, 4),
        evidence_turn_jaccard=round(t_jac, 4),
        rationale_token_jaccard=round(r_jac, 4),
        stability_score=round(stability, 4),
    )


@dataclass(frozen=True)
class JudgeRubricEval:
    """5-criterion meta-evaluation (1–5 scale) of rationale quality."""

    judge_backend: str
    criteria_scores: dict[str, int]
    criteria_comments: dict[str, str]
    average_score: float
    normalized_score: float
    overall_comment: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clamp_1_5(val: float) -> int:
    return max(1, min(5, int(round(val))))


def heuristic_judge_scorecard(
    dialog: Dialog,
    scorecard: ScorecardResult,
    rubric: Rubric,
    grounding: GroundingEval,
    coverage: RubricCoverageEval,
    consistency: ConsistencyEval,
) -> JudgeRubricEval:
    """Zero-key deterministic judge rubric evaluating rationale quality 1–5."""
    # 1. Grounding (1–5 from quote verification + citation rate).
    g_score = _clamp_1_5(1.0 + 4.0 * grounding.grounding_score)
    g_comment = (
        f"{grounding.verbatim_matches}/{grounding.total_quotes} verbatim quote matches; "
        f"citation rate {grounding.citation_rate:.0%}."
    )

    # 2. Specificity (mentions concrete words from dialog or numeric details/lengths).
    specific_hits = 0
    total_dims = max(1, len(scorecard.dimension_scores))
    for ds in scorecard.dimension_scores:
        has_detail = (
            len(ds.rationale.split()) >= 10
            and (
                bool(ds.evidence)
                or bool(re.search(r"\b(\d+(?:\.\d+)?|order|ticket|refund|policy|jargon|pii|password|cvv)\b", ds.rationale, re.I))
            )
        )
        if has_detail:
            specific_hits += 1
    spec_ratio = specific_hits / total_dims
    s_score = _clamp_1_5(1.0 + 4.0 * spec_ratio)
    s_comment = f"{specific_hits}/{total_dims} dimension rationales include concrete dialog-specific detail."

    # 3. Rubric Alignment (completeness + rubric keyword coverage).
    r_score = _clamp_1_5(1.0 + 4.0 * coverage.coverage_score)
    r_comment = f"Rubric keyword coverage {coverage.keyword_coverage_rate:.0%}, completeness {coverage.dimension_completeness:.0%}."

    # 4. Actionability (explains strengths, issues, or what to improve).
    action_hits = 0
    action_pat = r"\b(strengths?:|issues?:|improve|attention|next step|should|missing|verified|violation|protected|resolved|unresolved|apologiz|jargon|baseline)\b"
    for ds in scorecard.dimension_scores:
        if re.search(action_pat, ds.rationale, re.I):
            action_hits += 1
    if scorecard.summary_rationale and re.search(r"\b(improve|weakest|strongest|area|priority|strength)\b", scorecard.summary_rationale, re.I):
        action_ratio = min(1.0, (action_hits / total_dims) * 0.85 + 0.15)
    else:
        action_ratio = (action_hits / total_dims) * 0.85
    a_score = _clamp_1_5(1.0 + 4.0 * action_ratio)
    a_comment = f"{action_hits}/{total_dims} rationales highlight concrete strengths or improvement cues."

    # 5. Calibration (score–rationale polarity alignment + arithmetic consistency).
    c_score = _clamp_1_5(1.0 + 4.0 * consistency.consistency_score)
    c_comment = (
        f"Polarity alignment {consistency.polarity_alignment_rate:.0%}; "
        f"arithmetic consistent: {consistency.arithmetic_consistent}."
    )

    scores = {
        "grounding": g_score,
        "specificity": s_score,
        "rubric_alignment": r_score,
        "actionability": a_score,
        "calibration": c_score,
    }
    comments = {
        "grounding": g_comment,
        "specificity": s_comment,
        "rubric_alignment": r_comment,
        "actionability": a_comment,
        "calibration": c_comment,
    }
    avg = sum(scores.values()) / len(scores)
    return JudgeRubricEval(
        judge_backend="heuristic-judge-v1",
        criteria_scores=scores,
        criteria_comments=comments,
        average_score=round(avg, 4),
        normalized_score=round((avg - 1.0) / 4.0, 4),
        overall_comment=(
            f"Heuristic judge average {avg:.2f}/5.00 "
            f"(strongest: {max(scores, key=scores.get)}, weakest: {min(scores, key=scores.get)})."
        ),
    )


def llm_judge_scorecard(
    dialog: Dialog,
    scorecard: ScorecardResult,
    rubric: Rubric,
    judge_backend: ScoringBackend,
) -> JudgeRubricEval:
    """Audit rationale quality via an LLM-as-a-Judge backend."""
    raw = judge_backend.complete_json(
        build_reason_judge_system_prompt(),
        build_reason_judge_user_prompt(dialog, scorecard, rubric),
    )
    criteria_raw = raw.get("criteria") or {}
    scores: dict[str, int] = {}
    comments: dict[str, str] = {}
    for key in JUDGE_CRITERIA:
        entry = criteria_raw.get(key) or {}
        scores[key] = _clamp_1_5(float(entry.get("score", 3)))
        comments[key] = str(entry.get("comment", "")).strip()

    avg = sum(scores.values()) / len(scores)
    return JudgeRubricEval(
        judge_backend=f"{judge_backend.name}:{judge_backend.model}",
        criteria_scores=scores,
        criteria_comments=comments,
        average_score=round(avg, 4),
        normalized_score=round((avg - 1.0) / 4.0, 4),
        overall_comment=str(raw.get("overall_comment", "")).strip(),
    )


_ENTITY_PATTERN = re.compile(
    r"(?:#[A-Z0-9-]{3,}|\$\d+(?:\.\d{2})?|\b[A-Z]{2,4}-\d{3,}\b|\b\d+(?:\.\d+)?(?:-day|-hour|\s*(?:days?|hours?|minutes?))?\b|\b(?:cvv|cvc|ssn|pii|password|otp|jwt|idp|sso|dns|ttl|502|503|403)\b)",
    flags=re.IGNORECASE,
)


def extract_key_entities(text: str) -> set[str]:
    """Extract salient identifiers, amounts, numbers, and security/tech terms."""
    return {m.group(0).lower().strip() for m in _ENTITY_PATTERN.finditer(text)}


@dataclass(frozen=True)
class DimensionAlignment:
    """Lexical and entity overlap between AI rationale (+ evidence) and human reference rationale."""

    dimension: str
    token_precision: float
    token_recall: float
    token_f1: float
    token_jaccard: float
    entity_recall: float | None
    matched_entities: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "token_precision": self.token_precision,
            "token_recall": self.token_recall,
            "token_f1": self.token_f1,
            "token_jaccard": self.token_jaccard,
            "entity_recall": self.entity_recall,
            "matched_entities": list(self.matched_entities),
        }


@dataclass(frozen=True)
class RationaleAlignmentEval:
    """Dataset- or dialog-level comparison of AI rationales vs human reference rationales."""

    dimensions_compared: int
    mean_token_precision: float
    mean_token_recall: float
    mean_token_f1: float
    mean_token_jaccard: float
    mean_entity_recall: float | None
    per_dimension: dict[str, DimensionAlignment]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimensions_compared": self.dimensions_compared,
            "mean_token_precision": self.mean_token_precision,
            "mean_token_recall": self.mean_token_recall,
            "mean_token_f1": self.mean_token_f1,
            "mean_token_jaccard": self.mean_token_jaccard,
            "mean_entity_recall": self.mean_entity_recall,
            "per_dimension": {k: v.to_dict() for k, v in self.per_dimension.items()},
        }


def evaluate_rationale_alignment(
    scorecard: ScorecardResult,
    reference_rationales: dict[str, str],
) -> RationaleAlignmentEval | None:
    """Compare AI dimension rationales (and cited evidence) against human reference rationales."""
    per_dim: dict[str, DimensionAlignment] = {}
    for ds in scorecard.dimension_scores:
        ref_text = reference_rationales.get(ds.dimension, "").strip()
        if not ref_text:
            continue
        ai_text = " ".join([ds.rationale, *(ev.quote for ev in ds.evidence)])
        ai_tokens = _content_tokens(ai_text)
        ref_tokens = _content_tokens(ref_text)
        common = ai_tokens & ref_tokens

        prec = (len(common) / len(ai_tokens)) if ai_tokens else 0.0
        rec = (len(common) / len(ref_tokens)) if ref_tokens else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        jac = _jaccard(ai_tokens, ref_tokens)

        ref_entities = extract_key_entities(ref_text)
        ai_entities = extract_key_entities(ai_text)
        matched = sorted(ref_entities & ai_entities)
        ent_rec = (len(matched) / len(ref_entities)) if ref_entities else None

        per_dim[ds.dimension] = DimensionAlignment(
            dimension=ds.dimension,
            token_precision=round(prec, 4),
            token_recall=round(rec, 4),
            token_f1=round(f1, 4),
            token_jaccard=round(jac, 4),
            entity_recall=round(ent_rec, 4) if ent_rec is not None else None,
            matched_entities=tuple(matched),
        )

    if not per_dim:
        return None

    n = len(per_dim)
    ent_vals = [d.entity_recall for d in per_dim.values() if d.entity_recall is not None]
    return RationaleAlignmentEval(
        dimensions_compared=n,
        mean_token_precision=round(sum(d.token_precision for d in per_dim.values()) / n, 4),
        mean_token_recall=round(sum(d.token_recall for d in per_dim.values()) / n, 4),
        mean_token_f1=round(sum(d.token_f1 for d in per_dim.values()) / n, 4),
        mean_token_jaccard=round(sum(d.token_jaccard for d in per_dim.values()) / n, 4),
        mean_entity_recall=round(sum(ent_vals) / len(ent_vals), 4) if ent_vals else None,
        per_dimension=per_dim,
    )


@dataclass(frozen=True)
class DialogReasonEval:
    """Complete reason quality evaluation for one dialog scorecard."""

    dialog_id: str
    grounding: GroundingEval
    rubric_coverage: RubricCoverageEval
    consistency: ConsistencyEval
    judge: JudgeRubricEval
    composite_reason_score: float
    human_alignment: RationaleAlignmentEval | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialog_id": self.dialog_id,
            "composite_reason_score": self.composite_reason_score,
            "grounding": self.grounding.to_dict(),
            "rubric_coverage": self.rubric_coverage.to_dict(),
            "consistency": self.consistency.to_dict(),
            "judge": self.judge.to_dict(),
            "human_alignment": (
                self.human_alignment.to_dict() if self.human_alignment else None
            ),
        }


@dataclass(frozen=True)
class ReasonEvalSummary:
    """Dataset-level aggregated reason quality metrics."""

    count: int
    mean_grounding_score: float
    mean_verbatim_match_rate: float
    mean_citation_rate: float
    total_hallucinated_quotes: int
    mean_rubric_coverage_score: float
    mean_consistency_score: float
    arithmetic_pass_rate: float
    mean_judge_score: float
    judge_criteria_means: dict[str, float]
    judge_backend: str
    composite_reason_score: float
    cross_run_stability: CrossRunStabilityEval | None
    per_dialog: tuple[DialogReasonEval, ...]
    mean_human_alignment_f1: float | None = None
    mean_human_alignment_jaccard: float | None = None
    mean_human_entity_recall: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "mean_grounding_score": self.mean_grounding_score,
            "mean_verbatim_match_rate": self.mean_verbatim_match_rate,
            "mean_citation_rate": self.mean_citation_rate,
            "total_hallucinated_quotes": self.total_hallucinated_quotes,
            "mean_rubric_coverage_score": self.mean_rubric_coverage_score,
            "mean_consistency_score": self.mean_consistency_score,
            "arithmetic_pass_rate": self.arithmetic_pass_rate,
            "mean_judge_score": self.mean_judge_score,
            "judge_criteria_means": dict(self.judge_criteria_means),
            "judge_backend": self.judge_backend,
            "composite_reason_score": self.composite_reason_score,
            "mean_human_alignment_f1": self.mean_human_alignment_f1,
            "mean_human_alignment_jaccard": self.mean_human_alignment_jaccard,
            "mean_human_entity_recall": self.mean_human_entity_recall,
            "cross_run_stability": (
                self.cross_run_stability.to_dict() if self.cross_run_stability else None
            ),
            "per_dialog": [d.to_dict() for d in self.per_dialog],
        }


def evaluate_reason_quality_one(
    dialog: Dialog,
    scorecard: ScorecardResult,
    rubric: Rubric,
    judge_backend: ScoringBackend | None = None,
    reference_rationales: dict[str, str] | None = None,
) -> DialogReasonEval:
    """Run all reason quality evaluations on a single dialog scorecard."""
    grounding = evaluate_grounding(dialog, scorecard)
    coverage = evaluate_rubric_coverage(scorecard, rubric)
    consistency = evaluate_consistency(scorecard, rubric)

    if judge_backend is not None and judge_backend.supports_llm_judge:
        judge = llm_judge_scorecard(dialog, scorecard, rubric, judge_backend)
    else:
        judge = heuristic_judge_scorecard(dialog, scorecard, rubric, grounding, coverage, consistency)

    human_alignment = (
        evaluate_rationale_alignment(scorecard, reference_rationales)
        if reference_rationales
        else None
    )

    composite = (
        0.30 * grounding.grounding_score
        + 0.20 * coverage.coverage_score
        + 0.25 * consistency.consistency_score
        + 0.25 * judge.normalized_score
    )
    return DialogReasonEval(
        dialog_id=dialog.dialog_id,
        grounding=grounding,
        rubric_coverage=coverage,
        consistency=consistency,
        judge=judge,
        composite_reason_score=round(composite, 4),
        human_alignment=human_alignment,
    )


def evaluate_reason_quality(
    dialogs: Sequence[Dialog],
    scorecards: Sequence[ScorecardResult],
    rubric: Rubric,
    *,
    judge_backend: ScoringBackend | None = None,
    cross_run_batches: Sequence[Sequence[ScorecardResult]] | None = None,
    reference_rationales_by_id: dict[str, dict[str, str]] | None = None,
) -> ReasonEvalSummary:
    """Aggregate reason quality metrics across a dataset of dialogs and scorecards."""
    card_by_id = {sc.dialog_id: sc for sc in scorecards}
    per_dialog: list[DialogReasonEval] = []
    for dialog in dialogs:
        card = card_by_id.get(dialog.dialog_id)
        if card is not None:
            ref_rats = (
                reference_rationales_by_id.get(dialog.dialog_id)
                if reference_rationales_by_id
                else None
            )
            per_dialog.append(
                evaluate_reason_quality_one(
                    dialog,
                    card,
                    rubric,
                    judge_backend=judge_backend,
                    reference_rationales=ref_rats,
                )
            )

    if not per_dialog:
        raise ValueError("No overlapping dialog_ids found between dialogs and scorecards.")

    n = len(per_dialog)
    criteria_means = {
        key: round(sum(d.judge.criteria_scores[key] for d in per_dialog) / n, 4)
        for key in JUDGE_CRITERIA
    }
    stability = (
        evaluate_cross_run_stability(cross_run_batches)
        if cross_run_batches and len(cross_run_batches) >= 2
        else None
    )

    aligned_items = [d.human_alignment for d in per_dialog if d.human_alignment is not None]
    mean_f1 = (
        round(sum(a.mean_token_f1 for a in aligned_items) / len(aligned_items), 4)
        if aligned_items
        else None
    )
    mean_jac = (
        round(sum(a.mean_token_jaccard for a in aligned_items) / len(aligned_items), 4)
        if aligned_items
        else None
    )
    ent_items = [
        a.mean_entity_recall for a in aligned_items if a.mean_entity_recall is not None
    ]
    mean_ent = round(sum(ent_items) / len(ent_items), 4) if ent_items else None

    return ReasonEvalSummary(
        count=n,
        mean_grounding_score=round(sum(d.grounding.grounding_score for d in per_dialog) / n, 4),
        mean_verbatim_match_rate=round(sum(d.grounding.verbatim_match_rate for d in per_dialog) / n, 4),
        mean_citation_rate=round(sum(d.grounding.citation_rate for d in per_dialog) / n, 4),
        total_hallucinated_quotes=sum(d.grounding.hallucinated_quotes for d in per_dialog),
        mean_rubric_coverage_score=round(sum(d.rubric_coverage.coverage_score for d in per_dialog) / n, 4),
        mean_consistency_score=round(sum(d.consistency.consistency_score for d in per_dialog) / n, 4),
        arithmetic_pass_rate=round(
            sum(1 for d in per_dialog if d.consistency.arithmetic_consistent) / n, 4
        ),
        mean_judge_score=round(sum(d.judge.average_score for d in per_dialog) / n, 4),
        judge_criteria_means=criteria_means,
        judge_backend=per_dialog[0].judge.judge_backend,
        composite_reason_score=round(sum(d.composite_reason_score for d in per_dialog) / n, 4),
        cross_run_stability=stability,
        per_dialog=tuple(per_dialog),
        mean_human_alignment_f1=mean_f1,
        mean_human_alignment_jaccard=mean_jac,
        mean_human_entity_recall=mean_ent,
    )
