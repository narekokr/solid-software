import os

from flask import Flask

from shop.api import payments_api
from shop.db import db

DEFAULT_DATABASE_URL = "postgresql+psycopg2://shop:shop@localhost:5433/shop"


def create_app(database_url: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url or os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    db.init_app(app)
    app.register_blueprint(payments_api)
    return app
