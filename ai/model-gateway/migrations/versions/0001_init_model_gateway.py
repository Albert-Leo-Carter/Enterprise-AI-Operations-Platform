"""Initialize EAOP Model Gateway schema with PG16 FORCE RLS and Append-Only audit triggers.

Revision ID: 0001_init_model_gateway
Revises:
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_model_gateway"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "ai_model_providers",
    "ai_provider_api_keys",
    "ai_key_access_audits",
    "ai_models",
    "ai_model_pricing_versions",
    "ai_routing_policies",
    "ai_tenant_quotas",
    "ai_model_call_logs",
)

APPEND_ONLY_TABLES = (
    "ai_model_call_logs",
    "ai_key_access_audits",
)


def upgrade() -> None:
    op.create_table(
        "ai_model_providers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("provider_type", sa.String(32), nullable=False),
        sa.Column("base_url", sa.String(512), nullable=False),
        sa.Column("protocol", sa.String(32), nullable=False, server_default="openai_compatible"),
        sa.Column("default_headers", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("health_status", sa.String(24), nullable=False, server_default="UNKNOWN"),
        sa.Column("last_health_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_health_message", sa.String(512), nullable=True),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="uq_ai_providers_tenant_code"),
    )
    op.create_index("ix_ai_providers_tenant_status", "ai_model_providers", ["tenant_id", "status"])

    op.create_table(
        "ai_provider_api_keys",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "provider_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("ai_model_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key_name", sa.String(128), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("encryption_key_id", sa.String(64), nullable=False),
        sa.Column("encrypted_secret", sa.Text(), nullable=False),
        sa.Column("key_masked", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "provider_id", "key_version", name="uq_ai_provider_key_version"),
    )
    op.create_index("ix_ai_provider_keys_tenant_provider", "ai_provider_api_keys", ["tenant_id", "provider_id", "status"])

    op.create_table(
        "ai_key_access_audits",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("api_key_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(48), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("detail", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_key_audit_tenant_created", "ai_key_access_audits", ["tenant_id", "created_at"])

    op.create_table(
        "ai_models",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "provider_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("ai_model_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("model_type", sa.String(32), nullable=False, server_default="CHAT"),
        sa.Column("endpoint", sa.String(512), nullable=False),
        sa.Column("protocol", sa.String(32), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("context_window", sa.Integer(), nullable=False, server_default="128000"),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False, server_default="4096"),
        sa.Column("pricing_config", sa.JSON(), nullable=False),
        sa.Column("timeout_config", sa.JSON(), nullable=False),
        sa.Column("rpm_limit", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("tpm_limit", sa.Integer(), nullable=False, server_default="200000"),
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("health_status", sa.String(24), nullable=False, server_default="HEALTHY"),
        sa.Column("avg_latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "provider_id", "model_name", name="uq_ai_models_tenant_provider_name"),
    )
    op.create_index("ix_ai_models_tenant_status", "ai_models", ["tenant_id", "status", "model_type"])

    op.create_table(
        "ai_model_pricing_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("model_id", sa.Uuid(as_uuid=True), sa.ForeignKey("ai_models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("input_price_per_1m", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("output_price_per_1m", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("cached_input_price_per_1m", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "model_id", "version", name="uq_ai_model_pricing_ver"),
    )
    op.create_index("ix_ai_pricing_model_effective", "ai_model_pricing_versions", ["tenant_id", "model_id", "effective_from"])

    op.create_table(
        "ai_routing_policies",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("policy_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("strategy", sa.String(32), nullable=False, server_default="PRIORITY_FALLBACK"),
        sa.Column("task_type", sa.String(64), nullable=True),
        sa.Column("required_capabilities", sa.JSON(), nullable=False),
        sa.Column("primary_model_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fallback_model_ids", sa.JSON(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "policy_code", name="uq_ai_routing_tenant_code"),
    )
    op.create_index("ix_ai_routing_tenant_task", "ai_routing_policies", ["tenant_id", "task_type", "is_active"])

    op.create_table(
        "ai_tenant_quotas",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("scope_type", sa.String(24), nullable=False, server_default="TENANT"),
        sa.Column("scope_id", sa.String(64), nullable=False),
        sa.Column("rpm_limit", sa.Integer(), nullable=False, server_default="600"),
        sa.Column("tpm_limit", sa.Integer(), nullable=False, server_default="1000000"),
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("max_request_bytes", sa.Integer(), nullable=False, server_default="1048576"),
        sa.Column("daily_budget_amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("monthly_budget_amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("budget_currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "scope_type", "scope_id", name="uq_ai_quotas_scope"),
    )
    op.create_index("ix_ai_quotas_tenant", "ai_tenant_quotas", ["tenant_id", "scope_type"])

    op.create_table(
        "ai_model_call_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("model_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("provider_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("model_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("routing_strategy", sa.String(32), nullable=False, server_default="EXPLICIT"),
        sa.Column("is_streaming", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("fallback_used", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("output_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("total_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("pricing_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("request_duration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="SUCCESS"),
        sa.Column("error_category", sa.String(48), nullable=True),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_calls_tenant_created", "ai_model_call_logs", ["tenant_id", "created_at"])
    op.create_index("ix_ai_calls_tenant_model_curr", "ai_model_call_logs", ["tenant_id", "model_id", "currency"])
    op.create_index("ix_ai_calls_request_id", "ai_model_call_logs", ["request_id"])

    # PostgreSQL 16 FORCE RLS & Append-Only immutability triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_ai_prevent_audit_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'Table % is strictly append-only; UPDATE and DELETE are forbidden', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        for tbl in TENANT_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY rls_{tbl}_tenant_isolation ON {tbl}
                USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
                """
            )
        for tbl in APPEND_ONLY_TABLES:
            op.execute(
                f"""
                CREATE TRIGGER trg_{tbl}_append_only
                BEFORE UPDATE OR DELETE ON {tbl}
                FOR EACH ROW EXECUTE FUNCTION eaop_ai_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_ai_prevent_audit_mutation();")

    for tbl in reversed(TENANT_RLS_TABLES):
        op.drop_table(tbl)
