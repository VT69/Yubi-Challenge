# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

# Base image pinned by digest for reproducible builds. Update with: make pin-base
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
# Must match the uv version that produced uv.lock; pinned by digest like the base image.
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.32@sha256:df4cae8f3a96d175e2e5f992e597550000edbe78fdc2594d5cd8de1a217f504c

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------- builder
FROM ${PYTHON_IMAGE} AS builder

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so source edits don't invalidate this layer.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PATH="/app/.venv/bin:${PATH}"

RUN groupadd --system --gid 10001 argus \
    && useradd --system --uid 10001 --gid argus --no-create-home --shell /usr/sbin/nologin argus

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
RUN mkdir -p /app/out && chown argus:argus /app/out

# Runtime inputs (DEC-07), after the venv so editing them never re-installs dependencies.
# Least to most often changed: the policy pack, the trained model, the sample data.
COPY policies ./policies
COPY models ./models
COPY data/sample ./data/sample
# COPY keeps the host's file modes; a strict umask or ACL on the checkout would leave the
# non-root user unable to read these, so make them world-readable here.
RUN chmod -R a+rX /app/policies /app/models /app/data

# Shown in the report's environment block; there is no .git inside the image.
ARG ARGUS_COMMIT=unknown
ENV ARGUS_COMMIT=${ARGUS_COMMIT}

USER argus

ENTRYPOINT ["argus"]
CMD ["run", "--out", "/app/out"]
