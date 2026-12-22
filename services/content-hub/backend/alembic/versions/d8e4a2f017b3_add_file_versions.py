"""add file_versions

Revision ID: d8e4a2f017b3
Revises: a7d3e9c1b2f4
Create Date: 2026-12-22 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd8e4a2f017b3'
down_revision: Union[str, None] = 'a7d3e9c1b2f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'file_versions',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('file_id', sa.String(length=36), nullable=False),
        sa.Column('version_number', sa.Integer(), nullable=False),
        sa.Column('content', sa.LargeBinary(), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('original_name', sa.String(length=500), nullable=False, server_default=''),
        sa.Column('content_type', sa.String(length=200), nullable=False, server_default='application/octet-stream'),
        sa.Column('changed_by_id', sa.String(length=100), nullable=False, server_default=''),
        sa.Column('changed_by_name', sa.String(length=200), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_file_versions_file_id', 'file_versions', ['file_id'])


def downgrade() -> None:
    op.drop_index('ix_file_versions_file_id', table_name='file_versions')
    op.drop_table('file_versions')
