"""Add grant_source column to iam_user_roles for sync provenance isolation (IAM03).

Revision ID: 0003_user_role_grant_source
Revises: 0002_session_token_version
Create Date: 2026-12-29
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_user_role_grant_source"
down_revision: Union[str, None] = "0002_session_token_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("iam_user_roles")}
    if "grant_source" not in existing_cols:
        op.add_column(
            "iam_user_roles",
            sa.Column("grant_source", sa.String(length=32), nullable=False, server_default="MANUAL"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("iam_user_roles")}
    if "grant_source" in existing_cols:
        with op.batch_alter_table("iam_user_roles") as batch_op:
            batch_op.drop_column("grant_source")
