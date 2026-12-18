"""User list: query parameters (pydantic) and the service (search, pagination)."""

import pytest
from pydantic import ValidationError
from werkzeug.exceptions import NotFound

from app.extensions import db
from app.models import User
from app.schemas.user import UserListQuery
from app.services.user import list_users

# --- query parameters ---


def test_query_defaults():
    assert UserListQuery.model_validate({}) == UserListQuery(q="", page=1)


def test_query_from_request_arguments():
    """Request arguments are strings; the search is stripped."""
    assert UserListQuery.model_validate({"q": "  ann ", "page": "3"}) == UserListQuery(q="ann", page=3)


@pytest.mark.parametrize("args", [{"page": "0"}, {"page": "-1"}, {"page": "two"}, {"q": "x" * 255}])
def test_invalid_query_is_rejected(args: dict[str, str]):
    with pytest.raises(ValidationError):
        UserListQuery.model_validate(args)


# --- service ---


def add_users(*names: str) -> None:
    db.session.add_all(User(name=name, email=f"{name}@example.com") for name in names)
    db.session.commit()


def names(query: UserListQuery, per_page: int = 20) -> list[str]:
    return [user.name for user in list_users(query, per_page)]


@pytest.mark.usefixtures("database")
def test_all_users_sorted_by_login():
    add_users("cat", "ann", "bob")
    assert names(UserListQuery()) == ["ann", "bob", "cat"]


@pytest.mark.usefixtures("database")
@pytest.mark.parametrize(("q", "found"), [("an", ["ann", "joanna"]), ("JOAN", ["joanna"]), ("example.org", ["bob"])])
def test_search_in_login_or_email(q: str, found: list[str]):
    add_users("ann", "joanna")
    db.session.add(User(name="bob", email="bob@example.org"))
    db.session.commit()
    assert names(UserListQuery(q=q)) == found


@pytest.mark.usefixtures("database")
@pytest.mark.parametrize("q", ["%", "_"])
def test_search_wildcards_are_plain_characters(q: str):
    add_users("ann", "a_b")
    assert names(UserListQuery(q=q)) == (["a_b"] if q == "_" else [])


@pytest.mark.usefixtures("database")
def test_pages():
    add_users("a01", "a02", "a03", "a04", "a05")
    page = list_users(UserListQuery(page=2), per_page=2)
    assert [user.name for user in page] == ["a03", "a04"]
    assert (page.total, page.pages, page.has_prev, page.has_next) == (5, 3, True, True)


@pytest.mark.usefixtures("database")
def test_page_past_the_end_is_not_found():
    add_users("ann")
    with pytest.raises(NotFound):
        list_users(UserListQuery(page=2), per_page=20)


@pytest.mark.usefixtures("database")
def test_first_page_of_an_empty_result_exists():
    assert names(UserListQuery(q="nobody")) == []
