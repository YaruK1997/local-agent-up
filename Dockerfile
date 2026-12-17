FROM python:3.12-slim AS builder

WORKDIR /build

RUN apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv

COPY pyproject.toml README.md ./
COPY src/ ./src/

RUN /opt/venv/bin/pip install --no-cache-dir --upgrade pip setuptools wheel && \
    /opt/venv/bin/pip install --no-cache-dir . && \
    /opt/venv/bin/pip uninstall -y pip setuptools wheel


FROM python:3.12-slim AS runtime

RUN apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    apt-get install -y --no-install-recommends ca-certificates && \
    rm -rf /var/lib/apt/lists/* && \
    (python -m pip uninstall -y pip setuptools wheel || true)

RUN groupadd --gid 1000 appuser && \
    useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash appuser

WORKDIR /app

COPY --from=builder --chown=appuser:appuser /opt/venv /opt/venv
COPY --chown=appuser:appuser src/ ./src/
COPY --chown=appuser:appuser config/ ./config/
COPY --chown=appuser:appuser templates/ ./templates/

RUN mkdir -p /app/media_inbox /app/runtime/screenshots /app/runtime/logs && \
    chown -R appuser:appuser /app

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LOCAL_AGENT_DATA_DIR="/app" \
    BRIDGE_HOST="0.0.0.0"

EXPOSE 8090

USER appuser

CMD ["python", "-m", "src.gemini_bridge"]
