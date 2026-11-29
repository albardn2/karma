"""HR attendance: an RFID card per employee, a log of scans and admin manual
entries (wrong ones are voided, never deleted), and a per-company working-hours
policy.

Revision ID: c5f1a7d3e9b2
Revises: b3d9e1f4a2c7
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c5f1a7d3e9b2"
down_revision = "b3d9e1f4a2c7"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("employee", sa.Column("rfid_code", sa.String(length=128), nullable=True))
    op.create_index(
        "uq_employee_account_rfid_code",
        "employee",
        ["account_uuid", "rfid_code"],
        unique=True,
        postgresql_where=sa.text("rfid_code IS NOT NULL AND is_deleted = false"),
    )

    op.create_table(
        "attendance_event",
        sa.Column("uuid", sa.String(length=36), primary_key=True),
        sa.Column("account_uuid", sa.String(length=36), sa.ForeignKey("account.uuid"), nullable=False),
        sa.Column("employee_uuid", sa.String(length=36), sa.ForeignKey("employee.uuid"), nullable=False),
        sa.Column("scanned_at", sa.DateTime(), nullable=False),
        sa.Column("business_day", sa.Date(), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("rfid_code", sa.String(length=128), nullable=True),
        sa.Column("recorded_by_uuid", sa.String(length=36), sa.ForeignKey("user.uuid"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("voided_at", sa.DateTime(), nullable=True),
        sa.Column("voided_by_uuid", sa.String(length=36), sa.ForeignKey("user.uuid"), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("direction IN ('in', 'out')", name="ck_attendance_event_direction"),
    )
    op.create_index("ix_attendance_event_account_day", "attendance_event",
                    ["account_uuid", "business_day"])
    op.create_index("ix_attendance_event_account_employee_scanned", "attendance_event",
                    ["account_uuid", "employee_uuid", "scanned_at"])

    op.create_table(
        "attendance_policy",
        sa.Column("uuid", sa.String(length=36), primary_key=True),
        sa.Column("account_uuid", sa.String(length=36), sa.ForeignKey("account.uuid"),
                  nullable=False, unique=True),
        sa.Column("work_start", sa.Time(), nullable=False),
        sa.Column("work_end", sa.Time(), nullable=False),
        sa.Column("late_grace_minutes", sa.Integer(), nullable=False),
        sa.Column("weekend_days", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by_uuid", sa.String(length=36), sa.ForeignKey("user.uuid"), nullable=True),
    )


def downgrade():
    op.drop_table("attendance_policy")
    op.drop_index("ix_attendance_event_account_employee_scanned", table_name="attendance_event")
    op.drop_index("ix_attendance_event_account_day", table_name="attendance_event")
    op.drop_table("attendance_event")
    op.drop_index("uq_employee_account_rfid_code", table_name="employee")
    op.drop_column("employee", "rfid_code")
