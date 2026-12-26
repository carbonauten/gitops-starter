"""add meeting attendee rsvp status and response token

Revision ID: b2d4f9a63c71
Revises: a1c3e8f52b60
Create Date: 2026-12-26 00:00:00.000000

"""
from __future__ import annotations

import secrets
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b2d4f9a63c71'
down_revision: Union[str, None] = 'a1c3e8f52b60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'meeting_attendees',
        sa.Column('status', sa.String(length=20), nullable=False, server_default='pending'),
    )
    # response_token must be unique per row, so it can't be backfilled with a
    # single server_default - add it nullable first, generate a distinct
    # token per existing row, then tighten it to NOT NULL and index it.
    op.add_column(
        'meeting_attendees',
        sa.Column('response_token', sa.String(length=64), nullable=True),
    )

    conn = op.get_bind()
    attendees = sa.table(
        'meeting_attendees',
        sa.column('id', sa.String()),
        sa.column('response_token', sa.String()),
    )
    rows = conn.execute(sa.select(attendees.c.id)).fetchall()
    for (attendee_id,) in rows:
        conn.execute(
            attendees.update()
            .where(attendees.c.id == attendee_id)
            .values(response_token=secrets.token_urlsafe(32))
        )

    with op.batch_alter_table('meeting_attendees') as batch_op:
        batch_op.alter_column('response_token', existing_type=sa.String(length=64), nullable=False)

    op.create_index(
        op.f('ix_meeting_attendees_response_token'),
        'meeting_attendees',
        ['response_token'],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_meeting_attendees_response_token'), table_name='meeting_attendees')
    op.drop_column('meeting_attendees', 'response_token')
    op.drop_column('meeting_attendees', 'status')
