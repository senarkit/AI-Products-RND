"""Pluggable scoring backend factory and environment auto-detection."""

from __future__ import annotations

import os
from typing import Any

from .base import BackendError, JsonTransport, LLMJsonBackend, ScoringBackend
from .gemini_adapter import GeminiBackend
from .heuristic import HeuristicBackend
from .ollama_adapter import OllamaBackend
from .openai_adapter import OpenAIBackend

BACKEND_NAMES = ("auto", "heuristic", "openai", "gemini", "ollama")


def detect_backend_name() -> str:
    """Resolve the best available backend from environment variables."""
    explicit = os.getenv("AI_SCORING_BACKEND", "auto").strip().lower()
    if explicit and explicit != "auto":
        if explicit not in BACKEND_NAMES:
            raise BackendError(
                f"Unknown AI_SCORING_BACKEND='{explicit}'. Valid options: {', '.join(BACKEND_NAMES)}."
            )
        return explicit

    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    if os.getenv("OLLAMA_MODEL"):
        return "ollama"
    return "heuristic"


def create_backend(
    name: str = "auto",
    *,
    model: str | None = None,
    transport: JsonTransport | None = None,
    timeout: float | None = None,
    **kwargs: Any,
) -> ScoringBackend:
    """Instantiate a scoring backend by name ('auto', 'heuristic', 'openai', 'gemini', 'ollama')."""
    selected = name.strip().lower()
    if selected == "auto":
        selected = detect_backend_name()

    if selected == "heuristic":
        return HeuristicBackend()
    if selected == "openai":
        return OpenAIBackend(model=model, transport=transport, timeout=timeout, **kwargs)
    if selected == "gemini":
        return GeminiBackend(model=model, transport=transport, timeout=timeout, **kwargs)
    if selected == "ollama":
        return OllamaBackend(model=model, transport=transport, timeout=timeout, **kwargs)

    raise BackendError(
        f"Unknown backend '{name}'. Valid options: {', '.join(BACKEND_NAMES)}."
    )


def available_backends_status() -> list[dict[str, Any]]:
    """Return readiness metadata for all supported scoring backends."""
    return [
        {
            "name": "heuristic",
            "ready": True,
            "model": HeuristicBackend.model,
            "requires": "None (zero-key local baseline)",
            "supports_llm_judge": False,
        },
        {
            "name": "openai",
            "ready": bool(os.getenv("OPENAI_API_KEY")),
            "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            "requires": "OPENAI_API_KEY (optional: OPENAI_MODEL, OPENAI_BASE_URL)",
            "supports_llm_judge": True,
        },
        {
            "name": "gemini",
            "ready": bool(os.getenv("GEMINI_API_KEY")),
            "model": os.getenv("GEMINI_MODEL", "gemini-2.0-flash"),
            "requires": "GEMINI_API_KEY (optional: GEMINI_MODEL, GEMINI_BASE_URL)",
            "supports_llm_judge": True,
        },
        {
            "name": "ollama",
            "ready": bool(os.getenv("OLLAMA_MODEL")),
            "model": os.getenv("OLLAMA_MODEL", "llama3.1:8b"),
            "requires": "Running Ollama server (OLLAMA_BASE_URL, OLLAMA_MODEL)",
            "supports_llm_judge": True,
        },
    ]


__all__ = [
    "BACKEND_NAMES",
    "BackendError",
    "GeminiBackend",
    "HeuristicBackend",
    "LLMJsonBackend",
    "OllamaBackend",
    "OpenAIBackend",
    "ScoringBackend",
    "available_backends_status",
    "create_backend",
    "detect_backend_name",
]
