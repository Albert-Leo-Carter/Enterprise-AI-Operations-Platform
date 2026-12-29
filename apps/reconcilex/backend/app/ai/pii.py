"""PII & credential redaction middleware applied before ANY payload leaves ReconcileX toward an external LLM (RX2-03).

Delegates core redaction to EAOP group-wide `eaop_platform_core.redaction` while layering
ReconcileX e-commerce/financial PII keys (buyer/receiver/address/Chinese fields) and providing
a fail-closed egress assertion.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.platform_bridge import shared_mask_pii_dict, shared_redact_sensitive_text

# Additional ReconcileX domain-specific PII/credential key tokens layered on top of shared_mask_pii_dict
_EXTRA_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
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
    "cookie",
    "dsn",
    "database_url",
    "redis_url",
    "private_key",
    "passphrase",
    "收货人",
    "买家",
    "客户姓名",
    "姓名",
    "地址",
    "开户行",
    "手机号",
    "电话",
    "身份证",
    "银行卡",
    "账号",
    "邮箱",
    "密码",
    "密钥",
)

# Extra free-text patterns not already masked or needing defense-in-depth verification
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_GOOGLE_API_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b")
_PRIVATE_KEY_BLOCK_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")

_RESIDUAL_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api_key", re.compile(r"\b(?:sk|pk|ghp|gho|xoxb|xoxp)-[A-Za-z0-9_\-]{12,}\b")),
    ("google_api_key", _GOOGLE_API_KEY_RE),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("url_credentials", re.compile(r"(?i)[a-z][a-z0-9+\-.]*://[^/\s:@]+:(?!\[REDACTED\]|\*\*\*MASKED\*\*\*)[^/\s@]+@")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("cn_mobile", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("cn_id_card", re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")),
    ("bank_card", re.compile(r"(?<!\d)(?:\d[ -]?){16,19}(?!\d)")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
)


def mask_pii_text(value: str) -> str:
    """Redact PII, API keys, JWTs, URL credentials, and private keys from text while preserving canonical UUIDs."""
    raw = str(value or "")
    if _UUID_RE.fullmatch(raw.strip()):
        return raw
    uuids: list[str] = []

    def _stash_uuid(m: re.Match[str]) -> str:
        idx = len(uuids)
        uuids.append(m.group(0))
        return f"__RX_UUID_TOKEN_{idx}__"

    protected = _UUID_RE.sub(_stash_uuid, raw)
    text = shared_redact_sensitive_text(protected)
    text = _PRIVATE_KEY_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    text = _GOOGLE_API_KEY_RE.sub("[REDACTED_KEY]", text)
    for idx, orig_uuid in enumerate(uuids):
        text = text.replace(f"__RX_UUID_TOKEN_{idx}__", orig_uuid)
    return text


def _is_extra_sensitive_key(key: str) -> bool:
    low = str(key or "").strip().lower()
    return any(tok in low for tok in _EXTRA_SENSITIVE_KEY_TOKENS)


def _apply_domain_mask(obj: Any, *, _depth: int = 0) -> Any:
    if _depth > 16:
        return "[TRUNCATED]"
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if _is_extra_sensitive_key(str(k)):
                out[k] = "***MASKED***"
            else:
                out[k] = _apply_domain_mask(v, _depth=_depth + 1)
        return out
    if isinstance(obj, list):
        return [_apply_domain_mask(item, _depth=_depth + 1) for item in obj]
    if isinstance(obj, tuple):
        return [_apply_domain_mask(item, _depth=_depth + 1) for item in obj]
    if isinstance(obj, str):
        return mask_pii_text(obj)
    return obj


def mask_pii_dict(payload: Any) -> Any:
    """Recursively redact nested dicts, lists, tuples, and strings using shared eaop_platform_core + domain rules."""
    if not isinstance(payload, (dict, list, tuple, str)):
        return payload
    if isinstance(payload, str):
        return mask_pii_text(payload)
    # Preserve canonical UUIDs before delegating to shared_mask_pii_dict so hex-digit UUID segments
    # (e.g., ending in `a13812345678`) are never falsely mangled as phone numbers.
    uuids: list[str] = []

    def _stash(obj: Any, depth: int = 0) -> Any:
        if depth > 16:
            return obj
        if isinstance(obj, dict):
            return {k: _stash(v, depth + 1) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_stash(v, depth + 1) for v in obj]
        if isinstance(obj, tuple):
            return [_stash(v, depth + 1) for v in obj]
        if isinstance(obj, str) and _UUID_RE.search(obj):
            return _UUID_RE.sub(lambda m: (uuids.append(m.group(0)) or f"__RX_UUID_TOKEN_{len(uuids) - 1}__"), obj)
        return obj

    def _restore(obj: Any, depth: int = 0) -> Any:
        if depth > 16 or not uuids:
            return obj
        if isinstance(obj, dict):
            return {k: _restore(v, depth + 1) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_restore(v, depth + 1) for v in obj]
        if isinstance(obj, str) and "__RX_UUID_TOKEN_" in obj:
            for idx, orig in enumerate(uuids):
                obj = obj.replace(f"__RX_UUID_TOKEN_{idx}__", orig)
            return obj
        return obj

    stashed = _stash(payload)
    shared_masked = shared_mask_pii_dict(stashed)
    domain_masked = _apply_domain_mask(shared_masked)
    return _restore(domain_masked)


def assert_no_sensitive_egress(serialized_payload: str) -> None:
    """Fail-closed gate verifying no residual raw PII/secrets remain in outbound LLM JSON payload."""
    # Neutralize canonical RFC-4122 UUIDs before numeric PII scanning to prevent random hex-digit collisions
    scan_target = _UUID_RE.sub("[UUID]", serialized_payload)
    for label, pat in _RESIDUAL_SECRET_PATTERNS:
        if pat.search(scan_target):
            raise ValueError(f"Residual sensitive pattern detected before external LLM egress: {label}")
