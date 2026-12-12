"""alerts: level « Alerte » (red) or « Info » (yellow) (spec alertes.md §4).

Revision ID: d34545cf2245
Revises: c7e2a9f4b1d8
Create Date: 2026-12-12 13:20:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd34545cf2245'
down_revision: Union[str, Sequence[str], None] = 'c7e2a9f4b1d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ('alert_reminders', 'alert_notices'):
        columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}
        if 'urgent' not in columns:
            with op.batch_alter_table(table) as batch:
                batch.add_column(sa.Column('urgent', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    for table in ('alert_notices', 'alert_reminders'):
        with op.batch_alter_table(table) as batch:
            batch.drop_column('urgent')
