"""Initialize EAOP SupplyChainX (`eaop_supplychainx`) 11-table schema with PG16 FORCE RLS & Append-Only triggers.

Revision ID: 0001_init_supplychainx
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_supplychainx"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "scx_suppliers",
    "scx_purchase_orders",
    "scx_purchase_order_lines",
    "scx_receipts",
    "scx_receipt_lines",
    "scx_warehouses",
    "scx_inventory_balances",
    "scx_inventory_ledger",
    "scx_inventory_alerts",
    "scx_risk_assessments",
    "scx_audit_events",
)

APPEND_ONLY_TABLES = (
    "scx_inventory_ledger",
    "scx_audit_events",
)


def upgrade() -> None:
    # 1. Suppliers
    op.create_table(
        "scx_suppliers",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("supplier_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("category", sa.String(64), nullable=False, server_default="GENERAL"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("qualification_score", sa.Numeric(5, 2), nullable=False, server_default="80.00"),
        sa.Column("risk_tier", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("country_code", sa.String(8), nullable=False, server_default="CN"),
        sa.Column("default_currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("contact_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("contact_email", sa.String(160), nullable=False, server_default=""),
        sa.Column("contact_phone", sa.String(64), nullable=False, server_default=""),
        sa.Column("bank_account", sa.String(128), nullable=False, server_default=""),
        sa.Column("blacklist_reason", sa.String(512), nullable=True),
        sa.Column("blacklisted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "supplier_code", name="uq_scx_supplier_tenant_code"),
    )
    op.create_index("ix_scx_supplier_tenant_status", "scx_suppliers", ["tenant_id", "status", "risk_tier"])

    # 2. Purchase Orders & Lines
    op.create_table(
        "scx_purchase_orders",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("po_number", sa.String(64), nullable=False),
        sa.Column(
            "supplier_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("scx_suppliers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("subtotal_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("tax_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("total_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_payload_hash", sa.String(64), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(512), nullable=True),
        sa.Column("expected_delivery_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "po_number", name="uq_scx_po_tenant_number"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_scx_po_tenant_idemp"),
    )
    op.create_index("ix_scx_po_tenant_status", "scx_purchase_orders", ["tenant_id", "status", "currency"])
    op.create_index("ix_scx_po_tenant_supplier", "scx_purchase_orders", ["tenant_id", "supplier_id", "created_at"])

    op.create_table(
        "scx_purchase_order_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "po_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("scx_purchase_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("item_name", sa.String(160), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("ordered_qty", sa.Numeric(18, 6), nullable=False),
        sa.Column("received_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("unit_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("tax_rate", sa.Numeric(8, 6), nullable=False, server_default="0.000000"),
        sa.Column("line_subtotal", sa.Numeric(18, 6), nullable=False),
        sa.Column("line_tax", sa.Numeric(18, 6), nullable=False),
        sa.Column("line_total", sa.Numeric(18, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("po_id", "line_no", name="uq_scx_po_line_no"),
    )
    op.create_index("ix_scx_po_line_tenant_po", "scx_purchase_order_lines", ["tenant_id", "po_id", "sku_code"])

    # 3. Receipts & 3-Way Match Lines
    op.create_table(
        "scx_receipts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("receipt_number", sa.String(64), nullable=False),
        sa.Column(
            "po_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("scx_purchase_orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("warehouse_code", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("invoice_number", sa.String(64), nullable=False),
        sa.Column("invoice_amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("receipt_subtotal", sa.Numeric(18, 6), nullable=False),
        sa.Column("receipt_tax", sa.Numeric(18, 6), nullable=False),
        sa.Column("receipt_total", sa.Numeric(18, 6), nullable=False),
        sa.Column("match_status", sa.String(32), nullable=False),
        sa.Column("variance_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("match_details_json", sa.JSON(), nullable=False),
        sa.Column("received_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "receipt_number", name="uq_scx_receipt_tenant_num"),
    )
    op.create_index("ix_scx_receipt_tenant_po", "scx_receipts", ["tenant_id", "po_id", "match_status"])

    op.create_table(
        "scx_receipt_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "receipt_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("scx_receipts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "po_line_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("scx_purchase_order_lines.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("received_qty", sa.Numeric(18, 6), nullable=False),
        sa.Column("unit_price", sa.Numeric(18, 6), nullable=False),
        sa.Column("tax_rate", sa.Numeric(8, 6), nullable=False, server_default="0.000000"),
        sa.Column("line_total", sa.Numeric(18, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_scx_receipt_line_tenant", "scx_receipt_lines", ["tenant_id", "receipt_id", "po_line_id"])

    # 4. Warehouses, Inventory Balances, Append-Only Ledger & Alerts
    op.create_table(
        "scx_warehouses",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("warehouse_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("region", sa.String(64), nullable=False, server_default="CN-EAST"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "warehouse_code", name="uq_scx_wh_tenant_code"),
    )
    op.create_index("ix_scx_wh_tenant_status", "scx_warehouses", ["tenant_id", "status"])

    op.create_table(
        "scx_inventory_balances",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("warehouse_code", sa.String(64), nullable=False),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("item_name", sa.String(160), nullable=False, server_default=""),
        sa.Column("on_hand_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("reserved_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("safety_stock_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("reorder_point_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_movement_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "warehouse_code", "sku_code", name="uq_scx_inv_bal_tenant_wh_sku"),
    )
    op.create_index("ix_scx_inv_bal_tenant_sku", "scx_inventory_balances", ["tenant_id", "sku_code", "warehouse_code"])

    op.create_table(
        "scx_inventory_ledger",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("warehouse_code", sa.String(64), nullable=False),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("movement_type", sa.String(32), nullable=False),
        sa.Column("qty_delta", sa.Numeric(18, 6), nullable=False),
        sa.Column("balance_after", sa.Numeric(18, 6), nullable=False),
        sa.Column("reference_type", sa.String(32), nullable=False, server_default="MANUAL"),
        sa.Column("reference_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_scx_inv_ledger_tenant_wh_sku_ts",
        "scx_inventory_ledger",
        ["tenant_id", "warehouse_code", "sku_code", "created_at"],
    )

    op.create_table(
        "scx_inventory_alerts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("warehouse_code", sa.String(64), nullable=False),
        sa.Column("sku_code", sa.String(64), nullable=False),
        sa.Column("alert_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("current_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("threshold_qty", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("days_since_movement", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="OPEN"),
        sa.Column("message", sa.String(512), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_scx_alert_tenant_status", "scx_inventory_alerts", ["tenant_id", "status", "alert_type"])
    op.create_index("ix_scx_alert_tenant_wh_sku", "scx_inventory_alerts", ["tenant_id", "warehouse_code", "sku_code"])

    # 5. Risk Assessments & Append-Only Audit Events
    op.create_table(
        "scx_risk_assessments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("event_category", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("risk_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("source_mode", sa.String(32), nullable=False),
        sa.Column("model_used", sa.String(128), nullable=False, server_default="deterministic-rules-v1"),
        sa.Column("redacted_prompt_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("attribution_summary", sa.Text(), nullable=False),
        sa.Column("recommendations_json", sa.JSON(), nullable=False),
        sa.Column("metrics_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_scx_risk_tenant_target",
        "scx_risk_assessments",
        ["tenant_id", "target_type", "target_id", "created_at"],
    )

    op.create_table(
        "scx_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(48), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=False),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(24), nullable=False, server_default="RECORDED"),
        sa.Column("details_redacted_json", sa.JSON(), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_scx_audit_tenant_ts", "scx_audit_events", ["tenant_id", "event_type", "created_at"])

    # PG16 FORCE RLS + HQ Read-Only Supervisory Scope + Append-Only Triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_scx_prevent_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_scx_prevent_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_scx_prevent_mutation();")

    op.drop_table("scx_audit_events")
    op.drop_table("scx_risk_assessments")
    op.drop_table("scx_inventory_alerts")
    op.drop_table("scx_inventory_ledger")
    op.drop_table("scx_inventory_balances")
    op.drop_table("scx_warehouses")
    op.drop_table("scx_receipt_lines")
    op.drop_table("scx_receipts")
    op.drop_table("scx_purchase_order_lines")
    op.drop_table("scx_purchase_orders")
    op.drop_table("scx_suppliers")
