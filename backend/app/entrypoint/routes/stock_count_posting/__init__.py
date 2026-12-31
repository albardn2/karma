from flask import Blueprint

stock_count_posting_blueprint = Blueprint('stock_count_posting', __name__)

from . import routes
