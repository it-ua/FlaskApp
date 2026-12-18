from pathlib import Path

from flask import Flask

from app import cli, log, models, security  # models: also registers the tables and the user loader
from app.config import load_config
from app.extensions import csrf, db, login_manager, mail, migrate
from app.views import auth, error, main, template_filter, user

# Absolute: commands and tests may run from another directory
MIGRATIONS = Path(__file__).parent.parent / "migrations"


def create_app(env: str | None = None) -> Flask:
    """Application factory. `env`: testing, development or production (default: APP_ENV)."""
    app = Flask(__name__)
    app.config.from_mapping(load_config(env))
    log.init_app(app)

    db.init_app(app)
    migrate.init_app(app, db, directory=str(MIGRATIONS), render_item=models.render_migration_item)
    login_manager.init_app(app)
    csrf.init_app(app)
    mail.init_app(app)
    security.init_app(app)

    auth.init_app(app)
    error.init_app(app)
    template_filter.init_app(app)
    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(user.bp)
    app.cli.add_command(cli.users)

    return app
