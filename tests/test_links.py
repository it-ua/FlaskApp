"""Links for messages and the command line: built from PUBLIC_URL, never from the request's Host."""

import pytest
from flask import Flask

from app.models import TokenPurpose
from app.services.link import password_link


@pytest.mark.parametrize(
    ("purpose", "path"), [(TokenPurpose.INVITE, "/invite/abc"), (TokenPurpose.PASSWORD_RESET, "/reset/abc")]
)
def test_link_outside_a_request(app: Flask, purpose: TokenPurpose, path: str):
    with app.app_context():
        assert password_link("abc", purpose) == f"http://localhost:5000{path}"


def test_link_keeps_a_path_prefix(app: Flask):
    app.config["PUBLIC_URL"] = "https://example.com/portal"
    with app.app_context():
        assert password_link("abc", TokenPurpose.INVITE) == "https://example.com/portal/invite/abc"


def test_link_ignores_the_host_of_the_request(app: Flask):
    with app.test_request_context("/", base_url="http://evil.test"):
        assert password_link("abc", TokenPurpose.INVITE) == "http://localhost:5000/invite/abc"
