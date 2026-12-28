"""add currency to fixed_asset

A fixed asset had a price but no currency, so the UI showed every asset in
dollars even when it was bought in SYP.

Existing rows: an asset bought on a purchase order item takes that item's
currency; one entered by hand has no record of it and is set to USD, which is
what the UI has always shown for it.

Revision ID: a3c5e7f9b1d2
Revises: d8a2f6c41e07
Create Date: 2026-12-26 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a3c5e7f9b1d2'
down_revision = 'd8a2f6c41e07'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('fixed_asset', sa.Column('currency', sa.String(length=120), nullable=True))
    op.execute(
        """
        UPDATE fixed_asset fa
        SET currency = poi.currency
        FROM purchase_order_item poi
        WHERE fa.purchase_order_item_uuid = poi.uuid
          AND fa.account_uuid = poi.account_uuid
        """
    )
    op.execute("UPDATE fixed_asset SET currency = 'USD' WHERE currency IS NULL")
    op.alter_column('fixed_asset', 'currency', existing_type=sa.String(length=120), nullable=False)


def downgrade():
    op.drop_column('fixed_asset', 'currency')
