"""Work behind the reverse proxy (headers and the allowed Host are its job)."""

from collections.abc import Iterator

import pytest
from flask import Flask, request

from app import create_app

HOST = "example.com"


@pytest.fixture
def production_app(monkeypatch: pytest.MonkeyPatch) -> Iterator[Flask]:
    monkeypatch.setenv("SECRET_KEY", "k" * 16 + "7f3a9c1e5b8d2046" * 2)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:password@db:5432/db")
    monkeypatch.setenv("SERVER_NAME", HOST)
    app = create_app("production")
    app.add_url_rule(
        "/probe",
        endpoint="probe",
        view_func=lambda: {"scheme": request.scheme, "remote_addr": request.remote_addr},
    )
    yield app


# --- reverse proxy ---


def test_production_trusts_one_proxy(production_app: Flask):
    headers = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"}
    data = production_app.test_client().get("/probe", base_url=f"http://{HOST}", headers=headers).get_json()
    assert data == {"scheme": "https", "remote_addr": "203.0.113.7"}


def test_production_ignores_addresses_added_before_the_proxy(production_app: Flask):
    """A client can send its own X-Forwarded-For; only the value the proxy appended counts."""
    headers = {"X-Forwarded-For": "10.0.0.1, 203.0.113.7"}
    data = production_app.test_client().get("/probe", base_url=f"http://{HOST}", headers=headers).get_json()
    assert data["remote_addr"] == "203.0.113.7"


def test_development_does_not_trust_forwarded_headers(development_app: Flask):
    development_app.add_url_rule("/probe", endpoint="probe", view_func=lambda: {"scheme": request.scheme})
    headers = {"X-Forwarded-Proto": "https"}
    assert development_app.test_client().get("/probe", headers=headers).get_json() == {"scheme": "http"}


@pytest.fixture
def development_app(monkeypatch: pytest.MonkeyPatch) -> Flask:
    monkeypatch.setenv("SECRET_KEY", "development-only-key")
    return create_app("development")
