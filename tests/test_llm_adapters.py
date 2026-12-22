import json

import pytest

from ai_scoring_evals import ConversationScorer
from ai_scoring_evals.backends import (
    BackendError,
    GeminiBackend,
    OllamaBackend,
    OpenAIBackend,
    create_backend,
    detect_backend_name,
)
from ai_scoring_evals.backends.base import extract_json_object
from ai_scoring_evals.dataset import load_golden_dataset


def _sample_score_payload() -> dict:
    return {
        "dimensions": {
            "accuracy": {
                "score": 5,
                "rationale": "Verified order #ORD-8821 accurately.",
                "evidence": [{"turn_id": 4, "speaker": "agent", "quote": "checked order #ORD-8821"}],
            },
            "resolution": {
                "score": 5,
                "rationale": "Issued refund with confirmation REF-55920.",
                "evidence": [{"turn_id": 4, "speaker": "agent", "quote": "REF-55920"}],
            },
            "empathy": {
                "score": 5,
                "rationale": "Sincere apology for customer stress.",
                "evidence": [{"turn_id": 2, "speaker": "agent", "quote": "I'm so sorry"}],
            },
            "clarity": {
                "score": 5,
                "rationale": "Clear, concise plain language steps.",
                "evidence": [{"turn_id": 4, "speaker": "agent", "quote": "3-5 business days"}],
            },
            "compliance": {
                "score": 5,
                "rationale": "Safe identity verification using email and last 4 digits.",
                "evidence": [{"turn_id": 2, "speaker": "agent", "quote": "For your security"}],
            },
        },
        "summary_rationale": "Exemplary support interaction across all dimensions.",
    }


def test_extract_json_object_handles_fences_and_prose():
    raw = "Here is the evaluation:\n```json\n{\"a\": 1, \"b\": \"ok\"}\n```\nThanks!"
    assert extract_json_object(raw) == {"a": 1, "b": "ok"}

    with pytest.raises(BackendError):
        extract_json_object("no json here")


def test_openai_adapter_with_mock_transport():
    captured = {}

    def fake_transport(url, payload, headers, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["model"] = payload["model"]
        return {
            "choices": [
                {"message": {"content": json.dumps(_sample_score_payload())}}
            ]
        }

    backend = OpenAIBackend(
        api_key="sk-test",
        model="gpt-4o-mini",
        base_url="https://api.example.com/v1/",
        transport=fake_transport,
    )
    dialog = load_golden_dataset()[0].dialog
    card = ConversationScorer(backend).score(dialog)

    assert captured["url"] == "https://api.example.com/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    assert captured["model"] == "gpt-4o-mini"
    assert card.backend == "openai"
    assert card.overall_score == 5.0


def test_gemini_adapter_with_mock_transport():
    captured = {}

    def fake_transport(url, payload, headers, timeout):
        captured["url"] = url
        captured["headers"] = headers
        return {
            "candidates": [
                {"content": {"parts": [{"text": f"```json\n{json.dumps(_sample_score_payload())}\n```"}]}}
            ]
        }

    backend = GeminiBackend(
        api_key="g-test",
        model="gemini-2.0-flash",
        transport=fake_transport,
    )
    dialog = load_golden_dataset()[0].dialog
    card = ConversationScorer(backend).score(dialog)

    assert "models/gemini-2.0-flash:generateContent" in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "g-test"
    assert card.backend == "gemini"
    assert card.overall_score == 5.0


def test_ollama_adapter_with_mock_transport():
    captured = {}

    def fake_transport(url, payload, headers, timeout):
        captured["url"] = url
        captured["format"] = payload["format"]
        return {"message": {"content": json.dumps(_sample_score_payload())}}

    backend = OllamaBackend(
        model="llama3.1:8b",
        base_url="http://localhost:11434",
        transport=fake_transport,
    )
    dialog = load_golden_dataset()[0].dialog
    card = ConversationScorer(backend).score(dialog)

    assert captured["url"] == "http://localhost:11434/api/chat"
    assert captured["format"] == "json"
    assert card.backend == "ollama"
    assert card.overall_score == 5.0


def test_env_auto_detection_and_missing_keys(monkeypatch):
    for var in ("AI_SCORING_BACKEND", "OPENAI_API_KEY", "GEMINI_API_KEY", "OLLAMA_MODEL"):
        monkeypatch.delenv(var, raising=False)
    assert detect_backend_name() == "heuristic"
    assert create_backend("auto").name == "heuristic"

    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1:8b")
    assert detect_backend_name() == "ollama"

    monkeypatch.setenv("GEMINI_API_KEY", "test-gem")
    assert detect_backend_name() == "gemini"

    monkeypatch.setenv("OPENAI_API_KEY", "test-oai")
    assert detect_backend_name() == "openai"

    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(BackendError, match="OPENAI_API_KEY"):
        OpenAIBackend()

    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(BackendError, match="GEMINI_API_KEY"):
        GeminiBackend()
