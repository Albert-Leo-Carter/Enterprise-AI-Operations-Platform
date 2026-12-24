"""Multi-strategy Model Routing Engine supporting 8 routing modes, capability filtering, and safe failover."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.core.errors import GatewayError, GatewayErrorCategory
from app.models.gateway import AIModel, AIModelPricingVersion, AIModelProvider, AIRoutingPolicy
from app.routing.circuit_breaker import ModelCircuitBreaker, get_circuit_breaker

ROUTING_STRATEGIES = frozenset(
    {
        "EXPLICIT",
        "TASK_TYPE",
        "CAPABILITY",
        "TENANT_POLICY",
        "LOWEST_COST",
        "LOWEST_LATENCY",
        "AVAILABILITY",
        "PRIORITY_FALLBACK",
    }
)


@dataclass
class RoutedCandidate:
    model: AIModel
    provider: AIModelProvider
    pricing: AIModelPricingVersion | None
    score_note: str = ""


def model_supports_capabilities(model: AIModel, required_capabilities: list[str]) -> bool:
    if not required_capabilities:
        return True
    caps = model.capabilities or {}
    return all(bool(caps.get(cap, False)) for cap in required_capabilities)


def _effective_cost_rank(candidate: RoutedCandidate) -> Decimal:
    if candidate.pricing is not None:
        return candidate.pricing.input_price_per_1m + candidate.pricing.output_price_per_1m
    cfg = candidate.model.pricing_config or {}
    in_p = Decimal(str(cfg.get("input_price_per_1m", "999999")))
    out_p = Decimal(str(cfg.get("output_price_per_1m", "999999")))
    return in_p + out_p


class ModelRouterEngine:
    """Selects ordered candidate models based on routing strategy, capabilities, health, and circuit breaker."""

    def __init__(self, circuit_breaker: ModelCircuitBreaker | None = None) -> None:
        self.circuit_breaker = circuit_breaker or get_circuit_breaker()

    def resolve_candidates(
        self,
        *,
        all_candidates: list[RoutedCandidate],
        strategy: str = "EXPLICIT",
        explicit_model_name: str | None = None,
        explicit_model_id: UUID | None = None,
        model_type: str = "CHAT",
        required_capabilities: list[str] | None = None,
        policy: AIRoutingPolicy | None = None,
        preferred_currency: str | None = None,
    ) -> list[RoutedCandidate]:
        req_caps = list(required_capabilities or [])
        if policy and policy.required_capabilities:
            req_caps = sorted(set(req_caps + list(policy.required_capabilities)))

        # Filter active models & providers matching requested model_type
        active = [
            c
            for c in all_candidates
            if c.model.status == "ACTIVE"
            and c.provider.status == "ACTIVE"
            and c.model.model_type.upper() == model_type.upper()
        ]
        if not active:
            raise GatewayError(
                f"No active '{model_type}' models registered for this tenant",
                category=GatewayErrorCategory.MODEL_UNAVAILABLE,
                status_code=503,
            )

        # Explicit model selection (optionally augmented by tenant policy fallbacks)
        if explicit_model_id is not None or explicit_model_name:
            matched = [
                c
                for c in active
                if (explicit_model_id is not None and c.model.id == explicit_model_id)
                or (explicit_model_name and c.model.model_name == explicit_model_name)
            ]
            if not matched:
                raise GatewayError(
                    f"Requested model '{explicit_model_name or explicit_model_id}' not found or inactive",
                    category=GatewayErrorCategory.MODEL_UNAVAILABLE,
                    status_code=404,
                )
            primary = matched[0]
            if not model_supports_capabilities(primary.model, req_caps):
                raise GatewayError(
                    f"Model '{primary.model.model_name}' does not support required capabilities: {req_caps}",
                    category=GatewayErrorCategory.CAPABILITY_UNSUPPORTED,
                    status_code=400,
                )
            ordered: list[RoutedCandidate] = [primary]
            if policy and policy.fallback_model_ids:
                by_id = {str(c.model.id): c for c in active}
                for fid in policy.fallback_model_ids:
                    cand = by_id.get(str(fid))
                    if cand and cand.model.id != primary.model.id and model_supports_capabilities(cand.model, req_caps):
                        ordered.append(cand)
            return self._filter_circuit_open(ordered)

        # Capability filtering for non-explicit routing
        capable = [c for c in active if model_supports_capabilities(c.model, req_caps)]
        if not capable:
            raise GatewayError(
                f"No active '{model_type}' model supports all required capabilities: {req_caps}",
                category=GatewayErrorCategory.CAPABILITY_UNSUPPORTED,
                status_code=400,
            )

        strat = (policy.strategy if policy and strategy in ("TENANT_POLICY", "TASK_TYPE") else strategy).upper()

        # Policy-based explicit priority order
        if policy and strat in ("PRIORITY_FALLBACK", "TENANT_POLICY", "TASK_TYPE"):
            by_id = {str(c.model.id): c for c in capable}
            ordered = []
            if policy.primary_model_id and str(policy.primary_model_id) in by_id:
                ordered.append(by_id[str(policy.primary_model_id)])
            for fid in policy.fallback_model_ids or []:
                cand = by_id.get(str(fid))
                if cand and all(x.model.id != cand.model.id for x in ordered):
                    ordered.append(cand)
            for cand in capable:
                if all(x.model.id != cand.model.id for x in ordered):
                    ordered.append(cand)
            return self._filter_circuit_open(ordered)

        if strat == "LOWEST_COST":
            pool = capable
            if preferred_currency:
                same_curr = [
                    c
                    for c in capable
                    if (c.pricing.currency if c.pricing else str((c.model.pricing_config or {}).get("currency", "USD"))).upper()
                    == preferred_currency.upper()
                ]
                if same_curr:
                    pool = same_curr
            ordered = sorted(pool, key=lambda c: (_effective_cost_rank(c), c.model.avg_latency_ms))
            return self._filter_circuit_open(ordered)

        if strat == "LOWEST_LATENCY":
            ordered = sorted(
                capable,
                key=lambda c: (
                    0 if c.model.health_status == "HEALTHY" else 1,
                    self.circuit_breaker.get_snapshot(str(c.model.id))["ema_latency_ms"] or c.model.avg_latency_ms,
                ),
            )
            return self._filter_circuit_open(ordered)

        # AVAILABILITY / CAPABILITY / default healthy-first order
        health_rank = {"HEALTHY": 0, "UNKNOWN": 1, "DEGRADED": 2, "UNHEALTHY": 3}
        ordered = sorted(
            capable,
            key=lambda c: (
                health_rank.get(c.model.health_status, 2),
                health_rank.get(c.provider.health_status, 2),
                c.model.avg_latency_ms,
            ),
        )
        return self._filter_circuit_open(ordered)

    def _filter_circuit_open(self, ordered: list[RoutedCandidate]) -> list[RoutedCandidate]:
        healthy_order = [c for c in ordered if not self.circuit_breaker.is_open(str(c.model.id))]
        if not healthy_order:
            raise GatewayError(
                "All candidate models are currently open in circuit breaker; try again after cooldown",
                category=GatewayErrorCategory.MODEL_UNAVAILABLE,
                status_code=503,
            )
        return healthy_order

    async def execute_with_failover(
        self,
        *,
        candidates: list[RoutedCandidate],
        max_retries_per_model: int,
        invoker,
    ):
        """Execute invoker across candidates with strict error-aware retry & failover (no blind double-billing)."""
        last_error: GatewayError | None = None
        for idx, cand in enumerate(candidates):
            model_key = str(cand.model.id)
            for attempt in range(max(0, max_retries_per_model) + 1):
                try:
                    result = await invoker(cand)
                    return result, cand, idx > 0
                except GatewayError as err:
                    last_error = err
                    # Non-retryable caller mistake (400/422/unsupported) -> fail fast immediately!
                    if not err.retryable_same_model and not err.allow_failover:
                        raise
                    # Safe transient error on same model -> bounded exponential backoff retry
                    if err.retryable_same_model and attempt < max_retries_per_model:
                        await asyncio.sleep(0.05 * (2**attempt))
                        continue
                    # Record failure in circuit breaker (trip fast on quota or auth failure)
                    trip_fast = err.category in (GatewayErrorCategory.QUOTA_ERROR, GatewayErrorCategory.AUTH_ERROR)
                    self.circuit_breaker.record_failure(model_key, trip_immediately=trip_fast)
                    if err.allow_failover:
                        break
                    raise
        assert last_error is not None
        raise last_error
