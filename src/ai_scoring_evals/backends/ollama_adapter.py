"""Ollama local HTTP API adapter using stdlib HTTP."""

from __future__ import annotations

import os
from typing import Any

from .base import BackendError, JsonTransport, LLMJsonBackend, extract_json_object


class OllamaBackend(LLMJsonBackend):
    """Calls POST {base_url}/api/chat on a local or remote Ollama server."""

    name = "ollama"

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        temperature: float = 0.0,
        timeout: float | None = None,
        transport: JsonTransport | None = None,
    ) -> None:
        resolved_model = model or os.getenv("OLLAMA_MODEL", "llama3.1:8b")
        resolved_base = (base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")).rstrip("/")
        super().__init__(model=resolved_model, timeout=timeout, transport=transport)
        self.base_url = resolved_base
        self.temperature = temperature

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = f"{self.base_url}/api/chat"
        payload = {
            "model": self.model,
            "stream": False,
            "format": "json",
            "options": {"temperature": self.temperature},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        response = self._transport(url, payload, {}, self.timeout)
        try:
            content = response["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise BackendError(f"Unexpected Ollama response structure: {response!r}") from exc
        if not isinstance(content, str):
            raise BackendError(f"Expected string content from Ollama, got {type(content).__name__}.")
        return extract_json_object(content)
