-- EAOP Go Infrastructure #2: DataSync & Connector Hub (eaop_datasync)
-- Migration: 0001_init_datasync.sql
-- Compliance: EAOP-PG16-MODULE-INTEGRATION-CONTRACT (NOBYPASSRLS, FORCE RLS, HQ Read-Only, Append-Only Triggers)

BEGIN;

-- 1. Connector Hub registry (credentials stored AES-256-GCM encrypted)
CREATE TABLE IF NOT EXISTS datasync_connectors (
    id                          UUID PRIMARY KEY,
    tenant_id                   UUID NOT NULL,
    name                        VARCHAR(128) NOT NULL,
    protocol                    VARCHAR(32) NOT NULL CHECK (protocol IN ('HTTP_REST', 'SFTP', 'WEBHOOK_STREAM', 'MOCK')),
    endpoint                    VARCHAR(1024) NOT NULL,
    host_key_fingerprint_sha256 VARCHAR(128) NOT NULL DEFAULT '',
    encrypted_credentials       TEXT NOT NULL DEFAULT '',
    config_json                 JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled                     BOOLEAN NOT NULL DEFAULT TRUE,
    created_by                  UUID NOT NULL,
    created_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ds_connectors_tenant_name UNIQUE (tenant_id, name)
);

CREATE INDEX IF NOT EXISTS ix_ds_connectors_tenant_proto
    ON datasync_connectors (tenant_id, protocol, enabled);

-- 2. DataSync streaming pipelines
CREATE TABLE IF NOT EXISTS datasync_pipelines (
    id                  UUID PRIMARY KEY,
    tenant_id           UUID NOT NULL,
    name                VARCHAR(128) NOT NULL,
    source_connector_id UUID NOT NULL REFERENCES datasync_connectors(id) ON DELETE RESTRICT,
    target_connector_id UUID NULL REFERENCES datasync_connectors(id) ON DELETE RESTRICT,
    max_concurrency     INTEGER NOT NULL DEFAULT 4 CHECK (max_concurrency >= 1 AND max_concurrency <= 64),
    channel_buffer_size INTEGER NOT NULL DEFAULT 16 CHECK (channel_buffer_size >= 1 AND channel_buffer_size <= 1024),
    batch_size          INTEGER NOT NULL DEFAULT 100 CHECK (batch_size >= 1 AND batch_size <= 10000),
    max_payload_bytes   BIGINT NOT NULL DEFAULT 10485760 CHECK (max_payload_bytes >= 1024),
    timeout_seconds     INTEGER NOT NULL DEFAULT 60 CHECK (timeout_seconds >= 1 AND timeout_seconds <= 3600),
    checkpoint_field    VARCHAR(128) NOT NULL DEFAULT 'cursor',
    checkpoint_cursor   VARCHAR(512) NOT NULL DEFAULT '',
    decimal_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    enabled             BOOLEAN NOT NULL DEFAULT TRUE,
    created_by          UUID NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ds_pipelines_tenant_name UNIQUE (tenant_id, name)
);

CREATE INDEX IF NOT EXISTS ix_ds_pipelines_tenant_enabled
    ON datasync_pipelines (tenant_id, enabled);

