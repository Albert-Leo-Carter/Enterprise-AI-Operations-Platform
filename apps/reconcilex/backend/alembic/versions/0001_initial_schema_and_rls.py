"""Frozen initial ReconcileX V1.0 schema (20 tables) with PostgreSQL RLS & append-only protection.

Resolves H3 (append-only protection + owner/app separation), H4 (explicit frozen DDL, no create_all),
and M7 (import_row_errors table for rejected rows).

Revision ID: 0001_initial_schema_and_rls
Revises:
Create Date: 2026-12-19 19:40:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema_and_rls"
down_revision = None
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
INET_TYPE = sa.String(45).with_variant(postgresql.INET(), "postgresql")
MONEY_TYPE = sa.Numeric(18, 4)

TENANT_SCOPED_TABLES: tuple[str, ...] = (
    "users",
    "user_roles",
    "data_sources",
    "field_mapping_templates",
    "import_batches",
    "import_row_errors",
    "standardized_transactions",
    "reconciliation_rules",
    "reconciliation_jobs",
    "reconciliation_matches",
    "reconciliation_match_items",
    "reconciliation_exceptions",
    "ai_analysis_runs",
    "exception_resolutions",
    "approval_records",
    "reverification_runs",
    "audit_logs",
    "task_checkpoints",
)

APPEND_ONLY_TABLES: tuple[str, ...] = (
    "audit_logs",
    "approval_records",
    "standardized_transactions",
    "import_row_errors",
)


def upgrade() -> None:
    # 1. tenants (platform table)
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ACTIVE"),
        sa.Column("approval_policy", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # 2. roles (platform table)
    op.create_table(
        "roles",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("code", sa.String(50), nullable=False, unique=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("permissions", JSON_TYPE, nullable=False),
    )

    # 3. users
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "email", name="uq_users_tenant_email"),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])

    # 4. user_roles
    op.create_table(
        "user_roles",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey("roles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope_filter", JSON_TYPE, nullable=True),
        sa.UniqueConstraint("tenant_id", "user_id", "role_id", name="uq_user_roles_binding"),
    )
    op.create_index("ix_user_roles_tenant_id", "user_roles", ["tenant_id"])

    # 5. data_sources
    op.create_table(
        "data_sources",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("system_type", sa.String(20), nullable=False),
        sa.Column("ingest_mode", sa.String(20), nullable=False, server_default="FILE"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Shanghai"),
        sa.Column("default_currency", sa.String(3), nullable=False, server_default="CNY"),
        sa.Column("connection_config_enc", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "code", name="uq_data_sources_tenant_code"),
    )
    op.create_index("ix_data_sources_tenant_id", "data_sources", ["tenant_id"])

    # 6. field_mapping_templates
    op.create_table(
        "field_mapping_templates",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("file_format", sa.String(20), nullable=False),
        sa.Column("header_row_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("column_mappings", JSON_TYPE, nullable=False),
        sa.Column("status_mappings", JSON_TYPE, nullable=False),
        sa.Column("sign_rules", JSON_TYPE, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_field_mapping_templates_tenant_id", "field_mapping_templates", ["tenant_id"])

    # 7. import_batches
    op.create_table(
        "import_batches",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("mapping_template_id", sa.Uuid(), sa.ForeignKey("field_mapping_templates.id"), nullable=True),
        sa.Column("mapping_snapshot", JSON_TYPE, nullable=False),
        sa.Column("business_date_start", sa.Date(), nullable=False),
        sa.Column("business_date_end", sa.Date(), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_storage_path", sa.String(512), nullable=False),
        sa.Column("parquet_path", sa.String(512), nullable=True),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="UPLOADED"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("error_summary", JSON_TYPE, nullable=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_import_batches_idempotency"),
    )
    op.create_index("ix_import_batches_tenant_id", "import_batches", ["tenant_id"])
    op.create_index("ix_import_batches_sha256", "import_batches", ["tenant_id", "data_source_id", "file_sha256"])

    # 8. import_row_errors (M7 append-only)
    op.create_table(
        "import_row_errors",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), sa.ForeignKey("import_batches.id"), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("raw_payload", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_import_row_errors_tenant_id", "import_row_errors", ["tenant_id"])
    op.create_index("ix_import_row_errors_batch", "import_row_errors", ["tenant_id", "batch_id", "row_number"])

    # 9. standardized_transactions (append-only)
    op.create_table(
        "standardized_transactions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), sa.ForeignKey("import_batches.id"), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("system_type", sa.String(20), nullable=False),
        sa.Column("business_key", sa.String(128), nullable=False),
        sa.Column("parent_business_key", sa.String(128), nullable=True),
        sa.Column("external_ref_key", sa.String(128), nullable=True),
        sa.Column("trans_type", sa.String(24), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="CNY"),
        sa.Column("gross_amount", MONEY_TYPE, nullable=False),
        sa.Column("fee_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("net_amount", MONEY_TYPE, nullable=False),
        sa.Column("standard_status", sa.String(32), nullable=False),
        sa.Column("raw_status", sa.String(64), nullable=False),
        sa.Column("biz_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("biz_date", sa.Date(), nullable=False),
        sa.Column("counterparty_id", sa.String(128), nullable=True),
        sa.Column("dedup_hash", sa.String(64), nullable=False),
        sa.Column("duplicate_flag", sa.String(24), nullable=False, server_default="NONE"),
        sa.Column("raw_row_number", sa.Integer(), nullable=False),
        sa.Column("raw_payload", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_standardized_transactions_tenant_id", "standardized_transactions", ["tenant_id"])
    op.create_index("ix_std_tx_batch", "standardized_transactions", ["tenant_id", "batch_id", "system_type"])
    op.create_index("ix_std_tx_bkey", "standardized_transactions", ["tenant_id", "business_key"])
    op.create_index("ix_std_tx_pbkey", "standardized_transactions", ["tenant_id", "parent_business_key"])
    op.create_index("ix_std_tx_extkey", "standardized_transactions", ["tenant_id", "external_ref_key"])
    op.create_index("ix_std_tx_dedup", "standardized_transactions", ["tenant_id", "data_source_id", "dedup_hash"])

    # 10. reconciliation_rules
    op.create_table(
        "reconciliation_rules",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("recon_scope", sa.String(32), nullable=False),
        sa.Column("left_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("right_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("third_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=True),
        sa.Column("amount_field", sa.String(32), nullable=False, server_default="gross_amount"),
        sa.Column("amount_tolerance", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("enable_1_to_n", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("enable_n_to_1", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("enable_subset_match", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cross_period_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("match_key_config", JSON_TYPE, nullable=False),
        sa.Column("status_compatibility_matrix", JSON_TYPE, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_reconciliation_rules_tenant_id", "reconciliation_rules", ["tenant_id"])

    # 11. reconciliation_jobs
    op.create_table(
        "reconciliation_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.Uuid(), sa.ForeignKey("reconciliation_rules.id"), nullable=False),
        sa.Column("rule_snapshot", JSON_TYPE, nullable=False),
        sa.Column("input_batch_ids", JSON_TYPE, nullable=False),
        sa.Column("biz_date_start", sa.Date(), nullable=False),
        sa.Column("biz_date_end", sa.Date(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("current_stage", sa.String(32), nullable=False, server_default="INIT"),
        sa.Column("left_total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("right_total_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("left_total_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("right_total_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("matched_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("exception_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unresolved_exception_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_diff_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_recon_jobs_idempotency"),
    )
    op.create_index("ix_reconciliation_jobs_tenant_id", "reconciliation_jobs", ["tenant_id"])

    # 12. reconciliation_matches
    op.create_table(
        "reconciliation_matches",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("match_relation", sa.String(24), nullable=False),
        sa.Column("match_stage", sa.String(24), nullable=False),
        sa.Column("match_status", sa.String(32), nullable=False),
        sa.Column("match_key_value", sa.String(128), nullable=False),
        sa.Column("left_amount", MONEY_TYPE, nullable=False),
        sa.Column("right_amount", MONEY_TYPE, nullable=False),
        sa.Column("diff_amount", MONEY_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_reconciliation_matches_tenant_id", "reconciliation_matches", ["tenant_id"])
    op.create_index("ix_recon_matches_job_status", "reconciliation_matches", ["tenant_id", "job_id", "match_status"])

    # 13. reconciliation_match_items
    op.create_table(
        "reconciliation_match_items",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("match_id", sa.Uuid(), sa.ForeignKey("reconciliation_matches.id"), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), sa.ForeignKey("standardized_transactions.id"), nullable=False),
        sa.Column("side", sa.String(16), nullable=False),
        sa.Column("allocated_amount", MONEY_TYPE, nullable=False),
        sa.UniqueConstraint("tenant_id", "job_id", "transaction_id", "side", name="uq_match_items_tx_once"),
    )
    op.create_index("ix_reconciliation_match_items_tenant_id", "reconciliation_match_items", ["tenant_id"])

    # 14. reconciliation_exceptions
    op.create_table(
        "reconciliation_exceptions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("match_id", sa.Uuid(), sa.ForeignKey("reconciliation_matches.id"), nullable=True),
        sa.Column("exception_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("primary_business_key", sa.String(128), nullable=False),
        sa.Column("related_tx_ids", JSON_TYPE, nullable=False),
        sa.Column("expected_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("actual_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("diff_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("diff_detail", JSON_TYPE, nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="OPEN"),
        sa.Column("assigned_to", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_reconciliation_exceptions_tenant_id", "reconciliation_exceptions", ["tenant_id"])
    op.create_index(
        "ix_recon_exc_filter", "reconciliation_exceptions", ["tenant_id", "job_id", "status", "exception_type"]
    )

    # 15. ai_analysis_runs
    op.create_table(
        "ai_analysis_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("exception_id", sa.Uuid(), sa.ForeignKey("reconciliation_exceptions.id"), nullable=False),
        sa.Column("langgraph_thread_id", sa.String(160), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="RUNNING"),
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
    op.create_index("ix_ai_analysis_runs_tenant_id", "ai_analysis_runs", ["tenant_id"])

    # 16. exception_resolutions
    op.create_table(
        "exception_resolutions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("exception_id", sa.Uuid(), sa.ForeignKey("reconciliation_exceptions.id"), nullable=False),
        sa.Column("ai_analysis_id", sa.Uuid(), sa.ForeignKey("ai_analysis_runs.id"), nullable=True),
        sa.Column("action_type", sa.String(32), nullable=False),
        sa.Column("adjustment_amount", MONEY_TYPE, nullable=False, server_default="0.0000"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("attachments", JSON_TYPE, nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("required_approval_levels", sa.Integer(), nullable=False),
        sa.Column("current_approval_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING_APPROVAL"),
        sa.Column("proposer_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_exception_resolutions_tenant_id", "exception_resolutions", ["tenant_id"])

    # 17. approval_records (append-only)
    op.create_table(
        "approval_records",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("resolution_id", sa.Uuid(), sa.ForeignKey("exception_resolutions.id"), nullable=False),
        sa.Column("approval_level", sa.Integer(), nullable=False),
        sa.Column("approver_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "resolution_id", "approval_level", name="uq_approval_level_once"),
        sa.UniqueConstraint("tenant_id", "resolution_id", "approver_id", name="uq_approval_distinct_approver"),
    )
    op.create_index("ix_approval_records_tenant_id", "approval_records", ["tenant_id"])

    # 18. reverification_runs
    op.create_table(
        "reverification_runs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("reconciliation_jobs.id"), nullable=False),
        sa.Column("exception_id", sa.Uuid(), sa.ForeignKey("reconciliation_exceptions.id"), nullable=True),
        sa.Column("resolution_id", sa.Uuid(), sa.ForeignKey("exception_resolutions.id"), nullable=True),
        sa.Column("before_diff_amount", MONEY_TYPE, nullable=False),
        sa.Column("after_diff_amount", MONEY_TYPE, nullable=False),
        sa.Column("verify_result", sa.String(16), nullable=False),
        sa.Column("verify_detail", JSON_TYPE, nullable=False),
        sa.Column("triggered_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_reverification_runs_tenant_id", "reverification_runs", ["tenant_id"])

    # 19. audit_logs (append-only)
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("resource_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=True),
        sa.Column("before_state", JSON_TYPE, nullable=True),
        sa.Column("after_state", JSON_TYPE, nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("client_ip", INET_TYPE, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_audit_logs_tenant_id", "audit_logs", ["tenant_id"])
    op.create_index("ix_audit_logs_tenant_created", "audit_logs", ["tenant_id", "created_at"])

    # 20. task_checkpoints
    op.create_table(
        "task_checkpoints",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("task_type", sa.String(32), nullable=False),
        sa.Column("business_id", sa.Uuid(), nullable=False),
        sa.Column("celery_task_id", sa.String(128), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("stage_status", sa.String(24), nullable=False),
        sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("checkpoint_payload", JSON_TYPE, nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_task_checkpoints_tenant_id", "task_checkpoints", ["tenant_id"])
    op.create_index("ix_task_checkpoints_biz", "task_checkpoints", ["tenant_id", "task_type", "business_id"])

    # PostgreSQL-specific hardening: partial unique index, FORCE RLS, and append-only triggers/revokes
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_import_batches_active_file_sha256
                ON import_batches (tenant_id, data_source_id, file_sha256)
                WHERE status <> 'SUPERSEDED';
                """
            )
        )

        for table_name in TENANT_SCOPED_TABLES:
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

        # H3: Append-only protection trigger + privilege revoke from runtime app role
        op.execute(
            sa.text(
                """
                CREATE OR REPLACE FUNCTION prevent_append_only_mutation()
                RETURNS TRIGGER AS $$
                BEGIN
                    RAISE EXCEPTION 'Table % is append-only; % is forbidden', TG_TABLE_NAME, TG_OP;
                END;
                $$ LANGUAGE plpgsql;
                """
            )
        )
        for table_name in APPEND_ONLY_TABLES:
            op.execute(
                sa.text(
                    f"""
                    CREATE TRIGGER trg_{table_name}_append_only
                    BEFORE UPDATE OR DELETE ON {table_name}
                    FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();
                    """
                )
            )
            op.execute(
                sa.text(
                    f"""
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_app') THEN
                            REVOKE UPDATE, DELETE ON TABLE {table_name} FROM reconcilex_app;
                        END IF;
                    END
                    $$;
                    """
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name in APPEND_ONLY_TABLES:
            op.execute(sa.text(f"DROP TRIGGER IF EXISTS trg_{table_name}_append_only ON {table_name};"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS prevent_append_only_mutation();"))
        for table_name in TENANT_SCOPED_TABLES:
            op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_isolation_{table_name} ON {table_name};"))
            op.execute(sa.text(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;"))
        op.execute(sa.text("DROP INDEX IF EXISTS uq_import_batches_active_file_sha256;"))

    for table_name in reversed(
        [
            "tenants",
            "roles",
            "users",
            "user_roles",
            "data_sources",
            "field_mapping_templates",
            "import_batches",
            "import_row_errors",
            "standardized_transactions",
            "reconciliation_rules",
            "reconciliation_jobs",
            "reconciliation_matches",
            "reconciliation_match_items",
            "reconciliation_exceptions",
            "ai_analysis_runs",
            "exception_resolutions",
            "approval_records",
            "reverification_runs",
            "audit_logs",
            "task_checkpoints",
        ]
    ):
        op.drop_table(table_name)
