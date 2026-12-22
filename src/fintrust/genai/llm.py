"""LLM provider abstraction.

`offline` (default) is a deterministic extractor so the system, tests and parity comparisons run
without network access or API keys. `gemini` and `openai` call an approved hosted model and request
strict JSON; any failure falls back to the offline extractor and is flagged.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Protocol

import httpx

from fintrust.config import get_settings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


class JsonLLM(Protocol):
    name: str

    def generate_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]: ...


class GeminiLLM:
    name = "gemini"

    def __init__(self, model: str) -> None:
        from google import genai  # lazy import

        self._client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
        self._model = model

    def generate_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        from google.genai import types

        resp = self._client.models.generate_content(
            model=self._model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        try:
            return json.loads(resp.text or "")
        except json.JSONDecodeError as exc:
            raise LLMError(f"Gemini returned non-JSON output: {exc}") from exc


class OpenAILLM:
    name = "openai"

    def __init__(self, model: str) -> None:
        self._key = os.environ["OPENAI_API_KEY"]
        self._model = model
        self._base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")

    def generate_json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        r = httpx.post(
            f"{self._base}/chat/completions",
            headers={"Authorization": f"Bearer {self._key}"},
            json={
                "model": self._model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
            timeout=get_settings().llm_timeout_seconds,
        )
        r.raise_for_status()
        try:
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except (KeyError, json.JSONDecodeError) as exc:
            raise LLMError(f"OpenAI returned invalid output: {exc}") from exc


def get_llm() -> JsonLLM | None:
    """Return the configured hosted LLM, or None for offline deterministic mode."""
    s = get_settings()
    try:
        if s.llm_provider == "gemini" and os.environ.get("GOOGLE_API_KEY"):
            return GeminiLLM(s.llm_model)
        if s.llm_provider == "openai" and os.environ.get("OPENAI_API_KEY"):
            return OpenAILLM(s.llm_model)
    except Exception as exc:  # pragma: no cover - depends on external SDK
        log.warning("LLM provider init failed, using offline extractor: %s", exc)
    return None
