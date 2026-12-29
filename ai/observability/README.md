# EAOP Phase 3 M7 — Unified AI Observability Engine (`ai/observability/`)

- **Port**: `127.0.0.1:8099`
- **Logical DB**: `eaop_ai` (NOBYPASSRLS roles `eaop_ai_owner` / `eaop_ai_app`, isolated `alembic_version_obs`)
- **Redis Prefix**: `eaop:ai:obs:` (Fail-Closed by default)
- **Security**: `shared/platform_core` (PG16 FORCE RLS + `Session.after_begin`, readiness probes, redaction, SSRF) + `shared/iam_sdk` (RS256 JWKS + HQ read-only supervisory scope)

## Endpoints

- `GET /api/v1/ai/observability/overview` — Cross-module P50/P95/P99 latency, error rate, multi-currency `Decimal(18,6)` cost & alert summary
- `GET /api/v1/ai/observability/cost-ledger` — Multi-currency `Decimal(18,6)` (`ROUND_HALF_EVEN`) ledger aggregation & redacted CSV export
- `POST /api/v1/ai/observability/traces/ingest`, `GET /api/v1/ai/observability/traces`, `GET /api/v1/ai/observability/traces/{trace_id}` — Unified M3/M4/M5/M6 trace correlation
- `POST/GET/PATCH /api/v1/ai/observability/alerts/rules`, `POST /api/v1/ai/observability/alerts/evaluate`, `GET /api/v1/ai/observability/alerts` — Latency, error rate, cost & hallucination alerting with SSRF guard & Redis cooldown
- `POST/GET /api/v1/ai/observability/evaluations/datasets`, `POST/GET /api/v1/ai/observability/evaluations`, `GET /api/v1/ai/observability/evaluations/{run_id}` — Golden Dataset benchmarking
- `GET /health/live`, `GET /health/ready`, `GET /metrics`
