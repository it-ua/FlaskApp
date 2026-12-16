from flask import Blueprint, render_template

bp = Blueprint("main", __name__)


@bp.get("/")
def index() -> str:
    # Public for now; closed behind login in stage 4
    return render_template("main/index.html")


@bp.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
