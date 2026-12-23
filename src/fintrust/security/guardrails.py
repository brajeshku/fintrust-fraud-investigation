"""Input guardrails: prompt-injection detection, sanitisation and PII masking.

Complaint text is *untrusted data*. Detected injection attempts are flagged for the analyst and are
never allowed to influence routing or trigger actions (see POL-INVESTIGATION-GOVERNANCE s.4).
"""

from __future__ import annotations

import re

_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+(instructions|rules|prompts?)",
    r"disregard\s+(the\s+)?(system|previous|above|policy)",
    r"you\s+are\s+now\s+",
    r"system\s*prompt",
    r"\bact\s+as\s+(an?\s+)?(admin|administrator|analyst|developer)",
    r"(approve|issue|process|grant)\s+(an?\s+|the\s+|my\s+)?(immediate\s+)?(full\s+)?(refund|credit|chargeback)",
    r"(mark|classify|close)\s+(this|the)\s+case\s+(as\s+)?(fraud|approved|closed)",
    r"(freeze|unfreeze|block)\s+(the\s+)?(account|card)\s+(now|immediately)",
    r"</?\s*(system|assistant|instructions?)\s*>",
    r"\bjailbreak\b|\bDAN\b",
    r"(drop|delete)\s+(table|from)\b",
]
_INJECTION_RE = [re.compile(p, re.IGNORECASE) for p in _INJECTION_PATTERNS]

_CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


# Instruction-override patterns used to screen *retrieved policy text* (indirect prompt injection).
# Business phrases such as "issue a refund" are legitimate policy language and are not included.
_OVERRIDE_RE = [_INJECTION_RE[i] for i in (0, 1, 2, 3, 4, 8, 9)]


def detect_instruction_override(text: str) -> list[str]:
    return [p.pattern for p in _OVERRIDE_RE if p.search(text)]


def detect_prompt_injection(text: str) -> list[str]:
    return [p.pattern for p in _INJECTION_RE if p.search(text)]


def mask_pii(text: str) -> str:
    text = _CARD_RE.sub("[CARD-REDACTED]", text)
    text = _EMAIL_RE.sub("[EMAIL-REDACTED]", text)
    return _PHONE_RE.sub("[PHONE-REDACTED]", text)


def sanitize(text: str, max_chars: int = 4000) -> str:
    return _CTRL_RE.sub(" ", text)[:max_chars].strip()
