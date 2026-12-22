"""Complaint Intake / GenAI Assistant.

Produces: allegation category, structured facts, summary, unknown fields and validation flags,
validated against the `IntakeResult` schema.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import ValidationError

from fintrust.config import get_settings
from fintrust.domain.schemas import AllegationType, ComplaintIn, IntakeResult
from fintrust.genai.llm import get_llm
from fintrust.genai.prompts import (
    INTAKE_JSON_SCHEMA,
    INTAKE_PROMPT_VERSION,
    INTAKE_SYSTEM_PROMPT,
    INTAKE_USER_TEMPLATE,
)
from fintrust.security.guardrails import detect_prompt_injection, mask_pii, sanitize

log = logging.getLogger(__name__)

KNOWN_CITIES = [
    "Bengaluru",
    "Bangalore",
    "Mumbai",
    "Delhi",
    "New Delhi",
    "Chennai",
    "Pune",
    "Hyderabad",
    "Kolkata",
    "Ahmedabad",
    "Jaipur",
    "Kochi",
    "Singapore",
    "Dubai",
    "London",
]
_CITY_ALIASES = {"bangalore": "Bengaluru", "new delhi": "Delhi"}

FACT_KEYS = [
    "customer_claimed_location",
    "customer_denies_transaction",
    "customer_possesses_card",
    "shared_credentials_or_otp",
    "reported_device",
    "mentions_duplicate",
    "additional_notes",
]


def _norm_city(c: str | None) -> str | None:
    if not c:
        return None
    return _CITY_ALIASES.get(c.strip().lower(), c.strip().title())


def _offline_extract(c: ComplaintIn, text: str) -> dict[str, Any]:
    t = text.lower()
    location = c.customer_reported_location
    if not location:
        m = re.search(r"\b(?:i was|i am|i'm|was) (?:in|at) ([A-Za-z ]{3,20}?)(?:[,.]| when| at| on|$)", text, re.I)
        location = m.group(1) if m else None
        if not location:
            location = next((city for city in KNOWN_CITIES if city.lower() in t), None)

    def tri(pos: list[str], neg: list[str]) -> bool | None:
        if any(n in t for n in neg):
            return False
        if any(p in t for p in pos):
            return True
        return None

    facts: dict[str, Any] = {
        "customer_claimed_location": _norm_city(location),
        "customer_denies_transaction": tri(
            [
                "did not make",
                "didn't make",
                "not authorised",
                "not authorized",
                "never made",
                "did not authorise",
                "did not authorize",
                "unauthorized",
                "unauthorised",
                "not me",
            ],
            ["i made this payment", "i did make"],
        ),
        "customer_possesses_card": tri(
            ["card is with me", "still have my card", "card was with me", "have the card"],
            ["lost my card", "card was stolen", "card stolen"],
        ),
        "shared_credentials_or_otp": tri(
            ["shared the otp", "shared my otp", "gave the otp", "told them the otp"],
            ["did not share", "didn't share", "never shared", "no otp", "not share"],
        ),
        "reported_device": "unrecognized"
        if any(k in t for k in ["new device", "unknown device", "not my phone", "unrecognized", "unrecognised"])
        else None,
        "mentions_duplicate": any(k in t for k in ["twice", "two times", "double", "duplicate", "charged again"]) or None,
        "additional_notes": None,
    }
    category = c.allegation_type.value
    loc = facts["customer_claimed_location"] or "an unstated location"
    summary = (
        f"Customer {c.customer_id} disputes {c.transaction_id} ({c.currency} {c.amount:,.2f}, "
        f"{c.channel.value}, {c.merchant_or_beneficiary}) as {category}; customer reports being in {loc}."
    )
    unknown = [k for k in FACT_KEYS if facts.get(k) is None and k != "additional_notes"]
    return {"allegation_category": category, "summary": summary, "structured_facts": facts, "unknown_fields": unknown}


def run_intake(c: ComplaintIn) -> IntakeResult:
    s = get_settings()
    flags: list[str] = []
    raw = c.complaint_text
    clean = sanitize(raw, s.max_complaint_chars)
    if clean != raw.strip():
        flags.append("CONTROL_CHARS_REMOVED")
    injections = detect_prompt_injection(clean)
    if injections:
        flags.append("PROMPT_INJECTION_SUSPECTED")
    masked = mask_pii(clean)
    if masked != clean:
        flags.append("PII_REDACTED")

    method = "offline-deterministic"
    payload: dict[str, Any] | None = None
    llm = get_llm()
    if llm is not None:
        ref = {
            "customer_id": c.customer_id,
            "transaction_id": c.transaction_id,
            "allegation_type": c.allegation_type.value,
            "amount": c.amount,
            "currency": c.currency,
            "channel": c.channel.value,
            "merchant_or_beneficiary": c.merchant_or_beneficiary,
            "customer_reported_location": c.customer_reported_location,
        }
        try:
            payload = llm.generate_json(
                INTAKE_SYSTEM_PROMPT,
                INTAKE_USER_TEMPLATE.format(reference_json=json.dumps(ref), complaint=masked),
                INTAKE_JSON_SCHEMA,
            )
            method = f"{llm.name}:{INTAKE_PROMPT_VERSION}"
        except Exception as exc:
            log.warning("LLM intake failed; falling back to offline extractor: %s", exc)
            flags.append("LLM_UNAVAILABLE_FALLBACK_USED")

    if payload is None:
        payload = _offline_extract(c, masked)

    # The validated API field is authoritative for category; disagreement is flagged, not obeyed.
    if payload.get("allegation_category") != c.allegation_type.value:
        flags.append("ALLEGATION_CATEGORY_MISMATCH")
        payload["allegation_category"] = c.allegation_type.value
    payload["structured_facts"] = {k: payload.get("structured_facts", {}).get(k) for k in FACT_KEYS}
    payload["unknown_fields"] = sorted(set(payload.get("unknown_fields") or []))
    try:
        result = IntakeResult(**payload, validation_flags=sorted(set(flags)), extraction_method=method)
    except ValidationError as exc:
        log.warning("Intake JSON failed schema validation; using offline extractor: %s", exc)
        flags.append("LLM_OUTPUT_SCHEMA_INVALID")
        result = IntakeResult(**_offline_extract(c, masked), validation_flags=sorted(set(flags)))
    AllegationType(result.allegation_category)
    return result
