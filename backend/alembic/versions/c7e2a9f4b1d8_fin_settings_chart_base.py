"""fin_settings.chart_base

Starting chart of accounts chosen by the organisation (financier.md §8.2
quater, Seb 11/12): "associatif" or "general". Empty: not chosen yet, the
associative chart by default. Nullable column. Organisations that already
have a chart keep it: they are marked "associatif" (what they have), so the
question is only asked to a new organisation.

Revision ID: c7e2a9f4b1d8
Revises: d9f1b3c5e7a9
Create Date: 2026-12-11 11:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7e2a9f4b1d8'
down_revision: Union[str, Sequence[str], None] = 'd9f1b3c5e7a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('fin_settings')}
    if 'chart_base' not in columns:
        op.add_column('fin_settings', sa.Column('chart_base', sa.String(length=12), nullable=True))
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE fin_settings SET chart_base = 'associatif' WHERE chart_base IS NULL AND org_id IN (SELECT org_id FROM fin_chart_accounts)"))
    bind.execute(sa.text(
        "INSERT INTO fin_settings (org_id, level, chart_base) SELECT DISTINCT org_id, 'simple', 'associatif' FROM fin_chart_accounts "
        "WHERE org_id NOT IN (SELECT org_id FROM fin_settings)"
    ))


def downgrade() -> None:
    op.drop_column('fin_settings', 'chart_base')
