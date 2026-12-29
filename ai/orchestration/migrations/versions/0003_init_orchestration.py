"""Initialize EAOP Multi-Agent Orchestration schema (M5) in `eaop_ai` with PG16 FORCE RLS and Append-Only triggers.

Revision ID: 0003_init_orchestration
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_init_orchestration"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "orch_workflow_definitions",
    "orch_runs",
    "orch_subtask_links",
    "orch_checkpoints",
    "orch_a2a_messages",
    "orch_run_events",
)

APPEND_ONLY_TABLES = (
    "orch_a2a_messages",
    "orch_run_events",
)


def upgrade() -> None:
    op.create_table(
        "orch_workflow_definitions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("workflow_code", sa.String(64), nullable=False),
        sa.Column("workflow_name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("pattern", sa.String(32), nullable=False, server_default="DAG_PIPELINE"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("graph_spec", sa.JSON(), nullable=False),
        sa.Column("model_policy", sa.JSON(), nullable=False),
        sa.Column("policy_permissions", sa.JSON(), nullable=False),
        sa.Column("budget_limit_decimal", sa.Numeric(18, 6), nullable=True),
        sa.Column("budget_currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("max_handoffs", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("max_replans", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("max_wall_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("require_plan_approval", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "workflow_code", name="uq_orch_wf_tenant_code"),
    )
    op.create_index("ix_orch_wf_tenant_status", "orch_workflow_definitions", ["tenant_id", "status"])

    op.create_table(
        "orch_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "workflow_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orch_workflow_definitions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("workflow_code", sa.String(64), nullable=False),
        sa.Column("workflow_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("pattern", sa.String(32), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("application_id", sa.String(64), nullable=False, server_default="eaop_console"),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("waiting_reason", sa.String(32), nullable=True),
        sa.Column("waiting_approval_id", sa.String(64), nullable=True),
        sa.Column("goal", sa.Text(), nullable=False, server_default=""),
        sa.Column("input_payload", sa.JSON(), nullable=False),
        sa.Column("plan_steps", sa.JSON(), nullable=False),
        sa.Column("completed_node_ids", sa.JSON(), nullable=False),
        sa.Column("node_outputs", sa.JSON(), nullable=False),
        sa.Column("final_output", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("current_node_id", sa.String(64), nullable=True),
        sa.Column("current_checkpoint_id", sa.String(96), nullable=True),
        sa.Column("handoff_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_handoffs", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("replan_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_replans", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("max_wall_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("worker_id", sa.String(96), nullable=True),
        sa.Column("fencing_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("budget_limit_decimal", sa.Numeric(18, 6), nullable=True),
        sa.Column("budget_currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("planner_cost_decimal", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("subtask_cost_decimal", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("total_cost_decimal", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("cost_by_currency", sa.JSON(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_readonly_session", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("plan_approval_status", sa.String(24), nullable=False, server_default="NONE"),
        sa.Column("plan_requested_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("plan_reviewed_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("plan_review_comment", sa.String(512), nullable=True),
        sa.Column("plan_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_orch_runs_tenant_idem"),
    )
    op.create_index("ix_orch_runs_tenant_status", "orch_runs", ["tenant_id", "status", "created_at"])
    op.create_index("ix_orch_runs_wf_created", "orch_runs", ["tenant_id", "workflow_id", "created_at"])

    op.create_table(
        "orch_subtask_links",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "orch_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orch_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("node_id", sa.String(64), nullable=False),
        sa.Column("node_label", sa.String(128), nullable=False, server_default=""),
        sa.Column("target_agent_id", sa.String(64), nullable=True),
        sa.Column("target_agent_code", sa.String(64), nullable=False),
        sa.Column("target_agent_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("m4_run_id", sa.String(64), nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("effective_permissions", sa.JSON(), nullable=False),
        sa.Column("input_summary", sa.JSON(), nullable=False),
        sa.Column("output_summary", sa.JSON(), nullable=True),
        sa.Column("m4_approval_id", sa.String(64), nullable=True),
        sa.Column("cost_decimal", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "orch_run_id", "node_id", "attempt", name="uq_orch_subtasks_run_node_att"),
    )
    op.create_index("ix_orch_subtasks_tenant_run", "orch_subtask_links", ["tenant_id", "orch_run_id", "created_at"])

    op.create_table(
        "orch_checkpoints",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "orch_run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orch_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("thread_id", sa.String(96), nullable=False),
        sa.Column("checkpoint_ns", sa.String(64), nullable=False, server_default=""),
        sa.Column("checkpoint_id", sa.String(96), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(96), nullable=True),
        sa.Column("node_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_blob", sa.JSON(), nullable=False),
        sa.Column("metadata_blob", sa.JSON(), nullable=False),
        sa.Column("state_summary", sa.JSON(), nullable=False),
        sa.Column("pending_writes", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "thread_id", "checkpoint_ns", "checkpoint_id", name="uq_orch_chk_thread_id"),
    )
    op.create_index("ix_orch_chk_tenant_run", "orch_checkpoints", ["tenant_id", "orch_run_id", "created_at"])

    op.create_table(
        "orch_a2a_messages",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("orch_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("from_node_id", sa.String(64), nullable=False),
        sa.Column("to_node_id", sa.String(64), nullable=False),
        sa.Column("to_agent_run_id", sa.String(64), nullable=True),
        sa.Column("message_type", sa.String(32), nullable=False, server_default="TASK_DISPATCH"),
        sa.Column("payload_schema_version", sa.String(16), nullable=False, server_default="1.0"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("artifact_refs", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_orch_a2a_tenant_run", "orch_a2a_messages", ["tenant_id", "orch_run_id", "created_at"])
    op.create_index("ix_orch_a2a_trace", "orch_a2a_messages", ["trace_id"])

    op.create_table(
        "orch_run_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("orch_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("step_number", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_id", sa.String(96), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="INFO"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_orch_events_tenant_run", "orch_run_events", ["tenant_id", "orch_run_id", "created_at"])
    op.create_index("ix_orch_events_trace", "orch_run_events", ["trace_id"])

    # PostgreSQL 16 FORCE RLS & Append-Only immutability triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_orch_prevent_audit_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_orch_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_orch_prevent_audit_mutation();")

    for tbl in reversed(TENANT_RLS_TABLES):
        op.drop_table(tbl)
