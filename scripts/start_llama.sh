#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

HF_REPO="${LLAMA_HF_REPO:-ggml-org/gemma-4-E4B-it-GGUF:Q8_0}"
ALIAS="${LLAMA_MODEL_ALIAS:-gemma-4-e4b-it}"
HOST="${LLAMA_HOST:-127.0.0.1}"
PORT="${LLAMA_PORT:-8080}"
CTX="${LLAMA_CTX_SIZE:-32768}"
IMG_MAX_TOKENS="${LLAMA_IMAGE_MAX_TOKENS:-1120}"

echo "Starting llama-server ($HF_REPO) on http://$HOST:$PORT (Metal, --jinja, --mmproj-auto)..."
exec llama-server \
  -hf "$HF_REPO" \
  --alias "$ALIAS" \
  --jinja \
  --mmproj-auto \
  -ngl 99 \
  -fa on \
  -ctk q8_0 \
  -ctv q8_0 \
  -c "$CTX" \
  -b 2048 \
  -ub 2048 \
  --image-max-tokens "$IMG_MAX_TOKENS" \
  --temp 0.2 \
  --host "$HOST" \
  --port "$PORT"
