"""add meeting agenda and notes fields

Revision ID: a1c3e8f52b60
Revises: f3b8c1d6a924
Create Date: 2026-12-26 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c3e8f52b60'
down_revision: Union[str, None] = 'f3b8c1d6a924'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('meetings', sa.Column('agenda', sa.Text(), nullable=False, server_default=''))
    op.add_column('meetings', sa.Column('notes', sa.Text(), nullable=False, server_default=''))


def downgrade() -> None:
    op.drop_column('meetings', 'notes')
    op.drop_column('meetings', 'agenda')
