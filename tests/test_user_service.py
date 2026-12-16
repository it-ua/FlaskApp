"""User service: creating users with an invitation, finding them by login."""

import pytest

from app.extensions import db
from app.models import Role, Token, TokenPurpose, User
from app.services.user import UserError, create_user, find_by_login, reissue_invite

pytestmark = pytest.mark.usefixtures("database")


def test_create_user_without_password_and_with_invitation():
    user, raw = create_user("Ann", "Ann@Example.com", Role.ADMIN)
    assert (user.name, user.email, user.role) == ("ann", "ann@example.com", Role.ADMIN)
    assert not user.is_activated
    assert Token.find(raw, TokenPurpose.INVITE) is not None
    assert User.count() == 1


@pytest.mark.parametrize(("name", "email"), [("ann", "other@example.com"), ("other", "ANN@example.com")])
def test_name_and_email_must_be_free(name: str, email: str):
    create_user("ann", "ann@example.com")
    with pytest.raises(UserError, match="already"):
        create_user(name, email)
    assert User.count() == 1


def test_invalid_data_is_reported_and_nothing_is_saved():
    with pytest.raises(UserError):
        create_user("a b", "ann@example.com")
    assert User.count() == 0
    assert Token.count() == 0


@pytest.mark.parametrize("login", ["ann", "ANN", "ann@example.com", " Ann@Example.COM "])
def test_find_by_login_accepts_name_or_email(login: str):
    user, _ = create_user("ann", "ann@example.com")
    assert find_by_login(login) is user


def test_find_by_login_unknown():
    assert find_by_login("nobody") is None
    assert find_by_login("") is None


def test_reissue_invite_replaces_the_old_one():
    user, old = create_user("ann", "ann@example.com")
    new = reissue_invite(user)
    assert Token.find(old, TokenPurpose.INVITE) is None
    assert Token.find(new, TokenPurpose.INVITE) is not None


def test_activated_user_gets_no_invite():
    user, _ = create_user("ann", "ann@example.com")
    user.set_password("correct horse battery")
    db.session.commit()
    with pytest.raises(UserError, match="already activated"):
        reissue_invite(user)
