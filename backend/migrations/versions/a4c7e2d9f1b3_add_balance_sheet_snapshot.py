"""Balance sheet snapshots: the month-end position, one saved sheet per company
per month (saving again replaces it).

Revision ID: a4c7e2d9f1b3
Revises: a3c5e7f9b1d2
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a4c7e2d9f1b3"
down_revision = "a3c5e7f9b1d2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "balance_sheet_snapshot",
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("account_uuid", sa.String(length=36), nullable=False),
        sa.Column("created_by_uuid", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("input_currency", sa.String(length=3), nullable=False),
        sa.Column("cash", sa.Float(), nullable=False),
        sa.Column("debt", sa.Float(), nullable=False),
        sa.Column("sheets", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["account_uuid"], ["account.uuid"], name="fk_balance_sheet_snapshot_account_uuid"),
        sa.ForeignKeyConstraint(["created_by_uuid"], ["user.uuid"], name="fk_balance_sheet_snapshot_created_by_uuid"),
        sa.PrimaryKeyConstraint("uuid", name="pk_balance_sheet_snapshot"),
        sa.UniqueConstraint("account_uuid", "month", name="uq_balance_sheet_snapshot_account_month"),
    )
    op.create_index("ix_balance_sheet_snapshot_account_uuid", "balance_sheet_snapshot", ["account_uuid"])


def downgrade():
    op.drop_index("ix_balance_sheet_snapshot_account_uuid", table_name="balance_sheet_snapshot")
    op.drop_table("balance_sheet_snapshot")
