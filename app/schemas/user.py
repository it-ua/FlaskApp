"""Query parameters of the user list."""

from pydantic import Field

from app.models.user import EMAIL_MAX_LENGTH
from app.schemas.pagination import PageQuery


class UserListQuery(PageQuery):
    # Part of a login name or email
    q: str = Field(default="", max_length=EMAIL_MAX_LENGTH)
