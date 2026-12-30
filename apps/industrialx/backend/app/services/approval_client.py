"""Group Approval Center outbound HTTP client (`platform/approval`) with SSRF guard."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import BadRequestError, INDXErrorCode
from app.core.iam_auth import INDXIdentity

attach_monorepo_packages()

from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

_approval_transport_override: httpx.AsyncBaseTransport | None = None


def set_approval_http_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _approval_transport_override
    _approval_transport_override = transport


async def dispatch_group_approval_request(
    identity: INDXIdentity,
    *,
    business_type: str,
    business_id: str,
    title: str,
    snapshot_payload: dict[str, Any],
    expected_snapshot_sha256: str,
) -> UUID | None:
    """Notify EAOP Group Approval Center (`POST /api/v1/approvals/requests`).

    Must ONLY be called after the local DB transaction has been committed.
    """
    settings = get_settings()
    base_url = (settings.APPROVAL_CENTER_BASE_URL or "").strip()
    if not base_url:
        return None
    try:
        clean_url, _ = validate_endpoint_url(
            base_url,
            allowed_hosts=settings.parsed_approval_allowed_hosts(),
            resolve_dns=settings.OUTBOUND_SSRF_RESOLVE_DNS,
        )
    except SSRFBlockedError as exc:
        raise BadRequestError(
            f"Approval Center URL blocked by SSRF policy: {exc}",
            code=INDXErrorCode.SSRF_BLOCKED,
        ) from exc

    headers = {
        "X-Trace-Id": identity.trace_id,
        "X-EAOP-App-Id": "eaop_industrialx",
    }
    if identity.bearer_token:
        headers["Authorization"] = f"Bearer {identity.bearer_token}"

    body = {
        "source_app": "eaop_industrialx",
        "business_type": business_type,
        "business_id": business_id,
        "title": title,
        "snapshot_payload": snapshot_payload,
        "expected_snapshot_sha256": expected_snapshot_sha256,
    }

    client_kwargs: dict[str, Any] = {
        "timeout": settings.APPROVAL_TIMEOUT_SECONDS,
        "trust_env": False,
        "follow_redirects": False,
    }
    if _approval_transport_override is not None:
        client_kwargs["transport"] = _approval_transport_override
        client_kwargs["base_url"] = clean_url
        url = "/api/v1/approvals/requests"
    else:
        url = f"{clean_url}/api/v1/approvals/requests"

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post(url, json=body, headers=headers)
        if resp.status_code in (200, 201):
            data = resp.json().get("data") or resp.json()
            raw_id = data.get("id") or data.get("request_id")
            if raw_id:
                return UUID(str(raw_id))
    except Exception:
        return None
    return None
