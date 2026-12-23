"""GovernanceGateAgent: tiered release verdict and Model/Data Card summary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from ..evals.gates import (
    DEFAULT_THRESHOLDS,
    EvalThresholds,
    GateCheck,
    GateResult,
    evaluate_gates,
    resolve_thresholds,
)

_DEFAULT_LIMITATIONS = (
    "Scores are generated solely from cleaned dialogue turns; external metadata is quarantined.",
    "Small sample sizes (n < 20) trigger wider bootstrap confidence intervals and low_sample_warning.",
    "Automated checks supplement, and do not replace, AQM Quality Team stratified human QA audits.",
)


@dataclass(frozen=True)
class ModelCardSummary:
    """Compact Model/Data Card documenting scoring inputs, quarantine policy, and verdict."""

    rubric_name: str
    backend: str
    model: str
    num_dialogs: int
    active_inputs: tuple[str, ...]
    quarantined_fields: tuple[str, ...]
    limitations: tuple[str, ...]
    release_verdict: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rubric_name": self.rubric_name,
            "backend": self.backend,
            "model": self.model,
            "num_dialogs": self.num_dialogs,
            "active_inputs": list(self.active_inputs),
            "quarantined_fields": list(self.quarantined_fields),
            "limitations": list(self.limitations),
            "release_verdict": self.release_verdict,
        }


@dataclass(frozen=True)
class GovernanceVerdict:
    """Tiered governance release verdict with blockers, warnings, and Model Card."""

    tier: str
    verdict: str  # "ALLOW" | "WARN_ESCALATE" | "BLOCK"
    passed: bool
    blockers: tuple[GateCheck, ...]
    warnings: tuple[GateCheck, ...]
    gate_result: GateResult
    model_card: ModelCardSummary
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "verdict": self.verdict,
            "passed": self.passed,
            "blockers": [b.to_dict() for b in self.blockers],
            "warnings": [w.to_dict() for w in self.warnings],
            "gate_result": self.gate_result.to_dict(),
            "model_card": self.model_card.to_dict(),
            "summary": self.summary,
        }


class GovernanceGateAgent:
    """Evaluates tiered quality gates and emits release verdict + Model/Data Card."""

    name = "GovernanceGateAgent"

    def run(
        self,
        report: Any,
        *,
        thresholds: EvalThresholds | str | None = None,
        backend: str | None = None,
        model: str | None = None,
        rubric_name: str | None = None,
        num_dialogs: int | None = None,
        active_inputs: Sequence[str] = ("dialogue",),
        quarantined_fields: Sequence[str] = (
            "resolved",
            "passthrough_metadata",
            "human_label",
            "qa_status",
        ),
        limitations: Sequence[str] | None = None,
    ) -> GovernanceVerdict:
        """Apply tier thresholds to an eval report/bundle and build GovernanceVerdict."""
        if isinstance(thresholds, str):
            cfg = resolve_thresholds(thresholds)
        elif thresholds is None:
            cfg = DEFAULT_THRESHOLDS
        else:
            cfg = thresholds

        gate_result = evaluate_gates(report, cfg)
        failed = gate_result.failed_checks()
        blockers = tuple(c for c in failed if c.severity == "blocker")
        warnings = tuple(c for c in failed if c.severity != "blocker")

        data = report.to_dict() if hasattr(report, "to_dict") else report
        resolved_rubric = rubric_name or str(data.get("rubric_name", "unknown"))
        resolved_backend = backend or str(data.get("backend", "unknown"))
        resolved_model = model or str(data.get("model", "unknown"))
        resolved_num = (
            num_dialogs
            if num_dialogs is not None
            else int(
                data.get("num_dialogs")
                or ((data.get("score_eval") or {}).get("overall") or {}).get("count")
                or 0
            )
        )

        lim_list = list(limitations) if limitations is not None else list(_DEFAULT_LIMITATIONS)
        if resolved_num < 20:
            note = f"Low evaluation sample size (num_dialogs={resolved_num} < 20)."
            if note not in lim_list:
                lim_list.append(note)

        model_card = ModelCardSummary(
            rubric_name=resolved_rubric,
            backend=resolved_backend,
            model=resolved_model,
            num_dialogs=resolved_num,
            active_inputs=tuple(active_inputs),
            quarantined_fields=tuple(quarantined_fields),
            limitations=tuple(lim_list),
            release_verdict=gate_result.verdict,
        )

        summary = (
            f"[{gate_result.tier.upper()}] Verdict={gate_result.verdict} "
            f"({gate_result.passed_count}/{gate_result.total_count} passed, "
            f"{len(blockers)} blocker(s), {len(warnings)} warning(s)). "
            f"Active inputs: {', '.join(model_card.active_inputs)}; "
            f"quarantined: {', '.join(model_card.quarantined_fields)}."
        )

        return GovernanceVerdict(
            tier=gate_result.tier,
            verdict=gate_result.verdict,
            passed=gate_result.passed,
            blockers=blockers,
            warnings=warnings,
            gate_result=gate_result,
            model_card=model_card,
            summary=summary,
        )
