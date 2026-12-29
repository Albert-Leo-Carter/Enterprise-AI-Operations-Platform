"""Initialize EAOP Data Platform (`eaop_data`) 13-table schema with PG16 FORCE RLS & Append-Only triggers.

Revision ID: 0001_init_data_platform
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_data_platform"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "data_connectors",
    "data_sync_runs",
    "data_assets",
    "data_asset_fields",
    "data_asset_versions",
    "data_classification_policies",
    "data_masking_rules",
    "data_share_policies",
    "data_governance_audit_events",
    "data_quality_rules",
    "data_quality_run_logs",
    "data_lineage_nodes",
    "data_lineage_edges",
)

APPEND_ONLY_TABLES = (
    "data_quality_run_logs",
    "data_governance_audit_events",
)


def upgrade() -> None:
    # 1. Data Integration
    op.create_table(
        "data_connectors",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("connector_type", sa.String(16), nullable=False),
        sa.Column("endpoint_url", sa.String(512), nullable=False),
        sa.Column("sftp_host_key_fingerprint", sa.String(128), nullable=True),
        sa.Column("db_driver", sa.String(32), nullable=True),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("credentials_ciphertext", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "connector_code", name="uq_data_conn_tenant_code"),
    )
    op.create_index("ix_data_conn_tenant_type", "data_connectors", ["tenant_id", "connector_type", "enabled"])

    op.create_table(
        "data_sync_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "connector_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_connectors.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="PENDING"),
        sa.Column("records_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_loaded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checksum_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("http_status_code", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("triggered_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_data_sync_tenant_idemp"),
    )
    op.create_index("ix_data_sync_tenant_conn", "data_sync_runs", ["tenant_id", "connector_id", "created_at"])

    # 2. Unified Metadata
    op.create_table(
        "data_assets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("asset_qualified_name", sa.String(256), nullable=False),
        sa.Column("database_name", sa.String(128), nullable=False),
        sa.Column("schema_name", sa.String(128), nullable=False, server_default="public"),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("asset_type", sa.String(24), nullable=False, server_default="TABLE"),
        sa.Column("domain", sa.String(64), nullable=False, server_default="general"),
        sa.Column("business_owner", sa.String(128), nullable=False),
        sa.Column("pii_level", sa.String(24), nullable=False, server_default="INTERNAL"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags_json", sa.JSON(), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "asset_qualified_name", name="uq_data_asset_tenant_qname"),
    )
    op.create_index("ix_data_asset_tenant_domain", "data_assets", ["tenant_id", "domain", "pii_level"])

    op.create_table(
        "data_asset_fields",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("field_name", sa.String(128), nullable=False),
        sa.Column("data_type", sa.String(64), nullable=False),
        sa.Column("nullable", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_primary_key", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("pii_tag", sa.String(32), nullable=False, server_default="NONE"),
        sa.Column("sensitivity_level", sa.String(24), nullable=False, server_default="INTERNAL"),
        sa.Column("description", sa.String(512), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("asset_id", "field_name", name="uq_data_field_asset_name"),
    )
    op.create_index("ix_data_field_tenant_pii", "data_asset_fields", ["tenant_id", "pii_tag", "sensitivity_level"])

    op.create_table(
        "data_asset_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("change_summary", sa.String(512), nullable=False, server_default=""),
        sa.Column("schema_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("changed_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("asset_id", "version_number", name="uq_data_asset_ver_num"),
    )
    op.create_index("ix_data_asset_ver_tenant", "data_asset_versions", ["tenant_id", "asset_id", "version_number"])

    # 3. Data Governance
    op.create_table(
        "data_classification_policies",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("policy_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("field_pattern", sa.String(256), nullable=False),
        sa.Column("sensitivity_level", sa.String(24), nullable=False),
        sa.Column("pii_tag", sa.String(32), nullable=False, server_default="NONE"),
        sa.Column("default_masking_strategy", sa.String(24), nullable=False, server_default="REDACT_PII"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "policy_code", name="uq_data_cls_tenant_code"),
    )
    op.create_index("ix_data_cls_tenant_level", "data_classification_policies", ["tenant_id", "sensitivity_level", "enabled"])

    op.create_table(
        "data_masking_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("target_field", sa.String(128), nullable=False),
        sa.Column("strategy", sa.String(24), nullable=False),
        sa.Column("exempt_roles_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "rule_code", name="uq_data_mask_tenant_code"),
    )
    op.create_index("ix_data_mask_tenant_field", "data_masking_rules", ["tenant_id", "target_field", "enabled"])

    op.create_table(
        "data_share_policies",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("policy_code", sa.String(64), nullable=False),
        sa.Column("asset_qualified_name", sa.String(256), nullable=False),
        sa.Column("target_tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("allowed_fields_json", sa.JSON(), nullable=False),
        sa.Column("require_masking", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("purpose", sa.String(256), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "policy_code", name="uq_data_share_tenant_code"),
    )
    op.create_index("ix_data_share_tenant_target", "data_share_policies", ["tenant_id", "target_tenant_id", "asset_qualified_name"])

    op.create_table(
        "data_governance_audit_events",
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
    op.create_index("ix_data_gov_audit_tenant_ts", "data_governance_audit_events", ["tenant_id", "event_type", "created_at"])

    # 4. Data Quality
    op.create_table(
        "data_quality_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("asset_qualified_name", sa.String(256), nullable=False),
        sa.Column("field_name", sa.String(128), nullable=False),
        sa.Column("rule_type", sa.String(32), nullable=False),
        sa.Column("params_json", sa.JSON(), nullable=False),
        sa.Column("threshold", sa.Numeric(18, 6), nullable=False, server_default="1.000000"),
        sa.Column("severity", sa.String(16), nullable=False, server_default="ERROR"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "rule_code", name="uq_data_qr_tenant_code"),
    )
    op.create_index("ix_data_qr_tenant_asset", "data_quality_rules", ["tenant_id", "asset_qualified_name", "enabled"])

    op.create_table(
        "data_quality_run_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("asset_qualified_name", sa.String(256), nullable=False),
        sa.Column("engine_name", sa.String(32), nullable=False, server_default="duckdb"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rules_evaluated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rules_passed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("overall_score", sa.Numeric(18, 6), nullable=False, server_default="0.000000"),
        sa.Column("status", sa.String(24), nullable=False, server_default="PASSED"),
        sa.Column("rule_results_json", sa.JSON(), nullable=False),
        sa.Column("triggered_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_data_qrun_tenant_asset_ts", "data_quality_run_logs", ["tenant_id", "asset_qualified_name", "created_at"])

    # 5. Data Lineage
    op.create_table(
        "data_lineage_nodes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("node_key", sa.String(384), nullable=False),
        sa.Column("node_type", sa.String(16), nullable=False),
        sa.Column("asset_qualified_name", sa.String(256), nullable=False),
        sa.Column("field_name", sa.String(128), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "node_key", name="uq_data_lin_node_tenant_key"),
    )
    op.create_index("ix_data_lin_node_tenant_type", "data_lineage_nodes", ["tenant_id", "node_type", "asset_qualified_name"])

    op.create_table(
        "data_lineage_edges",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "upstream_node_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_lineage_nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "downstream_node_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("data_lineage_nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("transformation_type", sa.String(32), nullable=False, server_default="DIRECT"),
        sa.Column("transformation_expr", sa.String(512), nullable=False, server_default=""),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "upstream_node_id", "downstream_node_id", name="uq_data_lin_edge_pair"),
    )
    op.create_index("ix_data_lin_edge_up", "data_lineage_edges", ["tenant_id", "upstream_node_id"])
    op.create_index("ix_data_lin_edge_down", "data_lineage_edges", ["tenant_id", "downstream_node_id"])

    # PG16 FORCE RLS + HQ Read-Only Supervisory Scope + Append-Only Triggers
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_data_prevent_audit_mutation()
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
                FOR EACH ROW EXECUTE FUNCTION eaop_data_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_data_prevent_audit_mutation();")

    op.drop_table("data_lineage_edges")
    op.drop_table("data_lineage_nodes")
    op.drop_table("data_quality_run_logs")
    op.drop_table("data_quality_rules")
    op.drop_table("data_governance_audit_events")
    op.drop_table("data_share_policies")
    op.drop_table("data_masking_rules")
    op.drop_table("data_classification_policies")
    op.drop_table("data_asset_versions")
    op.drop_table("data_asset_fields")
    op.drop_table("data_assets")
    op.drop_table("data_sync_runs")
    op.drop_table("data_connectors")
