"""add meeting recurrence columns

Revision ID: f58b2d1a9c47
Revises: f1b4a7c8d3e2
Create Date: 2026-12-14 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f58b2d1a9c47'
# Rebased onto f1b4a7c8d3e2 (the IMAP SMTP-fields migration, merged from
# main concurrently with this branch) rather than their shared parent
# e3a7c9d4f218 - both originally branched off the same revision, which
# alembic rejects as "multiple heads" once both land on main.
down_revision: Union[str, None] = 'f1b4a7c8d3e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # All three columns are nullable with no server_default - purely
    # additive, every existing meeting row gets NULL on all of them (i.e.
    # "standalone meeting"), no backfill needed.
    op.add_column('meetings', sa.Column('recurrence_id', sa.String(length=36), nullable=True))
    op.add_column('meetings', sa.Column('recurrence_rule', sa.String(length=100), nullable=True))
    op.add_column('meetings', sa.Column('recurrence_index', sa.Integer(), nullable=True))
    op.create_index('ix_meetings_recurrence_id', 'meetings', ['recurrence_id'])


def downgrade() -> None:
    op.drop_index('ix_meetings_recurrence_id', table_name='meetings')
    op.drop_column('meetings', 'recurrence_index')
    op.drop_column('meetings', 'recurrence_rule')
    op.drop_column('meetings', 'recurrence_id')
