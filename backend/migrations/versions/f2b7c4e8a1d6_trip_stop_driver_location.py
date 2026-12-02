"""Trip stop driver location: where the driver's phone was when a manual stop was
added or a routed stop completed, and how the stop came onto the trip.

New nullable columns only; existing rows keep NULL (their origin is inferred
when read, and their driver position comes from the trip's location pings).

Revision ID: f2b7c4e8a1d6
Revises: e5a8c1d3b7f2
"""
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry

revision = "f2b7c4e8a1d6"
down_revision = "e5a8c1d3b7f2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("trip_stop", sa.Column("origin", sa.String(32), nullable=True))
    op.add_column(
        "trip_stop",
        sa.Column(
            "driver_coordinates",
            Geometry("POINT", srid=4326, spatial_index=False),
            nullable=True,
        ),
    )
    op.add_column("trip_stop", sa.Column("driver_accuracy_m", sa.Float(), nullable=True))
    op.add_column("trip_stop", sa.Column("driver_located_at", sa.DateTime(), nullable=True))


def downgrade():
    op.drop_column("trip_stop", "driver_located_at")
    op.drop_column("trip_stop", "driver_accuracy_m")
    op.drop_column("trip_stop", "driver_coordinates")
    op.drop_column("trip_stop", "origin")
