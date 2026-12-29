"""HTTP client delegating sub-agent execution strictly to M4 EAOP Agent Engine.

Security & reliability invariants:
- `httpx.AsyncClient(trust_env=False, follow_redirects=False)` + SSRF URL validation.
- Deterministic `Idempotency-Key: orch:<orch_run_id>:<node_id>:attempt<n>` on every dispatch.
- Forwards initiating user's RS256 Bearer token (zero privilege escalation!).
- Supports cascade cancel (`POST /api/v1/ai/runs/{id}/cancel`) and status polling (`GET /api/v1/ai/runs/{id}`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx

from app.core.config import get_settings
from app.core.errors import OrchError, OrchErrorCode
from app.core.security import redact_sensitive_text, validate_upstream_url


@dataclass(frozen=True)
class M4SubAgentResult:
    m4_run_id: str
    agent_id: str
    agent_code: str
    agent_version: int
    status: str  # SUCCEEDED | WAITING | FAILED | CANCELLED | RUNNING
    output_payload: dict[str, Any] = field(default_factory=dict)
    total_tokens: int = 0
    total_cost: Decimal = Decimal("0.000000")
    currency: str = "USD"
    waiting_approval_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class AgentEngineClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        allow_mock_fallback: bool | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.AGENT_ENGINE_URL).rstrip("/")
        self.timeout_seconds = timeout_seconds or settings.AGENT_ENGINE_TIMEOUT_SECONDS
        self._http_transport = http_transport
        self.allow_mock_fallback = (
            allow_mock_fallback if allow_mock_fallback is not None else settings.ALLOW_MOCK_UPSTREAM_FALLBACK
        )

    def _client_kwargs(self, clean_base: str) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "timeout": self.timeout_seconds,
            "trust_env": False,
            "follow_redirects": False,
        }
        if self._http_transport is not None:
            kwargs["transport"] = self._http_transport
            kwargs["base_url"] = clean_base
        return kwargs

    def _url(self, clean_base: str, path: str) -> str:
        return path if self._http_transport is not None else f"{clean_base}{path}"

    def _headers(self, *, bearer_token: str, trace_id: str, application_id: str, idempotency_key: str | None = None) -> dict[str, str]:
        h = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {bearer_token}",
            "X-Trace-Id": trace_id,
            "X-EAOP-App-Id": application_id,
        }
        if idempotency_key:
            h["Idempotency-Key"] = idempotency_key
        return h

    def _mock_dispatch(self, *, agent_code: str, prompt: str, idempotency_key: str) -> M4SubAgentResult:
        return M4SubAgentResult(
            m4_run_id=f"m4mock-{uuid4().hex[:12]}",
            agent_id=f"ag-{agent_code}",
            agent_code=agent_code,
            agent_version=1,
            status="SUCCEEDED",
            output_payload={
                "answer": f"[M4 Sub-Agent {agent_code}] Completed: {prompt[:160]}",
                "idempotency_key": idempotency_key,
            },
            total_tokens=96,
            total_cost=Decimal("0.000250"),
            currency="USD",
        )

    async def resolve_agent_by_code(
        self,
        *,
        agent_code: str,
        bearer_token: str,
        trace_id: str,
        application_id: str,
    ) -> dict[str, Any] | None:
        settings = get_settings()
        clean_base = validate_upstream_url(self.base_url, allowed_hosts=settings.allowed_upstream_hosts)
        headers = self._headers(bearer_token=bearer_token, trace_id=trace_id, application_id=application_id)
        try:
            async with httpx.AsyncClient(**self._client_kwargs(clean_base)) as client:
                resp = await client.get(self._url(clean_base, "/api/v1/ai/agents"), headers=headers)
        except httpx.HTTPError as exc:
            if self.allow_mock_fallback:
                return {"id": f"ag-{agent_code}", "agent_code": agent_code, "version": 1, "tool_permissions": []}
            raise OrchError(
                f"M4 Agent Engine unreachable while resolving agent '{agent_code}': {exc.__class__.__name__}",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=503,
            ) from exc

        if resp.status_code >= 400:
            if self.allow_mock_fallback and resp.status_code in (404, 502, 503):
                return {"id": f"ag-{agent_code}", "agent_code": agent_code, "version": 1, "tool_permissions": []}
            raise OrchError(
                f"M4 Agent Engine rejected agent listing ({resp.status_code}): {redact_sensitive_text(resp.text)[:200]}",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )

        body = resp.json()
        items = body.get("data") or []
        for ag in items:
            if str(ag.get("agent_code") or "") == agent_code:
                return ag
        return None

    async def dispatch_sub_agent(
        self,
        *,
        agent_id: str,
        agent_code: str,
        prompt: str,
        idempotency_key: str,
        bearer_token: str,
        trace_id: str,
        application_id: str,
        session_id: str | None = None,
    ) -> M4SubAgentResult:
        settings = get_settings()
        clean_base = validate_upstream_url(self.base_url, allowed_hosts=settings.allowed_upstream_hosts)
        headers = self._headers(
            bearer_token=bearer_token,
            trace_id=trace_id,
            application_id=application_id,
            idempotency_key=idempotency_key,
        )
        payload: dict[str, Any] = {
            "agent_id": agent_id,
            "prompt": prompt,
            "idempotency_key": idempotency_key,
            "auto_start": True,
        }
        if session_id:
            payload["session_id"] = session_id

        try:
            async with httpx.AsyncClient(**self._client_kwargs(clean_base)) as client:
                resp = await client.post(self._url(clean_base, "/api/v1/ai/runs"), headers=headers, json=payload)
        except httpx.HTTPError as exc:
            if self.allow_mock_fallback:
                return self._mock_dispatch(agent_code=agent_code, prompt=prompt, idempotency_key=idempotency_key)
            raise OrchError(
                f"M4 Agent Engine unreachable during dispatch: {exc.__class__.__name__}",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=503,
            ) from exc

        if resp.status_code >= 400:
            if self.allow_mock_fallback and resp.status_code in (404, 502, 503):
                return self._mock_dispatch(agent_code=agent_code, prompt=prompt, idempotency_key=idempotency_key)
            raise OrchError(
                f"M4 Agent Engine rejected sub-agent run ({resp.status_code}): {redact_sensitive_text(resp.text)[:240]}",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )

        body = resp.json()
        data = body.get("data") or body
        return self._parse_run_payload(data, fallback_agent_id=agent_id, fallback_agent_code=agent_code)

    async def get_sub_agent_run(
        self,
        *,
        m4_run_id: str,
        bearer_token: str,
        trace_id: str,
        application_id: str,
    ) -> M4SubAgentResult:
        settings = get_settings()
        clean_base = validate_upstream_url(self.base_url, allowed_hosts=settings.allowed_upstream_hosts)
        headers = self._headers(bearer_token=bearer_token, trace_id=trace_id, application_id=application_id)
        try:
            async with httpx.AsyncClient(**self._client_kwargs(clean_base)) as client:
                resp = await client.get(self._url(clean_base, f"/api/v1/ai/runs/{m4_run_id}"), headers=headers)
        except httpx.HTTPError as exc:
            raise OrchError(
                f"M4 Agent Engine unreachable while querying run '{m4_run_id}': {exc.__class__.__name__}",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=503,
            ) from exc
        if resp.status_code >= 400:
            raise OrchError(
                f"M4 Agent Engine get_run failed ({resp.status_code}): {redact_sensitive_text(resp.text)[:200]}",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )
        body = resp.json()
        data = body.get("data") or body
        return self._parse_run_payload(data, fallback_agent_id=str(data.get("agent_id") or ""), fallback_agent_code=str(data.get("agent_code") or ""))

    async def cancel_sub_agent_run(
        self,
        *,
        m4_run_id: str,
        bearer_token: str,
        trace_id: str,
        application_id: str,
    ) -> bool:
        settings = get_settings()
        clean_base = validate_upstream_url(self.base_url, allowed_hosts=settings.allowed_upstream_hosts)
        headers = self._headers(bearer_token=bearer_token, trace_id=trace_id, application_id=application_id)
        try:
            async with httpx.AsyncClient(**self._client_kwargs(clean_base)) as client:
                resp = await client.post(self._url(clean_base, f"/api/v1/ai/runs/{m4_run_id}/cancel"), headers=headers)
            return resp.status_code < 400
        except httpx.HTTPError:
            return False

    @staticmethod
    def _parse_run_payload(
        data: dict[str, Any], *, fallback_agent_id: str, fallback_agent_code: str
    ) -> M4SubAgentResult:
        out = data.get("output_payload")
        if not isinstance(out, dict):
            out = {"raw": out} if out is not None else {}
        return M4SubAgentResult(
            m4_run_id=str(data.get("id") or data.get("run_id") or ""),
            agent_id=str(data.get("agent_id") or fallback_agent_id),
            agent_code=str(data.get("agent_code") or fallback_agent_code),
            agent_version=int(data.get("agent_version") or 1),
            status=str(data.get("status") or "FAILED").upper(),
            output_payload=out,
            total_tokens=int(data.get("total_tokens") or 0),
            total_cost=Decimal(str(data.get("total_cost") or "0.000000")),
            currency=str(data.get("currency") or "USD").upper(),
            waiting_approval_id=(
                str(out.get("waiting_approval_id")) if out.get("waiting_approval_id") else None
            ),
            error_code=str(data["error_code"]) if data.get("error_code") else None,
            error_message=str(data["error_message"]) if data.get("error_message") else None,
        )


_agent_client_singleton: AgentEngineClient | None = None


def get_agent_engine_client() -> AgentEngineClient:
    global _agent_client_singleton
    if _agent_client_singleton is None:
        _agent_client_singleton = AgentEngineClient()
    return _agent_client_singleton


def set_agent_engine_client_for_tests(client: AgentEngineClient | None) -> None:
    global _agent_client_singleton
    _agent_client_singleton = client
