"""delivery results on orders and runs: notes, times, CO2 and how soon a run must leave

Revision ID: 0005
Revises: 0004
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('orders') as batch:
        batch.add_column(sa.Column('note', sa.String(length=255), nullable=True))
        batch.add_column(sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table('dispatch_runs') as batch:
        batch.add_column(sa.Column('departed_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('co2_kg', sa.Float(), nullable=True))
        batch.add_column(sa.Column('leave_within_h', sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('dispatch_runs') as batch:
        for name in ('leave_within_h', 'co2_kg', 'finished_at', 'departed_at'):
            batch.drop_column(name)
    with op.batch_alter_table('orders') as batch:
        batch.drop_column('delivered_at')
        batch.drop_column('note')
