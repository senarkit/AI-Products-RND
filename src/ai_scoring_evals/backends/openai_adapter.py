"""OpenAI (and OpenAI-compatible) Chat Completions adapter using stdlib HTTP."""

from __future__ import annotations

import os
from typing import Any

from .base import BackendError, JsonTransport, LLMJsonBackend, extract_json_object


class OpenAIBackend(LLMJsonBackend):
    """Calls POST {base_url}/chat/completions with JSON response formatting."""

    name = "openai"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        temperature: float = 0.0,
        timeout: float | None = None,
        transport: JsonTransport | None = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY", "")
        if not resolved_key:
            raise BackendError(
                "OPENAI_API_KEY is not set. Export OPENAI_API_KEY or use --backend heuristic."
            )
        resolved_model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        resolved_base = (base_url or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        super().__init__(model=resolved_model, timeout=timeout, transport=transport)
        self.api_key = resolved_key
        self.base_url = resolved_base
        self.temperature = temperature

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        response = self._transport(url, payload, headers, self.timeout)
        try:
            content = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise BackendError(f"Unexpected OpenAI response structure: {response!r}") from exc
        if not isinstance(content, str):
            raise BackendError(f"Expected string message content from OpenAI, got {type(content).__name__}.")
        return extract_json_object(content)
