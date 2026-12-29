"""Add token_version column to iam_refresh_sessions for cross-tenant global revocation (IAM-01).

Revision ID: 0002_add_refresh_session_token_version
Revises: 0001_init_eaop_iam
Create Date: 2026-12-29
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_add_refresh_session_token_version"
down_revision: Union[str, None] = "0001_init_eaop_iam"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("iam_refresh_sessions")}
    if "token_version" not in existing_cols:
        op.add_column(
            "iam_refresh_sessions",
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("iam_refresh_sessions")}
    if "token_version" in existing_cols:
        with op.batch_alter_table("iam_refresh_sessions") as batch_op:
            batch_op.drop_column("token_version")
