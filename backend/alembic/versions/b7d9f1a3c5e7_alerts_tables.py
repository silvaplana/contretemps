"""alerts: channel choices and added reminders (spec alertes.md §5).

Revision ID: b7d9f1a3c5e7
Revises: a3c5e7f9b1d4
Create Date: 2026-12-10 13:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b7d9f1a3c5e7'
down_revision: Union[str, Sequence[str], None] = 'a3c5e7f9b1d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    existing = sa.inspect(op.get_bind())
    if not existing.has_table('alert_reminders'):
        op.create_table(
            'alert_reminders',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('ecoles.id'), nullable=False, index=True),
            sa.Column('title', sa.String(length=200), nullable=False),
            sa.Column('due_at', sa.DateTime(), nullable=False),
            sa.Column('created_by', sa.Integer(), sa.ForeignKey('comptes.id', ondelete='SET NULL'), nullable=True),
            sa.Column('sent_at', sa.DateTime(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
        )
    if not existing.has_table('alert_choices'):
        op.create_table(
            'alert_choices',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('ecoles.id'), nullable=False, index=True),
            sa.Column('account_id', sa.Integer(), sa.ForeignKey('comptes.id', ondelete='CASCADE'), nullable=False),
            sa.Column('topic', sa.String(length=100), nullable=False),
            sa.Column('channels', sa.JSON(), nullable=False),
            sa.UniqueConstraint('org_id', 'account_id', 'topic'),
        )


def downgrade() -> None:
    op.drop_table('alert_choices')
    op.drop_table('alert_reminders')
