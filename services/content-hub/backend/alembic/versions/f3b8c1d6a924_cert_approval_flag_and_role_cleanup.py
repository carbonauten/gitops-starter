"""cert approval flag and role cleanup (drop certificate_manager/designer roles)

Revision ID: f3b8c1d6a924
Revises: d8e4a2f017b3
Create Date: 2026-12-22 00:00:00.000001

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f3b8c1d6a924'
down_revision: Union[str, None] = 'd8e4a2f017b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('can_approve_certificates', sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    # certificate_manager becomes editor + the can_approve_certificates flag;
    # designer becomes engineering (full edit rights, no special WordPress access).
    op.execute(
        "UPDATE users SET can_approve_certificates = true, role = 'editor' "
        "WHERE role = 'certificate_manager'"
    )
    op.execute("UPDATE users SET role = 'engineering' WHERE role = 'designer'")
    op.execute(
        "UPDATE user_invites SET role = 'editor' WHERE role = 'certificate_manager'"
    )
    op.execute("UPDATE user_invites SET role = 'engineering' WHERE role = 'designer'")
    op.execute(
        "UPDATE entra_group_role_mappings SET role = 'editor' WHERE role = 'certificate_manager'"
    )
    op.execute(
        "UPDATE entra_group_role_mappings SET role = 'engineering' WHERE role = 'designer'"
    )


def downgrade() -> None:
    op.execute("UPDATE users SET role = 'designer' WHERE role = 'engineering'")
    op.execute(
        "UPDATE users SET role = 'certificate_manager' WHERE can_approve_certificates = true AND role = 'editor'"
    )
    op.execute("UPDATE user_invites SET role = 'designer' WHERE role = 'engineering'")
    op.execute(
        "UPDATE entra_group_role_mappings SET role = 'designer' WHERE role = 'engineering'"
    )
    op.drop_column('users', 'can_approve_certificates')
