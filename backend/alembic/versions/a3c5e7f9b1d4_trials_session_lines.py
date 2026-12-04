"""trials: the lines of today's sign-up sheet (spec essai.md §4 bis).

Revision ID: a3c5e7f9b1d4
Revises: f2b4d6f8a0c3
Create Date: 2026-12-04 17:10:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a3c5e7f9b1d4'
down_revision: Union[str, Sequence[str], None] = 'f2b4d6f8a0c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('trial_session_lines'):
        return
    op.create_table(
        'trial_session_lines',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('org_id', sa.Integer(), sa.ForeignKey('ecoles.id'), nullable=False, index=True),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('text', sa.String(length=300), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('trial_session_lines')
