FROM python:3.12-alpine AS builder

WORKDIR /build

RUN apk update && \
    apk upgrade --no-cache && \
    apk add --no-cache build-base libffi-dev jpeg-dev zlib-dev freetype-dev

RUN python -m venv /opt/venv

COPY pyproject.toml README.md ./
COPY src/ ./src/

RUN /opt/venv/bin/pip install --no-cache-dir --upgrade pip setuptools wheel && \
    /opt/venv/bin/pip install --no-cache-dir . && \
    /opt/venv/bin/pip uninstall -y pip setuptools wheel && \
    rm -f /opt/venv/lib/python3.12/site-packages/playwright/driver/node


FROM python:3.12-alpine AS runtime

RUN apk update && \
    apk upgrade --no-cache && \
    apk add --no-cache ca-certificates shadow nodejs libjpeg-turbo zlib freetype && \
    apk upgrade --no-cache --repository=https://dl-cdn.alpinelinux.org/alpine/edge/main sqlite-libs && \
    (python -m pip uninstall -y pip setuptools wheel || true) && \
    rm -rf /usr/local/lib/python3.12/ensurepip

RUN groupadd --gid 1000 appuser && \
    useradd --uid 1000 --gid 1000 --create-home --shell /bin/sh appuser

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
    BRIDGE_HOST="0.0.0.0" \
    PLAYWRIGHT_NODEJS_PATH="/usr/bin/node"

EXPOSE 8090

USER appuser

CMD ["python", "-m", "src.gemini_bridge"]
