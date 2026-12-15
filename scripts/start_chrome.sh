#!/usr/bin/env bash
set -euo pipefail

CHROME_BIN="${CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
PROFILE_DIR="${CHROME_PROFILE_DIR:-$HOME/.local-agent-up/chrome-profile}"
CDP_PORT="${CHROME_CDP_PORT:-9222}"

mkdir -p "$PROFILE_DIR"

if curl -sf "http://127.0.0.1:${CDP_PORT}/json/version" >/dev/null 2>&1; then
  echo "Dedicated Chrome CDP is already running on http://127.0.0.1:${CDP_PORT}"
  exit 0
fi

echo "Launching dedicated persistent Chrome profile at $PROFILE_DIR (CDP port $CDP_PORT)..."
"$CHROME_BIN" \
  --remote-debugging-port="$CDP_PORT" \
  --user-data-dir="$PROFILE_DIR" \
  --no-first-run \
  --no-default-browser-check \
  --window-size=1280,900 \
  "https://www.instagram.com/" >/dev/null 2>&1 &

for _ in $(seq 1 20); do
  if curl -sf "http://127.0.0.1:${CDP_PORT}/json/version" >/dev/null 2>&1; then
    echo "Chrome CDP ready at http://127.0.0.1:${CDP_PORT}"
    exit 0
  fi
  sleep 0.5
done

echo "ERROR: Timed out waiting for Chrome CDP on port $CDP_PORT" >&2
exit 1
