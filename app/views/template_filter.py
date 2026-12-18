"""Jinja filters (registered with Flask's add_template_filter)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, current_app


def local_datetime(value: datetime | None) -> str:
    """A UTC time from the database in the TIMEZONE of the configuration, or a dash when there is none."""
    if value is None:
        return "—"
    return value.astimezone(ZoneInfo(current_app.config["TIMEZONE"])).strftime("%d.%m.%Y %H:%M")


def init_app(app: Flask) -> None:
    app.add_template_filter(local_datetime)
