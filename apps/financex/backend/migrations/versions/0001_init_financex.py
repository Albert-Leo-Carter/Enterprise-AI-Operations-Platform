"""Initialize EAOP FinanceX (`eaop_financex`) 10-table schema with PG16 FORCE RLS & Append-Only triggers.

Revision ID: 0001_init_financex
Revises:
Create Date: 2026-12-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_financex"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "finx_credit_limits",
    "finx_credit_limit_ledger",
    "finx_credit_drawdowns",
    "finx_risk_rules",
    "finx_blacklist_entries",
    "finx_transaction_evaluations",
    "finx_risk_alerts",
    "finx_risk_cases",
    "finx_ai_assessments",
    "finx_audit_events",
)

APPEND_ONLY_TABLES = (
    "finx_credit_limit_ledger",
    "finx_audit_events",
)


def upgrade() -> None:
    # 1. Credit Limits
    op.create_table(
        "finx_credit_limits",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("customer_code", sa.String(64), nullable=False),
        sa.Column("customer_name", sa.String(160), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("credit_limit", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("utilized_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("reserved_amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("risk_rating", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("freeze_reason", sa.String(512), nullable=True),
        sa.Column("frozen_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unfreeze_requested_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_snapshot_sha256", sa.String(64), nullable=True),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("contact_email", sa.String(160), nullable=False, server_default=""),
        sa.Column("contact_phone", sa.String(64), nullable=False, server_default=""),
        sa.Column("bank_account", sa.String(128), nullable=False, server_default=""),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "customer_code", "currency", name="uq_finx_credit_tenant_cust_ccy"),
    )
    op.create_index("ix_finx_credit_tenant_status", "finx_credit_limits", ["tenant_id", "status", "currency"])

    # 2. Credit Limit Ledger (Append-Only)
    op.create_table(
        "finx_credit_limit_ledger",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "credit_limit_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("finx_credit_limits.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("customer_code", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("movement_type", sa.String(32), nullable=False),
        sa.Column("amount_delta", sa.Numeric(18, 6), nullable=False),
        sa.Column("utilized_after", sa.Numeric(18, 6), nullable=False),
        sa.Column("reserved_after", sa.Numeric(18, 6), nullable=False),
        sa.Column("available_after", sa.Numeric(18, 6), nullable=False),
        sa.Column("reference_type", sa.String(32), nullable=False, server_default="MANUAL"),
        sa.Column("reference_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_finx_credit_ledger_tenant_cust_ts",
        "finx_credit_limit_ledger",
        ["tenant_id", "customer_code", "currency", "created_at"],
    )

    # 3. Credit Drawdowns
    op.create_table(
        "finx_credit_drawdowns",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("drawdown_number", sa.String(64), nullable=False),
        sa.Column(
            "credit_limit_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("finx_credit_limits.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("customer_code", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_payload_hash", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(256), nullable=False, server_default=""),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "drawdown_number", name="uq_finx_drawdown_tenant_num"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_finx_drawdown_tenant_idemp"),
    )
    op.create_index("ix_finx_drawdown_tenant_limit", "finx_credit_drawdowns", ["tenant_id", "credit_limit_id", "status"])

    # 4. Versioned Risk Rules
    op.create_table(
        "finx_risk_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("rule_type", sa.String(40), nullable=False),
        sa.Column("currency", sa.String(8), nullable=True),
        sa.Column("threshold_amount", sa.Numeric(18, 6), nullable=True),
        sa.Column("window_seconds", sa.Integer(), nullable=True),
        sa.Column("max_count_in_window", sa.Integer(), nullable=True),
        sa.Column("score_weight", sa.Numeric(5, 2), nullable=False, server_default="30.00"),
        sa.Column("action_on_hit", sa.String(24), nullable=False, server_default="MANUAL_REVIEW"),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "rule_code", "version", name="uq_finx_rule_tenant_code_ver"),
    )
    op.create_index("ix_finx_rule_tenant_active", "finx_risk_rules", ["tenant_id", "is_active", "rule_type"])

    # 5. Blacklist Entries
    op.create_table(
        "finx_blacklist_entries",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_value", sa.String(160), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False, server_default=""),
        sa.Column("severity", sa.String(16), nullable=False, server_default="CRITICAL"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "entity_type", "entity_value", name="uq_finx_blacklist_tenant_entity"),
    )
    op.create_index(
        "ix_finx_blacklist_tenant_active", "finx_blacklist_entries", ["tenant_id", "is_active", "entity_type"]
    )

    # 6. Transaction Risk Evaluations
    op.create_table(
        "finx_transaction_evaluations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_payload_hash", sa.String(64), nullable=False),
        sa.Column("transaction_ref", sa.String(64), nullable=False),
        sa.Column("customer_code", sa.String(64), nullable=False),
        sa.Column("counterparty_code", sa.String(64), nullable=False),
        sa.Column("counterparty_country", sa.String(8), nullable=False, server_default="CN"),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False, server_default="WIRE"),
        sa.Column("risk_score", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("matched_rules_json", sa.JSON(), nullable=False),
        sa.Column("credit_limit_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("alert_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("case_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("evaluated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_finx_txn_eval_tenant_idemp"),
    )
    op.create_index(
        "ix_finx_txn_eval_tenant_cust_ts",
        "finx_transaction_evaluations",
        ["tenant_id", "customer_code", "evaluated_at"],
    )

    # 7. Risk Alerts
    op.create_table(
        "finx_risk_alerts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("alert_number", sa.String(64), nullable=False),
        sa.Column("alert_type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="OPEN"),
        sa.Column("transaction_eval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("customer_code", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("message", sa.String(512), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "alert_number", name="uq_finx_alert_tenant_num"),
    )
    op.create_index("ix_finx_alert_tenant_status", "finx_risk_alerts", ["tenant_id", "status", "severity"])

    # 8. Risk Cases
    op.create_table(
        "finx_risk_cases",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("case_number", sa.String(64), nullable=False),
        sa.Column("transaction_eval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("alert_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("customer_code", sa.String(64), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("risk_score", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("severity", sa.String(16), nullable=False, server_default="HIGH"),
        sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
        sa.Column("disposition_action", sa.String(32), nullable=False, server_default="NONE"),
        sa.Column("receipt_type", sa.String(40), nullable=True),
        sa.Column("receipt_reference", sa.String(128), nullable=True),
        sa.Column("receipt_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("receipt_payload_json", sa.JSON(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approval_snapshot_sha256", sa.String(64), nullable=True),
        sa.Column("submitted_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "case_number", name="uq_finx_case_tenant_num"),
    )
    op.create_index("ix_finx_case_tenant_status", "finx_risk_cases", ["tenant_id", "status", "severity"])

    # 9. AI Risk & Compliance Assessments
    op.create_table(
        "finx_ai_assessments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("assessment_type", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("risk_score", sa.Numeric(5, 2), nullable=False),
        sa.Column("compliance_status", sa.String(24), nullable=False),
        sa.Column("source_mode", sa.String(32), nullable=False),
        sa.Column("model_used", sa.String(128), nullable=False, server_default="deterministic-finx-rules-v1"),
        sa.Column("redacted_prompt_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("assessment_summary", sa.Text(), nullable=False),
        sa.Column("compliance_report_json", sa.JSON(), nullable=False),
        sa.Column("recommendations_json", sa.JSON(), nullable=False),
        sa.Column("metrics_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_finx_ai_tenant_target",
        "finx_ai_assessments",
        ["tenant_id", "target_type", "target_id", "created_at"],
    )

    # 10. Audit Events (Append-Only)
    op.create_table(
        "finx_audit_events",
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
    op.create_index("ix_finx_audit_tenant_ts", "finx_audit_events", ["tenant_id", "event_type", "created_at"])

    # PG16 FORCE RLS + HQ Read-Only Supervisory Scope + Append-Only Triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_finx_prevent_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_finx_prevent_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_finx_prevent_mutation();")

    op.drop_table("finx_audit_events")
    op.drop_table("finx_ai_assessments")
    op.drop_table("finx_risk_cases")
    op.drop_table("finx_risk_alerts")
    op.drop_table("finx_transaction_evaluations")
    op.drop_table("finx_blacklist_entries")
    op.drop_table("finx_risk_rules")
    op.drop_table("finx_credit_drawdowns")
    op.drop_table("finx_credit_limit_ledger")
    op.drop_table("finx_credit_limits")
