"""`flask users` commands: the first admin and new invitations."""

import re

import pytest
from flask import Flask

from app.models import Role, Token, TokenPurpose, User

pytestmark = pytest.mark.usefixtures("database")


def run(app: Flask, *args: str):
    return app.test_cli_runner().invoke(args=["users", *args])


def printed_token(output: str) -> str:
    match = re.search(r"Invitation token: (\S+)", output)
    assert match, output
    return match.group(1)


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
