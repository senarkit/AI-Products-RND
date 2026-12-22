"""Dataset loading utilities for golden QA JSON/JSONL datasets and single dialogs."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Dialog, GoldenExample, Rubric
from .rubric import get_default_rubric


def default_golden_dataset_path() -> Path:
    """Return path to the bundled synthetic customer support golden dataset."""
    return Path(__file__).resolve().parents[2] / "data" / "golden_customer_support.json"


def load_golden_dataset(
    path: str | Path | None = None,
    rubric: Rubric | None = None,
) -> list[GoldenExample]:
    """Load golden human-labeled dialogs from a JSON or JSONL file."""
    resolved_path = Path(path) if path is not None else default_golden_dataset_path()
    resolved_rubric = rubric or get_default_rubric()

    if not resolved_path.exists():
        raise FileNotFoundError(f"Dataset file not found: {resolved_path}")

    raw_items: list[dict]
    if resolved_path.suffix.lower() == ".jsonl":
        raw_items = [
            json.loads(line)
            for line in resolved_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    else:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and "examples" in payload:
            raw_items = payload["examples"]
        elif isinstance(payload, list):
            raw_items = payload
        else:
            raise ValueError(
                f"Unsupported dataset format in {resolved_path}: expected list or object with 'examples'."
            )

    return [GoldenExample.from_dict(item, rubric=resolved_rubric) for item in raw_items]


def load_dialog(path: str | Path) -> Dialog:
    """Load a single dialog JSON file."""
    resolved_path = Path(path)
    if not resolved_path.exists():
        raise FileNotFoundError(f"Dialog file not found: {resolved_path}")
    payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "turns" in payload:
        return Dialog.from_dict(payload)
    raise ValueError(f"Expected a JSON object with a 'turns' list in {resolved_path}.")
