"""helloasso: the secretary can sign the reminders too (spec helloasso.md
§7.4 bis).

Revision ID: d7f9b1c3e5a7
Revises: c6e8a0b2d4f6
Create Date: 2026-12-02 12:15:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd7f9b1c3e5a7'
down_revision: Union[str, Sequence[str], None] = 'c6e8a0b2d4f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('helloasso_reminders')}
    if 'sign_secretary' not in columns:
        with op.batch_alter_table('helloasso_reminders') as batch:
            batch.add_column(sa.Column('sign_secretary', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('helloasso_reminders') as batch:
        batch.drop_column('sign_secretary')
