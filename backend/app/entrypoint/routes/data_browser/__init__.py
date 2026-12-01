from flask import Blueprint

# Read-only, SE16-style raw table viewer for the it_support ("IT Admin"), admin
# and superuser roles. Not in RESOURCE_SET on purpose: no permission checklist can
# grant it; the only gate is data_browser_access_required on every route.
data_browser_blueprint = Blueprint('data_browser', __name__)

# Import routes so they are registered with the blueprint
from . import routes
