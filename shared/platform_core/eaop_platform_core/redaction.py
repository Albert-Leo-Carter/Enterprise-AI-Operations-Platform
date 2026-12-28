"""Group-wide PII, secret, and URL credential redaction utilities (QSR W1)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

_SENSITIVE_KEY_TOKENS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "private_key",
    "phone",
    "mobile",
    "email",
    "id_card",
    "id_number",
    "bank_card",
    "bank_account",
    "card_no",
    "account_no",
    "手机号",
    "电话",
    "身份证",
    "银行卡",
    "账号",
    "邮箱",
    "密码",
    "密钥",
)

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:sk|pk|ghp|gho|xoxb|xoxp)-[A-Za-z0-9_\-]{12,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_\-\.=]{12,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"\b1[3-9]\d{9}\b"), "[REDACTED_PHONE]"),
    (re.compile(r"\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b"), "[REDACTED_ID]"),
    (re.compile(r"\b(?:\d[ -]?){16,19}\b"), "[REDACTED_CARD]"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?i)([a-z][a-z0-9+\-.]*://)([^/\s:@]+):([^/\s@]+)@"), r"\1\2:[REDACTED]@"),
)


def sanitize_url_no_userinfo(raw_url: str) -> str:
    """Strip any username/password/query/fragment from a URL for safe health or log output."""
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        if parts.username or parts.password:
            host = parts.hostname or ""
            netloc = f"{host}:{parts.port}" if parts.port else host
            return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except Exception:
        return ""


def redact_sensitive_text(text: str) -> str:
    """Redact common secrets, JWTs, URL credentials, and PII patterns from free text."""
    out = str(text or "")
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    return out


def _is_sensitive_key(key: str) -> bool:
    low = str(key or "").strip().lower()
    return any(tok in low for tok in _SENSITIVE_KEY_TOKENS)


def mask_pii_dict(obj: Any, *, _depth: int = 0) -> Any:
    """Recursively mask sensitive keys and PII/secret patterns in dicts/lists before LLM or log egress."""
    if _depth > 16:
        return "[TRUNCATED]"
    if isinstance(obj, dict):
        masked: dict[str, Any] = {}
        for k, v in obj.items():
            if _is_sensitive_key(str(k)):
                masked[k] = "[REDACTED]"
            else:
                masked[k] = mask_pii_dict(v, _depth=_depth + 1)
        return masked
    if isinstance(obj, list):
        return [mask_pii_dict(item, _depth=_depth + 1) for item in obj]
    if isinstance(obj, tuple):
        return tuple(mask_pii_dict(item, _depth=_depth + 1) for item in obj)
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    return obj
