"""add explicit SMTP override fields to imap_mail_accounts

Revision ID: f1b4a7c8d3e2
Revises: e3a7c9d4f218
Create Date: 2026-12-14 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f1b4a7c8d3e2'
down_revision: Union[str, None] = 'e3a7c9d4f218'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('imap_mail_accounts', sa.Column('smtp_host', sa.String(length=300), nullable=True))
    op.add_column('imap_mail_accounts', sa.Column('smtp_port', sa.Integer(), nullable=True))
    op.add_column('imap_mail_accounts', sa.Column('smtp_use_ssl', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('imap_mail_accounts', 'smtp_use_ssl')
    op.drop_column('imap_mail_accounts', 'smtp_port')
    op.drop_column('imap_mail_accounts', 'smtp_host')
