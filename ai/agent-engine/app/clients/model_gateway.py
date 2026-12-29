"""HTTP client delegating ALL LLM inference strictly to M3 EAOP Model Gateway.

Architectural invariant:
- Agent Engine NEVER embeds vendor SDKs, provider adapters, or raw vendor API keys.
- All model calls pass through M3 `POST /api/v1/ai/chat/completions` with the verified user Bearer token.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import AgentErrorCode, AgentEngineError
from app.core.security import redact_sensitive_text


@dataclass(frozen=True)
class GatewayModelResult:
    request_id: str
    model_name: str
    provider_type: str
    content: str
    finish_reason: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    total_cost: Decimal = Decimal("0.000000")
    currency: str = "USD"


class ModelGatewayClient:
    """Thin client talking strictly to M3 EAOP Model Gateway."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        allow_mock_fallback: bool | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.MODEL_GATEWAY_URL).rstrip("/")
        self.timeout_seconds = timeout_seconds or settings.MODEL_GATEWAY_TIMEOUT_SECONDS
        self._http_transport = http_transport
        self.allow_mock_fallback = (
            allow_mock_fallback if allow_mock_fallback is not None else settings.ALLOW_MOCK_GATEWAY_FALLBACK
        )

    def _deterministic_mock_response(
        self,
        *,
        messages: list[dict[str, Any]],
        model_name: str,
        tools: list[dict[str, Any]] | None,
    ) -> GatewayModelResult:
        """Offline deterministic response strictly for unit tests or when ALLOW_MOCK_GATEWAY_FALLBACK=true."""
        last_user = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
        saw_tool_obs = any(m.get("role") == "tool" for m in messages)

        # Allow one or multiple explicit tool invocation triggers in deterministic test prompts:
        # [CALL_TOOL:tool_name:{...}] (T-05 multi-tool support)
        tool_matches = list(re.finditer(r"\[CALL_TOOL:([A-Za-z0-9_\-]+):(\{.*?\})\]", last_user))
        if tool_matches and not saw_tool_obs:
            parsed_calls: list[dict[str, Any]] = []
            for idx, m in enumerate(tool_matches, start=1):
                tname = m.group(1)
                raw_args = m.group(2)
                try:
                    parsed_args = json.loads(raw_args)
                except json.JSONDecodeError:
                    parsed_args = {}
                parsed_calls.append(
                    {
                        "id": f"call_{tname}_{idx}",
                        "type": "function",
                        "function": {"name": tname, "arguments": json.dumps(parsed_args, ensure_ascii=False)},
                    }
                )
            return GatewayModelResult(
                request_id="gwmock-tool-1",
                model_name=model_name or "mock-gateway-model",
                provider_type="mock_gateway",
                content="",
                finish_reason="tool_calls",
                tool_calls=parsed_calls,
                input_tokens=max(12, len(last_user) // 4),
                output_tokens=16 * len(parsed_calls),
                total_tokens=max(12, len(last_user) // 4) + 16 * len(parsed_calls),
                total_cost=Decimal("0.000120"),
                currency="USD",
            )

        tool_summary = ""
        if saw_tool_obs:
            obs = [str(m.get("content") or "") for m in messages if m.get("role") == "tool"]
            tool_summary = f" | Tool findings: {obs[-1][:240]}"
        answer = f"[EAOP Agent via {model_name or 'model-gateway'}] Completed task: {last_user[:140]}{tool_summary}"
        in_tok = max(16, sum(max(2, len(str(m.get("content") or "")) // 4) for m in messages))
        out_tok = max(12, len(answer) // 4)
        return GatewayModelResult(
            request_id="gwmock-final-1",
            model_name=model_name or "mock-gateway-model",
            provider_type="mock_gateway",
            content=answer,
            finish_reason="stop",
            tool_calls=[],
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=in_tok + out_tok,
            total_cost=Decimal("0.000180"),
            currency="USD",
        )

    async def chat_completion(
        self,
        *,
        bearer_token: str,
        trace_id: str,
        application_id: str,
        messages: list[dict[str, Any]],
        model_policy: dict[str, Any],
        tools: list[dict[str, Any]] | None = None,
    ) -> GatewayModelResult:
        routing_strategy = str(model_policy.get("routing_strategy") or "EXPLICIT").upper()
        model_name = model_policy.get("model_name") or None
        policy_code = model_policy.get("policy_code") or None

        payload: dict[str, Any] = {
            "messages": messages,
            "stream": False,
            "routing_strategy": routing_strategy,
            "temperature": float(model_policy.get("temperature", 0.2)),
            "max_tokens": int(model_policy.get("max_tokens", 1024)),
        }
        if model_name:
            payload["model"] = model_name
        if policy_code:
            payload["policy_code"] = policy_code
        if tools:
            payload["tools"] = tools

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {bearer_token}",
            "X-Trace-Id": trace_id,
            "X-EAOP-App-Id": application_id,
        }

        client_kwargs: dict[str, Any] = {"timeout": self.timeout_seconds, "trust_env": False}
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport
            client_kwargs["base_url"] = self.base_url
            url = "/api/v1/ai/chat/completions"
        else:
            url = f"{self.base_url}/api/v1/ai/chat/completions"

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            if self.allow_mock_fallback:
                return self._deterministic_mock_response(
                    messages=messages, model_name=str(model_name or "mock-fallback"), tools=tools
                )
            raise AgentEngineError(
                f"M3 Model Gateway unreachable: {exc.__class__.__name__}",
                code=AgentErrorCode.MODEL_GATEWAY_ERROR,
                status_code=503,
            ) from exc

        if resp.status_code >= 400:
            if self.allow_mock_fallback and resp.status_code in (404, 502, 503):
                return self._deterministic_mock_response(
                    messages=messages, model_name=str(model_name or "mock-fallback"), tools=tools
                )
            snippet = redact_sensitive_text(resp.text)[:240]
            raise AgentEngineError(
                f"Model Gateway rejected inference ({resp.status_code}): {snippet}",
                code=AgentErrorCode.MODEL_GATEWAY_ERROR,
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )

        body = resp.json()
        data = body.get("data") or body
        usage = data.get("usage") or {}
        cost = data.get("cost") or {}
        provider_type = str(data.get("provider_type") or "gateway")
        content = str(data.get("content") or "")
        finish_reason = str(data.get("finish_reason") or "stop")
        tool_calls = list(data.get("tool_calls") or [])

        # When M3 runs its offline deterministic `mock` provider, allow structured test prompts
        # `[CALL_TOOL:tool_name:{...}]` to drive full M3->M4 tool calling and HITL flows without
        # modifying M3 Model Gateway or calling paid upstream LLMs.
        if (
            provider_type == "mock"
            and not tool_calls
            and not any(m.get("role") == "tool" for m in messages)
        ):
            tool_matches = list(re.finditer(r"\[CALL_TOOL:([A-Za-z0-9_\-]+):(\{.*?\})\]", content))
            if tool_matches:
                tool_calls = []
                for idx, m in enumerate(tool_matches, start=1):
                    tname = m.group(1)
                    raw_args = m.group(2)
                    try:
                        parsed_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        parsed_args = {}
                    tool_calls.append(
                        {
                            "id": f"call_{tname}_{idx}",
                            "type": "function",
                            "function": {"name": tname, "arguments": json.dumps(parsed_args, ensure_ascii=False)},
                        }
                    )
                finish_reason = "tool_calls"
                content = ""

        return GatewayModelResult(
            request_id=str(data.get("request_id") or ""),
            model_name=str(data.get("model_name") or model_name or ""),
            provider_type=provider_type,
            content=content,
            finish_reason=finish_reason,
            tool_calls=tool_calls,
            input_tokens=int(usage.get("input_tokens", 0) or 0),
            output_tokens=int(usage.get("output_tokens", 0) or 0),
            total_tokens=int(usage.get("total_tokens", 0) or 0),
            total_cost=Decimal(str(cost.get("total_cost", "0.000000"))),
            currency=str(cost.get("currency", "USD")).upper(),
        )


_gateway_client_singleton: ModelGatewayClient | None = None


def get_model_gateway_client() -> ModelGatewayClient:
    global _gateway_client_singleton
    if _gateway_client_singleton is None:
        _gateway_client_singleton = ModelGatewayClient()
    return _gateway_client_singleton


def set_model_gateway_client_for_tests(client: ModelGatewayClient | None) -> None:
    global _gateway_client_singleton
    _gateway_client_singleton = client
