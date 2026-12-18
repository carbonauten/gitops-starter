"""add website_page_views

Revision ID: a7d3e9c1b2f4
Revises: c55e872bec33
Create Date: 2026-12-18 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7d3e9c1b2f4'
down_revision: Union[str, None] = 'c55e872bec33'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'website_page_views',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('site', sa.String(length=100), nullable=False),
        sa.Column('path', sa.String(length=500), nullable=False),
        sa.Column('lang', sa.String(length=10), nullable=False, server_default=''),
        sa.Column('referrer_host', sa.String(length=200), nullable=False, server_default=''),
        sa.Column('visitor_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_website_page_views_site', 'website_page_views', ['site'])
    op.create_index('ix_website_page_views_created_at', 'website_page_views', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_website_page_views_created_at', table_name='website_page_views')
    op.drop_index('ix_website_page_views_site', table_name='website_page_views')
    op.drop_table('website_page_views')
