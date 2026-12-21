"""V1.2 incremental schema: automated ingestion connectors (SFTP / HTTP API / Webhook), run logs, and checkpoints.

Revision ID: 0003_v12_automated_connectors
Revises: 0002_v11_rollover_and_batch_ops
Create Date: 2026-12-20 22:15:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_v12_automated_connectors"
down_revision = "0002_v11_rollover_and_batch_ops"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

V12_TENANT_TABLES: tuple[str, ...] = (
    "data_connectors",
    "connector_runs",
    "connector_checkpoints",
)


def upgrade() -> None:
    # 1. data_connectors
    op.create_table(
        "data_connectors",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column(
            "mapping_template_id", sa.Uuid(), sa.ForeignKey("field_mapping_templates.id"), nullable=False
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("connector_type", sa.String(20), nullable=False),
        sa.Column("config_json", JSON_TYPE, nullable=False),
        sa.Column("credentials_enc", sa.Text(), nullable=True),
        sa.Column("webhook_token", sa.String(96), nullable=True),
        sa.Column("schedule_cron", sa.String(64), nullable=True),
        sa.Column("schedule_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.String(24), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "name", name="uq_data_connectors_tenant_name"),
        sa.UniqueConstraint("tenant_id", "webhook_token", name="uq_data_connectors_tenant_webhook_token"),
    )
    op.create_index("ix_data_connectors_tenant_id", "data_connectors", ["tenant_id"])
    op.create_index(
        "ix_data_connectors_schedule",
        "data_connectors",
        ["tenant_id", "schedule_enabled", "is_active", "next_run_at"],
    )

    # 2. connector_runs
    op.create_table(
        "connector_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("connector_id", sa.Uuid(), sa.ForeignKey("data_connectors.id"), nullable=False),
        sa.Column("trigger_mode", sa.String(20), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("files_discovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("files_ingested", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("files_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("batches_created", JSON_TYPE, nullable=False),
        sa.Column("checkpoint_before", JSON_TYPE, nullable=True),
        sa.Column("checkpoint_after", JSON_TYPE, nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_connector_runs_idempotency"),
    )
    op.create_index("ix_connector_runs_tenant_id", "connector_runs", ["tenant_id"])
    op.create_index(
        "ix_connector_runs_connector_created",
        "connector_runs",
        ["tenant_id", "connector_id", "created_at"],
    )

    # 3. connector_checkpoints
    op.create_table(
        "connector_checkpoints",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("connector_id", sa.Uuid(), sa.ForeignKey("data_connectors.id"), nullable=False),
        sa.Column("cursor_type", sa.String(24), nullable=False),
        sa.Column("cursor_key", sa.String(255), nullable=False),
        sa.Column("cursor_state", JSON_TYPE, nullable=False),
        sa.Column("last_run_id", sa.Uuid(), sa.ForeignKey("connector_runs.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "tenant_id",
            "connector_id",
            "cursor_type",
            "cursor_key",
            name="uq_connector_checkpoint_key",
        ),
    )
    op.create_index("ix_connector_checkpoints_tenant_id", "connector_checkpoints", ["tenant_id"])
    op.create_index(
        "ix_connector_checkpoints_lookup",
        "connector_checkpoints",
        ["tenant_id", "connector_id", "cursor_type"],
    )

    # 4. PostgreSQL-specific hardening: FORCE RLS & least-privilege grants (NO DELETE for reconcilex_app)
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name in V12_TENANT_TABLES:
            op.execute(sa.text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;"))
            op.execute(sa.text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;"))
            op.execute(
                sa.text(
                    f"""
                    CREATE POLICY tenant_isolation_{table_name} ON {table_name}
                        USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                        WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
                    """
                )
            )
            op.execute(
                sa.text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_app') THEN
                            GRANT SELECT, INSERT, UPDATE ON TABLE {table_name} TO reconcilex_app;
                            REVOKE DELETE ON TABLE {table_name} FROM reconcilex_app;
                        END IF;
                    END
                    $$;
                    """
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name in V12_TENANT_TABLES:
            op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation_{table_name} ON {table_name};"))
            op.execute(sa.text(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;"))

    for table_name in reversed(V12_TENANT_TABLES):
        op.drop_table(table_name)
