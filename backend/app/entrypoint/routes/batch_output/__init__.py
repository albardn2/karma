from flask import Blueprint

batch_output_blueprint = Blueprint('batch_output', __name__)

from . import routes
