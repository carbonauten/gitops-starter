"""granular admin permission flags (article approval + 6 delegable admin flags)

Revision ID: a1c4e7f29b36
Revises: f3b8c1d6a924
Create Date: 2026-12-22 00:00:00.000002

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c4e7f29b36'
down_revision: Union[str, None] = 'f3b8c1d6a924'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_FLAG_COLUMNS = (
    "can_approve_articles",
    "can_manage_employees",
    "can_manage_m365",
    "can_manage_mail_server",
    "can_manage_imap",
    "can_manage_devices",
    "can_view_audit_log",
)


def upgrade() -> None:
    for column in NEW_FLAG_COLUMNS:
        op.add_column(
            'users',
            sa.Column(column, sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    # IT masters always have every admin flag implicitly (roles.py), but keep
    # the stored column in sync so direct column reads also reflect it.
    set_clause = ", ".join(f"{column} = true" for column in NEW_FLAG_COLUMNS)
    op.execute(f"UPDATE users SET {set_clause} WHERE role = 'it_master'")


def downgrade() -> None:
    for column in NEW_FLAG_COLUMNS:
        op.drop_column('users', column)
