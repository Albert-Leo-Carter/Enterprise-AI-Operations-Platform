"""PII masking middleware applied before any payload leaves deterministic storage toward an LLM."""

from __future__ import annotations

import re
from typing import Any

_SENSITIVE_KEY_TOKENS = (
    "phone",
    "mobile",
    "tel",
    "id_card",
    "identity",
    "ssn",
    "bank_card",
    "card_no",
    "account_no",
    "buyer_name",
    "receiver_name",
    "customer_name",
    "address",
    "email",
)

_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_LONG_DIGIT_RE = re.compile(r"(?<!\d)(\d{4})\d{6,14}(\d{4})(?!\d)")
_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def mask_pii_text(value: str) -> str:
    masked = _PHONE_RE.sub(r"\1****\2", value)
    masked = _LONG_DIGIT_RE.sub(r"\1******\2", masked)
    masked = _EMAIL_RE.sub(r"\1***\2", masked)
    return masked


def mask_pii_dict(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in payload.items():
        key_l = str(k).lower()
        if any(tok in key_l for tok in _SENSITIVE_KEY_TOKENS):
            out[k] = "***MASKED***"
        elif isinstance(v, dict):
            out[k] = mask_pii_dict(v)
        elif isinstance(v, list):
            out[k] = [mask_pii_dict(i) if isinstance(i, dict) else (mask_pii_text(i) if isinstance(i, str) else i) for i in v]
        elif isinstance(v, str):
            out[k] = mask_pii_text(v)
        else:
            out[k] = v
    return out
