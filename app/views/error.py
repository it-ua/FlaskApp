"""Error pages on the base layout (the "Handling Application Errors" pattern of the Flask documentation)."""

from flask import Flask, render_template
from werkzeug.exceptions import HTTPException

MESSAGES = {
    400: "Некоректний запит",
    403: "Доступ заборонено",
    404: "Сторінку не знайдено",
}


def render_error(error: HTTPException) -> tuple[str, int]:
    code = error.code or 500
    return render_template("error.html", code=code, message=MESSAGES[code]), code


def init_app(app: Flask) -> None:
    for code in MESSAGES:
        app.register_error_handler(code, render_error)
