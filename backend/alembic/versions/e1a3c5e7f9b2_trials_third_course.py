"""trials: a third trial course, noted by the session sign-up (spec
essai.md §4 bis).

Revision ID: e1a3c5e7f9b2
Revises: d7f9b1c3e5a7
Create Date: 2026-12-04 15:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e1a3c5e7f9b2'
down_revision: Union[str, Sequence[str], None] = 'd7f9b1c3e5a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('trial_students')}
    with op.batch_alter_table('trial_students') as batch:
        if 'course3_date' not in columns:
            batch.add_column(sa.Column('course3_date', sa.Date(), nullable=True))
        if 'course3_mode' not in columns:
            batch.add_column(sa.Column('course3_mode', sa.String(length=10), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('trial_students') as batch:
        batch.drop_column('course3_mode')
        batch.drop_column('course3_date')
