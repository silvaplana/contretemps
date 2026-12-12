"""alerts: alerts described in words (spec alertes.md §2.2).

Revision ID: fe6d56f1e486
Revises: d34545cf2245
Create Date: 2026-12-12 23:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'fe6d56f1e486'
down_revision: Union[str, Sequence[str], None] = 'd34545cf2245'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table('alert_rules'):
        return
    op.create_table(
        'alert_rules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('understood', sa.String(length=1000), nullable=False),
        sa.Column('code', sa.Text(), nullable=False),
        sa.Column('urgent', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('checked_on', sa.Date(), nullable=True),
        sa.Column('pending', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['comptes.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['org_id'], ['ecoles.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_alert_rules_org_id'), 'alert_rules', ['org_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_alert_rules_org_id'), table_name='alert_rules')
    op.drop_table('alert_rules')