-- 3. Sync run header (idempotency & checkpoint tracking)
CREATE TABLE IF NOT EXISTS datasync_sync_runs (
    id                  UUID PRIMARY KEY,
    tenant_id           UUID NOT NULL,
    pipeline_id         UUID NOT NULL REFERENCES datasync_pipelines(id) ON DELETE RESTRICT,
    idempotency_key     VARCHAR(256) NOT NULL,
    payload_hash        VARCHAR(64) NOT NULL,
    status              VARCHAR(32) NOT NULL CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'PAYLOAD_TOO_LARGE', 'TIMED_OUT')),
    start_cursor        VARCHAR(512) NOT NULL DEFAULT '',
    end_cursor          VARCHAR(512) NOT NULL DEFAULT '',
    records_processed   BIGINT NOT NULL DEFAULT 0,
    bytes_processed     BIGINT NOT NULL DEFAULT 0,
    batches_completed   INTEGER NOT NULL DEFAULT 0,
    decimal_checksum    VARCHAR(128) NOT NULL DEFAULT '0',
    error_code          VARCHAR(64) NOT NULL DEFAULT '',
    error_message       TEXT NOT NULL DEFAULT '',
    triggered_by        UUID NOT NULL,
    trace_id            VARCHAR(64) NOT NULL DEFAULT '',
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at         TIMESTAMPTZ NULL,
    CONSTRAINT uq_ds_runs_tenant_idem UNIQUE (tenant_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS ix_ds_runs_tenant_pipeline_ts
    ON datasync_sync_runs (tenant_id, pipeline_id, started_at DESC);

-- 4. Sync batch execution ledger (STRICTLY APPEND-ONLY)
CREATE TABLE IF NOT EXISTS datasync_sync_batch_logs (
    id                UUID PRIMARY KEY,
    tenant_id         UUID NOT NULL,
    run_id            UUID NOT NULL REFERENCES datasync_sync_runs(id) ON DELETE RESTRICT,
    pipeline_id       UUID NOT NULL REFERENCES datasync_pipelines(id) ON DELETE RESTRICT,
    batch_seq         INTEGER NOT NULL CHECK (batch_seq >= 1),
    records_in_batch  INTEGER NOT NULL DEFAULT 0,
    bytes_in_batch    BIGINT NOT NULL DEFAULT 0,
    checkpoint_cursor VARCHAR(512) NOT NULL DEFAULT '',
    decimal_sum       VARCHAR(128) NOT NULL DEFAULT '0',
    status            VARCHAR(32) NOT NULL CHECK (status IN ('COMMITTED', 'FAILED')),
    trace_id          VARCHAR(64) NOT NULL DEFAULT '',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ds_batch_run_seq UNIQUE (tenant_id, run_id, batch_seq)
);

CREATE INDEX IF NOT EXISTS ix_ds_batch_logs_tenant_run
    ON datasync_sync_batch_logs (tenant_id, run_id, batch_seq);

-- 5. Security & operations audit trail (STRICTLY APPEND-ONLY)
CREATE TABLE IF NOT EXISTS datasync_audit_events (
    id            UUID PRIMARY KEY,
    tenant_id     UUID NOT NULL,
    event_type    VARCHAR(64) NOT NULL,
    resource_type VARCHAR(64) NOT NULL,
    resource_id   VARCHAR(128) NOT NULL,
    actor_user_id UUID NOT NULL,
    trace_id      VARCHAR(64) NOT NULL DEFAULT '',
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_ds_audit_tenant_ts
    ON datasync_audit_events (tenant_id, created_at DESC);

-- 6. Append-Only mutation guard function
CREATE OR REPLACE FUNCTION eaop_datasync_prevent_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only; UPDATE and DELETE are forbidden', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

-- 7. PG16 ENABLE + FORCE ROW LEVEL SECURITY + HQ Read-Only Supervisory Policy on ALL business tables
DO $$
DECLARE
    tbl TEXT;
    all_tables TEXT[] := ARRAY[
        'datasync_connectors',
        'datasync_pipelines',
        'datasync_sync_runs',
        'datasync_sync_batch_logs',
        'datasync_audit_events'
    ];
BEGIN
    FOREACH tbl IN ARRAY all_tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);

        EXECUTE format('DROP POLICY IF EXISTS rls_%I_select ON %I;', tbl, tbl);
        EXECUTE format('DROP POLICY IF EXISTS rls_%I_insert ON %I;', tbl, tbl);
        EXECUTE format('DROP POLICY IF EXISTS rls_%I_update ON %I;', tbl, tbl);
        EXECUTE format('DROP POLICY IF EXISTS rls_%I_delete ON %I;', tbl, tbl);

        EXECUTE format(
            'CREATE POLICY rls_%I_select ON %I FOR SELECT USING (
                tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::uuid
                OR current_setting(''app.hq_supervisory_scope'', true) = ''true''
            );',
            tbl, tbl
        );

        EXECUTE format(
            'CREATE POLICY rls_%I_insert ON %I FOR INSERT WITH CHECK (
                tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::uuid
                AND COALESCE(current_setting(''app.hq_supervisory_scope'', true), ''false'') <> ''true''
            );',
            tbl, tbl
        );

        EXECUTE format(
            'CREATE POLICY rls_%I_update ON %I FOR UPDATE USING (
                tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::uuid
                AND COALESCE(current_setting(''app.hq_supervisory_scope'', true), ''false'') <> ''true''
            ) WITH CHECK (
                tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::uuid
                AND COALESCE(current_setting(''app.hq_supervisory_scope'', true), ''false'') <> ''true''
            );',
            tbl, tbl
        );

        EXECUTE format(
            'CREATE POLICY rls_%I_delete ON %I FOR DELETE USING (
                tenant_id = NULLIF(current_setting(''app.current_tenant_id'', true), '''')::uuid
                AND COALESCE(current_setting(''app.hq_supervisory_scope'', true), ''false'') <> ''true''
            );',
            tbl, tbl
        );
    END LOOP;
END $$;

-- 8. Bind BEFORE UPDATE OR DELETE Append-Only triggers on batch ledger & audit events
DROP TRIGGER IF EXISTS trg_datasync_sync_batch_logs_append_only ON datasync_sync_batch_logs;
CREATE TRIGGER trg_datasync_sync_batch_logs_append_only
    BEFORE UPDATE OR DELETE ON datasync_sync_batch_logs
    FOR EACH ROW EXECUTE FUNCTION eaop_datasync_prevent_mutation();

DROP TRIGGER IF EXISTS trg_datasync_audit_events_append_only ON datasync_audit_events;
CREATE TRIGGER trg_datasync_audit_events_append_only
    BEFORE UPDATE OR DELETE ON datasync_audit_events
    FOR EACH ROW EXECUTE FUNCTION eaop_datasync_prevent_mutation();

COMMIT;
