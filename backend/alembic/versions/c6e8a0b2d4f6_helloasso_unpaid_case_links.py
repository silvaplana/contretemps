"""helloasso: the links of a reminder (pay by card, one-click replies)
(spec helloasso.md §7.4 bis).

Revision ID: c6e8a0b2d4f6
Revises: b5d7f9a1c3e5
Create Date: 2026-12-01 21:10:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c6e8a0b2d4f6'
down_revision: Union[str, Sequence[str], None] = 'b5d7f9a1c3e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # `create_all` at start-up may have made the columns before the migration.
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('helloasso_unpaid_cases')}
    with op.batch_alter_table('helloasso_unpaid_cases') as batch:
        if 'token' not in columns:
            batch.add_column(sa.Column('token', sa.String(length=64), nullable=True))
            batch.create_unique_constraint('uq_helloasso_unpaid_cases_token', ['token'])
        if 'checkout_id' not in columns:
            batch.add_column(sa.Column('checkout_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('helloasso_unpaid_cases') as batch:
        batch.drop_constraint('uq_helloasso_unpaid_cases_token', type_='unique')
        batch.drop_column('checkout_id')
        batch.drop_column('token')
