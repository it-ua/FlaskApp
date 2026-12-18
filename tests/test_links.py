"""Links for the command line and messages: Flask url_for with SERVER_NAME."""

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


def test_link_uses_server_name_not_the_request_host(app: Flask):
    with app.test_request_context("/", base_url="http://evil.test"):
        assert password_link("abc", TokenPurpose.INVITE) == "http://localhost:5000/invite/abc"
