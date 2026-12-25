"""who drove a run, orders sent twice, parts of a split order, and whole boxes only

Revision ID: 0009
Revises: 0008
"""
import math
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('dispatch_runs', sa.Column('driver_id', sa.Integer(), nullable=True))
    op.add_column('orders', sa.Column('request_id', sa.String(length=40), nullable=True))
    op.add_column('orders', sa.Column('split_from', sa.Integer(), nullable=True))
    op.add_column('repeat_orders', sa.Column('request_id', sa.String(length=40), nullable=True))
    op.create_index('ix_orders_request_id', 'orders', ['request_id'])
    # Trucks carry whole boxes, so an open order of 22.4 boxes never matched its 23 on the truck
    db = op.get_bind()
    open_ = "('PENDING', 'CONFIRMED', 'UNSERVED', 'FAILED')"
    for id_, boxes in db.execute(sa.text(f"select id, boxes from orders where status in {open_}")).fetchall():
        if boxes != math.ceil(boxes):
            db.execute(sa.text("update orders set boxes = :b where id = :i"), {"b": math.ceil(boxes), "i": id_})


def downgrade() -> None:
    op.drop_index('ix_orders_request_id', 'orders')
    op.drop_column('repeat_orders', 'request_id')
    op.drop_column('orders', 'split_from')
    op.drop_column('orders', 'request_id')
    op.drop_column('dispatch_runs', 'driver_id')
