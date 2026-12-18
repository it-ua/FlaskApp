"""Query parameters of list pages."""

from pydantic import BaseModel, ConfigDict, Field


class PageQuery(BaseModel):
    # Request arguments are strings: pydantic converts "3" to 3 and rejects "two"
    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore", frozen=True)

    page: int = Field(default=1, ge=1)
