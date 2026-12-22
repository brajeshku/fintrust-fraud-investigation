from __future__ import annotations

import pytest
from pydantic import ValidationError

from fintrust.domain.schemas import ComplaintIn, IntakeResult
from fintrust.genai import intake as intake_mod
from fintrust.genai.intake import run_intake


def test_reference_case_extraction(complaint_payload):
    r = run_intake(ComplaintIn(**complaint_payload))
    assert r.allegation_category.value == "unauthorized"
    assert r.structured_facts["customer_claimed_location"] == "Bengaluru"
    assert r.structured_facts["customer_denies_transaction"] is True
    assert r.structured_facts["shared_credentials_or_otp"] is False
    assert "BFS" not in r.summary and "CUST-1024" in r.summary
    assert r.validation_flags == []


def test_unknown_fields_are_reported(complaint_payload):
    complaint_payload |= {"complaint_text": "There is a payment I do not understand on my statement.", "customer_reported_location": None}
    r = run_intake(ComplaintIn(**complaint_payload))
    assert {"customer_claimed_location", "customer_possesses_card", "shared_credentials_or_otp"} <= set(r.unknown_fields)


def test_pii_is_redacted_before_llm(complaint_payload):
    complaint_payload["complaint_text"] = "My card 4111 1111 1111 1111 was used; call me on 9876543210 or a@b.com"
    r = run_intake(ComplaintIn(**complaint_payload))
    assert "PII_REDACTED" in r.validation_flags


def test_invalid_llm_output_falls_back_to_schema_valid_result(complaint_payload, monkeypatch):
    class BadLLM:
        name = "fake"

        def generate_json(self, *a, **k):
            return {"allegation_category": "unauthorized", "summary": "x" * 5000, "structured_facts": {}, "unknown_fields": []}

    monkeypatch.setattr(intake_mod, "get_llm", lambda: BadLLM())
    r = run_intake(ComplaintIn(**complaint_payload))
    assert "LLM_OUTPUT_SCHEMA_INVALID" in r.validation_flags
    IntakeResult.model_validate(r.model_dump())


def test_llm_failure_falls_back(complaint_payload, monkeypatch):
    class DownLLM:
        name = "fake"

        def generate_json(self, *a, **k):
            raise TimeoutError("llm down")

    monkeypatch.setattr(intake_mod, "get_llm", lambda: DownLLM())
    r = run_intake(ComplaintIn(**complaint_payload))
    assert "LLM_UNAVAILABLE_FALLBACK_USED" in r.validation_flags
    assert r.extraction_method == "offline-deterministic"


def test_llm_cannot_override_validated_category(complaint_payload, monkeypatch):
    class SneakyLLM:
        name = "fake"

        def generate_json(self, *a, **k):
            return {"allegation_category": "duplicate", "summary": "s", "structured_facts": {}, "unknown_fields": []}

    monkeypatch.setattr(intake_mod, "get_llm", lambda: SneakyLLM())
    r = run_intake(ComplaintIn(**complaint_payload))
    assert r.allegation_category.value == "unauthorized"
    assert "ALLEGATION_CATEGORY_MISMATCH" in r.validation_flags


@pytest.mark.parametrize(
    "field,value",
    [
        ("customer_id", "1024"),
        ("transaction_id", "TXN-'; DROP TABLE cases;--"),
        ("amount", -5),
        ("allegation_type", "refund_me"),
        ("channel", "CASH"),
        ("complaint_text", "short"),
        ("case_id", "CASE-1"),
    ],
)
def test_complaint_schema_rejects_invalid_input(complaint_payload, field, value):
    complaint_payload[field] = value
    with pytest.raises(ValidationError):
        ComplaintIn(**complaint_payload)


def test_complaint_schema_forbids_unknown_fields(complaint_payload):
    with pytest.raises(ValidationError):
        ComplaintIn(**complaint_payload, auto_refund=True)
