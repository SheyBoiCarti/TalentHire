FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv-cache
WORKDIR /workspace/apps/api
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv sync --frozen --no-install-project \
    && groupadd --gid 10001 talentvector && useradd --uid 10001 --gid 10001 --no-create-home talentvector \
    && mkdir -p /data/documents /data/secrets \
    && chmod 0700 /data/documents /data/secrets
COPY apps/api/app ./app
COPY apps/api/migrations ./migrations
COPY apps/api/alembic.ini ./
COPY apps/api/tests ./tests
COPY spikes /workspace/spikes
COPY prompts /workspace/prompts
COPY prompts ./prompts
COPY benchmarks /workspace/benchmarks
RUN uv sync --frozen \
    && ln -s /workspace/benchmarks /workspace/apps/api/benchmarks \
    && chown -R 10001:10001 /data /workspace/apps/api /workspace/benchmarks /tmp/uv-cache \
    && chmod 0700 /data/documents /data/secrets
ENV PATH="/workspace/apps/api/.venv/bin:$PATH"
ENV PYTHONPATH="/workspace:/workspace/apps/api:${PYTHONPATH}"
USER 10001:10001
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
