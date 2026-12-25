"""phone numbers for customers, and prices for products and orders

Revision ID: 0008
Revises: 0007
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('phone', sa.String(length=20), nullable=True))
    op.add_column('products', sa.Column('price_rm', sa.Float(), nullable=True))
    op.add_column('orders', sa.Column('price_rm', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('orders', 'price_rm')
    op.drop_column('products', 'price_rm')
    op.drop_column('customers', 'phone')
