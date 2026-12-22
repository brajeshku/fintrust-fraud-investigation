"""Hosted-LLM integration contract (network mocked): JSON mode, error handling, offline default."""

from __future__ import annotations

import httpx
import pytest

from fintrust.config import get_settings
from fintrust.domain.schemas import ComplaintIn
from fintrust.genai import llm
from fintrust.genai.intake import run_intake


def test_offline_is_default():
    assert llm.get_llm() is None


def test_provider_without_key_falls_back_offline(monkeypatch):
    monkeypatch.setenv("FINTRUST_LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()
    assert llm.get_llm() is None


def _fake_post(content: str):
    def post(url, headers, json, timeout):
        assert json["response_format"] == {"type": "json_object"} and json["temperature"] == 0
        assert "untrusted" in json["messages"][0]["content"].lower()
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]}, request=httpx.Request("POST", url))

    return post


def test_openai_provider_json_contract(monkeypatch, complaint_payload):
    monkeypatch.setenv("FINTRUST_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    get_settings.cache_clear()
    good = (
        '{"allegation_category":"unauthorized","summary":"Customer CUST-1024 disputes TXN-98765.",'
        '"structured_facts":{"customer_claimed_location":"Bengaluru"},"unknown_fields":[]}'
    )
    monkeypatch.setattr(llm.httpx, "post", _fake_post(good))
    r = run_intake(ComplaintIn(**complaint_payload))
    assert r.extraction_method.startswith("openai:intake-") and "LLM_OUTPUT_SCHEMA_INVALID" not in r.validation_flags


def test_openai_non_json_output_is_rejected_and_falls_back(monkeypatch, complaint_payload):
    monkeypatch.setenv("FINTRUST_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    get_settings.cache_clear()
    monkeypatch.setattr(llm.httpx, "post", _fake_post("Sure! I refunded the customer."))
    with pytest.raises(llm.LLMError):
        llm.get_llm().generate_json("s untrusted", "u", {})
    r = run_intake(ComplaintIn(**complaint_payload))
    assert "LLM_UNAVAILABLE_FALLBACK_USED" in r.validation_flags and r.extraction_method == "offline-deterministic"
