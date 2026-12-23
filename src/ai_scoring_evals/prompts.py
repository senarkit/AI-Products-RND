"""Prompt templates for LLM QA scoring and LLM-as-a-Judge reason evaluation."""

from __future__ import annotations

import json
from typing import Any

from .models import Dialog, Rubric, ScorecardResult


def build_scoring_system_prompt(rubric: Rubric) -> str:
    """Build the system instruction for multi-dimensional QA scorecard scoring."""
    dim_list = ", ".join(f"{d.name} ({d.weight:.0%})" for d in rubric.dimensions)
    return (
        "You are an expert customer support Quality Assurance (QA) evaluator.\n"
        f"Score the agent's performance across these weighted dimensions: {dim_list}.\n"
        f"Every dimension score MUST be an integer from {rubric.min_score} to {rubric.max_score}.\n"
        "Every dimension MUST include:\n"
        "  - score: integer 1–5 matching the rubric anchor definitions\n"
        "  - rationale: concise, specific justification referencing the dialog and rubric\n"
        "  - evidence: array of 1–3 verbatim quotes copied EXACTLY from the transcript "
        "with turn_id (integer) and speaker ('customer' or 'agent')\n"
        "Return ONLY valid JSON matching the requested schema. No markdown fences or extra commentary."
    )


def build_scoring_user_prompt(
    dialog: Dialog,
    rubric: Rubric,
    research_context: str | None = None,
) -> str:
    """Build the user prompt containing rubric anchors, transcript, and JSON schema."""
    rubric_lines = [f"Rubric: {rubric.name}"]
    for dim in rubric.dimensions:
        rubric_lines.append(
            f"\n### {dim.display_name} (key: `{dim.name}`, weight: {dim.weight:.2f})"
        )
        rubric_lines.append(f"Description: {dim.description}")
        for level in range(rubric.min_score, rubric.max_score + 1):
            rubric_lines.append(f"  - {level}: {dim.anchors[level]}")

    schema_example: dict[str, Any] = {
        "dimensions": {
            dim.name: {
                "score": 4,
                "rationale": "Specific explanation tied to rubric criteria and transcript.",
                "evidence": [
                    {
                        "turn_id": 2,
                        "speaker": "agent",
                        "quote": "Exact verbatim substring from turn 2.",
                    }
                ],
            }
            for dim in rubric.dimensions
        },
        "summary_rationale": "Concise overall summary of strengths and key improvement areas.",
    }

    context_block = ""
    if research_context and research_context.strip():
        context_block = f"\n\n## Research Context\n{research_context.strip()}"

    return (
        "\n".join(rubric_lines)
        + context_block
        + f"\n\n## Dialog (id: {dialog.dialog_id}, category: {dialog.category})\n"
        + dialog.format_transcript()
        + "\n\n## Required JSON Output Schema\n"
        + json.dumps(schema_example, indent=2)
    )


def build_reason_judge_system_prompt() -> str:
    """Build the system prompt for evaluating QA rationale quality (LLM-as-a-Judge)."""
    return (
        "You are a meta-evaluator auditing the quality of AI-generated QA score rationales.\n"
        "Evaluate how well the scorecard's rationales and evidence quotes justify the assigned scores.\n"
        "Score each of these 5 criteria from 1 (very poor) to 5 (excellent):\n"
        "  - grounding: Quotes are verbatim from the dialog and claims match what actually happened.\n"
        "  - specificity: Rationales cite concrete dialog details rather than generic boilerplate.\n"
        "  - rubric_alignment: Rationales explicitly map observations to each rubric dimension's criteria.\n"
        "  - actionability: Clearly identifies what went well or what specific behavior should change.\n"
        "  - calibration: Rationale tone and strength are consistent with the numeric 1–5 scores.\n"
        "Return ONLY valid JSON with keys 'criteria' (each with score and comment) and 'overall_comment'."
    )


def build_reason_judge_user_prompt(
    dialog: Dialog,
    scorecard: ScorecardResult,
    rubric: Rubric,
) -> str:
    """Build the user prompt for the LLM-as-a-Judge reason quality evaluation."""
    rubric_summary = "\n".join(
        f"- {d.name} ({d.display_name}, {d.weight:.0%}): {d.description}"
        for d in rubric.dimensions
    )
    scorecard_payload = {
        "overall_score": scorecard.overall_score,
        "summary_rationale": scorecard.summary_rationale,
        "dimension_scores": [ds.to_dict() for ds in scorecard.dimension_scores],
    }
    schema = {
        "criteria": {
            "grounding": {"score": 4, "comment": "..."},
            "specificity": {"score": 4, "comment": "..."},
            "rubric_alignment": {"score": 4, "comment": "..."},
            "actionability": {"score": 4, "comment": "..."},
            "calibration": {"score": 4, "comment": "..."},
        },
        "overall_comment": "Brief synthesis of rationale quality.",
    }
    return (
        f"## Rubric Dimensions\n{rubric_summary}\n\n"
        f"## Dialog (id: {dialog.dialog_id})\n{dialog.format_transcript()}\n\n"
        f"## AI Scorecard to Audit\n{json.dumps(scorecard_payload, indent=2)}\n\n"
        f"## Required JSON Output Schema\n{json.dumps(schema, indent=2)}"
    )
