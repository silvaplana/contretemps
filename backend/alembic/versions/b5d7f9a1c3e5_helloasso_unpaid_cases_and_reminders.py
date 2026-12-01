"""helloasso: files of unpaid instalments, their log, and the school's
reminder message (spec helloasso.md §7.4 bis).

Revision ID: b5d7f9a1c3e5
Revises: a7c3e9f1b2d4
Create Date: 2026-12-01 20:40:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b5d7f9a1c3e5'
down_revision: Union[str, Sequence[str], None] = 'a7c3e9f1b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # `create_all` at start-up may have made the tables before the migration.
    tables = sa.inspect(op.get_bind())
    if not tables.has_table('helloasso_unpaid_cases'):
        op.create_table('helloasso_unpaid_cases',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('season_id', sa.Integer(), nullable=False),
        sa.Column('item_id', sa.String(length=40), nullable=False),
        sa.Column('installment', sa.String(length=20), nullable=False),
        sa.Column('first_name', sa.String(length=255), nullable=False),
        sa.Column('last_name', sa.String(length=255), nullable=False),
        sa.Column('due_date', sa.String(length=40), nullable=True),
        sa.Column('amount', sa.Integer(), nullable=False),
        sa.Column('opened_at', sa.DateTime(), nullable=False),
        sa.Column('paid_at', sa.DateTime(), nullable=True),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['ecoles.id'], ),
        sa.ForeignKeyConstraint(['season_id'], ['saisons.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('season_id', 'item_id', 'installment')
        )
        op.create_index(op.f('ix_helloasso_unpaid_cases_org_id'), 'helloasso_unpaid_cases', ['org_id'], unique=False)
        op.create_index(op.f('ix_helloasso_unpaid_cases_season_id'), 'helloasso_unpaid_cases', ['season_id'],
                        unique=False)
    if not tables.has_table('helloasso_case_events'):
        op.create_table('helloasso_case_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('case_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('author', sa.String(length=255), nullable=False),
        sa.Column('subject', sa.String(length=255), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['case_id'], ['helloasso_unpaid_cases.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_helloasso_case_events_case_id'), 'helloasso_case_events', ['case_id'], unique=False)
    if not tables.has_table('helloasso_reminders'):
        op.create_table('helloasso_reminders',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('box_id', sa.Integer(), nullable=True),
        sa.Column('sign_treasurer', sa.Boolean(), nullable=False),
        sa.Column('sign_president', sa.Boolean(), nullable=False),
        sa.Column('subject', sa.String(length=255), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('sms', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['org_id'], ['ecoles.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('org_id')
        )


def downgrade() -> None:
    op.drop_table('helloasso_reminders')
    op.drop_index(op.f('ix_helloasso_case_events_case_id'), table_name='helloasso_case_events')
    op.drop_table('helloasso_case_events')
    op.drop_index(op.f('ix_helloasso_unpaid_cases_season_id'), table_name='helloasso_unpaid_cases')
    op.drop_index(op.f('ix_helloasso_unpaid_cases_org_id'), table_name='helloasso_unpaid_cases')
    op.drop_table('helloasso_unpaid_cases')
