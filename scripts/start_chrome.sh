#!/usr/bin/env bash
set -euo pipefail

resolve_script_dir() {
  local src="${BASH_SOURCE[0]}"
  while [[ -L "$src" ]]; do
    local dir
    dir="$(cd -P "$(dirname "$src")" && pwd)"
    src="$(readlink "$src")"
    [[ "$src" != /* ]] && src="$dir/$src"
  done
  cd -P "$(dirname "$src")" && pwd
}

SCRIPT_DIR="$(resolve_script_dir)"

legacy_host_chrome() {
  local chrome_bin="${CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
  local profile_dir="${CHROME_PROFILE_DIR:-$HOME/.local-agent-up/chrome-profile}"
  local cdp_port="${CHROME_CDP_PORT:-9222}"

  mkdir -p "$profile_dir"

  if curl -sf "http://127.0.0.1:${cdp_port}/json/version" >/dev/null 2>&1; then
    echo "Dedicated Chrome CDP is already running on http://127.0.0.1:${cdp_port}"
    exit 0
  fi

  echo "Launching dedicated persistent Chrome profile at $profile_dir (CDP port $cdp_port)..."
  "$chrome_bin" \
    --remote-debugging-port="$cdp_port" \
    --user-data-dir="$profile_dir" \
    --no-first-run \
    --no-default-browser-check \
    --window-size=1280,900 \
    "https://www.instagram.com/" >/dev/null 2>&1 &

  for _ in $(seq 1 20); do
    if curl -sf "http://127.0.0.1:${cdp_port}/json/version" >/dev/null 2>&1; then
      echo "Chrome CDP ready at http://127.0.0.1:${cdp_port}"
      exit 0
    fi
    sleep 0.5
  done

  echo "ERROR: Timed out waiting for Chrome CDP on port $cdp_port" >&2
  exit 1
}

if [[ "${1:-}" == "--legacy-host" ]]; then
  shift
  legacy_host_chrome
fi

DAEMON_BIN="${AGY_DAEMON_BIN:-$SCRIPT_DIR/agy-daemon}"
NOVNC_PORT="${NOVNC_PORT:-6080}"

echo "Note: start_chrome.sh now delegates to the containerized social browser (agy-daemon up social)."
echo "Pass --legacy-host only if you explicitly need the legacy macOS host Chrome launch."
echo "Once started, open noVNC in your browser at: http://127.0.0.1:${NOVNC_PORT}"

exec "$DAEMON_BIN" up social
