"""V1.2.1 production operations hardening: FK retry indexes and cold Parquet archive ledger.

Revision ID: 0004_v121_ops_idx_archive
Revises: 0003_v12_automated_connectors
Create Date: 2026-12-21 13:20:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_v121_ops_idx_archive"
down_revision = "0003_v12_automated_connectors"
branch_labels = None
depends_on = None

MONEY_NUMERIC = sa.Numeric(18, 4)


def upgrade() -> None:
    # 1. Leading-column FK indexes to eliminate sequential scans during large reconciliation retry deletes
    op.create_index(
        "ix_recon_match_items_match_id",
        "reconciliation_match_items",
        ["match_id"],
    )
    op.create_index(
        "ix_recon_exceptions_match_id",
        "reconciliation_exceptions",
        ["match_id"],
        sqlite_where=sa.text("match_id IS NOT NULL"),
        postgresql_where=sa.text("match_id IS NOT NULL"),
    )
    op.create_index(
        "ix_carryovers_settled_match_id",
        "cross_period_carryovers",
        ["settled_match_id"],
        sqlite_where=sa.text("settled_match_id IS NOT NULL"),
        postgresql_where=sa.text("settled_match_id IS NOT NULL"),
    )
    op.create_index(
        "ix_import_batches_archive_scan",
        "import_batches",
        ["tenant_id", "status", "business_date_end"],
    )

    # 2. cold_archive_records (31st table, 29th FORCE RLS table, NO DELETE for reconcilex_app)
    op.create_table(
        "cold_archive_records",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), sa.ForeignKey("import_batches.id"), nullable=False),
        sa.Column("data_source_id", sa.Uuid(), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("archive_backend", sa.String(20), nullable=False, server_default="LOCAL_COLD"),
        sa.Column("archive_uri", sa.String(1024), nullable=False),
        sa.Column("compression_codec", sa.String(16), nullable=False, server_default="zstd"),
        sa.Column("source_file_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("archived_file_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_amount", MONEY_NUMERIC, nullable=False, server_default="0.0000"),
        sa.Column("archive_sha256", sa.String(64), nullable=False),
        sa.Column("business_date_start", sa.Date(), nullable=False),
        sa.Column("business_date_end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="ARCHIVING"),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hot_source_pruned", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "batch_id", name="uq_cold_archive_tenant_batch"),
    )
    op.create_index("ix_cold_archive_records_tenant_id", "cold_archive_records", ["tenant_id"])
    op.create_index(
        "ix_cold_archive_records_status_date",
        "cold_archive_records",
        ["tenant_id", "status", "business_date_end"],
    )

    # 3. PostgreSQL 16 hardening: FORCE RLS & least-privilege grants (NO DELETE for reconcilex_app)
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("ALTER TABLE cold_archive_records ENABLE ROW LEVEL SECURITY;"))
        op.execute(sa.text("ALTER TABLE cold_archive_records FORCE ROW LEVEL SECURITY;"))
        op.execute(
            sa.text(
                """
                CREATE POLICY tenant_isolation_cold_archive_records ON cold_archive_records
                    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
                """
            )
        )
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_app') THEN
                        GRANT SELECT, INSERT, UPDATE ON TABLE cold_archive_records TO reconcilex_app;
                        REVOKE DELETE ON TABLE cold_archive_records FROM reconcilex_app;
                    END IF;
                END
                $$;
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("DROP POLICY IF EXISTS tenant_isolation_cold_archive_records ON cold_archive_records;"))
        op.execute(sa.text("ALTER TABLE cold_archive_records DISABLE ROW LEVEL SECURITY;"))

    op.drop_table("cold_archive_records")
    op.drop_index("ix_import_batches_archive_scan", table_name="import_batches")
    op.drop_index("ix_carryovers_settled_match_id", table_name="cross_period_carryovers")
    op.drop_index("ix_recon_exceptions_match_id", table_name="reconciliation_exceptions")
    op.drop_index("ix_recon_match_items_match_id", table_name="reconciliation_match_items")
