"""HTTP security: response headers, allowed Host, work behind a reverse proxy."""

from collections.abc import Iterator

import pytest
from flask import Flask, request

from app import create_app
from app.views.auth import public

HOST = "example.com"


@pytest.fixture
def production_app(monkeypatch: pytest.MonkeyPatch) -> Iterator[Flask]:
    monkeypatch.setenv("SECRET_KEY", "k" * 16 + "7f3a9c1e5b8d2046" * 2)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:password@db:5432/db")
    monkeypatch.setenv("ALLOWED_HOSTS", HOST)
    monkeypatch.setenv("PUBLIC_URL", f"https://{HOST}")
    app = create_app("production")
    app.add_url_rule(
        "/probe",
        endpoint="probe",
        view_func=public(lambda: {"scheme": request.scheme, "remote_addr": request.remote_addr}),
    )
    yield app


# --- headers on every response ---


def test_content_security_policy_allows_only_own_origin(app: Flask):
    csp = app.test_client().get("/health").headers["Content-Security-Policy"]
    directives = dict(d.strip().split(" ", 1) for d in csp.split(";"))
    assert directives["default-src"] == "'self'"
    assert directives["script-src"] == "'self'"
    assert directives["object-src"] == "'none'"
    assert directives["frame-ancestors"] == "'none'"
    assert directives["form-action"] == "'self'"
    assert directives["base-uri"] == "'self'"
    assert "unsafe-inline" not in csp
    assert "unsafe-eval" not in csp


def test_content_type_sniffing_is_disabled(app: Flask):
    assert app.test_client().get("/health").headers["X-Content-Type-Options"] == "nosniff"


def test_framing_is_denied(app: Flask):
    assert app.test_client().get("/health").headers["X-Frame-Options"] == "DENY"


def test_referrer_does_not_leak_urls_to_other_sites(app: Flask):
    """Password and invitation links carry tokens in the URL."""
    assert app.test_client().get("/health").headers["Referrer-Policy"] == "same-origin"


def test_security_headers_are_on_error_responses(app: Flask):
    response = app.test_client().get("/no-such-page")
    assert response.status_code == 404
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "Content-Security-Policy" in response.headers


# --- HSTS ---


def test_hsts_only_in_production(app: Flask, production_app: Flask):
    assert "Strict-Transport-Security" not in app.test_client().get("/health").headers
    response = production_app.test_client().get("/health", base_url=f"https://{HOST}")
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000"


# --- allowed Host ---


def test_production_rejects_unknown_host(production_app: Flask):
    assert production_app.test_client().get("/health", base_url="https://evil.test").status_code == 400


def test_production_accepts_allowed_host(production_app: Flask):
    assert production_app.test_client().get("/health", base_url=f"https://{HOST}").status_code == 200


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
    development_app.add_url_rule("/probe", endpoint="probe", view_func=public(lambda: {"scheme": request.scheme}))
    headers = {"X-Forwarded-Proto": "https"}
    assert development_app.test_client().get("/probe", headers=headers).get_json() == {"scheme": "http"}


@pytest.fixture
def development_app(monkeypatch: pytest.MonkeyPatch) -> Flask:
    monkeypatch.setenv("SECRET_KEY", "development-only-key")
    return create_app("development")
