"""Google Gemini generateContent REST adapter using stdlib HTTP."""

from __future__ import annotations

import os
from typing import Any

from .base import BackendError, JsonTransport, LLMJsonBackend, extract_json_object


class GeminiBackend(LLMJsonBackend):
    """Calls Gemini generateContent endpoint with structured JSON MIME type."""

    name = "gemini"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        temperature: float = 0.0,
        timeout: float | None = None,
        transport: JsonTransport | None = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        if not resolved_key:
            raise BackendError(
                "GEMINI_API_KEY is not set. Export GEMINI_API_KEY or use --backend heuristic."
            )
        resolved_model = model or os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        resolved_base = (
            base_url
            or os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta")
        ).rstrip("/")
        super().__init__(model=resolved_model, timeout=timeout, transport=transport)
        self.api_key = resolved_key
        self.base_url = resolved_base
        self.temperature = temperature

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = f"{self.base_url}/models/{self.model}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "responseMimeType": "application/json",
            },
        }
        headers = {"x-goog-api-key": self.api_key}
        response = self._transport(url, payload, headers, self.timeout)
        try:
            text = response["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise BackendError(f"Unexpected Gemini response structure: {response!r}") from exc
        if not isinstance(text, str):
            raise BackendError(f"Expected string text from Gemini, got {type(text).__name__}.")
        return extract_json_object(text)
