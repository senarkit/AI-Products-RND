"""CI-ready quality gates validating score accuracy and rationale quality thresholds."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EvalThresholds:
    """Threshold configuration for automated EvalReport pass/fail gates."""

    max_overall_mae: float | None = 0.75
    min_overall_qwk: float | None = 0.75
    min_overall_pearson: float | None = 0.80
    max_severe_error_rate: float | None = 0.10
    max_false_pass_rate: float | None = 0.25
    min_grounding_score: float | None = 0.90
    max_hallucinated_quotes: int | None = 0
    min_rubric_coverage_score: float | None = 0.85
    min_consistency_score: float | None = 0.90
    min_judge_score: float | None = 3.80
    min_human_alignment_f1: float | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvalThresholds:
        known = set(cls.__dataclass_fields__.keys())
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    @classmethod
    def from_json_file(cls, path: str | Path) -> EvalThresholds:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(payload)


DEFAULT_THRESHOLDS = EvalThresholds()

STRICT_THRESHOLDS = EvalThresholds(
    max_overall_mae=0.50,
    min_overall_qwk=0.85,
    min_overall_pearson=0.90,
    max_severe_error_rate=0.05,
    max_false_pass_rate=0.10,
    min_grounding_score=0.98,
    max_hallucinated_quotes=0,
    min_rubric_coverage_score=0.95,
    min_consistency_score=0.95,
    min_judge_score=4.20,
    min_human_alignment_f1=0.20,
)


@dataclass(frozen=True)
class GateCheck:
    """Single quality gate check outcome."""

    name: str
    operator: str
    threshold: float | int
    actual: float | int | None
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GateResult:
    """Aggregate pass/fail result across all configured quality gates."""

    passed: bool
    passed_count: int
    total_count: int
    checks: tuple[GateCheck, ...]

    def failed_checks(self) -> list[GateCheck]:
        return [c for c in self.checks if not c.passed]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "passed_count": self.passed_count,
            "total_count": self.total_count,
            "checks": [c.to_dict() for c in self.checks],
        }


def _check_min(name: str, actual: float | int | None, threshold: float | int | None) -> GateCheck | None:
    if threshold is None:
        return None
    ok = actual is not None and actual >= threshold - 1e-9
    return GateCheck(name=name, operator=">=", threshold=threshold, actual=actual, passed=ok)


def _check_max(name: str, actual: float | int | None, threshold: float | int | None) -> GateCheck | None:
    if threshold is None:
        return None
    ok = actual is not None and actual <= threshold + 1e-9
    return GateCheck(name=name, operator="<=", threshold=threshold, actual=actual, passed=ok)


def evaluate_gates(
    report: Any,
    thresholds: EvalThresholds | None = None,
) -> GateResult:
    """Check an EvalReport (or its serialized dict) against quality thresholds."""
    cfg = thresholds or DEFAULT_THRESHOLDS
    data = report.to_dict() if hasattr(report, "to_dict") else report
    se = data["score_eval"]
    overall = se["overall"]
    pf = se.get("pass_fail") or {}
    re_ = data["reason_eval"]

    candidates = [
        _check_max("overall_mae", overall.get("mae"), cfg.max_overall_mae),
        _check_min("overall_qwk", overall.get("qwk"), cfg.min_overall_qwk),
        _check_min("overall_pearson", overall.get("pearson"), cfg.min_overall_pearson),
        _check_max("severe_error_rate", overall.get("severe_error_rate"), cfg.max_severe_error_rate),
        _check_max("false_pass_rate", pf.get("false_pass_rate"), cfg.max_false_pass_rate),
        _check_min("grounding_score", re_.get("mean_grounding_score"), cfg.min_grounding_score),
        _check_max("hallucinated_quotes", re_.get("total_hallucinated_quotes"), cfg.max_hallucinated_quotes),
        _check_min("rubric_coverage_score", re_.get("mean_rubric_coverage_score"), cfg.min_rubric_coverage_score),
        _check_min("consistency_score", re_.get("mean_consistency_score"), cfg.min_consistency_score),
        _check_min("judge_score", re_.get("mean_judge_score"), cfg.min_judge_score),
        _check_min(
            "human_alignment_f1",
            re_.get("mean_human_alignment_f1"),
            cfg.min_human_alignment_f1,
        ),
    ]
    checks = tuple(c for c in candidates if c is not None)
    passed_count = sum(1 for c in checks if c.passed)
    return GateResult(
        passed=(passed_count == len(checks)),
        passed_count=passed_count,
        total_count=len(checks),
        checks=checks,
    )
