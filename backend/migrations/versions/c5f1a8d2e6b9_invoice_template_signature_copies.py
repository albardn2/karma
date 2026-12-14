"""Invoice templates: a signature space at the end, and a second copy for the
merchant. Both off for existing templates.

Revision ID: c5f1a8d2e6b9
Revises: b3e9c4a7d1f5
"""
import sqlalchemy as sa
from alembic import op

revision = "c5f1a8d2e6b9"
down_revision = "b3e9c4a7d1f5"
branch_labels = None
depends_on = None

COLUMNS = ("show_signature", "print_merchant_copy")


def upgrade():
    for name in COLUMNS:
        op.add_column(
            "invoice_template",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade():
    for name in COLUMNS:
        op.drop_column("invoice_template", name)
