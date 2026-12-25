"""Initialize EAOP Agent Engine schema in `eaop_ai` with PG16 FORCE RLS and Append-Only triggers.

Revision ID: 0002_init_agent_engine
Revises:
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_init_agent_engine"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "agent_definitions",
    "agent_versions",
    "agent_tools",
    "agent_runs",
    "agent_checkpoints",
    "agent_run_events",
    "agent_tool_calls",
    "agent_approvals",
    "agent_session_memories",
)

APPEND_ONLY_TABLES = (
    "agent_run_events",
    "agent_tool_calls",
)


def upgrade() -> None:
    op.create_table(
        "agent_definitions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("agent_code", sa.String(64), nullable=False),
        sa.Column("agent_name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("agent_type", sa.String(32), nullable=False, server_default="SINGLE_REACT"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("model_policy", sa.JSON(), nullable=False),
        sa.Column("tool_permissions", sa.JSON(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("system_prompt_version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "agent_code", name="uq_agent_def_tenant_code"),
    )
    op.create_index("ix_agent_def_tenant_status", "agent_definitions", ["tenant_id", "status"])

    op.create_table(
        "agent_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), sa.ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("system_prompt_version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("model_policy", sa.JSON(), nullable=False),
        sa.Column("tool_permissions", sa.JSON(), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("change_summary", sa.String(255), nullable=False, server_default="initial version"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "agent_id", "version", name="uq_agent_versions_ver"),
    )
    op.create_index("ix_agent_versions_tenant_agent", "agent_versions", ["tenant_id", "agent_id"])

    op.create_table(
        "agent_tools",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tool_name", sa.String(96), nullable=False),
        sa.Column("tool_type", sa.String(32), nullable=False, server_default="FUNCTION_CALLING"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("input_schema", sa.JSON(), nullable=False),
        sa.Column("output_schema", sa.JSON(), nullable=False),
        sa.Column("version", sa.String(32), nullable=False, server_default="1.0.0"),
        sa.Column("permissions", sa.JSON(), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("retry_policy", sa.JSON(), nullable=False),
        sa.Column("execution_config", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "tool_name", name="uq_agent_tools_tenant_name"),
    )
    op.create_index("ix_agent_tools_tenant_enabled", "agent_tools", ["tenant_id", "enabled"])

    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), sa.ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_code", sa.String(64), nullable=False),
        sa.Column("agent_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("session_id", sa.String(64), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("input_payload", sa.JSON(), nullable=False),
        sa.Column("output_payload", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("current_node", sa.String(64), nullable=True),
        sa.Column("current_checkpoint_id", sa.String(64), nullable=True),
        sa.Column("step_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_steps", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="120"),
        sa.Column("worker_id", sa.String(96), nullable=True),
        sa.Column("fencing_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_agent_runs_tenant_idem"),
    )
    op.create_index("ix_agent_runs_tenant_status", "agent_runs", ["tenant_id", "status", "created_at"])
    op.create_index("ix_agent_runs_agent_created", "agent_runs", ["tenant_id", "agent_id", "created_at"])

    op.create_table(
        "agent_checkpoints",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), sa.ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("thread_id", sa.String(96), nullable=False),
        sa.Column("checkpoint_ns", sa.String(64), nullable=False, server_default=""),
        sa.Column("checkpoint_id", sa.String(96), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(96), nullable=True),
        sa.Column("node_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_type", sa.String(32), nullable=False, server_default="langgraph"),
        sa.Column("checkpoint_blob", sa.JSON(), nullable=False),
        sa.Column("metadata_blob", sa.JSON(), nullable=False),
        sa.Column("state_summary", sa.JSON(), nullable=False),
        sa.Column("pending_writes", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "thread_id", "checkpoint_ns", "checkpoint_id", name="uq_agent_chk_thread_id"),
    )
    op.create_index("ix_agent_chk_tenant_run", "agent_checkpoints", ["tenant_id", "run_id", "created_at"])

    op.create_table(
        "agent_run_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("node_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_id", sa.String(96), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="INFO"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_events_tenant_run", "agent_run_events", ["tenant_id", "run_id", "created_at"])
    op.create_index("ix_agent_events_trace", "agent_run_events", ["trace_id"])

    op.create_table(
        "agent_tool_calls",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tool_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("tool_name", sa.String(96), nullable=False),
        sa.Column("tool_type", sa.String(32), nullable=False, server_default="FUNCTION_CALLING"),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_args", sa.JSON(), nullable=False),
        sa.Column("output_summary", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("approval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_tool_calls_tenant_run", "agent_tool_calls", ["tenant_id", "run_id", "created_at"])

    op.create_table(
        "agent_approvals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_id", sa.Uuid(as_uuid=True), sa.ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("checkpoint_id", sa.String(96), nullable=True),
        sa.Column("node_name", sa.String(64), nullable=False, server_default="tool_policy_gate"),
        sa.Column("tool_name", sa.String(96), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="HIGH"),
        sa.Column("proposed_action", sa.JSON(), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("requested_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("review_comment", sa.String(512), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_approvals_tenant_status", "agent_approvals", ["tenant_id", "status", "created_at"])
    op.create_index("ix_agent_approvals_run", "agent_approvals", ["tenant_id", "run_id"])

    op.create_table(
        "agent_session_memories",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("memory_scope", sa.String(32), nullable=False, server_default="SHORT_TERM_SESSION"),
        sa.Column("scope_key", sa.String(96), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("structured_context", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_mem_tenant_scope", "agent_session_memories", ["tenant_id", "memory_scope", "scope_key"])

    # PostgreSQL 16 FORCE RLS & Append-Only immutability triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_agent_prevent_audit_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_agent_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_agent_prevent_audit_mutation();")

    for tbl in reversed(TENANT_RLS_TABLES):
        op.drop_table(tbl)
