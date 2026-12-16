from flask import Flask

import app.models  # noqa: F401  (registers the tables and the user loader)
from app import security
from app.config import load_config
from app.extensions import csrf, db, login_manager, mail, migrate
from app.views import main


def create_app(env: str | None = None) -> Flask:
    """Application factory. `env`: testing, development or production (default: APP_ENV)."""
    app = Flask(__name__)
    app.config.from_mapping(load_config(env))

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    mail.init_app(app)
    security.init_app(app)

    app.register_blueprint(main.bp)

    return app
