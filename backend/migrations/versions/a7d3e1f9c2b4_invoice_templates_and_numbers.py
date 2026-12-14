"""Invoice templates and per-company invoice numbers.

invoice_template holds how a company's printed invoice looks. Every invoice gets
an invoice_number, 1, 2, 3, ... per company: existing invoices (deleted ones
included, so no number is ever reused) are numbered in the order they were
created, and invoice_number_counter starts each company after its last one.

Revision ID: a7d3e1f9c2b4
Revises: f2b7c4e8a1d6
"""
import sqlalchemy as sa
from alembic import op

revision = "a7d3e1f9c2b4"
down_revision = "f2b7c4e8a1d6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "invoice_template",
        sa.Column("uuid", sa.String(36), primary_key=True),
        sa.Column("account_uuid", sa.String(36), sa.ForeignKey("account.uuid"), nullable=False),
        sa.Column("created_by_uuid", sa.String(36), sa.ForeignKey("user.uuid"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("paper_width_mm", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("company_name", sa.String(200), nullable=True),
        sa.Column("company_name_ar", sa.String(200), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("address_ar", sa.Text(), nullable=True),
        sa.Column("phone", sa.String(60), nullable=True),
        sa.Column("tax_id", sa.String(60), nullable=True),
        sa.Column("footer_text", sa.Text(), nullable=True),
        sa.Column("footer_text_ar", sa.Text(), nullable=True),
        sa.Column("show_customer", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_due_date", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("show_amount_due", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_notes", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_invoice_template_account_uuid", "invoice_template", ["account_uuid"])
    op.create_index(
        "uq_invoice_template_default",
        "invoice_template",
        ["account_uuid"],
        unique=True,
        postgresql_where=sa.text("is_default = true AND is_deleted = false"),
    )

    op.create_table(
        "invoice_number_counter",
        sa.Column("account_uuid", sa.String(36), sa.ForeignKey("account.uuid"), primary_key=True),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default="0"),
    )

    op.add_column("invoice", sa.Column("invoice_number", sa.Integer(), nullable=True))
    op.execute(
        """
        UPDATE invoice AS i
        SET invoice_number = n.num
        FROM (
            SELECT uuid,
                   ROW_NUMBER() OVER (PARTITION BY account_uuid ORDER BY created_at, uuid) AS num
            FROM invoice
        ) AS n
        WHERE i.uuid = n.uuid
        """
    )
    op.execute(
        """
        INSERT INTO invoice_number_counter (account_uuid, last_number)
        SELECT account_uuid, MAX(invoice_number) FROM invoice GROUP BY account_uuid
        """
    )
    op.alter_column("invoice", "invoice_number", nullable=False)
    op.create_unique_constraint(
        "uq_invoice_account_number", "invoice", ["account_uuid", "invoice_number"]
    )


def downgrade():
    op.drop_constraint("uq_invoice_account_number", "invoice", type_="unique")
    op.drop_column("invoice", "invoice_number")
    op.drop_table("invoice_number_counter")
    op.drop_index("uq_invoice_template_default", table_name="invoice_template")
    op.drop_index("ix_invoice_template_account_uuid", table_name="invoice_template")
    op.drop_table("invoice_template")
