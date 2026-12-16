"""Migrations: apply cleanly, match the models, roll back."""

import pytest
from flask import Flask
from flask_migrate import check, downgrade, upgrade
from sqlalchemy import inspect

from app.extensions import db


@pytest.fixture
def migrated(app: Flask):
    with app.app_context():
        upgrade()
        yield
        db.session.remove()


def table_names() -> set[str]:
    return set(inspect(db.engine).get_table_names())


@pytest.mark.usefixtures("migrated")
def test_upgrade_creates_the_tables():
    assert {"users", "alembic_version"} <= table_names()


@pytest.mark.usefixtures("migrated")
def test_migrations_match_the_models():
    """Fails when a model changed without a migration: run `flask db migrate`."""
    check()


@pytest.mark.usefixtures("migrated")
def test_downgrade_removes_everything():
    downgrade(revision="base")
    assert table_names() <= {"alembic_version"}
