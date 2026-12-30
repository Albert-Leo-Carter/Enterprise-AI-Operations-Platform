# EAOP TaskFlow Distributed Scheduler & Execution Engine (`eaop-taskflow-api`)

Pure Go 1.23 distributed job scheduler and high-concurrency execution engine for Enterprise AI Operations Platform (EAOP), listening on port `8110` (`/api/v1/taskflow/*`).

## Core Capabilities

- **Job Definitions & Dispatch (`/api/v1/taskflow/jobs`, `/api/v1/taskflow/runs`)**:
  - `CRON` (5-field standard & descriptors), `ONCE`, and `DAG` (topological sort + cycle detection).
  - Deterministic `Idempotency-Key` deduplication (same payload replays `200 OK` with `X-Idempotency-Replayed: true`; mismatched payload returns `409 Conflict`).
- **High-Concurrency Worker Pool & Redis 7 Lua Leases**:
  - Bounded Go goroutine worker pool with per-run heartbeat renewal.
  - Strict Redis key namespace `eaop:taskflow:` with atomic Lua lease acquire/renew/release and monotonic `fencing_token` floored by PostgreSQL 16 state.
  - **Fail-Closed by default**: Redis unavailability returns `503 Service Unavailable`.
  - Exponential backoff retries and Dead Letter Queue (`/api/v1/taskflow/dlq`, `POST /api/v1/taskflow/dlq/{id}/redrive`).
- **Safe Executor & Short-Transaction Red Line**:
  - Short DB transaction commits `RUNNING` + `fencing_token` and releases the DB connection **before** any outbound HTTP/Webhook call.
  - Built-in Go SSRF Guard (DNS-resolved IP pinning blocking loopback, RFC1918, `169.254.0.0/16`, CGNAT, IPv4-mapped IPv6 `::ffff:*`, no auto-redirects, enforced timeout & response body cap).
  - Built-in PII & secret redaction for logs, errors, and audit records.
- **Zero-Trust Group IAM & PG16 FORCE RLS**:
  - Local RS256 JWKS verification compatible with `platform/iam` (`/.well-known/jwks.json`).
  - Blocks `X-Tenant-Id` spoofing (`403 Forbidden`).
  - Enforces `GROUP_HQ_SUPERVISORY_VIEW` strictly read-only (`403 Forbidden` on all writes; cross-tenant read via PG16 `app.hq_supervisory_scope = 'true'`).
  - Independent logical DB `eaop_taskflow` with `NOBYPASSRLS` roles (`eaop_tf_owner` / `eaop_tf_app`), `ENABLE + FORCE ROW LEVEL SECURITY` on all 5 tables, and `BEFORE UPDATE OR DELETE` Append-Only triggers on `tf_execution_logs` and `tf_dlq_audit_logs`.
- **Observability & Container Security**:
  - `/health/live`, `/health/ready` (PG16 + Redis 7 live probes), Prometheus `/metrics`.
  - Multi-stage non-root Dockerfile (`UID 10001`).
