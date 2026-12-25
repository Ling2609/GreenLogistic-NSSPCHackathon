"""orders that repeat on chosen weekdays

Revision ID: 0007
Revises: 0006
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'repeat_orders',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('customer_id', sa.String(length=40), sa.ForeignKey('customers.customer_id', ondelete='CASCADE'), nullable=False),
        sa.Column('sku_id', sa.String(length=40), sa.ForeignKey('products.sku_id', ondelete='CASCADE'), nullable=False),
        sa.Column('boxes', sa.Float(), nullable=False),
        sa.Column('cold', sa.Boolean(), nullable=False),
        sa.Column('max_lead_time_h', sa.Float(), nullable=False),
        sa.Column('weekdays', sa.JSON(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('added_until', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_repeat_orders_customer_id', 'repeat_orders', ['customer_id'])


def downgrade() -> None:
    op.drop_table('repeat_orders')
