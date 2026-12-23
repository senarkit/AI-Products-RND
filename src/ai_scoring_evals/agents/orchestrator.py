"""LeadOrchestrator coordinating the 7 specialist agents (Layers 0–6) with immutable PipelineTrace."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from ..backends.base import ScoringBackend
from ..evals.gates import DEV_THRESHOLDS, EvalThresholds, resolve_thresholds
from ..evals.runner import DialogEvalBreakdown, EvalReport
from ..models import GoldenExample, GoldenLabel, ScorecardResult
from ..rubric import Rubric, get_default_rubric
from .diagnostics_agent import DiagnosticsAgent, DiagnosticsBundle
from .eval_agent import EvalAgent, EvaluationBundle
from .evidence_auditor import EvidenceAuditBundle, EvidenceAuditorAgent
from .governance_gate import GovernanceGateAgent, GovernanceVerdict
from .ingestion_cleaner import CleanedEnvelope, IngestionCleanerAgent
from .research_agent import ResearchAgent, ResearchDossier
from .scoring_agent import ScoringAgent, ScoringDecision


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_json(obj: Any) -> str:
    payload = json.dumps(obj, sort_keys=True, default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()[:16]


@dataclass(frozen=True)
class AgentTraceEvent:
    """Single immutable audit trace entry emitted by one specialist agent."""

    trace_id: str
    step_index: int
    layer: str
    agent: str
    status: str  # "OK" | "WARN" | "BLOCK"
    started_at_utc: str
    latency_ms: float
    input_hash: str
    output_hash: str
    summary: str
    metrics: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["warnings"] = list(self.warnings)
        return data


@dataclass(frozen=True)
class PipelineTrace:
    """Complete ordered execution lineage for a single orchestrator run."""

    run_id: str
    schema_version: str
    tier: str
    events: tuple[AgentTraceEvent, ...]

    def total_latency_ms(self) -> float:
        return round(sum(e.latency_ms for e in self.events), 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "schema_version": self.schema_version,
            "tier": self.tier,
            "total_latency_ms": self.total_latency_ms(),
            "events": [e.to_dict() for e in self.events],
        }


@dataclass(frozen=True)
class PipelineResult:
    """End-to-end output of the 7-agent AQM AI Scoring & Evals pipeline."""

    run_id: str
    backend: str
    model: str
    tier: str
    num_input_records: int
    num_scored_records: int
    envelopes: tuple[CleanedEnvelope, ...]
    dossiers: tuple[ResearchDossier, ...]
    decisions: tuple[ScoringDecision, ...]
    evidence_audit: EvidenceAuditBundle
    evaluation: EvaluationBundle | None
    diagnostics: DiagnosticsBundle | None
    governance: GovernanceVerdict | None
    pipeline_trace: PipelineTrace
    report: EvalReport | None = None

    def to_dict(self, *, include_dialogs: bool = True) -> dict[str, Any]:
        records_out: list[dict[str, Any]] = []
        dossier_by_id = {d.journey_id: d for d in self.dossiers}
        decision_by_id = {d.dialog_id: d for d in self.decisions}
        reason_by_id = {
            r.dialog_id: r for r in self.evidence_audit.per_dialog_reason
        }
        internal_by_id = {
            c.dialog_id: c for c in self.evidence_audit.internal_consistencies
        }
        route_by_id = (
            {r.dialog_id: r for r in self.diagnostics.routing_summary.decisions}
            if self.diagnostics
            else {}
        )
        diag_by_id = (
            {d.dialog_id: d for d in self.diagnostics.top_disagreements}
            if self.diagnostics
            else {}
        )
        for env in self.envelopes:
            did = env.journey_id
            rec: dict[str, Any] = {
                "journey_id": did,
                "journey_name": env.journey_name,
                "journey_l3": env.journey_l3,
                "journey_l4": env.journey_l4,
                "passthrough_metadata": dict(env.passthrough_metadata),
                "cleaning_audit": env.audit.to_dict(),
                "human_label": (
                    {
                        "dimension_scores": dict(env.human_label.dimension_scores),
                        "overall_score": env.human_label.overall_score,
                        "rationales": dict(env.human_label.rationales),
                        "notes": env.human_label.notes,
                    }
                    if env.human_label
                    else None
                ),
                "research_dossier": (
                    dossier_by_id[did].to_dict() if did in dossier_by_id else None
                ),
                "scoring_decision": (
                    decision_by_id[did].to_dict() if did in decision_by_id else None
                ),
                "reason_eval": (
                    reason_by_id[did].to_dict() if did in reason_by_id else None
                ),
                "internal_consistency": (
                    internal_by_id[did].to_dict() if did in internal_by_id else None
                ),
                "routing_decision": (
                    route_by_id[did].to_dict() if did in route_by_id else None
                ),
                "diagnostic": (
                    diag_by_id[did].to_dict() if did in diag_by_id else None
                ),
            }
            if include_dialogs and env.dialog is not None:
                rec["dialogue"] = [t.to_dict() for t in env.dialog.turns]
            records_out.append(rec)

        return {
            "schema_version": "3.2",
            "run_id": self.run_id,
            "backend": self.backend,
            "model": self.model,
            "tier": self.tier,
            "num_input_records": self.num_input_records,
            "num_scored_records": self.num_scored_records,
            "score_eval": self.evaluation.score_eval.to_dict() if self.evaluation else None,
            "reason_eval": self.evidence_audit.summary_metrics,
            "evaluation_stats": (
                {
                    "overall_mae_ci": self.evaluation.overall_mae_ci.to_dict() if self.evaluation.overall_mae_ci else None,
                    "overall_qwk_ci": self.evaluation.overall_qwk_ci.to_dict() if self.evaluation.overall_qwk_ci else None,
                    "pass_fail_f1_ci": self.evaluation.pass_fail_f1_ci.to_dict() if self.evaluation.pass_fail_f1_ci else None,
                    "linear_kappa": self.evaluation.linear_kappa,
                    "krippendorff_alpha": self.evaluation.krippendorff_alpha,
                    "calibration": self.evaluation.calibration.to_dict() if self.evaluation.calibration else None,
                    "by_journey_name": {k: dict(v) for k, v in self.evaluation.by_journey_name.items()},
                    "by_journey_l3": {k: dict(v) for k, v in self.evaluation.by_journey_l3.items()},
                    "by_journey_l4": {k: dict(v) for k, v in self.evaluation.by_journey_l4.items()},
                }
                if self.evaluation
                else None
            ),
            "diagnostics": self.diagnostics.to_dict() if self.diagnostics else None,
            "governance": self.governance.to_dict() if self.governance else None,
            "pipeline_trace": self.pipeline_trace.to_dict(),
            "breakdowns": (
                [b.to_dict() for b in self.report.breakdowns] if self.report else []
            ),
            "top_disagreements": (
                [d.to_dict() for d in self.report.top_disagreements] if self.report else []
            ),
            "gates": (
                self.governance.gate_result.to_dict() if self.governance else None
            ),
            "scorecards": [d.scorecard.to_dict() for d in self.decisions],
            "records": records_out,
        }


class LeadOrchestrator:
    """Coordinates all 7 specialist agents (Layers 0–6) and records immutable lineage."""

    def __init__(
        self,
        *,
        backend: ScoringBackend | str = "heuristic",
        model: str | None = None,
        judge_backend: ScoringBackend | None = None,
        base_rubric: Rubric | None = None,
        cleaner: IngestionCleanerAgent | None = None,
        researcher: ResearchAgent | None = None,
        scorer: ScoringAgent | None = None,
        auditor: EvidenceAuditorAgent | None = None,
        evaluator: EvalAgent | None = None,
        diagnostics: DiagnosticsAgent | None = None,
        governance: GovernanceGateAgent | None = None,
    ) -> None:
        self.base_rubric = base_rubric or get_default_rubric()
        self.cleaner = cleaner or IngestionCleanerAgent()
        self.researcher = researcher or ResearchAgent()
        self.scorer = scorer or ScoringAgent(
            backend=backend, model=model, base_rubric=self.base_rubric
        )
        self.judge_backend = judge_backend
        self.auditor = auditor or EvidenceAuditorAgent()
        self.evaluator = evaluator or EvalAgent()
        self.diagnostics = diagnostics or DiagnosticsAgent()
        self.governance = governance or GovernanceGateAgent()

    def run(
        self,
        raw_records: Sequence[dict[str, Any] | str],
        *,
        tier: str | EvalThresholds = "dev",
        repeats: int = 1,
        pass_threshold: float = 3.5,
        top_k_disagreements: int = 5,
        sample_rate: float = 0.05,
        min_per_stratum: int = 1,
        seed: int = 42,
        n_resamples: int = 1000,
    ) -> PipelineResult:
        """Execute Layers 0 → 6 sequentially with strict input-schema isolation."""
        thresholds = resolve_thresholds(tier) if isinstance(tier, str) else tier
        tier_label = thresholds.tier or (tier if isinstance(tier, str) else "dev")
        run_id = f"aqm_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
        events: list[AgentTraceEvent] = []

        # Layer 0: IngestionCleanerAgent
        t0 = time.perf_counter()
        started = _utc_now()
        envelopes = self.cleaner.clean_batch(raw_records)
        scorable_envs = [e for e in envelopes if e.audit.safe_to_score and e.dialog is not None]
        quarantined_count = len(envelopes) - len(scorable_envs)
        pii_total = sum(r.count for e in envelopes for r in e.audit.pii_redactions)
        sig_total = sum(len(e.audit.compliance_signals) for e in envelopes)
        l0_warnings: list[str] = []
        if quarantined_count:
            l0_warnings.append(f"{quarantined_count} record(s) marked safe_to_score=False.")
        events.append(
            AgentTraceEvent(
                trace_id=f"{run_id}:01",
                step_index=1,
                layer="L0",
                agent=self.cleaner.name,
                status="WARN" if l0_warnings else "OK",
                started_at_utc=started,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                input_hash=_sha256_json({"count": len(raw_records)}),
                output_hash=_sha256_json([e.audit.cleaned_sha256 for e in envelopes]),
                summary=(
                    f"Cleaned {len(envelopes)} record(s); {len(scorable_envs)} safe to score; "
                    f"redacted {pii_total} PII item(s); captured {sig_total} pre-redaction signal(s)."
                ),
                metrics={
                    "input_records": len(raw_records),
                    "safe_to_score": len(scorable_envs),
                    "pii_redactions": pii_total,
                    "compliance_signals": sig_total,
                },
                warnings=tuple(l0_warnings),
            )
        )

        scorable_dialogs = [e.dialog for e in scorable_envs if e.dialog is not None]
        # Layer 1: ResearchAgent (strictly cleaned dialog + journey intent; NO passthrough fields!)
        t0 = time.perf_counter()
        started = _utc_now()
        dossiers = self.researcher.research_batch(
            scorable_dialogs,
            journey_names=[e.journey_name for e in scorable_envs],
            journey_l3s=[e.journey_l3 or "" for e in scorable_envs],
            journey_l4s=[e.journey_l4 or "" for e in scorable_envs],
        )
        crit_profiles = sum(1 for d in dossiers if d.profile.risk_tier == "CRITICAL")
        events.append(
            AgentTraceEvent(
                trace_id=f"{run_id}:02",
                step_index=2,
                layer="L1",
                agent=self.researcher.name,
                status="OK",
                started_at_utc=started,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                input_hash=_sha256_json([d.dialog_id for d in scorable_dialogs]),
                output_hash=_sha256_json([d.profile.profile_id for d in dossiers]),
                summary=(
                    f"Built {len(dossiers)} ResearchDossier(s) from cleaned dialogues & journey intents "
                    f"({crit_profiles} CRITICAL-risk journey(s))."
                ),
                metrics={
                    "dossiers_built": len(dossiers),
                    "critical_journeys": crit_profiles,
                    "total_entities": sum(len(d.dialogue_profile.entities) for d in dossiers),
                },
            )
        )

        # Layer 2: ScoringAgent (optional repeats for cross-run stability)
        t0 = time.perf_counter()
        started = _utc_now()
        decision_batches = [
            self.scorer.score_batch(scorable_dialogs, dossiers)
            for _ in range(max(1, repeats))
        ]
        decisions = decision_batches[0]
        scorecards = [d.scorecard for d in decisions]
        card_batches = [[d.scorecard for d in b] for b in decision_batches]
        crit_fails = sum(1 for d in decisions if d.qa_status == "CRITICAL_FAIL")
        review_flagged = sum(1 for d in decisions if d.needs_human_review)
        events.append(
            AgentTraceEvent(
                trace_id=f"{run_id}:03",
                step_index=3,
                layer="L2",
                agent=self.scorer.name,
                status="WARN" if crit_fails else "OK",
                started_at_utc=started,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                input_hash=_sha256_json([d.journey_id for d in dossiers]),
                output_hash=_sha256_json([sc.overall_score for sc in scorecards]),
                summary=(
                    f"Scored {len(scorecards)} dialogue(s) via {self.scorer.backend.name} "
                    f"({self.scorer.backend.model}); {crit_fails} CRITICAL_FAIL, "
                    f"{review_flagged} flagged for human review."
                ),
                metrics={
                    "scored_count": len(scorecards),
                    "repeats": max(1, repeats),
                    "critical_fails": crit_fails,
                    "needs_human_review": review_flagged,
                },
                warnings=(f"{crit_fails} dialog(s) triggered CRITICAL_FAIL auto-fail." ,) if crit_fails else (),
            )
        )

        # Reference rationales (eval-only sidecar; never sent to L1 or L2!)
        ref_rationales_by_id = {
            e.journey_id: e.human_label.rationales
            for e in scorable_envs
            if e.human_label is not None and e.human_label.rationales
        }

        # Layer 3: EvidenceAuditorAgent
        t0 = time.perf_counter()
        started = _utc_now()
        evidence_audit = self.auditor.run(
            scorable_dialogs,
            scorecards,
            self.base_rubric,
            judge_backend=self.judge_backend,
            cross_run_batches=card_batches if repeats >= 2 else None,
            reference_rationales_by_id=ref_rationales_by_id or None,
        )
        hallucinated = evidence_audit.summary_metrics.get("total_hallucinated_quotes", 0)
        l3_warnings: list[str] = []
        if hallucinated:
            l3_warnings.append(f"{hallucinated} hallucinated quote(s) detected.")
        if evidence_audit.internal_contradiction_count:
            l3_warnings.append(
                f"{evidence_audit.internal_contradiction_count} dialogue-internal contradiction(s) detected."
            )
        events.append(
            AgentTraceEvent(
                trace_id=f"{run_id}:04",
                step_index=4,
                layer="L3",
                agent=self.auditor.name,
                status="WARN" if l3_warnings else "OK",
                started_at_utc=started,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                input_hash=_sha256_json([sc.dialog_id for sc in scorecards]),
                output_hash=_sha256_json(evidence_audit.summary_metrics.get("mean_grounding_score")),
                summary=(
                    f"Audited evidence across {len(scorecards)} scorecard(s): "
                    f"grounding={evidence_audit.summary_metrics['mean_grounding_score']:.2f}, "
                    f"hallucinated={hallucinated}, "
                    f"internal contradictions={evidence_audit.internal_contradiction_count}."
                ),
                metrics={
                    "grounding_score": evidence_audit.summary_metrics["mean_grounding_score"],
                    "hallucinated_quotes": hallucinated,
                    "consistency_score": evidence_audit.summary_metrics["mean_consistency_score"],
                    "internal_contradictions": evidence_audit.internal_contradiction_count,
                },
                warnings=tuple(l3_warnings),
            )
        )

        # Build GoldenExamples only when human labels are present.
        labeled_examples = [
            GoldenExample(
                dialog=e.dialog,
                label=e.human_label,
                passthrough_metadata=dict(e.passthrough_metadata),
            )
            for e in scorable_envs
            if e.dialog is not None and e.human_label is not None
        ]

        evaluation: EvaluationBundle | None = None
        diagnostics_bundle: DiagnosticsBundle | None = None
        governance_verdict: GovernanceVerdict | None = None
        report: EvalReport | None = None

        if labeled_examples:
            labeled_ids = {ex.dialog.dialog_id for ex in labeled_examples}
            labeled_cards = [sc for sc in scorecards if sc.dialog_id in labeled_ids]

            # Layer 4: EvalAgent
            t0 = time.perf_counter()
            started = _utc_now()
            evaluation = self.evaluator.run(
                labeled_examples,
                labeled_cards,
                self.base_rubric,
                judge_backend=self.judge_backend,
                reason_eval=None,
                pass_threshold=pass_threshold,
                n_resamples=n_resamples,
                seed=seed,
                cross_run_batches=card_batches if repeats >= 2 else None,
            )
            # Reuse audited reason_eval inside EvaluationBundle summary via EvalReport construction.
            from ..evals.reason_metrics import ReasonEvalSummary
            reason_summary = ReasonEvalSummary(
                count=len(evidence_audit.per_dialog_reason),
                mean_grounding_score=evidence_audit.summary_metrics["mean_grounding_score"],
                mean_verbatim_match_rate=evidence_audit.summary_metrics["mean_verbatim_match_rate"],
                mean_citation_rate=evidence_audit.summary_metrics["mean_citation_rate"],
                total_hallucinated_quotes=evidence_audit.summary_metrics["total_hallucinated_quotes"],
                mean_rubric_coverage_score=evidence_audit.summary_metrics["mean_rubric_coverage_score"],
                mean_consistency_score=evidence_audit.summary_metrics["mean_consistency_score"],
                arithmetic_pass_rate=evidence_audit.summary_metrics["arithmetic_pass_rate"],
                mean_judge_score=evidence_audit.summary_metrics["mean_judge_score"],
                judge_criteria_means=evidence_audit.summary_metrics["judge_criteria_means"],
                judge_backend=evidence_audit.summary_metrics["judge_backend"],
                composite_reason_score=evidence_audit.summary_metrics["composite_reason_score"],
                cross_run_stability=evaluation.reason_eval.cross_run_stability,
                per_dialog=evidence_audit.per_dialog_reason,
                mean_human_alignment_f1=evidence_audit.summary_metrics.get("mean_human_alignment_f1"),
                mean_human_alignment_jaccard=evidence_audit.summary_metrics.get("mean_human_alignment_jaccard"),
                mean_human_entity_recall=evidence_audit.summary_metrics.get("mean_human_entity_recall"),
            )
            l4_warnings: list[str] = []
            if evaluation.overall_mae_ci and evaluation.overall_mae_ci.low_sample_warning:
                l4_warnings.append(
                    f"Low sample size (n={len(labeled_examples)} < 20): interpret 95% CIs cautiously."
                )
            events.append(
                AgentTraceEvent(
                    trace_id=f"{run_id}:05",
                    step_index=5,
                    layer="L4",
                    agent=self.evaluator.name,
                    status="WARN" if l4_warnings else "OK",
                    started_at_utc=started,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    input_hash=_sha256_json([ex.dialog.dialog_id for ex in labeled_examples]),
                    output_hash=_sha256_json(evaluation.score_eval.overall.to_dict()),
                    summary=(
                        f"Evaluated n={len(labeled_examples)} labeled dialogs: "
                        f"MAE={evaluation.score_eval.overall.mae:.3f}, "
                        f"QWK={evaluation.score_eval.overall.qwk}, "
                        f"alpha={evaluation.krippendorff_alpha}, "
                        f"ECE={evaluation.calibration.ece:.3f}."
                    ),
                    metrics={
                        "mae": evaluation.score_eval.overall.mae,
                        "qwk": evaluation.score_eval.overall.qwk,
                        "krippendorff_alpha": evaluation.krippendorff_alpha,
                        "ece": evaluation.calibration.ece,
                    },
                    warnings=tuple(l4_warnings),
                )
            )

            # Layer 5: DiagnosticsAgent + AQM 5% Stratified Audit Sample
            t0 = time.perf_counter()
            started = _utc_now()
            decision_by_id = {d.dialog_id: d for d in decisions}
            population_records = [
                {
                    "dialog_id": e.journey_id,
                    "journey_name": e.journey_name,
                    "journey_l3": e.journey_l3 or e.journey_name,
                    "qa_status": (
                        decision_by_id[e.journey_id].qa_status
                        if e.journey_id in decision_by_id
                        else "UNKNOWN"
                    ),
                    "passthrough_metadata": dict(e.passthrough_metadata),
                }
                for e in scorable_envs
            ]
            diagnostics_bundle = self.diagnostics.run(
                labeled_examples,
                labeled_cards,
                reason_eval=reason_summary,
                internal_consistencies=evidence_audit.internal_consistencies,
                decisions=decisions,
                pass_threshold=pass_threshold,
                top_k=top_k_disagreements,
                sample_rate=sample_rate,
                min_per_stratum=min_per_stratum,
                seed=seed,
                population_records=population_records,
            )
            rs = diagnostics_bundle.routing_summary
            events.append(
                AgentTraceEvent(
                    trace_id=f"{run_id}:06",
                    step_index=6,
                    layer="L5",
                    agent=self.diagnostics.name,
                    status="WARN" if diagnostics_bundle.failure_clusters else "OK",
                    started_at_utc=started,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    input_hash=_sha256_json([sc.dialog_id for sc in labeled_cards]),
                    output_hash=_sha256_json(rs.to_dict()),
                    summary=(
                        f"Found {len(diagnostics_bundle.failure_clusters)} failure cluster(s); "
                        f"routed {rs.auto_approved_count} AUTO_APPROVE / "
                        f"{rs.escalated_count} ESCALATE_HUMAN_QA; "
                        f"drew {diagnostics_bundle.stratified_sample.sample_size} stratified QA audit record(s)."
                    ),
                    metrics={
                        "failure_clusters": len(diagnostics_bundle.failure_clusters),
                        "auto_approved": rs.auto_approved_count,
                        "escalated": rs.escalated_count,
                        "stratified_sample_size": diagnostics_bundle.stratified_sample.sample_size,
                    },
                )
            )

            # Build backward-compatible EvalReport for GovernanceGateAgent & compare CLI.
            card_by_id = {sc.dialog_id: sc for sc in scorecards}
            reason_by_id = {r.dialog_id: r for r in evidence_audit.per_dialog_reason}
            breakdowns = tuple(
                DialogEvalBreakdown(
                    dialog_id=ex.dialog.dialog_id,
                    category=ex.dialog.category,
                    human_overall=round(ex.label.overall_score, 4),
                    ai_overall=round(card_by_id[ex.dialog.dialog_id].overall_score, 4),
                    abs_error=round(
                        abs(card_by_id[ex.dialog.dialog_id].overall_score - ex.label.overall_score),
                        4,
                    ),
                    human_dimensions=dict(ex.label.dimension_scores),
                    ai_dimensions=card_by_id[ex.dialog.dialog_id].score_map(),
                    grounding_score=reason_by_id[ex.dialog.dialog_id].grounding.grounding_score,
                    rubric_coverage=reason_by_id[ex.dialog.dialog_id].rubric_coverage.coverage_score,
                    consistency_score=reason_by_id[ex.dialog.dialog_id].consistency.consistency_score,
                    judge_score=reason_by_id[ex.dialog.dialog_id].judge.average_score,
                    composite_reason_score=reason_by_id[ex.dialog.dialog_id].composite_reason_score,
                    human_alignment_f1=(
                        reason_by_id[ex.dialog.dialog_id].human_alignment.mean_token_f1
                        if reason_by_id[ex.dialog.dialog_id].human_alignment
                        else None
                    ),
                )
                for ex in labeled_examples
            )
            prelim_report = EvalReport(
                backend=self.scorer.backend.name,
                model=self.scorer.backend.model,
                rubric_name=self.base_rubric.name,
                num_dialogs=len(labeled_examples),
                score_eval=evaluation.score_eval,
                reason_eval=reason_summary,
                breakdowns=breakdowns,
                scorecards=tuple(labeled_cards),
                top_disagreements=diagnostics_bundle.top_disagreements,
                gates=None,
            )

            # Layer 6: GovernanceGateAgent
            t0 = time.perf_counter()
            started = _utc_now()
            gate_payload = prelim_report.to_dict()
            gate_payload["evaluation_stats"] = {
                "krippendorff_alpha": evaluation.krippendorff_alpha,
                "calibration": evaluation.calibration.to_dict() if evaluation.calibration else None,
            }
            gate_payload["diagnostics"] = {
                "routing_summary": diagnostics_bundle.routing_summary.to_dict(),
            }
            governance_verdict = self.governance.run(
                gate_payload,
                thresholds=thresholds,
                backend=self.scorer.backend.name,
                model=self.scorer.backend.model,
                rubric_name=self.base_rubric.name,
                num_dialogs=len(labeled_examples),
                active_inputs=("dialogue", "journey_id", "journey_name", "journey_l3", "journey_l4"),
                quarantined_fields=("resolved", "passthrough_metadata", "human_label"),
            )
            report = EvalReport(
                backend=prelim_report.backend,
                model=prelim_report.model,
                rubric_name=prelim_report.rubric_name,
                num_dialogs=prelim_report.num_dialogs,
                score_eval=prelim_report.score_eval,
                reason_eval=prelim_report.reason_eval,
                breakdowns=prelim_report.breakdowns,
                scorecards=prelim_report.scorecards,
                top_disagreements=prelim_report.top_disagreements,
                gates=governance_verdict.gate_result,
            )
            events.append(
                AgentTraceEvent(
                    trace_id=f"{run_id}:07",
                    step_index=7,
                    layer="L6",
                    agent=self.governance.name,
                    status=(
                        "BLOCK"
                        if governance_verdict.verdict == "BLOCK"
                        else ("WARN" if governance_verdict.verdict == "WARN_ESCALATE" else "OK")
                    ),
                    started_at_utc=started,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    input_hash=_sha256_json(prelim_report.score_eval.overall.to_dict()),
                    output_hash=_sha256_json(governance_verdict.gate_result.to_dict()),
                    summary=governance_verdict.summary,
                    metrics={
                        "verdict": governance_verdict.verdict,
                        "passed_count": governance_verdict.gate_result.passed_count,
                        "total_count": governance_verdict.gate_result.total_count,
                        "blockers_failed": governance_verdict.gate_result.blockers_failed,
                    },
                    warnings=tuple(governance_verdict.warnings),
                )
            )

        trace = PipelineTrace(
            run_id=run_id,
            schema_version="3.2",
            tier=tier_label,
            events=tuple(events),
        )
        return PipelineResult(
            run_id=run_id,
            backend=self.scorer.backend.name,
            model=self.scorer.backend.model,
            tier=tier_label,
            num_input_records=len(raw_records),
            num_scored_records=len(scorecards),
            envelopes=tuple(envelopes),
            dossiers=tuple(dossiers),
            decisions=tuple(decisions),
            evidence_audit=evidence_audit,
            evaluation=evaluation,
            diagnostics=diagnostics_bundle,
            governance=governance_verdict,
            pipeline_trace=trace,
            report=report,
        )
