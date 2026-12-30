"""Initialize EAOP AssetX (`eaop_assetx`) 9-table schema with PG16 FORCE RLS & Append-Only triggers.

Revision ID: 0001_init_assetx
Revises:
Create Date: 2026-12-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_assetx"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "assetx_assets",
    "assetx_asset_assignments",
    "assetx_depreciation_runs",
    "assetx_depreciation_entries",
    "assetx_transfers",
    "assetx_disposals",
    "assetx_inventory_counts",
    "assetx_ai_insights",
    "assetx_audit_events",
)

APPEND_ONLY_TABLES = (
    "assetx_depreciation_entries",
    "assetx_audit_events",
)


def upgrade() -> None:
    # 1. Fixed & Intangible Assets Master Ledger
    op.create_table(
        "assetx_assets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("asset_code", sa.String(64), nullable=False),
        sa.Column("barcode", sa.String(64), nullable=False),
        sa.Column("asset_name", sa.String(160), nullable=False),
        sa.Column("asset_type", sa.String(24), nullable=False, server_default="FIXED"),
        sa.Column("asset_category", sa.String(64), nullable=False, server_default="EQUIPMENT"),
        sa.Column("department_code", sa.String(64), nullable=False, server_default="OPS-01"),
        sa.Column("location", sa.String(160), nullable=False, server_default=""),
        sa.Column("custodian_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("custodian_email", sa.String(160), nullable=False, server_default=""),
        sa.Column("custodian_phone", sa.String(64), nullable=False, server_default=""),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("acquisition_cost", sa.Numeric(18, 6), nullable=False),
        sa.Column("salvage_rate", sa.Numeric(8, 6), nullable=False, server_default="0.050000"),
        sa.Column("salvage_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("useful_life_months", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("depreciation_method", sa.String(32), nullable=False, server_default="STRAIGHT_LINE"),
        sa.Column("accumulated_depreciation", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("net_book_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="IN_USE"),
        sa.Column("disposal_reason", sa.String(512), nullable=True),
        sa.Column("disposed_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("disposed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "asset_code", name="uq_assetx_asset_tenant_code"),
        sa.UniqueConstraint("tenant_id", "barcode", name="uq_assetx_asset_tenant_barcode"),
    )
    op.create_index("ix_assetx_asset_tenant_status_dept", "assetx_assets", ["tenant_id", "status", "department_code"])

    # 2. Asset Assignments / Checkout History
    op.create_table(
        "assetx_asset_assignments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assetx_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("asset_code", sa.String(64), nullable=False),
        sa.Column("department_code", sa.String(64), nullable=False),
        sa.Column("custodian_name", sa.String(120), nullable=False),
        sa.Column("custodian_email", sa.String(160), nullable=False, server_default=""),
        sa.Column("purpose", sa.String(256), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("assigned_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_assetx_assign_tenant_asset", "assetx_asset_assignments", ["tenant_id", "asset_id", "assigned_at"])

    # 3. Monthly Depreciation Runs (Idempotency Header)
    op.create_table(
        "assetx_depreciation_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("fiscal_period", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("method_filter", sa.String(32), nullable=True),
        sa.Column("assets_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency_totals_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="COMPLETED"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_assetx_dep_run_tenant_idem"),
    )
    op.create_index("ix_assetx_dep_run_tenant_period", "assetx_depreciation_runs", ["tenant_id", "fiscal_period", "created_at"])

    # 4. Depreciation Entries (Append-Only Ledger)
    op.create_table(
        "assetx_depreciation_entries",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assetx_depreciation_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assetx_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("asset_code", sa.String(64), nullable=False),
        sa.Column("fiscal_period", sa.String(16), nullable=False),
        sa.Column("depreciation_method", sa.String(32), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("opening_nbv", sa.Numeric(18, 6), nullable=False),
        sa.Column("depreciation_amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("accumulated_depreciation", sa.Numeric(18, 6), nullable=False),
        sa.Column("closing_nbv", sa.Numeric(18, 6), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "asset_id", "fiscal_period", name="uq_assetx_dep_entry_tenant_asset_period"),
    )
    op.create_index("ix_assetx_dep_entry_tenant_run", "assetx_depreciation_entries", ["tenant_id", "run_id", "currency"])

    # 5. Asset Transfers (Group Approval + Handover Receipt Gate)
    op.create_table(
        "assetx_transfers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("transfer_number", sa.String(64), nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assetx_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("asset_code", sa.String(64), nullable=False),
        sa.Column("from_department", sa.String(64), nullable=False),
        sa.Column("to_department", sa.String(64), nullable=False),
        sa.Column("from_custodian", sa.String(120), nullable=False, server_default=""),
        sa.Column("to_custodian", sa.String(120), nullable=False, server_default=""),
        sa.Column("reason", sa.String(512), nullable=False, server_default=""),
        sa.Column("asset_nbv_snapshot", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("requires_group_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("submitted_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_snapshot_sha256", sa.String(64), nullable=True),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_decision_notes", sa.String(512), nullable=False, server_default=""),
        sa.Column("handover_receipt_ref", sa.String(128), nullable=True),
        sa.Column("handover_receipt_sha256", sa.String(64), nullable=True),
        sa.Column("handover_receipt_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("handover_verified_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("handover_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completion_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "transfer_number", name="uq_assetx_transfer_tenant_num"),
    )
    op.create_index("ix_assetx_transfer_tenant_status", "assetx_transfers", ["tenant_id", "status", "asset_id"])

    # 6. Asset Disposals (Group Approval + Disposal Receipt Gate)
    op.create_table(
        "assetx_disposals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("disposal_number", sa.String(64), nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assetx_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("asset_code", sa.String(64), nullable=False),
        sa.Column("disposal_type", sa.String(24), nullable=False, server_default="SCRAP"),
        sa.Column("disposal_reason", sa.String(512), nullable=False),
        sa.Column("net_book_value_snapshot", sa.Numeric(18, 6), nullable=False),
        sa.Column("proceeds_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("gain_loss_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("requires_group_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("submitted_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_snapshot_sha256", sa.String(64), nullable=True),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_decision_notes", sa.String(512), nullable=False, server_default=""),
        sa.Column("disposal_receipt_ref", sa.String(128), nullable=True),
        sa.Column("disposal_receipt_sha256", sa.String(64), nullable=True),
        sa.Column("disposal_receipt_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("disposal_verified_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("disposal_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completion_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "disposal_number", name="uq_assetx_disposal_tenant_num"),
    )
    op.create_index("ix_assetx_disposal_tenant_status", "assetx_disposals", ["tenant_id", "status", "asset_id"])

    # 7. Physical Inventory Counts & Discrepancies
    op.create_table(
        "assetx_inventory_counts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("count_number", sa.String(64), nullable=False),
        sa.Column("fiscal_period", sa.String(16), nullable=False),
        sa.Column("location", sa.String(160), nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assetx_assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("asset_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("barcode", sa.String(64), nullable=False, server_default=""),
        sa.Column("expected_status", sa.String(24), nullable=False, server_default="IN_USE"),
        sa.Column("observed_status", sa.String(24), nullable=False, server_default="IN_USE"),
        sa.Column("discrepancy_type", sa.String(24), nullable=False, server_default="MATCHED"),
        sa.Column("book_value", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("reconciled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("counted_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reconciled_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "count_number", name="uq_assetx_inv_tenant_num"),
    )
    op.create_index("ix_assetx_inv_tenant_period_disc", "assetx_inventory_counts", ["tenant_id", "fiscal_period", "discrepancy_type"])

    # 8. AI Asset Utilization & Residual Value Insights
    op.create_table(
        "assetx_ai_insights",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("insight_type", sa.String(48), nullable=False, server_default="UTILIZATION_AND_RESIDUAL"),
        sa.Column("utilization_rating", sa.String(24), nullable=False),
        sa.Column("estimated_residual_value", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("confidence_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("source_mode", sa.String(32), nullable=False),
        sa.Column("model_used", sa.String(128), nullable=False, server_default="deterministic-assetx-rules-v1"),
        sa.Column("redacted_prompt_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("insight_summary", sa.Text(), nullable=False),
        sa.Column("analysis_report_json", sa.JSON(), nullable=False),
        sa.Column("recommendations_json", sa.JSON(), nullable=False),
        sa.Column("asset_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assetx_ai_insight_tenant_target", "assetx_ai_insights", ["tenant_id", "target_type", "target_id", "created_at"])

    # 9. Asset & Security Audit Events (Append-Only)
    op.create_table(
        "assetx_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(48), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=False),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False, server_default="RECORDED"),
        sa.Column("details_redacted_json", sa.JSON(), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assetx_audit_tenant_ts", "assetx_audit_events", ["tenant_id", "event_type", "created_at"])

    # PG16 FORCE RLS + HQ Read-Only Supervisory Scope + Append-Only Triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_assetx_prevent_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_assetx_prevent_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_assetx_prevent_mutation();")

    op.drop_table("assetx_audit_events")
    op.drop_table("assetx_ai_insights")
    op.drop_table("assetx_inventory_counts")
    op.drop_table("assetx_disposals")
    op.drop_table("assetx_transfers")
    op.drop_table("assetx_depreciation_entries")
    op.drop_table("assetx_depreciation_runs")
    op.drop_table("assetx_asset_assignments")
    op.drop_table("assetx_assets")
