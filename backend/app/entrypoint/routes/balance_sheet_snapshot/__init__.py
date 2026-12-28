from flask import Blueprint

# The blueprint NAME is the ACL endpoint key (see permissions.py RESOURCES) —
# it is what before_request checks, not the url_prefix. Renaming this without
# updating RESOURCES silently disables the permission check for this resource.
balance_sheet_snapshot_blueprint = Blueprint('balance_sheet_snapshot', __name__)

from . import routes
