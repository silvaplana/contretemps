"""alerts: the screen a notice's « Voir » opens (spec alertes.md §4).

Revision ID: d9f1b3c5e7a9
Revises: c8e0a2b4d6f8
Create Date: 2026-12-10 17:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd9f1b3c5e7a9'
down_revision: Union[str, Sequence[str], None] = 'c8e0a2b4d6f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('alert_notices')}
    if 'link' not in columns:
        op.add_column('alert_notices', sa.Column('link', sa.String(length=60), nullable=True))


def downgrade() -> None:
    op.drop_column('alert_notices', 'link')
