"""Service area names: unique per company, not across the whole platform.

The original migration (f0bc3fa89804) put a plain UNIQUE (name) on the table,
so one company's "North 1" blocked every other company from using that name.
Nothing needs that: every lookup by name goes through a tenant-scoped
repository. Within a company the name still has to be unique, deleted rows
included — trips and workflow results store area NAMES, and the router
resolves them without an is_deleted filter (domains/service_area/geometry.py),
so a live area reusing a deleted one's name would merge both shapes into one
route.

Existing data cannot violate the new constraint: names are unique across the
platform today, so they are already unique within each company.

Revision ID: d8a2f6c41e07
Revises: c5f1a8d2e6b9
"""
import sqlalchemy as sa
from alembic import op

revision = "d8a2f6c41e07"
down_revision = "c5f1a8d2e6b9"
branch_labels = None
depends_on = None

TABLE = "service_area"
NEW = "uq_service_area_account_uuid_name"


def _global_name_constraint(bind):
    """The original constraint was unnamed, so Postgres named it
    (service_area_name_key locally). Found by its columns rather than trusting
    that every database picked the same name."""
    for uc in sa.inspect(bind).get_unique_constraints(TABLE):
        if uc["column_names"] == ["name"]:
            return uc["name"]
    return None


def upgrade():
    old = _global_name_constraint(op.get_bind())
    if old:
        op.drop_constraint(old, TABLE, type_="unique")
    op.create_unique_constraint(NEW, TABLE, ["account_uuid", "name"])


def downgrade():
    bind = op.get_bind()
    clashes = bind.execute(sa.text(
        "SELECT name FROM service_area GROUP BY name HAVING COUNT(*) > 1 ORDER BY name"
    )).scalars().all()
    if clashes:
        # Renaming somebody's areas to make the old constraint fit is a data
        # decision, not something a downgrade should do silently.
        raise RuntimeError(
            "Cannot restore the platform-wide unique name: these names are used "
            f"by more than one company: {', '.join(clashes)}"
        )
    op.drop_constraint(NEW, TABLE, type_="unique")
    op.create_unique_constraint("service_area_name_key", TABLE, ["name"])
