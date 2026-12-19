"""what each farm loads onto a run

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('dispatch_runs') as batch:
        batch.add_column(sa.Column('pickups', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('dispatch_runs') as batch:
        batch.drop_column('pickups')
