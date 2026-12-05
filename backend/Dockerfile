# syntax=docker/dockerfile:1

# One image, three entrypoints: the Cloud Run service `api` uses the default CMD,
# the jobs `migrate` and `ingest` override it with `command`/`args` (infra/jobs.tf).

# ---- build stage: resolve and install dependencies with uv -------------------
FROM python:3.12-slim-trixie AS builder

# uv is copied from its official image (pinned) instead of pip-installed.
COPY --from=ghcr.io/astral-sh/uv:0.11.12 /uv /uvx /bin/

# COMPILE_BYTECODE: .pyc files are built now, so cold starts on Cloud Run skip compilation.
# LINK_MODE=copy: the cache is a mount, so hardlinks into the venv would not survive.
# PYTHON_DOWNLOADS=never: use the interpreter of the base image, the same one the runtime has.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Layer 1: third-party dependencies only. It is rebuilt only when pyproject.toml
# or uv.lock change, not on every code change.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev --no-install-project

# Layer 2: the whole backend directory (app/, migrations/, alembic.ini, ...), so
# new top-level files need no Dockerfile change. .dockerignore keeps junk out.
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# ---- runtime stage: interpreter + venv + code, nothing else ------------------
FROM python:3.12-slim-trixie AS runtime

# The venv lives at the same path as in the build stage, so its shebangs and the
# python symlink (/usr/local/bin/python3.12, same base image) stay valid.
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

# Non-root user. /app stays owned by root and read-only for this user: a compromised
# process cannot rewrite the code it runs.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /app /app

USER app

# Cloud Run injects PORT (8080). `sh -c exec` expands the variable and still makes
# fastapi PID 1, so it receives SIGTERM on scale-down and shuts down cleanly.
CMD ["sh", "-c", "exec fastapi run app/main.py --host 0.0.0.0 --port ${PORT}"]
