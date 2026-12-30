-- EAOP TaskFlow Distributed Scheduler & Execution Engine
-- Migration: 0001_init_taskflow.sql
-- Logical Database: eaop_taskflow
-- Owner Role (DDL): eaop_tf_owner (NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS)
-- App Role (DML):   eaop_tf_app   (NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS)
--
-- Security Guarantees:
--   1. All 5 business & audit tables enforce PG16 ENABLE + FORCE ROW LEVEL SECURITY.
--   2. SELECT policy allows exact tenant_id match OR HQ supervisory read-only scope
--      (current_setting('app.hq_supervisory_scope', true) = 'true').
--   3. INSERT/UPDATE/DELETE policies enforce exact tenant_id match AND strictly deny
--      writes when app.hq_supervisory_scope = 'true'.
--   4. tf_execution_logs and tf_dlq_audit_logs are strictly Append-Only via
--      BEFORE UPDATE OR DELETE triggers (blocks even table owner mutations).

BEGIN;

CREATE TABLE IF NOT EXISTS tf_schema_migrations (
    version     VARCHAR(64) PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS tf_jobs (
    id                      UUID PRIMARY KEY,
    tenant_id               UUID NOT NULL,
    name                    VARCHAR(128) NOT NULL,
    description             VARCHAR(512) NOT NULL DEFAULT '',
    schedule_type           VARCHAR(16)  NOT NULL CHECK (schedule_type IN ('CRON', 'ONCE', 'DAG')),
    cron_expr               VARCHAR(128) NOT NULL DEFAULT '',
    dag_spec_json           JSONB        NOT NULL DEFAULT '{}'::jsonb,
    executor_type           VARCHAR(32)  NOT NULL CHECK (executor_type IN ('HTTP_WEBHOOK', 'NOOP', 'DAG_ORCHESTRATOR')),
    target_url              VARCHAR(1024) NOT NULL DEFAULT '',
    http_method             VARCHAR(16)  NOT NULL DEFAULT 'POST',
    headers_json            JSONB        NOT NULL DEFAULT '{}'::jsonb,
    payload_json            JSONB        NOT NULL DEFAULT '{}'::jsonb,
    max_retries             INTEGER      NOT NULL DEFAULT 3 CHECK (max_retries >= 0 AND max_retries <= 10),
    retry_backoff_seconds   INTEGER      NOT NULL DEFAULT 5 CHECK (retry_backoff_seconds >= 1 AND retry_backoff_seconds <= 3600),
    timeout_seconds         INTEGER      NOT NULL DEFAULT 30 CHECK (timeout_seconds >= 1 AND timeout_seconds <= 300),
    max_concurrency         INTEGER      NOT NULL DEFAULT 5 CHECK (max_concurrency >= 1 AND max_concurrency <= 100),
    enabled                 BOOLEAN      NOT NULL DEFAULT TRUE,
    next_run_at             TIMESTAMPTZ  NULL,
    created_by              UUID         NOT NULL,
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tf_jobs_tenant_name UNIQUE (tenant_id, name)
);

CREATE INDEX IF NOT EXISTS ix_tf_jobs_tenant_enabled_next
    ON tf_jobs (tenant_id, enabled, next_run_at);

CREATE TABLE IF NOT EXISTS tf_runs (
    id                      UUID PRIMARY KEY,
    tenant_id               UUID NOT NULL,
    job_id                  UUID NOT NULL REFERENCES tf_jobs(id) ON DELETE RESTRICT,
    trigger_type            VARCHAR(24)  NOT NULL CHECK (trigger_type IN ('MANUAL', 'CRON', 'ONCE', 'DAG', 'DLQ_REDRIVE')),
    status                  VARCHAR(24)  NOT NULL CHECK (status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'RETRY_WAIT', 'FAILED', 'DEAD_LETTERED', 'CANCELLED')),
    idempotency_key         VARCHAR(128) NULL,
    request_hash            VARCHAR(64)  NOT NULL DEFAULT '',
    payload_json            JSONB        NOT NULL DEFAULT '{}'::jsonb,
    attempt                 INTEGER      NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    max_retries             INTEGER      NOT NULL DEFAULT 3 CHECK (max_retries >= 0),
    fencing_token           BIGINT       NOT NULL DEFAULT 0 CHECK (fencing_token >= 0),
    lease_owner             VARCHAR(128) NOT NULL DEFAULT '',
    scheduled_for           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    started_at              TIMESTAMPTZ  NULL,
    finished_at             TIMESTAMPTZ  NULL,
    next_retry_at           TIMESTAMPTZ  NULL,
    last_error              TEXT         NOT NULL DEFAULT '',
    result_summary_json     JSONB        NOT NULL DEFAULT '{}'::jsonb,
    redriven_from_dlq_id    UUID         NULL,
    trace_id                VARCHAR(64)  NOT NULL DEFAULT '',
    created_by              UUID         NOT NULL,
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_tf_runs_tenant_idempotency
    ON tf_runs (tenant_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_tf_runs_tenant_job_created
    ON tf_runs (tenant_id, job_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_tf_runs_tenant_status_sched
    ON tf_runs (tenant_id, status, scheduled_for);

CREATE TABLE IF NOT EXISTS tf_dead_letters (
    id                      UUID PRIMARY KEY,
    tenant_id               UUID NOT NULL,
    job_id                  UUID NOT NULL REFERENCES tf_jobs(id) ON DELETE RESTRICT,
    run_id                  UUID NOT NULL REFERENCES tf_runs(id) ON DELETE RESTRICT,
    payload_json            JSONB        NOT NULL DEFAULT '{}'::jsonb,
    error_message           TEXT         NOT NULL DEFAULT '',
    attempts                INTEGER      NOT NULL DEFAULT 1,
    status                  VARCHAR(24)  NOT NULL DEFAULT 'PENDING_REDRIVE' CHECK (status IN ('PENDING_REDRIVE', 'REDRIVEN', 'DISCARDED')),
    redriven_run_id         UUID         NULL,
    redriven_by             UUID         NULL,
    redriven_at             TIMESTAMPTZ  NULL,
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tf_dead_letters_run UNIQUE (run_id)
);

CREATE INDEX IF NOT EXISTS ix_tf_dlq_tenant_status_created
    ON tf_dead_letters (tenant_id, status, created_at DESC);

-- Append-Only Execution Audit Log
CREATE TABLE IF NOT EXISTS tf_execution_logs (
    id                      UUID PRIMARY KEY,
    tenant_id               UUID NOT NULL,
    job_id                  UUID NOT NULL REFERENCES tf_jobs(id) ON DELETE RESTRICT,
    run_id                  UUID NOT NULL REFERENCES tf_runs(id) ON DELETE RESTRICT,
    attempt                 INTEGER      NOT NULL DEFAULT 0,
    fencing_token           BIGINT       NOT NULL DEFAULT 0,
    event_type              VARCHAR(32)  NOT NULL,
    message                 TEXT         NOT NULL DEFAULT '',
    metadata_json           JSONB        NOT NULL DEFAULT '{}'::jsonb,
    trace_id                VARCHAR(64)  NOT NULL DEFAULT '',
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_tf_exec_logs_tenant_run_created
    ON tf_execution_logs (tenant_id, run_id, created_at ASC);

-- Append-Only DLQ Audit Log
CREATE TABLE IF NOT EXISTS tf_dlq_audit_logs (
    id                      UUID PRIMARY KEY,
    tenant_id               UUID NOT NULL,
    dlq_id                  UUID NOT NULL REFERENCES tf_dead_letters(id) ON DELETE RESTRICT,
    run_id                  UUID NOT NULL REFERENCES tf_runs(id) ON DELETE RESTRICT,
    action                  VARCHAR(32)  NOT NULL,
    actor_user_id           UUID         NOT NULL,
    target_run_id           UUID         NULL,
    reason                  VARCHAR(512) NOT NULL DEFAULT '',
    trace_id                VARCHAR(64)  NOT NULL DEFAULT '',
    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_tf_dlq_audit_tenant_dlq_created
    ON tf_dlq_audit_logs (tenant_id, dlq_id, created_at ASC);

-- Append-Only Guard Function
CREATE OR REPLACE FUNCTION eaop_tf_prevent_audit_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only; UPDATE and DELETE are forbidden', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_tf_execution_logs_append_only ON tf_execution_logs;
CREATE TRIGGER trg_tf_execution_logs_append_only
    BEFORE UPDATE OR DELETE ON tf_execution_logs
    FOR EACH ROW EXECUTE FUNCTION eaop_tf_prevent_audit_mutation();

DROP TRIGGER IF EXISTS trg_tf_dlq_audit_logs_append_only ON tf_dlq_audit_logs;
CREATE TRIGGER trg_tf_dlq_audit_logs_append_only
    BEFORE UPDATE OR DELETE ON tf_dlq_audit_logs
    FOR EACH ROW EXECUTE FUNCTION eaop_tf_prevent_audit_mutation();

-- Enforce PG16 ENABLE + FORCE ROW LEVEL SECURITY across all 5 business & audit tables
DO $$
DECLARE
    tbl TEXT;
    rls_tables TEXT[] := ARRAY[
        'tf_jobs',
        'tf_runs',
        'tf_dead_letters',
        'tf_execution_logs',
        'tf_dlq_audit_logs'
    ];
BEGIN
    FOREACH tbl IN ARRAY rls_tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);

        EXECUTE format('DROP POLICY IF EXISTS rls_%s_select ON %I;', tbl, tbl);
        EXECUTE format($p$
            CREATE POLICY rls_%s_select ON %I
            FOR SELECT
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                OR current_setting('app.hq_supervisory_scope', true) = 'true'
            );
        $p$, tbl, tbl);

        EXECUTE format('DROP POLICY IF EXISTS rls_%s_insert ON %I;', tbl, tbl);
        EXECUTE format($p$
            CREATE POLICY rls_%s_insert ON %I
            FOR INSERT
            WITH CHECK (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
            );
        $p$, tbl, tbl);

        EXECUTE format('DROP POLICY IF EXISTS rls_%s_update ON %I;', tbl, tbl);
        EXECUTE format($p$
            CREATE POLICY rls_%s_update ON %I
            FOR UPDATE
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
            )
            WITH CHECK (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
            );
        $p$, tbl, tbl);

        EXECUTE format('DROP POLICY IF EXISTS rls_%s_delete ON %I;', tbl, tbl);
        EXECUTE format($p$
            CREATE POLICY rls_%s_delete ON %I
            FOR DELETE
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
            );
        $p$, tbl, tbl);
    END LOOP;
END $$;

INSERT INTO tf_schema_migrations (version)
VALUES ('0001_init_taskflow')
ON CONFLICT (version) DO NOTHING;

COMMIT;
