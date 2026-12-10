"""add meeting attendees, status, description, timezone, external event ids

Revision ID: e3a7c9d4f218
Revises: c4f3a8e1b6d2
Create Date: 2026-12-10 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e3a7c9d4f218'
down_revision: Union[str, None] = 'c4f3a8e1b6d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('meetings', sa.Column('status', sa.String(length=20), nullable=False, server_default='scheduled'))
    op.add_column('meetings', sa.Column('description', sa.Text(), nullable=False, server_default=''))
    op.add_column('meetings', sa.Column('timezone', sa.String(length=64), nullable=False, server_default='UTC'))
    op.add_column('meetings', sa.Column('outlook_event_id', sa.String(length=300), nullable=True))
    op.add_column('meetings', sa.Column('mailbox_org_event_uid', sa.String(length=300), nullable=True))

    op.create_table(
        'meeting_attendees',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('meeting_id', sa.String(length=36), nullable=False),
        sa.Column('email', sa.String(length=300), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['meeting_id'], ['meetings.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_meeting_attendees_meeting_id', 'meeting_attendees', ['meeting_id']
    )


def downgrade() -> None:
    op.drop_index('ix_meeting_attendees_meeting_id', table_name='meeting_attendees')
    op.drop_table('meeting_attendees')

    op.drop_column('meetings', 'mailbox_org_event_uid')
    op.drop_column('meetings', 'outlook_event_id')
    op.drop_column('meetings', 'timezone')
    op.drop_column('meetings', 'description')
    op.drop_column('meetings', 'status')
