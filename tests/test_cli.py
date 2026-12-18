"""`flask users` commands: the first admin, invitation and password reset links."""

import re

import pytest
from flask import Flask

from app.models import Role, Token, TokenPurpose, User

pytestmark = pytest.mark.usefixtures("database")


def run(app: Flask, *args: str):
    return app.test_cli_runner().invoke(args=["users", *args])


def printed_token(output: str, label: str = "Invitation link") -> str:
    match = re.search(rf"{label}: http://localhost:5000/(invite|reset)/(\S+)", output)
    assert match, output
    return match.group(2)


def test_create_admin(app: Flask):
    result = run(app, "create-admin", "Ann", "ann@example.com")
    assert result.exit_code == 0, result.output
    user = User.get(1)
    assert user is not None
    assert (user.name, user.role, user.is_activated) == ("ann", Role.ADMIN, False)
    assert Token.find(printed_token(result.output), TokenPurpose.INVITE) is not None
    assert "24 hours" in result.output


def test_create_admin_with_taken_name_fails(app: Flask):
    run(app, "create-admin", "ann", "ann@example.com")
    result = run(app, "create-admin", "ann", "other@example.com")
    assert result.exit_code != 0
    assert "already" in result.output
    assert User.count() == 1


def test_create_admin_with_invalid_name_fails(app: Flask):
    result = run(app, "create-admin", "a b", "ann@example.com")
    assert result.exit_code != 0
    assert "Error" in result.output
    assert User.count() == 0


def test_invite_reissues_token_by_name_or_email(app: Flask):
    old = printed_token(run(app, "create-admin", "ann", "ann@example.com").output)
    result = run(app, "invite", "ANN@example.com")
    assert result.exit_code == 0, result.output
    assert Token.find(old, TokenPurpose.INVITE) is None
    assert Token.find(printed_token(result.output), TokenPurpose.INVITE) is not None


def test_invite_unknown_user_fails(app: Flask):
    result = run(app, "invite", "nobody")
    assert result.exit_code != 0
    assert "not found" in result.output


# --- full links ---


def test_printed_link_opens_the_password_page(app: Flask):
    output = run(app, "create-admin", "ann", "ann@example.com").output
    link = re.search(r"Invitation link: (\S+)", output)
    assert link
    path = link.group(1).removeprefix("http://localhost:5000")
    assert app.test_client().get(path).status_code == 200


def test_reset_link_for_an_activated_user(app: Flask):
    run(app, "create-admin", "ann", "ann@example.com")
    user = User.get(1)
    assert user is not None
    user.set_password("correct horse battery")
    result = run(app, "reset-link", "ann")
    assert result.exit_code == 0, result.output
    raw = printed_token(result.output, "Password reset link")
    assert Token.find(raw, TokenPurpose.PASSWORD_RESET) is not None
    assert "30 minutes" in result.output


def test_reset_link_needs_an_activated_user(app: Flask):
    run(app, "create-admin", "ann", "ann@example.com")
    result = run(app, "reset-link", "ann")
    assert result.exit_code != 0
    assert "invite" in result.output


def test_reset_link_for_unknown_user_fails(app: Flask):
    result = run(app, "reset-link", "nobody")
    assert result.exit_code != 0
    assert "not found" in result.output
