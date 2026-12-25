"""delivery days on orders, plans and runs; settings changed in the app

Revision ID: 0006
Revises: 0005
"""
from datetime import timedelta, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0006'
down_revision: Union[str, Sequence[str], None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'settings',
        sa.Column('key', sa.String(length=40), primary_key=True),
        sa.Column('value', sa.JSON(), nullable=False),
    )
    with op.batch_alter_table('orders') as batch:
        batch.add_column(sa.Column('deliver_on', sa.Date(), nullable=True))
    with op.batch_alter_table('dispatch_plans') as batch:
        batch.add_column(sa.Column('for_day', sa.Date(), nullable=True))
    with op.batch_alter_table('dispatch_runs') as batch:
        batch.add_column(sa.Column('for_day', sa.Date(), nullable=True))

    # Plans made before this version were always for the day they were made, in Malaysia time
    plans = sa.table('dispatch_plans', sa.column('id', sa.Integer), sa.column('created_at', sa.DateTime(timezone=True)),
                     sa.column('for_day', sa.Date))
    runs = sa.table('dispatch_runs', sa.column('plan_id', sa.Integer), sa.column('for_day', sa.Date))
    db = op.get_bind()
    for plan_id, made in db.execute(sa.select(plans.c.id, plans.c.created_at)).all():
        made = made if made.tzinfo else made.replace(tzinfo=timezone.utc)
        day = made.astimezone(timezone(timedelta(hours=8))).date()
        db.execute(plans.update().where(plans.c.id == plan_id).values(for_day=day))
        db.execute(runs.update().where(runs.c.plan_id == plan_id).values(for_day=day))


def downgrade() -> None:
    # Not in batch mode: on SQLite that rebuilds the table, and dropping the old plans table takes its runs with it
    op.drop_column('dispatch_runs', 'for_day')
    op.drop_column('dispatch_plans', 'for_day')
    op.drop_column('orders', 'deliver_on')
    op.drop_table('settings')
