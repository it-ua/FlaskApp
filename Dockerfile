# syntax=docker/dockerfile:1
# Production image: gunicorn serving the application as a non-root user.
# Build: docker build -t flaskapp .   (compose.prod.yaml builds it too)

# uv, pinned: copies its binary only
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# Python dependencies from uv.lock into /app/.venv (the uv Docker guide: no dev tools, compiled bytecode)
FROM python:3.14.11-slim-trixie AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# CSS: the pinned Tailwind standalone CLI and daisyUI (checksum verified by the script) scan the templates
FROM python:3.14.11-slim-trixie AS css
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl openssl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY scripts/tailwind.sh scripts/
COPY assets assets
COPY app app
RUN scripts/tailwind.sh build

FROM python:3.14.11-slim-trixie
RUN groupadd --system app && useradd --system --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY app app
COPY migrations migrations
COPY gunicorn.conf.py .
COPY --from=css /src/app/static/css/app.css app/static/css/app.css
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
ENV APP_ENV=production
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["gunicorn"]
