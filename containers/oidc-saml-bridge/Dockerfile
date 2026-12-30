FROM python:3.15.3-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

# UV_PYTHON_DOWNLOADS=0: use this image's interpreter, never a managed download.
# UV_COMPILE_BYTECODE=1: the runtime root filesystem is read-only, so compile now.
# HOME=/tmp: gunicorn puts its control socket under $HOME, and /tmp is the only writable mount.
ENV UV_PYTHON_DOWNLOADS=0 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Two steps so a source-only change does not reinstall the dependencies.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project
COPY src ./src
RUN uv sync --locked

# Matches runAsUser/runAsGroup in the HelmRelease.
USER 65532:65532

EXPOSE 8080

ENTRYPOINT ["gunicorn", \
    "--bind", "0.0.0.0:8080", \
    "--workers", "4", \
    "--worker-class", "sync", \
    "--timeout", "30", \
    "--max-requests", "1000", \
    "--max-requests-jitter", "100", \
    "--access-logfile", "-", \
    "--access-logformat", "%({x-forwarded-for}i)s %(l)s %(u)s %(t)s \"%(m)s %(U)s %(H)s\" %(s)s %(b)s \"%(f)s\" \"%(a)s\"", \
    "--error-logfile", "-", \
    "oidc_saml_bridge.app:create_app()"]
