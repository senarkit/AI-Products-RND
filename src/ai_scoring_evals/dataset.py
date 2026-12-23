"""Dataset loading utilities for golden QA JSON/JSONL datasets and single dialogs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Dialog, GoldenExample, Rubric
from .rubric import get_default_rubric


def default_golden_dataset_path() -> Path:
    """Return path to the bundled synthetic customer support golden dataset."""
    return Path(__file__).resolve().parents[2] / "data" / "golden_customer_support.json"


def load_raw_records(path: str | Path | None = None) -> list[dict[str, Any]]:
    """Load raw dialog record dictionaries from a JSON or JSONL file for Layer 0 ingestion."""
    resolved_path = Path(path) if path is not None else default_golden_dataset_path()
    if not resolved_path.exists():
        raise FileNotFoundError(f"Dataset file not found: {resolved_path}")

    if resolved_path.suffix.lower() == ".jsonl":
        return [
            json.loads(line)
            for line in resolved_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "examples" in payload:
        return list(payload["examples"])
    if isinstance(payload, list):
        return list(payload)
    raise ValueError(
        f"Unsupported dataset format in {resolved_path}: expected list or object with 'examples'."
    )


def load_golden_dataset(
    path: str | Path | None = None,
    rubric: Rubric | None = None,
) -> list[GoldenExample]:
    """Load golden human-labeled dialogs (enterprise or legacy schema) from JSON or JSONL."""
    resolved_rubric = rubric or get_default_rubric()
    raw_items = load_raw_records(path)
    return [GoldenExample.from_dict(item, rubric=resolved_rubric) for item in raw_items]


def load_dialog(path: str | Path) -> Dialog:
    """Load a single dialog JSON file in either enterprise ('dialogue') or legacy ('turns') schema."""
    resolved_path = Path(path)
    if not resolved_path.exists():
        raise FileNotFoundError(f"Dialog file not found: {resolved_path}")
    payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        if "dialogue" in payload and "turns" not in payload:
            return Dialog.from_enterprise_dict(payload)
        if "turns" in payload:
            return Dialog.from_dict(payload)
    raise ValueError(
        f"Expected a JSON object with a 'dialogue' or 'turns' list in {resolved_path}."
    )
