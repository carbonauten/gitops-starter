"""add meeting reminder_sent_at

Revision ID: c55e872bec33
Revises: f58b2d1a9c47
Create Date: 2026-12-14 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c55e872bec33'
down_revision: Union[str, None] = 'f58b2d1a9c47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable, no server_default - purely additive, every existing meeting
    # row gets NULL (i.e. "no reminder attempted yet"), no backfill needed.
    op.add_column('meetings', sa.Column('reminder_sent_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('meetings', 'reminder_sent_at')
