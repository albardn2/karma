"""make fixed_asset.material_uuid optional

A fixed asset entered by hand (a building, office furniture) is not always a
catalogued material, but the column was NOT NULL, so every asset had to point
at a material even when nothing matched.

Existing rows all have a material, so nothing to backfill.

Revision ID: b6e2d8f4a3c1
Revises: a4c7e2d9f1b3
Create Date: 2026-12-28 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b6e2d8f4a3c1'
down_revision = 'a4c7e2d9f1b3'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column('fixed_asset', 'material_uuid',
                    existing_type=sa.String(length=36), nullable=True)


def downgrade():
    # Assets created without a material have no value to put back; refuse rather
    # than guess one or delete them.
    conn = op.get_bind()
    missing = conn.execute(sa.text(
        "SELECT count(*) FROM fixed_asset WHERE material_uuid IS NULL"
    )).scalar()
    if missing:
        raise RuntimeError(
            f"{missing} fixed asset(s) have no material; link or delete them before downgrading"
        )
    op.alter_column('fixed_asset', 'material_uuid',
                    existing_type=sa.String(length=36), nullable=False)
