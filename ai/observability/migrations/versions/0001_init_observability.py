"""Initialize EAOP Phase 3 M7 AI Observability schema in `eaop_ai`.

Revision ID: 0001_init_observability
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_observability"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "ai_obs_trace_spans",
    "ai_obs_cost_ledger",
    "ai_obs_alert_rules",
    "ai_obs_alert_events",
    "ai_obs_eval_datasets",
    "ai_obs_eval_runs",
    "ai_obs_eval_case_results",
)

APPEND_ONLY_TABLES = (
    "ai_obs_trace_spans",
    "ai_obs_cost_ledger",
    "ai_obs_alert_events",
)


def upgrade() -> None:
    op.create_table(
        "ai_obs_trace_spans",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("span_id", sa.String(64), nullable=False),
        sa.Column("parent_span_id", sa.String(64), nullable=True),
        sa.Column("source_module", sa.String(32), nullable=False),
        sa.Column("operation_name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="OK"),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("model_code", sa.String(96), nullable=True),
        sa.Column("provider_code", sa.String(64), nullable=True),
        sa.Column("agent_code", sa.String(96), nullable=True),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_decimal", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("hallucination_score", sa.Float(), nullable=True),
        sa.Column("attributes_redacted", sa.JSON(), nullable=False),
        sa.Column("error_message_redacted", sa.String(512), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_obs_spans_tenant_created", "ai_obs_trace_spans", ["tenant_id", "created_at"])
    op.create_index("ix_ai_obs_spans_tenant_trace", "ai_obs_trace_spans", ["tenant_id", "trace_id"])
    op.create_index("ix_ai_obs_spans_module_status", "ai_obs_trace_spans", ["tenant_id", "source_module", "status"])

    op.create_table(
        "ai_obs_cost_ledger",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("span_id", sa.String(64), nullable=False),
        sa.Column("source_module", sa.String(32), nullable=False),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("model_code", sa.String(96), nullable=False, server_default="unknown"),
        sa.Column("provider_code", sa.String(64), nullable=False, server_default="unknown"),
        sa.Column("agent_code", sa.String(96), nullable=True),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("output_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("total_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("billing_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_obs_ledger_tenant_date_curr", "ai_obs_cost_ledger", ["tenant_id", "billing_date", "currency"])
    op.create_index("ix_ai_obs_ledger_tenant_module", "ai_obs_cost_ledger", ["tenant_id", "source_module", "model_code"])
    op.create_index("ix_ai_obs_ledger_trace", "ai_obs_cost_ledger", ["trace_id"])

    op.create_table(
        "ai_obs_alert_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("metric_type", sa.String(32), nullable=False),
        sa.Column("source_module", sa.String(32), nullable=True),
        sa.Column("threshold_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.String(8), nullable=True),
        sa.Column("window_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("severity", sa.String(16), nullable=False, server_default="WARNING"),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("webhook_url", sa.String(512), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "rule_code", name="uq_ai_obs_alert_rule_code"),
    )
    op.create_index("ix_ai_obs_alert_rules_tenant_enabled", "ai_obs_alert_rules", ["tenant_id", "enabled"])

    op.create_table(
        "ai_obs_alert_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "rule_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("ai_obs_alert_rules.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("metric_type", sa.String(32), nullable=False),
        sa.Column("source_module", sa.String(32), nullable=True),
        sa.Column("observed_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("threshold_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.String(8), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="TRIGGERED"),
        sa.Column("summary_redacted", sa.String(512), nullable=False),
        sa.Column("details_redacted", sa.JSON(), nullable=False),
        sa.Column("triggered_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_obs_alert_events_tenant_created", "ai_obs_alert_events", ["tenant_id", "created_at"])
    op.create_index("ix_ai_obs_alert_events_rule", "ai_obs_alert_events", ["tenant_id", "rule_code"])
    op.create_index("ix_ai_obs_alert_events_trace", "ai_obs_alert_events", ["trace_id"])

    op.create_table(
        "ai_obs_eval_datasets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dataset_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("domain", sa.String(64), nullable=False, server_default="general"),
        sa.Column("version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("cases_redacted", sa.JSON(), nullable=False),
        sa.Column("case_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "dataset_code", "version", name="uq_ai_obs_eval_dataset_ver"),
    )
    op.create_index("ix_ai_obs_eval_datasets_tenant", "ai_obs_eval_datasets", ["tenant_id", "domain"])

    op.create_table(
        "ai_obs_eval_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "dataset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("ai_obs_eval_datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dataset_code", sa.String(64), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("target_module", sa.String(32), nullable=False),
        sa.Column("model_code", sa.String(96), nullable=False),
        sa.Column("agent_code", sa.String(96), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="COMPLETED"),
        sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("passed_cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accuracy_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("faithfulness_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("hallucination_rate", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("avg_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("p95_latency_ms", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("triggered_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ai_obs_eval_runs_tenant_created", "ai_obs_eval_runs", ["tenant_id", "created_at"])
    op.create_index("ix_ai_obs_eval_runs_dataset", "ai_obs_eval_runs", ["tenant_id", "dataset_id"])

    op.create_table(
        "ai_obs_eval_case_results",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "eval_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("ai_obs_eval_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("case_index", sa.Integer(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("similarity_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("hallucination_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_decimal", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("input_preview_redacted", sa.String(256), nullable=False, server_default=""),
        sa.Column("expected_preview_redacted", sa.String(256), nullable=False, server_default=""),
        sa.Column("actual_preview_redacted", sa.String(256), nullable=False, server_default=""),
        sa.Column("rationale_redacted", sa.String(512), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_obs_eval_cases_run", "ai_obs_eval_case_results", ["tenant_id", "eval_run_id", "case_index"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_obs_prevent_audit_mutation()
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
            # Strict tenant isolation on SELECT + optional HQ read-only supervisory scope
            op.execute(
                f"""
                CREATE POLICY rls_{tbl}_select ON {tbl}
                FOR SELECT
                USING (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    OR current_setting('app.hq_supervisory_scope', true) = 'true'
                );
                """
            )
            # Writes strictly locked to own tenant and blocked during HQ read-only supervisory sessions
            op.execute(
                f"""
                CREATE POLICY rls_{tbl}_insert ON {tbl}
                FOR INSERT
                WITH CHECK (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
                );
                """
            )
            op.execute(
                f"""
                CREATE POLICY rls_{tbl}_update ON {tbl}
                FOR UPDATE
                USING (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
                )
                WITH CHECK (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
                );
                """
            )
            op.execute(
                f"""
                CREATE POLICY rls_{tbl}_delete ON {tbl}
                FOR DELETE
                USING (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    AND COALESCE(current_setting('app.hq_supervisory_scope', true), 'false') <> 'true'
                );
                """
            )
        for tbl in APPEND_ONLY_TABLES:
            op.execute(
                f"""
                CREATE TRIGGER trg_{tbl}_append_only
                BEFORE UPDATE OR DELETE ON {tbl}
                FOR EACH ROW EXECUTE FUNCTION eaop_obs_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_obs_prevent_audit_mutation();")

    for tbl in reversed(TENANT_RLS_TABLES):
        op.drop_table(tbl)
