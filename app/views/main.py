from flask import Blueprint, render_template

from app.views.auth import public

bp = Blueprint("main", __name__)


@bp.get("/")
def index() -> str:
    return render_template("main/index.html")


@bp.get("/health")
@public
def health() -> dict[str, str]:
    return {"status": "ok"}
