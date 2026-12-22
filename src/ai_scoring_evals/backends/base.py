"""Abstract scoring backend interface and shared JSON/HTTP utilities."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from ..models import Dialog, Rubric
from ..prompts import build_scoring_system_prompt, build_scoring_user_prompt

JsonTransport = Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]]


class BackendError(RuntimeError):
    """Raised when a scoring backend fails to produce a valid response."""


def default_timeout() -> float:
    raw = os.getenv("AI_SCORING_TIMEOUT_SECONDS", "60")
    try:
        return max(1.0, float(raw))
    except ValueError:
        return 60.0


def post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Send an HTTP POST request with a JSON body using the Python stdlib."""
    body = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **headers}
    request = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw_text = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise BackendError(f"HTTP {exc.code} from {url}: {detail[:500]}") from exc
    except urllib.error.URLError as exc:
        raise BackendError(f"Network error calling {url}: {exc.reason}") from exc

    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise BackendError(f"Invalid JSON returned from {url}: {raw_text[:300]}") from exc
    if not isinstance(parsed, dict):
        raise BackendError(f"Expected JSON object from {url}, got {type(parsed).__name__}.")
    return parsed


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from raw model output, tolerating markdown fences."""
    cleaned = text.strip()
    if not cleaned:
        raise BackendError("Model returned empty text.")

    # Direct parse first.
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    # Try fenced ```json ... ``` blocks.
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        try:
            obj = json.loads(fence_match.group(1))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass

    # Fallback: slice from first '{' to last '}'.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(cleaned[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError as exc:
            raise BackendError(f"Could not parse JSON from model output: {exc}") from exc

    raise BackendError(f"No JSON object found in model output: {cleaned[:300]}")


class ScoringBackend(ABC):
    """Base interface implemented by all local and LLM scoring backends."""

    name: str
    model: str
    supports_llm_judge: bool = False

    @abstractmethod
    def score_dialog(self, dialog: Dialog, rubric: Rubric) -> dict[str, Any]:
        """Return raw scorecard payload matching the standard JSON schema."""

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Optional JSON completion hook used by LLM-as-a-Judge evals."""
        raise NotImplementedError(
            f"Backend '{self.name}' does not support generic JSON judge completions."
        )


class LLMJsonBackend(ScoringBackend):
    """Shared base for LLM backends that accept system+user prompts and emit JSON."""

    supports_llm_judge: bool = True

    def __init__(
        self,
        model: str,
        timeout: float | None = None,
        transport: JsonTransport | None = None,
    ) -> None:
        self.model = model
        self.timeout = default_timeout() if timeout is None else timeout
        self._transport: JsonTransport = transport or post_json

    def score_dialog(self, dialog: Dialog, rubric: Rubric) -> dict[str, Any]:
        system_prompt = build_scoring_system_prompt(rubric)
        user_prompt = build_scoring_user_prompt(dialog, rubric)
        return self.complete_json(system_prompt, user_prompt)
