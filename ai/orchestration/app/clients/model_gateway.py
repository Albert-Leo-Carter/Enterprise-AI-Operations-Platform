"""HTTP client delegating Planner/Supervisor LLM calls strictly to M3 EAOP Model Gateway.

Security invariants:
- ZERO vendor SDKs or raw API keys in Orchestration.
- `httpx.AsyncClient(trust_env=False, follow_redirects=False)` + SSRF URL validation.
- Forwards initiating user's RS256 Bearer token & `X-Trace-Id`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import OrchError, OrchErrorCode
from app.core.security import redact_sensitive_text, validate_upstream_url


@dataclass(frozen=True)
class GatewayPlanResult:
    request_id: str
    model_name: str
    provider_type: str
    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    total_cost: Decimal = Decimal("0.000000")
    currency: str = "USD"


class ModelGatewayClient:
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
            allow_mock_fallback if allow_mock_fallback is not None else settings.ALLOW_MOCK_UPSTREAM_FALLBACK
        )

    def _deterministic_mock(self, *, messages: list[dict[str, Any]], model_name: str) -> GatewayPlanResult:
        joined = " ".join(str(m.get("content") or "") for m in messages)
        if "SUPERVISOR_ROUTING_MODE" in joined:
            # Parse available nodes and completed nodes from prompt JSON marker if present
            content = json.dumps({"done": True, "next_node": None, "instruction": "", "final_summary": "Supervisor completed"}, ensure_ascii=False)
            for m in reversed(messages):
                raw = str(m.get("content") or "")
                if "CANDIDATE_NODES:" in raw:
                    try:
                        meta = json.loads(raw.split("CANDIDATE_NODES:", 1)[1].strip())
                        remaining = [n for n in meta.get("candidates", []) if n not in set(meta.get("completed", []))]
                        if remaining:
                            content = json.dumps(
                                {
                                    "done": False,
                                    "next_node": remaining[0],
                                    "instruction": f"Execute specialist step for {remaining[0]}",
                                    "final_summary": "",
                                },
                                ensure_ascii=False,
                            )
                        else:
                            content = json.dumps(
                                {
                                    "done": True,
                                    "next_node": None,
                                    "instruction": "",
                                    "final_summary": f"All {len(meta.get('completed', []))} specialist agents completed.",
                                },
                                ensure_ascii=False,
                            )
                    except Exception:
                        pass
                    break
        elif "PLANNER_EXECUTION_MODE" in joined:
            steps = [
                {
                    "step_id": "step_1",
                    "label": "Primary Analysis",
                    "target_agent_code": "reconcile_analyst",
                    "depends_on": [],
                    "expected_output_schema": {"summary": "string"},
                    "requires_write": False,
                }
            ]
            for m in reversed(messages):
                raw = str(m.get("content") or "")
                if "PLANNER_SPEC:" in raw:
                    try:
                        spec = json.loads(raw.split("PLANNER_SPEC:", 1)[1].strip())
                        agents = spec.get("available_agents") or ["reconcile_analyst"]
                        requires_write = bool(spec.get("requires_write", False))
                        steps = []
                        for idx, ag in enumerate(agents, start=1):
                            steps.append(
                                {
                                    "step_id": f"step_{idx}",
                                    "label": f"Step {idx}: {ag}",
                                    "target_agent_code": str(ag),
                                    "depends_on": [f"step_{idx - 1}"] if idx > 1 else [],
                                    "expected_output_schema": {"summary": "string"},
                                    "requires_write": requires_write if idx == len(agents) else False,
                                }
                            )
                    except Exception:
                        pass
                    break
            content = json.dumps({"plan_steps": steps}, ensure_ascii=False)
        else:
            content = json.dumps({"summary": "Deterministic M3 synthesis completed."}, ensure_ascii=False)

        return GatewayPlanResult(
            request_id="orch-m3-mock",
            model_name=model_name or "mock-planner",
            provider_type="mock_gateway",
            content=content,
            input_tokens=48,
            output_tokens=32,
            total_tokens=80,
            total_cost=Decimal("0.000150"),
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
    ) -> GatewayPlanResult:
        settings = get_settings()
        clean_base = validate_upstream_url(self.base_url, allowed_hosts=settings.allowed_upstream_hosts)

        routing_strategy = str(model_policy.get("routing_strategy") or "EXPLICIT").upper()
        model_name = model_policy.get("model_name") or None
        policy_code = model_policy.get("policy_code") or None

        payload: dict[str, Any] = {
            "messages": messages,
            "stream": False,
            "routing_strategy": routing_strategy,
            "temperature": float(model_policy.get("temperature", 0.1)),
            "max_tokens": int(model_policy.get("max_tokens", 1024)),
        }
        if model_name:
            payload["model"] = model_name
        if policy_code:
            payload["policy_code"] = policy_code

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {bearer_token}",
            "X-Trace-Id": trace_id,
            "X-EAOP-App-Id": application_id,
        }

        client_kwargs: dict[str, Any] = {
            "timeout": self.timeout_seconds,
            "trust_env": False,
            "follow_redirects": False,
        }
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport
            client_kwargs["base_url"] = clean_base
            url = "/api/v1/ai/chat/completions"
        else:
            url = f"{clean_base}/api/v1/ai/chat/completions"

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            if self.allow_mock_fallback:
                return self._deterministic_mock(messages=messages, model_name=str(model_name or "mock-planner"))
            raise OrchError(
                f"M3 Model Gateway unreachable: {exc.__class__.__name__}",
                code=OrchErrorCode.MODEL_GATEWAY_ERROR,
                status_code=503,
            ) from exc

        if resp.status_code >= 400:
            if self.allow_mock_fallback and resp.status_code in (404, 502, 503):
                return self._deterministic_mock(messages=messages, model_name=str(model_name or "mock-planner"))
            snippet = redact_sensitive_text(resp.text)[:240]
            raise OrchError(
                f"M3 Model Gateway rejected call ({resp.status_code}): {snippet}",
                code=OrchErrorCode.MODEL_GATEWAY_ERROR,
                status_code=502 if resp.status_code >= 500 else resp.status_code,
            )

        body = resp.json()
        data = body.get("data") or body
        usage = data.get("usage") or {}
        cost = data.get("cost") or {}
        return GatewayPlanResult(
            request_id=str(data.get("request_id") or ""),
            model_name=str(data.get("model_name") or model_name or ""),
            provider_type=str(data.get("provider_type") or "gateway"),
            content=str(data.get("content") or ""),
            input_tokens=int(usage.get("input_tokens", 0) or 0),
            output_tokens=int(usage.get("output_tokens", 0) or 0),
            total_tokens=int(usage.get("total_tokens", 0) or 0),
            total_cost=Decimal(str(cost.get("total_cost", "0.000000"))),
            currency=str(cost.get("currency", "USD")).upper(),
        )


_gateway_singleton: ModelGatewayClient | None = None


def get_model_gateway_client() -> ModelGatewayClient:
    global _gateway_singleton
    if _gateway_singleton is None:
        _gateway_singleton = ModelGatewayClient()
    return _gateway_singleton


def set_model_gateway_client_for_tests(client: ModelGatewayClient | None) -> None:
    global _gateway_singleton
    _gateway_singleton = client
