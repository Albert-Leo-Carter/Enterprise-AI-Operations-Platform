"""Initialize EAOP Group Workflow Engine & Multi-Level Approval Center schema in `eaop_workflow`.

Revision ID: 0001_init_workflow_approval
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_workflow_approval"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "wf_definitions",
    "wf_instances",
    "wf_checkpoints",
    "wf_state_events",
    "appr_templates",
    "appr_requests",
    "appr_tasks",
    "appr_decisions",
)

APPEND_ONLY_TABLES = (
    "wf_state_events",
    "appr_decisions",
)


def upgrade() -> None:
    op.create_table(
        "wf_definitions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workflow_code", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("engine_mode", sa.String(16), nullable=False, server_default="DAG"),
        sa.Column("source_app", sa.String(64), nullable=False, server_default="general"),
        sa.Column("status", sa.String(24), nullable=False, server_default="PUBLISHED"),
        sa.Column("nodes_json", sa.JSON(), nullable=False),
        sa.Column("edges_json", sa.JSON(), nullable=False),
        sa.Column("default_timeout_seconds", sa.Integer(), nullable=False, server_default="3600"),
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "workflow_code", "version", name="uq_wf_def_tenant_code_ver"),
    )
    op.create_index("ix_wf_def_tenant_status", "wf_definitions", ["tenant_id", "status"])

    op.create_table(
        "wf_instances",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "definition_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("wf_definitions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("workflow_code", sa.String(64), nullable=False),
        sa.Column("workflow_version", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("source_app", sa.String(64), nullable=False, server_default="general"),
        sa.Column("business_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("current_node_id", sa.String(64), nullable=True),
        sa.Column("completed_nodes_json", sa.JSON(), nullable=False),
        sa.Column("context_json", sa.JSON(), nullable=False),
        sa.Column("output_json", sa.JSON(), nullable=True),
        sa.Column("waiting_approval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fencing_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timeout_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("started_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_wf_inst_tenant_idemp"),
    )
    op.create_index("ix_wf_inst_tenant_status", "wf_instances", ["tenant_id", "status"])
    op.create_index("ix_wf_inst_tenant_created", "wf_instances", ["tenant_id", "created_at"])

    op.create_table(
        "wf_checkpoints",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "instance_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("wf_instances.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=False),
        sa.Column("status_at_checkpoint", sa.String(24), nullable=False),
        sa.Column("fencing_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("state_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instance_id", "step_index", name="uq_wf_chk_inst_step"),
    )
    op.create_index("ix_wf_chk_tenant_inst", "wf_checkpoints", ["tenant_id", "instance_id"])

    op.create_table(
        "wf_state_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "instance_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("wf_instances.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(24), nullable=True),
        sa.Column("to_status", sa.String(24), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=True),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("fencing_token", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("payload_redacted", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_wf_evt_tenant_inst", "wf_state_events", ["tenant_id", "instance_id", "created_at"])
    op.create_index("ix_wf_evt_trace", "wf_state_events", ["trace_id"])

    op.create_table(
        "appr_templates",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("template_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_app", sa.String(64), nullable=False, server_default="general"),
        sa.Column("require_sod", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("require_snapshot_hash", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("allow_delegation", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="86400"),
        sa.Column("callback_url", sa.String(512), nullable=True),
        sa.Column("currency_tiers_json", sa.JSON(), nullable=False),
        sa.Column("default_stages_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "template_code", name="uq_appr_tpl_tenant_code"),
    )
    op.create_index("ix_appr_tpl_tenant_app", "appr_templates", ["tenant_id", "source_app", "enabled"])

    op.create_table(
        "appr_requests",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "template_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("appr_templates.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("template_code", sa.String(64), nullable=False),
        sa.Column("source_app", sa.String(64), nullable=False, server_default="general"),
        sa.Column("business_key", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("workflow_instance_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("matched_tier_code", sa.String(32), nullable=True),
        sa.Column("snapshot_payload_json", sa.JSON(), nullable=False),
        sa.Column("snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("current_stage_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("total_stages", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("requested_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("requested_by_email", sa.String(128), nullable=False, server_default=""),
        sa.Column("callback_url", sa.String(512), nullable=True),
        sa.Column("callback_status", sa.String(24), nullable=False, server_default="NONE"),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_appr_req_tenant_idemp"),
    )
    op.create_index("ix_appr_req_tenant_status", "appr_requests", ["tenant_id", "status", "created_at"])
    op.create_index("ix_appr_req_tenant_app", "appr_requests", ["tenant_id", "source_app", "business_key"])

    op.create_table(
        "appr_tasks",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "request_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("appr_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage_order", sa.Integer(), nullable=False),
        sa.Column("stage_name", sa.String(128), nullable=False),
        sa.Column("stage_mode", sa.String(16), nullable=False, server_default="SERIAL"),
        sa.Column("required_approvals", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("approved_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("approver_roles_json", sa.JSON(), nullable=False),
        sa.Column("assignee_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("delegated_from_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("delegation_reason", sa.String(256), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="WAITING"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("request_id", "stage_order", name="uq_appr_task_req_stage"),
    )
    op.create_index("ix_appr_task_tenant_status", "appr_tasks", ["tenant_id", "status"])

    op.create_table(
        "appr_decisions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "request_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("appr_requests.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("appr_tasks.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("stage_order", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("requested_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reviewed_by_roles_json", sa.JSON(), nullable=False),
        sa.Column("snapshot_sha256_verified", sa.String(64), nullable=False),
        sa.Column("comment", sa.String(512), nullable=False, server_default=""),
        sa.Column("delegate_to_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_appr_dec_tenant_req", "appr_decisions", ["tenant_id", "request_id", "created_at"])
    op.create_index("ix_appr_dec_reviewer", "appr_decisions", ["tenant_id", "reviewed_by"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_wf_prevent_audit_mutation()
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
                CREATE POLICY rls_{tbl}_select ON {tbl}
                FOR SELECT
                USING (
                    tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
                    OR current_setting('app.hq_supervisory_scope', true) = 'true'
                );
                """
            )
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
                FOR EACH ROW EXECUTE FUNCTION eaop_wf_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_wf_prevent_audit_mutation();")

    op.drop_table("appr_decisions")
    op.drop_table("appr_tasks")
    op.drop_table("appr_requests")
    op.drop_table("appr_templates")
    op.drop_table("wf_state_events")
    op.drop_table("wf_checkpoints")
    op.drop_table("wf_instances")
    op.drop_table("wf_definitions")
