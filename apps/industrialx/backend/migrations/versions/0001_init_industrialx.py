"""Initialize EAOP IndustrialX (`eaop_industrialx`) 9-table schema with PG16 FORCE RLS & Append-Only triggers.

Revision ID: 0001_init_industrialx
Revises:
Create Date: 2026-12-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_industrialx"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "indx_production_lines",
    "indx_equipment_assets",
    "indx_telemetry_rules",
    "indx_telemetry_records",
    "indx_anomaly_alerts",
    "indx_work_orders",
    "indx_work_order_spare_parts",
    "indx_ai_diagnostics",
    "indx_work_order_audit_events",
)

APPEND_ONLY_TABLES = (
    "indx_telemetry_records",
    "indx_work_order_audit_events",
)


def upgrade() -> None:
    # 1. Production Lines
    op.create_table(
        "indx_production_lines",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("line_code", sa.String(64), nullable=False),
        sa.Column("line_name", sa.String(160), nullable=False),
        sa.Column("plant_code", sa.String(64), nullable=False, server_default="PLANT-01"),
        sa.Column("status", sa.String(24), nullable=False, server_default="RUNNING"),
        sa.Column("oee_target_pct", sa.Numeric(5, 2), nullable=False, server_default="85.00"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "line_code", name="uq_indx_line_tenant_code"),
    )
    op.create_index("ix_indx_line_tenant_status", "indx_production_lines", ["tenant_id", "status"])

    # 2. Equipment Assets
    op.create_table(
        "indx_equipment_assets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "line_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_production_lines.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("equipment_code", sa.String(64), nullable=False),
        sa.Column("equipment_name", sa.String(160), nullable=False),
        sa.Column("asset_type", sa.String(48), nullable=False, server_default="CNC_MACHINE"),
        sa.Column("manufacturer", sa.String(120), nullable=False, server_default=""),
        sa.Column("serial_number", sa.String(120), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="RUNNING"),
        sa.Column("health_score", sa.Numeric(5, 2), nullable=False, server_default="100.00"),
        sa.Column("decommission_reason", sa.String(512), nullable=True),
        sa.Column("decommissioned_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("decommissioned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("operator_email", sa.String(160), nullable=False, server_default=""),
        sa.Column("operator_phone", sa.String(64), nullable=False, server_default=""),
        sa.Column("plc_credentials_ref", sa.String(160), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "equipment_code", name="uq_indx_equip_tenant_code"),
    )
    op.create_index("ix_indx_equip_tenant_status", "indx_equipment_assets", ["tenant_id", "status", "line_id"])

    # 3. Telemetry Rules
    op.create_table(
        "indx_telemetry_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("rule_name", sa.String(160), nullable=False),
        sa.Column("metric_type", sa.String(32), nullable=False),
        sa.Column(
            "equipment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_equipment_assets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("asset_type", sa.String(48), nullable=True),
        sa.Column("comparison_op", sa.String(8), nullable=False, server_default="GT"),
        sa.Column("warning_threshold", sa.Numeric(18, 6), nullable=True),
        sa.Column("critical_threshold", sa.Numeric(18, 6), nullable=True),
        sa.Column("drift_pct_threshold", sa.Numeric(10, 4), nullable=True),
        sa.Column("severity", sa.String(16), nullable=False, server_default="HIGH"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "rule_code", "version", name="uq_indx_rule_tenant_code_ver"),
    )
    op.create_index(
        "ix_indx_rule_tenant_metric_active", "indx_telemetry_rules", ["tenant_id", "metric_type", "is_active"]
    )

    # 4. Telemetry Records (Append-Only)
    op.create_table(
        "indx_telemetry_records",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "equipment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_equipment_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("equipment_code", sa.String(64), nullable=False),
        sa.Column("metric_type", sa.String(32), nullable=False),
        sa.Column("metric_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("unit", sa.String(24), nullable=False, server_default=""),
        sa.Column("baseline_value", sa.Numeric(18, 6), nullable=True),
        sa.Column("drift_pct", sa.Numeric(10, 4), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("anomaly_detected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("evaluation_status", sa.String(24), nullable=False, server_default="NORMAL"),
        sa.Column("triggered_rules_json", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_indx_telemetry_tenant_idem"),
    )
    op.create_index(
        "ix_indx_telemetry_tenant_equip_ts",
        "indx_telemetry_records",
        ["tenant_id", "equipment_id", "metric_type", "recorded_at"],
    )

    # 5. Anomaly Alerts
    op.create_table(
        "indx_anomaly_alerts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("alert_number", sa.String(64), nullable=False),
        sa.Column(
            "equipment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_equipment_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("equipment_code", sa.String(64), nullable=False),
        sa.Column(
            "telemetry_record_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_telemetry_records.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "rule_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_telemetry_rules.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("metric_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="HIGH"),
        sa.Column("status", sa.String(24), nullable=False, server_default="OPEN"),
        sa.Column("summary", sa.String(512), nullable=False),
        sa.Column("measured_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("threshold_value", sa.Numeric(18, 6), nullable=True),
        sa.Column("acknowledged_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "alert_number", name="uq_indx_alert_tenant_num"),
    )
    op.create_index("ix_indx_alert_tenant_status_sev", "indx_anomaly_alerts", ["tenant_id", "status", "severity"])

    # 6. Maintenance Work Orders
    op.create_table(
        "indx_work_orders",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("work_order_number", sa.String(64), nullable=False),
        sa.Column(
            "equipment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_equipment_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("equipment_code", sa.String(64), nullable=False),
        sa.Column(
            "alert_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_anomaly_alerts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("maintenance_type", sa.String(32), nullable=False, server_default="PREDICTIVE"),
        sa.Column("priority", sa.String(16), nullable=False, server_default="MEDIUM"),
        sa.Column("requires_line_stoppage", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("requires_group_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("estimated_cost", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("estimated_currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("submitted_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_snapshot_sha256", sa.String(64), nullable=True),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_decision_notes", sa.String(512), nullable=False, server_default=""),
        sa.Column("completion_receipt_ref", sa.String(128), nullable=True),
        sa.Column("completion_receipt_sha256", sa.String(64), nullable=True),
        sa.Column("completion_receipt_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("completion_verified_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("completion_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closure_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "work_order_number", name="uq_indx_wo_tenant_num"),
    )
    op.create_index("ix_indx_wo_tenant_status_prio", "indx_work_orders", ["tenant_id", "status", "priority"])

    # 7. Work Order Spare Parts (Multi-Currency Decimal(18,6))
    op.create_table(
        "indx_work_order_spare_parts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "work_order_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("indx_work_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("part_code", sa.String(64), nullable=False),
        sa.Column("part_name", sa.String(160), nullable=False),
        sa.Column("cost_category", sa.String(32), nullable=False, server_default="SPARE_PART"),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("unit_cost", sa.Numeric(18, 6), nullable=False),
        sa.Column("line_total", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_indx_wo_part_tenant_wo", "indx_work_order_spare_parts", ["tenant_id", "work_order_id", "currency"]
    )

    # 8. AI Diagnostics
    op.create_table(
        "indx_ai_diagnostics",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("diagnostic_type", sa.String(48), nullable=False, server_default="ROOT_CAUSE_ANALYSIS"),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("confidence_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("root_cause_category", sa.String(48), nullable=False),
        sa.Column("source_mode", sa.String(32), nullable=False),
        sa.Column("model_used", sa.String(128), nullable=False, server_default="deterministic-indx-rules-v1"),
        sa.Column("redacted_prompt_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("diagnostic_summary", sa.Text(), nullable=False),
        sa.Column("root_cause_report_json", sa.JSON(), nullable=False),
        sa.Column("recommendations_json", sa.JSON(), nullable=False),
        sa.Column("telemetry_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_indx_ai_diag_tenant_target",
        "indx_ai_diagnostics",
        ["tenant_id", "target_type", "target_id", "created_at"],
    )

    # 9. Work Order & Security Audit Events (Append-Only)
    op.create_table(
        "indx_work_order_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(48), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=False),
        sa.Column("work_order_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(24), nullable=False, server_default="RECORDED"),
        sa.Column("details_redacted_json", sa.JSON(), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_indx_audit_tenant_ts", "indx_work_order_audit_events", ["tenant_id", "event_type", "created_at"]
    )

    # PG16 FORCE RLS + HQ Read-Only Supervisory Scope + Append-Only Triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_indx_prevent_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_indx_prevent_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_indx_prevent_mutation();")

    op.drop_table("indx_work_order_audit_events")
    op.drop_table("indx_ai_diagnostics")
    op.drop_table("indx_work_order_spare_parts")
    op.drop_table("indx_work_orders")
    op.drop_table("indx_anomaly_alerts")
    op.drop_table("indx_telemetry_records")
    op.drop_table("indx_telemetry_rules")
    op.drop_table("indx_equipment_assets")
    op.drop_table("indx_production_lines")
