"""gunicorn settings for production (read from the working directory: `gunicorn` with no arguments).

Workers: gunicorn's standard WEB_CONCURRENCY variable (default 1). The access log is written by Nginx in front.
"""

wsgi_app = "app:create_app()"
bind = ["0.0.0.0:8000"]
# The control socket (gunicornc) is not needed in a container: Docker restarts and scales it
control_socket_disable = True

# gunicorn's own messages (start, workers, errors) in the format of the application log (app/log.py)
logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"console": {"()": "app.log.console_formatter", "colors": False}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "console", "stream": "ext://sys.stderr"}},
    "root": {"level": "INFO", "handlers": ["console"]},
    "loggers": {
        "gunicorn.error": {"level": "INFO", "handlers": ["console"], "propagate": False},
        # Requests are logged by Nginx; gunicorn writes its access log at INFO, so WARNING turns it off
        "gunicorn.access": {"level": "WARNING", "handlers": ["console"], "propagate": False},
    },
}
