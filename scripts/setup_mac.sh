#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "=== [1/4] Checking Homebrew & llama.cpp ==="
if ! command -v llama-server >/dev/null 2>&1; then
  echo "Installing llama.cpp via Homebrew..."
  brew install llama.cpp
else
  echo "Found llama-server: $(llama-server --version 2>&1 | head -n 1)"
fi

echo "=== [2/4] Checking Antigravity CLI (agy) ==="
AGY_BIN="${AGY_BIN:-$(command -v agy || echo "$HOME/.gemini/bin/agy")}"
if [[ -x "$AGY_BIN" ]]; then
  echo "Found agy: $AGY_BIN ($("$AGY_BIN" --version))"
else
  echo "WARNING: agy CLI not found on PATH or at ~/.gemini/bin/agy."
  echo "Install from https://antigravity.google/docs/getting-started?tab=cli"
fi

echo "=== [3/4] Checking Google Chrome ==="
CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if [[ -x "$CHROME_BIN" ]]; then
  echo "Found Chrome: $("$CHROME_BIN" --version)"
else
  echo "WARNING: Google Chrome not found at $CHROME_BIN"
fi

echo "=== [4/4] Setting up Python 3.12 virtualenv via uv ==="
if [[ ! -d ".venv" ]]; then
  uv venv --python 3.12 .venv
fi
uv pip install --python .venv/bin/python -e ".[dev]"

mkdir -p .runtime/logs .runtime/screenshots media_inbox "$HOME/.local-agent-up/chrome-profile"
echo "Setup complete! Run ./scripts/agy-local to start the local Gemma 4 E4B agent in agy CLI."
