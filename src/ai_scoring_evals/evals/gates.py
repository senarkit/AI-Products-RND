"""CI-ready quality gates validating score accuracy and rationale quality thresholds."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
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
    tier: str = "default"
    severity_by_check: dict[str, str] = field(default_factory=dict)
    min_dialogs: int | None = None
    min_krippendorff_alpha: float | None = None
    max_ece: float | None = None
    min_compliance_critical_recall: float | None = None
    min_empathy_critical_recall: float | None = None
    max_escalation_rate: float | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvalThresholds:
        known = set(cls.__dataclass_fields__.keys())
        filtered = {k: v for k, v in data.items() if k in known}
        if "severity_by_check" in filtered and filtered["severity_by_check"] is not None:
            filtered["severity_by_check"] = dict(filtered["severity_by_check"])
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
    tier="strict",
)

DEV_THRESHOLDS = EvalThresholds(
    max_overall_mae=1.00,
    min_overall_qwk=0.55,
    min_overall_pearson=0.65,
    max_severe_error_rate=0.20,
    max_false_pass_rate=0.40,
    min_grounding_score=0.80,
    max_hallucinated_quotes=2,
    min_rubric_coverage_score=0.70,
    min_consistency_score=0.80,
    min_judge_score=3.20,
    tier="dev",
    severity_by_check={
        "overall_qwk": "warn",
        "overall_pearson": "warn",
        "severe_error_rate": "warn",
        "false_pass_rate": "warn",
        "grounding_score": "warn",
        "rubric_coverage_score": "warn",
        "consistency_score": "warn",
        "judge_score": "warn",
    },
    min_dialogs=1,
)

STAGING_THRESHOLDS = EvalThresholds(
    max_overall_mae=0.75,
    min_overall_qwk=0.75,
    min_overall_pearson=0.80,
    max_severe_error_rate=0.10,
    max_false_pass_rate=0.25,
    min_grounding_score=0.90,
    max_hallucinated_quotes=0,
    min_rubric_coverage_score=0.85,
    min_consistency_score=0.90,
    min_judge_score=3.80,
    tier="staging",
    severity_by_check={
        "krippendorff_alpha": "warn",
        "ece": "warn",
        "empathy_critical_recall": "warn",
        "escalation_rate": "warn",
    },
    min_dialogs=10,
    min_krippendorff_alpha=0.65,
    max_ece=0.20,
    min_compliance_critical_recall=0.80,
    min_empathy_critical_recall=0.75,
    max_escalation_rate=0.45,
)

PROD_RELEASE_THRESHOLDS = EvalThresholds(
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
    tier="prod_release",
    min_dialogs=20,
    min_krippendorff_alpha=0.80,
    max_ece=0.10,
    min_compliance_critical_recall=0.95,
    min_empathy_critical_recall=0.90,
    max_escalation_rate=0.30,
)

TIER_THRESHOLDS: dict[str, EvalThresholds] = {
    "dev": DEV_THRESHOLDS,
    "staging": STAGING_THRESHOLDS,
    "prod_release": PROD_RELEASE_THRESHOLDS,
    "default": DEFAULT_THRESHOLDS,
    "strict": STRICT_THRESHOLDS,
}


def resolve_thresholds(spec: str) -> EvalThresholds:
    """Resolve a named tier profile or path to a JSON thresholds file."""
    key = spec.strip().lower()
    if key in TIER_THRESHOLDS:
        return TIER_THRESHOLDS[key]
    return EvalThresholds.from_json_file(spec)


@dataclass(frozen=True)
class GateCheck:
    """Single quality gate check outcome."""

    name: str
    operator: str
    threshold: float | int
    actual: float | int | None
    passed: bool
    severity: str = "blocker"  # "blocker" | "warn"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GateResult:
    """Aggregate pass/fail result across all configured quality gates."""

    passed: bool
    passed_count: int
    total_count: int
    checks: tuple[GateCheck, ...]
    tier: str = "default"
    blockers_failed: int = 0
    warnings_count: int = 0
    verdict: str = "ALLOW"  # "ALLOW" | "WARN_ESCALATE" | "BLOCK"

    def failed_checks(self) -> list[GateCheck]:
        return [c for c in self.checks if not c.passed]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "passed_count": self.passed_count,
            "total_count": self.total_count,
            "tier": self.tier,
            "blockers_failed": self.blockers_failed,
            "warnings_count": self.warnings_count,
            "verdict": self.verdict,
            "checks": [c.to_dict() for c in self.checks],
        }


def _check_min(
    name: str,
    actual: float | int | None,
    threshold: float | int | None,
    severity: str = "blocker",
) -> GateCheck | None:
    if threshold is None:
        return None
    ok = actual is not None and actual >= threshold - 1e-9
    return GateCheck(
        name=name,
        operator=">=",
        threshold=threshold,
        actual=actual,
        passed=ok,
        severity=severity,
    )


def _check_max(
    name: str,
    actual: float | int | None,
    threshold: float | int | None,
    severity: str = "blocker",
) -> GateCheck | None:
    if threshold is None:
        return None
    ok = actual is not None and actual <= threshold + 1e-9
    return GateCheck(
        name=name,
        operator="<=",
        threshold=threshold,
        actual=actual,
        passed=ok,
        severity=severity,
    )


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
    crit = se.get("critical_failures") or {}
    re_ = data["reason_eval"]
    cal = data.get("calibration") or se.get("calibration") or {}
    routing = data.get("routing_summary") or data.get("routing") or {}
    k_alpha = data.get("krippendorff_alpha")
    if k_alpha is None:
        k_alpha = se.get("krippendorff_alpha")
    num_dialogs = data.get("num_dialogs")
    if num_dialogs is None:
        num_dialogs = overall.get("count")

    def _sev(name: str) -> str:
        return cfg.severity_by_check.get(name, "blocker")

    candidates = [
        _check_max("overall_mae", overall.get("mae"), cfg.max_overall_mae, _sev("overall_mae")),
        _check_min("overall_qwk", overall.get("qwk"), cfg.min_overall_qwk, _sev("overall_qwk")),
        _check_min("overall_pearson", overall.get("pearson"), cfg.min_overall_pearson, _sev("overall_pearson")),
        _check_max("severe_error_rate", overall.get("severe_error_rate"), cfg.max_severe_error_rate, _sev("severe_error_rate")),
        _check_max("false_pass_rate", pf.get("false_pass_rate"), cfg.max_false_pass_rate, _sev("false_pass_rate")),
        _check_min("grounding_score", re_.get("mean_grounding_score"), cfg.min_grounding_score, _sev("grounding_score")),
        _check_max("hallucinated_quotes", re_.get("total_hallucinated_quotes"), cfg.max_hallucinated_quotes, _sev("hallucinated_quotes")),
        _check_min("rubric_coverage_score", re_.get("mean_rubric_coverage_score"), cfg.min_rubric_coverage_score, _sev("rubric_coverage_score")),
        _check_min("consistency_score", re_.get("mean_consistency_score"), cfg.min_consistency_score, _sev("consistency_score")),
        _check_min("judge_score", re_.get("mean_judge_score"), cfg.min_judge_score, _sev("judge_score")),
        _check_min(
            "human_alignment_f1",
            re_.get("mean_human_alignment_f1"),
            cfg.min_human_alignment_f1,
            _sev("human_alignment_f1"),
        ),
        _check_min("min_dialogs", num_dialogs, cfg.min_dialogs, _sev("min_dialogs")),
        _check_min("krippendorff_alpha", k_alpha, cfg.min_krippendorff_alpha, _sev("krippendorff_alpha")),
        _check_max("ece", cal.get("ece"), cfg.max_ece, _sev("ece")),
        _check_min(
            "compliance_critical_recall",
            (crit.get("compliance") or {}).get("recall"),
            cfg.min_compliance_critical_recall,
            _sev("compliance_critical_recall"),
        ),
        _check_min(
            "empathy_critical_recall",
            (crit.get("empathy") or {}).get("recall"),
            cfg.min_empathy_critical_recall,
            _sev("empathy_critical_recall"),
        ),
        _check_max(
            "escalation_rate",
            routing.get("escalated_rate"),
            cfg.max_escalation_rate,
            _sev("escalation_rate"),
        ),
    ]
    checks = tuple(c for c in candidates if c is not None)
    passed_count = sum(1 for c in checks if c.passed)
    blockers_failed = sum(1 for c in checks if not c.passed and c.severity == "blocker")
    warnings_count = sum(1 for c in checks if not c.passed and c.severity != "blocker")

    if blockers_failed > 0:
        verdict = "BLOCK"
        overall_passed = False
    elif warnings_count > 0:
        verdict = "WARN_ESCALATE"
        overall_passed = True
    else:
        verdict = "ALLOW"
        overall_passed = True

    return GateResult(
        passed=overall_passed,
        passed_count=passed_count,
        total_count=len(checks),
        checks=checks,
        tier=cfg.tier,
        blockers_failed=blockers_failed,
        warnings_count=warnings_count,
        verdict=verdict,
    )
