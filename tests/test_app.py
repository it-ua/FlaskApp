import pytest
from flask import Flask
from sqlalchemy import text

from app import create_app
from app.extensions import db


@pytest.fixture
def app() -> Flask:
    return create_app("testing")


def test_extensions_are_initialised(app: Flask):
    assert {"sqlalchemy", "migrate", "csrf", "mail"} <= set(app.extensions)
    assert hasattr(app, "login_manager")


def test_database_is_reachable(app: Flask):
    with app.app_context():
        assert db.session.scalar(text("SELECT 1")) == 1


def test_health_endpoint(app: Flask):
    response = app.test_client().get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_post_without_csrf_token_is_rejected(app: Flask):
    app.add_url_rule("/probe", view_func=lambda: "accepted", methods=["POST"], endpoint="probe")
    assert app.test_client().post("/probe").status_code == 400
