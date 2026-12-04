"""trials: the invitation mail model of each school (spec essai.md §4 ter).

Revision ID: f2b4d6f8a0c3
Revises: e1a3c5e7f9b2
Create Date: 2026-12-04 16:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f2b4d6f8a0c3'
down_revision: Union[str, Sequence[str], None] = 'e1a3c5e7f9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('trial_invitations'):
        return
    op.create_table(
        'trial_invitations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('org_id', sa.Integer(), sa.ForeignKey('ecoles.id'), nullable=False, unique=True),
        sa.Column('box_id', sa.Integer(), nullable=True),
        sa.Column('sign_treasurer', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('sign_president', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('sign_secretary', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('link', sa.String(length=500), nullable=False, server_default=''),
        sa.Column('formulas', sa.JSON(), nullable=False),
        sa.Column('codes', sa.JSON(), nullable=False),
        sa.Column('subject', sa.String(length=300), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('sms', sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('trial_invitations')
