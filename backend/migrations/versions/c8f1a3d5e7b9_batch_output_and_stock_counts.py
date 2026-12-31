"""Batch output that can be finalized later, and physical stock counts.

Existing batches become "final": their output has been trusted until now, and an
admin can reopen one that was wrong.

Revision ID: c8f1a3d5e7b9
Revises: b6e2d8f4a3c1
Create Date: 2026-12-31 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c8f1a3d5e7b9"
down_revision = "b6e2d8f4a3c1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("process", sa.Column("output_status", sa.String(length=20), nullable=False, server_default="final"))
    op.add_column("process", sa.Column("estimated_outputs", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("process", sa.Column("output_history", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("process", sa.Column("finalized_at", sa.DateTime(), nullable=True))
    op.add_column("process", sa.Column("finalized_by_uuid", sa.String(length=36), nullable=True))
    op.create_foreign_key("fk_process_finalized_by_uuid", "process", "user", ["finalized_by_uuid"], ["uuid"])

    op.create_table(
        "stock_count",
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("account_uuid", sa.String(length=36), nullable=False),
        sa.Column("created_by_uuid", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("warehouse_uuid", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(), nullable=True),
        sa.Column("posted_by_uuid", sa.String(length=36), nullable=True),
        sa.Column("reversed_at", sa.DateTime(), nullable=True),
        sa.Column("reversed_by_uuid", sa.String(length=36), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["account_uuid"], ["account.uuid"], name="fk_stock_count_account_uuid"),
        sa.ForeignKeyConstraint(["created_by_uuid"], ["user.uuid"], name="fk_stock_count_created_by_uuid"),
        sa.ForeignKeyConstraint(["warehouse_uuid"], ["warehouse.uuid"], name="fk_stock_count_warehouse_uuid"),
        sa.ForeignKeyConstraint(["posted_by_uuid"], ["user.uuid"], name="fk_stock_count_posted_by_uuid"),
        sa.ForeignKeyConstraint(["reversed_by_uuid"], ["user.uuid"], name="fk_stock_count_reversed_by_uuid"),
        sa.PrimaryKeyConstraint("uuid", name="pk_stock_count"),
    )
    op.create_index("ix_stock_count_account_uuid", "stock_count", ["account_uuid"])

    op.create_table(
        "stock_count_line",
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("account_uuid", sa.String(length=36), nullable=False),
        sa.Column("stock_count_uuid", sa.String(length=36), nullable=False),
        sa.Column("material_uuid", sa.String(length=36), nullable=False),
        sa.Column("counted_quantity", sa.Float(), nullable=True),
        sa.Column("counted_at", sa.DateTime(), nullable=True),
        sa.Column("counted_by_uuid", sa.String(length=36), nullable=True),
        sa.Column("system_quantity", sa.Float(), nullable=True),
        sa.Column("vehicle_quantity", sa.Float(), nullable=True),
        sa.Column("vehicle_negative", sa.Boolean(), nullable=False),
        sa.Column("is_skipped", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cost_per_unit", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=120), nullable=True),
        sa.ForeignKeyConstraint(["account_uuid"], ["account.uuid"], name="fk_stock_count_line_account_uuid"),
        sa.ForeignKeyConstraint(["stock_count_uuid"], ["stock_count.uuid"],
                                name="fk_stock_count_line_stock_count_uuid"),
        sa.ForeignKeyConstraint(["material_uuid"], ["material.uuid"], name="fk_stock_count_line_material_uuid"),
        sa.ForeignKeyConstraint(["counted_by_uuid"], ["user.uuid"], name="fk_stock_count_line_counted_by_uuid"),
        sa.PrimaryKeyConstraint("uuid", name="pk_stock_count_line"),
        sa.UniqueConstraint("stock_count_uuid", "material_uuid", name="uq_stock_count_line_count_material"),
    )
    op.create_index("ix_stock_count_line_account_uuid", "stock_count_line", ["account_uuid"])
    op.create_index("ix_stock_count_line_stock_count_uuid", "stock_count_line", ["stock_count_uuid"])
    op.create_index("ix_stock_count_line_material_uuid", "stock_count_line", ["material_uuid"])

    op.add_column("inventory_event", sa.Column("reason", sa.String(length=40), nullable=True))
    op.add_column("inventory_event", sa.Column("stock_count_line_uuid", sa.String(length=36), nullable=True))
    op.create_foreign_key("fk_inventory_event_stock_count_line_uuid", "inventory_event", "stock_count_line",
                          ["stock_count_line_uuid"], ["uuid"])
    op.create_index("ix_inventory_event_stock_count_line_uuid", "inventory_event", ["stock_count_line_uuid"])


def downgrade():
    # The adjustments themselves stay: removing them would silently change stock.
    op.drop_index("ix_inventory_event_stock_count_line_uuid", table_name="inventory_event")
    op.drop_constraint("fk_inventory_event_stock_count_line_uuid", "inventory_event", type_="foreignkey")
    op.drop_column("inventory_event", "stock_count_line_uuid")
    op.drop_column("inventory_event", "reason")
    op.drop_table("stock_count_line")
    op.drop_table("stock_count")
    op.drop_constraint("fk_process_finalized_by_uuid", "process", type_="foreignkey")
    for col in ("finalized_by_uuid", "finalized_at", "output_history", "estimated_outputs", "output_status"):
        op.drop_column("process", col)
