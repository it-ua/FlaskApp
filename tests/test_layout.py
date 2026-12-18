"""Page layouts: the portal (sidebar, top bar, footer) and the sign-in layout."""

import re
from datetime import UTC, datetime

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.models import User
from tests.conftest import csrf_token, sign_in


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def signed_in(client: FlaskClient, user: User) -> FlaskClient:
    sign_in(client, user.name)
    return client


def sidebar(html: str) -> str:
    match = re.search(r'<div id="sidebar" class="drawer-side[^"]*">.*?</aside>', html, re.DOTALL)
    assert match, "no sidebar"
    return match.group(0)


def toggle(client: FlaskClient, next_: str = "/") -> None:
    response = client.post("/ui/sidebar", data={"next": next_, "csrf_token": csrf_token(client, "/")})
    assert response.status_code == 303


# --- portal layout ---


def test_sidebar_is_a_drawer_opened_by_a_button_on_mobile(signed_in: FlaskClient):
    html = signed_in.get("/").get_data(as_text=True)
    assert re.search(r'<div class="drawer lg:drawer-open">\s*<input id="sidebar-toggle" type="checkbox"', html)
    assert re.search(r'<label for="sidebar-toggle"[^>]*aria-label="Відкрити меню"', html)
    assert re.search(r'<label for="sidebar-toggle"[^>]*aria-label="Закрити меню"[^>]*class="drawer-overlay"', html)


def test_sidebar_navigation_marks_the_current_page(signed_in: FlaskClient):
    html = sidebar(signed_in.get("/account/password").get_data(as_text=True))
    assert '<nav aria-label="Головна навігація"' in html
    current = re.findall(r'<a [^>]*aria-current="page"[^>]*>(.*?)</a>', html, re.DOTALL)
    assert len(current) == 1
    assert "Змінити пароль" in current[0]
    assert 'href="/"' in html


def test_sidebar_shows_the_user_and_signs_out_with_post(signed_in: FlaskClient):
    html = sidebar(signed_in.get("/").get_data(as_text=True))
    assert "ann" in html
    assert re.search(r'<form method="post" action="/logout"', html)


def test_page_title_is_the_only_heading_in_the_top_bar(signed_in: FlaskClient):
    html = signed_in.get("/account/password").get_data(as_text=True)
    assert re.findall(r"<h1[^>]*>(.*?)</h1>", html) == ["Зміна пароля"]
    assert re.search(r"<header[^>]*>.*<h1", html, re.DOTALL)


def test_footer_names_the_application_and_the_year(signed_in: FlaskClient):
    html = signed_in.get("/").get_data(as_text=True)
    footer = re.search(r"<footer[^>]*>(.*?)</footer>", html, re.DOTALL)
    assert footer
    assert f"© {datetime.now(UTC).year} FlaskApp" in footer.group(1)


def test_skip_link_leads_to_the_content(signed_in: FlaskClient):
    html = signed_in.get("/").get_data(as_text=True)
    body = html[html.index("<body") :]
    assert re.search(r'<a [^>]*href="#main"', body[: body.index("drawer")])
    assert '<main id="main"' in html


# --- collapsing the sidebar ---


def test_sidebar_starts_expanded(signed_in: FlaskClient):
    html = sidebar(signed_in.get("/").get_data(as_text=True))
    assert "lg:w-16" not in html
    assert 'aria-label="Згорнути меню"' in html


def test_collapsed_sidebar_keeps_icons_and_shows_labels_as_tooltips(signed_in: FlaskClient):
    toggle(signed_in)
    html = sidebar(signed_in.get("/").get_data(as_text=True))
    assert "lg:w-16" in html
    assert 'aria-label="Розгорнути меню"' in html
    assert 'data-tip="Огляд"' in html
    assert "lg:overflow-visible" in html, "an open daisyUI drawer-side scrolls and would clip the tooltips"


def test_collapsing_is_remembered_until_toggled_again(signed_in: FlaskClient):
    toggle(signed_in)
    assert "lg:w-16" in sidebar(signed_in.get("/account/password").get_data(as_text=True))
    toggle(signed_in)
    assert "lg:w-16" not in sidebar(signed_in.get("/").get_data(as_text=True))


def test_toggle_returns_to_the_page_or_home(signed_in: FlaskClient):
    token = csrf_token(signed_in, "/")
    for next_, location in (("/users?q=a", "/users?q=a"), ("https://evil.test/", "/"), ("", "/")):
        response = signed_in.post("/ui/sidebar", data={"next": next_, "csrf_token": token})
        assert response.headers["Location"] == location


def test_toggle_form_works_with_and_without_htmx(signed_in: FlaskClient):
    html = sidebar(signed_in.get("/users?q=a").get_data(as_text=True))
    form = re.search(r'<form method="post" action="/ui/sidebar"[^>]*>(.*?)</form>', html, re.DOTALL)
    assert form, "a plain POST form without JavaScript"
    for attribute in ('hx-post="/ui/sidebar"', 'hx-target="#sidebar"', 'hx-select="#sidebar"', 'hx-swap="outerHTML"'):
        assert attribute in form.group(0)
    assert 'name="next" value="/users?q=a"' in form.group(1)
    assert 'name="csrf_token"' in form.group(1)


def test_toggle_needs_sign_in_and_post(client: FlaskClient, user: User):
    assert client.post("/ui/sidebar").status_code in (302, 400)  # sign-in redirect, or CSRF refusal first
    sign_in(client, user.name)
    assert client.get("/ui/sidebar").status_code == 405


# --- sign-in layout ---


@pytest.mark.usefixtures("database")
def test_sign_in_pages_have_no_sidebar(client: FlaskClient):
    for path in ("/login", "/forgot", "/invite/unknown"):
        html = client.get(path).get_data(as_text=True)
        assert "drawer" not in html, path
        assert '<main id="main"' in html, path
        assert re.search(r'<a [^>]*href="/"[^>]*>.*?FlaskApp.*?</a>', html, re.DOTALL), path


# --- error pages ---


def test_error_page_layout_follows_sign_in(client: FlaskClient, user: User):
    assert "drawer" not in client.get("/no-such-page").get_data(as_text=True)
    sign_in(client, user.name)
    assert "drawer" in client.get("/no-such-page").get_data(as_text=True)
