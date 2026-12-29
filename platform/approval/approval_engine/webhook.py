"""SSRF-protected, HMAC-SHA256-signed approval callback webhook dispatcher.

Security invariants:
- URL validated via `shared/platform_core` `validate_endpoint_url` BEFORE registration and BEFORE dispatch.
- Caller MUST commit the DB transaction before calling `dispatch_approval_webhook` (short-tx rule).
- Strictly uses `httpx.AsyncClient(trust_env=False, follow_redirects=False)`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import ForbiddenError, WFErrorCode
from app.telemetry.metrics import APPR_SECURITY_BLOCKS, APPR_WEBHOOK_DISPATCHES

attach_monorepo_packages()

from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402


def validate_webhook_url(url: str) -> str:
    """Validate callback webhook URL against EAOP zero-trust SSRF policy."""
    settings = get_settings()
    try:
        clean_url, _ = validate_endpoint_url(
            url,
            allowed_hosts=settings.parsed_webhook_allowed_hosts(),
            allow_mock=False,
            resolve_dns=settings.WEBHOOK_SSRF_RESOLVE_DNS,
        )
        return clean_url
    except SSRFBlockedError as exc:
        APPR_SECURITY_BLOCKS.labels(reason="ssrf").inc()
        raise ForbiddenError(f"Webhook URL blocked by SSRF policy: {exc}", code=WFErrorCode.SSRF_BLOCKED) from exc


def sign_webhook_payload(raw_body: bytes, timestamp: str, secret: str) -> str:
    """Compute HMAC-SHA256 signature over `f'{timestamp}.' + raw_body`."""
    mac = hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("utf-8") + raw_body, hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


async def dispatch_approval_webhook(
    *,
    callback_url: str,
    payload: dict[str, Any],
    trace_id: str,
    http_transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, int | None]:
    """Dispatch signed approval callback webhook AFTER DB transaction commit.

    Returns (callback_status, http_status_code).
    """
    settings = get_settings()
    try:
        clean_url = validate_webhook_url(callback_url)
    except ForbiddenError:
        APPR_WEBHOOK_DISPATCHES.labels(outcome="blocked_ssrf").inc()
        return "BLOCKED_SSRF", None

    ts = str(int(time.time()))
    raw_body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    signature = sign_webhook_payload(raw_body, ts, settings.WEBHOOK_SIGNING_SECRET)

    headers = {
        "Content-Type": "application/json",
        "X-EAOP-Event": "approval.completed",
        "X-EAOP-Timestamp": ts,
        "X-EAOP-Signature-256": signature,
        "X-Trace-Id": trace_id,
    }

    client_kwargs: dict[str, Any] = {
        "timeout": settings.WEBHOOK_TIMEOUT_SECONDS,
        "trust_env": False,
        "follow_redirects": False,
    }
    if http_transport is not None:
        client_kwargs["transport"] = http_transport

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post(clean_url, content=raw_body, headers=headers)
        if 200 <= resp.status_code < 300:
            APPR_WEBHOOK_DISPATCHES.labels(outcome="dispatched").inc()
            return "DISPATCHED", resp.status_code
        APPR_WEBHOOK_DISPATCHES.labels(outcome="failed_http").inc()
        return "FAILED", resp.status_code
    except Exception:
        APPR_WEBHOOK_DISPATCHES.labels(outcome="failed_network").inc()
        return "FAILED", None
