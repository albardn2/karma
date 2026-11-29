"""Add data_browser_audit_log: who opened which raw table in the read-only Data
Browser, with which filters, and when.

New table only; no existing rows are touched.

Revision ID: e5a8c1d3b7f2
Revises: c5f1a7d3e9b2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e5a8c1d3b7f2"
down_revision = "c5f1a7d3e9b2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "data_browser_audit_log",
        sa.Column("uuid", sa.String(36), primary_key=True),
        sa.Column("account_uuid", sa.String(36), sa.ForeignKey("account.uuid"), nullable=False),
        sa.Column("user_uuid", sa.String(36), sa.ForeignKey("user.uuid"), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("table_name", sa.String(64), nullable=True),
        sa.Column("columns", postgresql.JSONB(), nullable=True),
        sa.Column("filters", postgresql.JSONB(), nullable=True),
        sa.Column("sort", postgresql.JSONB(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("per_page", sa.Integer(), nullable=True),
        sa.Column("result_total", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_data_browser_audit_log_account_created",
        "data_browser_audit_log",
        ["account_uuid", "created_at"],
    )
    op.create_index(
        "ix_data_browser_audit_log_user_uuid",
        "data_browser_audit_log",
        ["user_uuid"],
    )


def downgrade():
    op.drop_index("ix_data_browser_audit_log_user_uuid", table_name="data_browser_audit_log")
    op.drop_index("ix_data_browser_audit_log_account_created", table_name="data_browser_audit_log")
    op.drop_table("data_browser_audit_log")
