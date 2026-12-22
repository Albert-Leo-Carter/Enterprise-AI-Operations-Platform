"""Add nullable EAOP Group IAM identity mapping columns for zero-downtime hybrid/iam integration.

Revision ID: 0005_add_iam_identity_mapping
Revises: 0004_v121_ops_idx_archive
Create Date: 2026-12-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_add_iam_identity_mapping"
down_revision = "0004_v121_ops_idx_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("iam_tenant_id", sa.Uuid(), nullable=True))
    op.create_index("uq_tenants_iam_tenant_id", "tenants", ["iam_tenant_id"], unique=True)

    op.add_column("users", sa.Column("iam_user_id", sa.Uuid(), nullable=True))
    op.create_index("ix_users_iam_user_id", "users", ["iam_user_id"], unique=False)
    op.create_index("uq_users_tenant_iam_user", "users", ["tenant_id", "iam_user_id"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_tenant_iam_user", table_name="users")
    op.drop_index("ix_users_iam_user_id", table_name="users")
    op.drop_column("users", "iam_user_id")

    op.drop_index("uq_tenants_iam_tenant_id", table_name="tenants")
    op.drop_column("tenants", "iam_tenant_id")
