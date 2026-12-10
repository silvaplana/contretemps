"""alerts: in-app notices (spec alertes.md §4).

Revision ID: c8e0a2b4d6f8
Revises: b7d9f1a3c5e7
Create Date: 2026-12-10 14:40:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c8e0a2b4d6f8'
down_revision: Union[str, Sequence[str], None] = 'b7d9f1a3c5e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('alert_notices'):
        return
    op.create_table(
        'alert_notices',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('org_id', sa.Integer(), sa.ForeignKey('ecoles.id'), nullable=False, index=True),
        sa.Column('account_id', sa.Integer(), sa.ForeignKey('comptes.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('text', sa.String(length=300), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('seen_at', sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table('alert_notices')
