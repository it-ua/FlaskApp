"""Base layout: local assets only, no inline scripts, CSRF token for htmx requests."""

import json
import re
from pathlib import Path

from flask import Flask

STATIC = Path(__file__).parent.parent / "app" / "static"
HTMX_VERSION = "4.0.2"


# /login: a public page on the base layout (every other page needs sign-in)
def page(app: Flask) -> str:
    return app.test_client().get("/login").get_data(as_text=True)


def test_htmx_is_pinned_and_local():
    assert f'version="{HTMX_VERSION}"' in (STATIC / "js" / "htmx.min.js").read_text()


def test_public_page_renders_base_layout(app: Flask):
    response = app.test_client().get("/login")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert '<html lang="uk">' in html
    assert 'href="/static/css/app.css"' in html
    assert 'src="/static/js/htmx.min.js"' in html


def test_no_inline_scripts_or_styles(app: Flask):
    """CSP forbids them: they would silently not run."""
    html = page(app)
    assert all("src=" in tag for tag in re.findall(r"<script[^>]*>", html))
    assert "<style" not in html
    assert " style=" not in html
    assert not re.search(r"\son\w+=", html), "inline event handlers"
    assert "hx-on" not in html, "hx-on needs unsafe-eval"


def test_no_external_assets(app: Flask):
    assert not re.search(r'(src|href)="(https?:)?//', page(app))


def csrf_header(app: Flask, client) -> dict[str, str]:
    html = client.get("/login").get_data(as_text=True)
    match = re.search(r"hx-headers:inherited='([^']+)'", html)
    assert match, "body must pass the CSRF header to every htmx request"
    return json.loads(match.group(1))


def test_htmx_request_with_csrf_header_is_accepted(app: Flask):
    app.add_url_rule("/probe", view_func=lambda: "accepted", methods=["POST"], endpoint="probe")
    client = app.test_client()
    headers = csrf_header(app, client) | {"HX-Request": "true"}
    response = client.post("/probe", headers=headers)
    assert response.status_code == 200


def test_htmx_request_with_foreign_csrf_token_is_rejected(app: Flask):
    app.add_url_rule("/probe", view_func=lambda: "accepted", methods=["POST"], endpoint="probe")
    headers = csrf_header(app, app.test_client())
    # a different client (another session) cannot reuse the token
    assert app.test_client().post("/probe", headers=headers).status_code == 400


def test_favicon_is_linked_and_served(app: Flask):
    """Without the link the browser requests /favicon.ico and logs a 404."""
    assert 'rel="icon" href="/static/img/favicon.svg"' in page(app)
    with app.test_client().get("/static/img/favicon.svg") as response:  # closes the served file
        assert response.status_code == 200


def test_navbar_is_a_labelled_landmark_with_home_link(app: Flask):
    html = page(app)
    nav = re.search(r'<nav class="navbar[^"]*" aria-label="([^"]+)">(.*?)</nav>', html, re.DOTALL)
    assert nav, "navbar must be a <nav> landmark with aria-label"
    assert nav.group(1) == "Головна навігація"
    assert re.search(r'<a [^>]*href="/"[^>]*>FlaskApp</a>', nav.group(2))


def test_app_name_comes_from_config(app: Flask):
    app.config["APP_NAME"] = "Портал"
    html = page(app)
    assert "<title>Вхід · Портал</title>" in html
    assert re.search(r'<a [^>]*href="/"[^>]*>Портал</a>', html)
    assert "FlaskApp" not in html


def test_navbar_comes_before_main_content(app: Flask):
    html = page(app)
    assert html.index("<nav") < html.index("<main")
