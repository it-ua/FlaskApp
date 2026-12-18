"""Production image and gunicorn: what can be checked without Docker (the image itself is built in CI)."""

import logging
import logging.config
import re
import runpy
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text()


@pytest.fixture
def gunicorn_config() -> dict:
    return runpy.run_path(str(ROOT / "gunicorn.conf.py"))


# --- gunicorn ---


def test_gunicorn_serves_the_application_factory(gunicorn_config: dict):
    assert gunicorn_config["wsgi_app"] == "app:create_app()"
    assert gunicorn_config["bind"] == ["0.0.0.0:8000"]


def test_gunicorn_has_no_control_socket(gunicorn_config: dict):
    """gunicornc needs a writable home directory, which the non-root user of the image does not have."""
    assert gunicorn_config["control_socket_disable"] is True


@pytest.fixture
def restore_logging() -> Iterator[None]:
    loggers = [logging.getLogger(), logging.getLogger("gunicorn.error"), logging.getLogger("gunicorn.access")]
    saved = [(logger, logger.handlers[:], logger.level, logger.propagate) for logger in loggers]
    yield
    for logger, handlers, level, propagate in saved:
        logger.handlers[:] = handlers
        logger.setLevel(level)
        logger.propagate = propagate


@pytest.mark.usefixtures("restore_logging")
def test_gunicorn_logs_go_through_the_structlog_formatter(gunicorn_config: dict, capsys: pytest.CaptureFixture[str]):
    logging.config.dictConfig(gunicorn_config["logconfig_dict"])
    logging.getLogger("gunicorn.error").info("Booting worker with pid: %s", 7)
    line = capsys.readouterr().err
    assert re.search(r"^\d{4}-\d\d-\d\dT\S+Z \[info\s*\] Booting worker with pid: 7\s+\[gunicorn.error\]", line)


# --- image ---


def test_images_are_pinned_to_versions():
    images = re.findall(r"^FROM (\S+)", DOCKERFILE, re.MULTILINE)
    assert images, "no FROM lines"
    for image in images:
        if ":" not in image:  # a stage of this Dockerfile
            continue
        assert re.search(r":\d+\.\d+(\.\d+)?", image), f"{image} is not pinned to a version"


def test_dependencies_come_from_the_lock_file_without_dev_tools():
    assert "uv sync --locked --no-dev" in DOCKERFILE


def test_css_is_built_in_the_image():
    assert "scripts/tailwind.sh build" in DOCKERFILE


def test_runs_as_production_without_root():
    assert "ENV APP_ENV=production" in DOCKERFILE
    users = re.findall(r"^USER (\S+)", DOCKERFILE, re.MULTILINE)
    assert users and users[-1] not in {"root", "0"}


def test_health_is_checked():
    instruction = re.search(r"^HEALTHCHECK (?:.*\\\n)*.*$", DOCKERFILE, re.MULTILINE)  # with continuation lines
    assert instruction
    assert "/health" in instruction.group(0)


def test_secrets_and_local_files_stay_out_of_the_image():
    ignored = (ROOT / ".dockerignore").read_text().split()
    for path in (".env", ".git", ".venv", "bin", "tests", "app/static/css/app.css"):
        assert path in ignored


@pytest.mark.usefixtures("restore_logging")
def test_gunicorn_leaves_the_access_log_to_nginx(gunicorn_config: dict, capsys: pytest.CaptureFixture[str]):
    logging.config.dictConfig(gunicorn_config["logconfig_dict"])
    logging.getLogger("gunicorn.access").info('172.19.0.1 - - "GET /health HTTP/1.1" 200 16')
    assert capsys.readouterr().err == ""


# --- compose.prod.yaml ---


@pytest.fixture
def prod() -> dict:
    return yaml.safe_load((ROOT / "compose.prod.yaml").read_text())


def test_production_project_is_separate_from_development(prod: dict):
    """Its own project name: containers and volumes never mix with those of compose.yaml."""
    assert prod["name"] == "flaskapp-prod"


def test_database_is_not_published(prod: dict):
    assert "ports" not in prod["services"]["db"]
    assert prod["services"]["db"]["healthcheck"]


def test_migrations_run_once_before_the_application(prod: dict):
    services = prod["services"]
    assert services["migrate"]["command"] == ["flask", "db", "upgrade"]
    assert services["migrate"]["restart"] == "no"
    assert services["migrate"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert services["app"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"


def test_application_runs_as_production_against_the_container_database(prod: dict):
    for name in ("migrate", "app"):
        environment = prod["services"][name]["environment"]
        assert environment["APP_ENV"] == "production", "wins over APP_ENV in .env"
        assert environment["DATABASE_URL"].startswith("postgresql+psycopg://")
        assert "@db:5432/db" in environment["DATABASE_URL"]


def test_application_is_not_published(prod: dict):
    """Only Nginx is reachable from outside."""
    assert "ports" not in prod["services"]["app"]
    assert prod["services"]["app"]["restart"] == "unless-stopped"
