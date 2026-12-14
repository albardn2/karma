"""Invoice templates: commercial register, industrial register and industrial
decision numbers (سجل تجاري، سجل صناعي، قرار صناعي), all optional.

Revision ID: b3e9c4a7d1f5
Revises: a7d3e1f9c2b4
"""
import sqlalchemy as sa
from alembic import op

revision = "b3e9c4a7d1f5"
down_revision = "a7d3e1f9c2b4"
branch_labels = None
depends_on = None

COLUMNS = ("commercial_register", "industrial_register", "industrial_decision")


def upgrade():
    for name in COLUMNS:
        op.add_column("invoice_template", sa.Column(name, sa.String(60), nullable=True))


def downgrade():
    for name in COLUMNS:
        op.drop_column("invoice_template", name)
