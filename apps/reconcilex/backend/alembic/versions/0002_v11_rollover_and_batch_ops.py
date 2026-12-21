"""V1.1 incremental schema: cross-period carryovers, exception clustering, and batch approval governance.

Revision ID: 0002_v11_rollover_and_batch_ops
Revises: 0001_initial_schema_and_rls
Create Date: 2026-12-20 16:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_v11_rollover_and_batch_ops"
down_revision = "0001_initial_schema_and_rls"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
MONEY_TYPE = sa.Numeric(18, 4)

V11_TENANT_TABLES: tuple[str, ...] = (
    "exception_clusters",
    "exception_cluster_members",
    "ai_cluster_runs",
    "batch_resolutions",
    "batch_resolution_items",
    "batch_approval_records",
    "cross_period_carryovers",
)

V11_MUTABLE_TABLES: tuple[str, ...] = (
    "exception_clusters",
    "exception_cluster_members",
    "ai_cluster_runs",
    "batch_resolutions",
    "batch_resolution_items",
    "cross_period_carryovers",
)


def upgrade() -> None:
    # 1. Incremental non-breaking columns on existing V1.0 rule & job tables
    op.add_column(
        "reconciliation_rules",
        sa.Column("carryover_window_days", sa.Integer(), nullable=False, server_default="31"),
    )
    op.add_column(
        "reconciliation_jobs",
        sa.Column("carryover_settled_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "reconciliation_jobs",
        sa.Column("carryover_settled_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
    )

    # 2. exception_clusters
    op.create_table(
        "exception_clusters",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("cluster_key", sa.String(64), nullable=False),
        sa.Column("cluster_label", sa.String(255), nullable=False),
        sa.Column("exception_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("diff_direction", sa.String(16), nullable=False),
        sa.Column("system_pattern", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="CNY"),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_abs_diff_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("net_diff_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("sample_exception_ids", JSON_TYPE, nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="OPEN"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "job_id", "cluster_key", name="uq_exc_cluster_job_key"),
    )
    op.create_index("ix_exception_clusters_tenant_id", "exception_clusters", ["tenant_id"])
    op.create_index("ix_exc_cluster_job_status", "exception_clusters", ["tenant_id", "job_id", "status"])

    # 3. exception_cluster_members
    op.create_table(
        "exception_cluster_members",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), sa.ForeignKey("exception_clusters.id"), nullable=False),
        sa.Column("exception_id", sa.Uuid(), sa.ForeignKey("reconciliation_exceptions.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "cluster_id", "exception_id", name="uq_cluster_member_once"),
    )
    op.create_index("ix_exception_cluster_members_tenant_id", "exception_cluster_members", ["tenant_id"])
    op.create_index("ix_cluster_member_exc", "exception_cluster_members", ["tenant_id", "exception_id"])

    # 4. ai_cluster_runs
    op.create_table(
        "ai_cluster_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), sa.ForeignKey("exception_clusters.id"), nullable=True),
        sa.Column("langgraph_thread_id", sa.String(160), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="RUNNING"),
        sa.Column("sampled_exception_ids", JSON_TYPE, nullable=False),
        sa.Column("target_exception_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_abs_diff_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("root_cause_category", sa.String(64), nullable=True),
        sa.Column("root_cause_summary", sa.Text(), nullable=True),
        sa.Column("evidence_chain", JSON_TYPE, nullable=False),
        sa.Column("suggested_actions", JSON_TYPE, nullable=False),
        sa.Column("confidence_score", sa.Numeric(5, 4), nullable=True),
        sa.Column("guardrail_report", JSON_TYPE, nullable=False),
        sa.Column("model_name", sa.String(64), nullable=False),
        sa.Column("token_usage", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ai_cluster_runs_tenant_id", "ai_cluster_runs", ["tenant_id"])
    op.create_index("ix_ai_cluster_runs_cluster", "ai_cluster_runs", ["tenant_id", "cluster_id"])

    # 5. batch_resolutions
    op.create_table(
        "batch_resolutions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), sa.ForeignKey("exception_clusters.id"), nullable=True),
        sa.Column("ai_cluster_run_id", sa.Uuid(), sa.ForeignKey("ai_cluster_runs.id"), nullable=True),
        sa.Column("exception_type", sa.String(32), nullable=False),
        sa.Column("action_type", sa.String(32), nullable=False),
        sa.Column("adjustment_mode", sa.String(32), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("total_abs_diff_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("total_adjustment_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("attachments", JSON_TYPE, nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("required_approval_levels", sa.Integer(), nullable=False),
        sa.Column("current_approval_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING_APPROVAL"),
        sa.Column("proposer_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_batch_resolutions_tenant_id", "batch_resolutions", ["tenant_id"])
    op.create_index("ix_batch_resolutions_status", "batch_resolutions", ["tenant_id", "status"])

    # 6. batch_resolution_items
    op.create_table(
        "batch_resolution_items",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("batch_resolution_id", sa.Uuid(), sa.ForeignKey("batch_resolutions.id"), nullable=False),
        sa.Column("exception_id", sa.Uuid(), sa.ForeignKey("reconciliation_exceptions.id"), nullable=False),
        sa.Column("before_diff_amount", MONEY_TYPE, nullable=False),
        sa.Column("adjustment_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("verify_status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.UniqueConstraint("tenant_id", "batch_resolution_id", "exception_id", name="uq_batch_res_item_once"),
    )
    op.create_index("ix_batch_resolution_items_tenant_id", "batch_resolution_items", ["tenant_id"])
    op.create_index("ix_batch_res_item_exc", "batch_resolution_items", ["tenant_id", "exception_id"])

    # 7. batch_approval_records (append-only)
    op.create_table(
        "batch_approval_records",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("batch_resolution_id", sa.Uuid(), sa.ForeignKey("batch_resolutions.id"), nullable=False),
        sa.Column("approval_level", sa.Integer(), nullable=False),
        sa.Column("approver_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "batch_resolution_id", "approval_level", name="uq_batch_approval_level_once"),
        sa.UniqueConstraint(
            "tenant_id", "batch_resolution_id", "approver_id", name="uq_batch_approval_distinct_approver"
        ),
    )
    op.create_index("ix_batch_approval_records_tenant_id", "batch_approval_records", ["tenant_id"])

    # 8. cross_period_carryovers
    op.create_table(
        "cross_period_carryovers",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("origin_job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("origin_exception_id", sa.Uuid(), sa.ForeignKey("reconciliation_exceptions.id"), nullable=False),
        sa.Column("origin_resolution_id", sa.Uuid(), sa.ForeignKey("exception_resolutions.id"), nullable=True),
        sa.Column("origin_batch_resolution_id", sa.Uuid(), sa.ForeignKey("batch_resolutions.id"), nullable=True),
        sa.Column("rule_id", sa.Uuid(), sa.ForeignKey("reconciliation_rules.id"), nullable=False),
        sa.Column("recon_scope", sa.String(32), nullable=False),
        sa.Column("pair_scope", sa.String(32), nullable=False),
        sa.Column("anchor_side", sa.String(16), nullable=False),
        sa.Column("waiting_side", sa.String(16), nullable=False),
        sa.Column("anchor_data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("waiting_data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("origin_tx_id", sa.Uuid(), sa.ForeignKey("standardized_transactions.id"), nullable=False),
        sa.Column("match_business_key", sa.String(128), nullable=False),
        sa.Column("match_parent_key", sa.String(128), nullable=True),
        sa.Column("match_external_key", sa.String(128), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="CNY"),
        sa.Column("expected_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("origin_biz_date", sa.Date(), nullable=False),
        sa.Column("target_settle_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="OPEN_CARRYOVER"),
        sa.Column("settled_job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=True),
        sa.Column("settled_match_id", sa.Uuid(), sa.ForeignKey("reconciliation_matches.id"), nullable=True),
        sa.Column("settled_tx_ids", JSON_TYPE, nullable=False),
        sa.Column("settled_amount", MONEY_TYPE, nullable=True),
        sa.Column("settled_diff_amount", MONEY_TYPE, nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cross_period_carryovers_tenant_id", "cross_period_carryovers", ["tenant_id"])
    op.create_index(
        "ix_carryovers_open_lookup",
        "cross_period_carryovers",
        ["tenant_id", "status", "waiting_data_source_id", "match_business_key"],
    )
    op.create_index("ix_carryovers_settled_job", "cross_period_carryovers", ["tenant_id", "settled_job_id"])

    # Partial unique index compatible with both PostgreSQL and SQLite (>=3.8)
    op.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_carryover_active_tx_scope
            ON cross_period_carryovers (tenant_id, origin_tx_id, pair_scope)
            WHERE status = 'OPEN_CARRYOVER';
            """
        )
    )

    # 9. PostgreSQL-specific hardening: FORCE RLS, append-only trigger, and explicit reconcilex_app grants
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name in V11_TENANT_TABLES:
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

        for table_name in V11_MUTABLE_TABLES:
            op.execute(
                sa.text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_app') THEN
                            GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table_name} TO reconcilex_app;
                        END IF;
                    END
                    $$;
                    """
                )
            )

        op.execute(
            sa.text(
                """
                CREATE TRIGGER trg_batch_approval_records_append_only
                BEFORE UPDATE OR DELETE ON batch_approval_records
                FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();
                """
            )
        )
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_app') THEN
                        GRANT SELECT, INSERT ON TABLE batch_approval_records TO reconcilex_app;
                        REVOKE UPDATE, DELETE ON TABLE batch_approval_records FROM reconcilex_app;
                    END IF;
                END
                $$;
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_batch_approval_records_append_only ON batch_approval_records;"))
        for table_name in V11_TENANT_TABLES:
            op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation_{table_name} ON {table_name};"))
            op.execute(sa.text(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;"))

    op.execute(sa.text("DROP INDEX IF EXISTS uq_carryover_active_tx_scope;"))

    for table_name in reversed(V11_TENANT_TABLES):
        op.drop_table(table_name)

    op.drop_column("reconciliation_jobs", "carryover_settled_amount")
    op.drop_column("reconciliation_jobs", "carryover_settled_count")
    op.drop_column("reconciliation_rules", "carryover_window_days")
