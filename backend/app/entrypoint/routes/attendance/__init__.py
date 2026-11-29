from flask import Blueprint

attendance_blueprint = Blueprint('attendance', __name__)

from . import routes  # noqa: E402,F401  (registers the routes)
