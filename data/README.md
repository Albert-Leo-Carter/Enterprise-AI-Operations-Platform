# EAOP Enterprise Unified Data Platform (`eaop-data-platform-api`, port `8093`)

Phase 4 Group Shared Data Platform covering 5 core subdomains:

1. **`data/integration/`** (`/api/v1/data/integrations/*`): SFTP/HTTP/DB connector registry with `shared/platform_core` SSRF protection, SFTP host key fingerprint pinning, MultiFernet credential encryption, and deterministic idempotent sync execution (short-tx `commit()` before outbound `httpx.AsyncClient(trust_env=False, follow_redirects=False)`).
2. **`data/metadata/`** (`/api/v1/data/metadata/*`): Unified data asset catalog (database/schema/table/fields, PII sensitivity tags, business owner, version change tracking, and search).
3. **`data/governance/`** (`/api/v1/data/governance/*`): Field classification policies, masking rules (reusing `eaop_platform_core.redaction`), cross-tenant share access policy evaluation, and append-only governance audit trail.
4. **`data/quality/`** (`/api/v1/data/quality/*`): Executable quality rule engine (Completeness, Uniqueness, Range, Regex, `Decimal(18, 6)` precision), DuckDB OLAP profiler implementing the reserved `AnalyticsRepository` interface (for future ClickHouse integration), and append-only quality run logs.
5. **`data/lineage/`** (`/api/v1/data/lineage/*`): Table-level and field-level DAG registration with strict cycle prevention, downstream impact analysis, and upstream provenance queries.

## Database & Security Isolation

- Independent logical database `eaop_data` with `NOBYPASSRLS` roles `eaop_data_owner` / `eaop_data_app`.
- Independent Alembic migration chain (`0001_init_data_platform`).
- All 13 tables enforce PostgreSQL 16 `FORCE ROW LEVEL SECURITY` (strict subsidiary tenant isolation + HQ read-only supervisory scope).
- `data_quality_run_logs` and `data_governance_audit_events` enforce `BEFORE UPDATE OR DELETE` Append-Only triggers.
- Redis 7 coordinator uses dedicated `eaop:data:` prefix with Fail-Closed default.
