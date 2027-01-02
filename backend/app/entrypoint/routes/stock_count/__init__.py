from flask import Blueprint

stock_count_blueprint = Blueprint('stock_count', __name__)

from . import routes
