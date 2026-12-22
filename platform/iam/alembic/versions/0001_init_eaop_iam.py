"""Initialize EAOP Platform IAM schema, PG16 FORCE RLS policies, and Append-Only audit triggers.

Revision ID: 0001_init_eaop_iam
Revises:
Create Date: 2026-12-22
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

from app.db.base import Base
import app.models  # noqa: F401

revision: str = "0001_init_eaop_iam"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TENANT_RLS_TABLES: tuple[str, ...] = (
    "iam_tenant_memberships",
    "iam_org_units",
    "iam_user_org_units",
    "iam_roles",
    "iam_role_permissions",
    "iam_user_roles",
    "iam_sod_policies",
    "iam_refresh_sessions",
    "iam_login_logs",
    "iam_audit_logs",
)

APPEND_ONLY_TABLES: tuple[str, ...] = (
    "iam_login_logs",
    "iam_audit_logs",
)


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    if bind.dialect.name != "postgresql":
        return

    # 1. PostgreSQL varchar_pattern_ops index for fast O(1) materialized org_path prefix subtree queries
    op.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_iam_org_units_path_pattern "
            "ON iam_org_units (tenant_id, org_path varchar_pattern_ops)"
        )
    )

    # 2. Enforce strict tenant isolation via ENABLE + FORCE ROW LEVEL SECURITY on all 10 tenant tables
    for table_name in TENANT_RLS_TABLES:
        op.execute(text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY"))
        op.execute(text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY"))
        op.execute(text(f"DROP POLICY IF EXISTS iam_tenant_isolation_policy ON {table_name}"))
        op.execute(
            text(
                f"CREATE POLICY iam_tenant_isolation_policy ON {table_name} "
                "USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid) "
                "WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)"
            )
        )

    # 2b. Cross-tier RLS policy on iam_personnel_change_requests:
    # Group HQ sees all its supervised requests; each Subsidiary sees ONLY requests involving itself.
    op.execute(text("ALTER TABLE iam_personnel_change_requests ENABLE ROW LEVEL SECURITY"))
    op.execute(text("ALTER TABLE iam_personnel_change_requests FORCE ROW LEVEL SECURITY"))
    op.execute(text("DROP POLICY IF EXISTS iam_pcr_tenant_visibility_policy ON iam_personnel_change_requests"))
    op.execute(
        text(
            "CREATE POLICY iam_pcr_tenant_visibility_policy ON iam_personnel_change_requests "
            "USING ("
            "  hq_tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
            "  OR source_tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
            "  OR target_tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
            ") "
            "WITH CHECK ("
            "  hq_tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
            "  OR source_tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
            ")"
        )
    )

    # 3. Immutable Append-Only database trigger protecting login & security audit logs
    op.execute(
        text(
            """
            CREATE OR REPLACE FUNCTION eaop_iam_prevent_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Table % is append-only; % is strictly forbidden', TG_TABLE_NAME, TG_OP;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
    )
    for table_name in APPEND_ONLY_TABLES:
        trg_name = f"trg_{table_name}_append_only"
        op.execute(text(f"DROP TRIGGER IF EXISTS {trg_name} ON {table_name}"))
        op.execute(
            text(
                f"CREATE TRIGGER {trg_name} "
                f"BEFORE UPDATE OR DELETE ON {table_name} "
                "FOR EACH ROW EXECUTE FUNCTION eaop_iam_prevent_mutation()"
            )
        )

    # 4. Grant least-privilege runtime permissions to eaop_iam_app role if present
    op.execute(
        text(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'eaop_iam_app') THEN
                    GRANT USAGE ON SCHEMA public TO eaop_iam_app;
                    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO eaop_iam_app;
                    REVOKE UPDATE, DELETE ON iam_login_logs, iam_audit_logs FROM eaop_iam_app;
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
            op.execute(text(f"DROP TRIGGER IF EXISTS trg_{table_name}_append_only ON {table_name}"))
        op.execute(text("DROP FUNCTION IF EXISTS eaop_iam_prevent_mutation()"))
        for table_name in TENANT_RLS_TABLES:
            op.execute(text(f"DROP POLICY IF EXISTS iam_tenant_isolation_policy ON {table_name}"))
            op.execute(text(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY"))
            op.execute(text(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY"))
        op.execute(text("DROP POLICY IF EXISTS iam_pcr_tenant_visibility_policy ON iam_personnel_change_requests"))
        op.execute(text("ALTER TABLE iam_personnel_change_requests NO FORCE ROW LEVEL SECURITY"))
        op.execute(text("ALTER TABLE iam_personnel_change_requests DISABLE ROW LEVEL SECURITY"))
        op.execute(text("DROP INDEX IF EXISTS ix_iam_org_units_path_pattern"))

    Base.metadata.drop_all(bind=bind)
