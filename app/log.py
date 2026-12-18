"""Logging: structlog events on top of the standard logging module, as text to stderr.

    log = structlog.get_logger("app.auth")
    log.info("sign_in", outcome="ok", user_id=1)

Logs of Flask, SQLAlchemy and gunicorn go through the same formatter. Never log passwords or tokens.
"""

import logging
import sys

import structlog
from flask import Flask, request
from flask.logging import default_handler
from structlog.contextvars import bind_contextvars, clear_contextvars, merge_contextvars
from structlog.typing import Processor

# Applied to every entry: ours (structlog) and foreign (standard logging)
SHARED_PROCESSORS: list[Processor] = [
    merge_contextvars,  # per-request fields, e.g. ip
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
]


def console_formatter(colors: bool) -> logging.Formatter:
    # To switch to JSON later: structlog.processors.JSONRenderer() instead of ConsoleRenderer
    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=SHARED_PROCESSORS,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(colors=colors),
        ],
    )


def init_app(app: Flask) -> None:
    structlog.configure(
        processors=[*SHARED_PROCESSORS, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,  # tests replace the processors with structlog.testing.capture_logs
    )

    @app.before_request
    def bind_request_context() -> None:
        clear_contextvars()
        bind_contextvars(ip=request.remote_addr)

    if app.testing:  # pytest collects the logs itself
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(console_formatter(colors=app.debug and sys.stderr.isatty()))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(app.config["LOG_LEVEL"])
    app.logger.removeHandler(default_handler)  # otherwise Flask's own handler prints every line twice
