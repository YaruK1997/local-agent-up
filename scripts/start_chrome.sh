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
REPO_ROOT="${LOCAL_AGENT_REPO_ROOT:-$(cd -P "$SCRIPT_DIR/.." && pwd)}"

LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$REPO_ROOT}"
RUNTIME_DIR="${LOCAL_AGENT_RUNTIME_DIR:-$LOCAL_AGENT_HOME/.runtime}"
VENV_PYTHON="${LOCAL_AGENT_VENV_PYTHON:-${LOCAL_AGENT_PYTHON:-$LOCAL_AGENT_HOME/.venv/bin/python}}"
CHROME_PROFILE_DIR="${CHROME_PROFILE_DIR:-$LOCAL_AGENT_HOME/chrome-profile}"
MEDIA_INBOX_DIR="${LOCAL_AGENT_MEDIA_INBOX:-$LOCAL_AGENT_HOME/media_inbox}"
CONFIG_FILE="${LOCAL_AGENT_CONFIG:-$LOCAL_AGENT_HOME/config/settings.yaml}"
SETTINGS_FILE="${LOCAL_AGENT_SETTINGS:-${AGY_SETTINGS_FILE:-$RUNTIME_DIR/agy-local-settings.json}}"

CHROME_CDP_HOST="${CHROME_CDP_HOST:-127.0.0.1}"
CHROME_CDP_PORT="${CHROME_CDP_PORT:-9222}"
CHROME_PID_FILE="${CHROME_PID_FILE:-$RUNTIME_DIR/chrome.pid}"
CHROME_LOG_FILE="${CHROME_LOG_FILE:-$RUNTIME_DIR/logs/chrome.log}"
CHROME_BIN="${CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
CHROME_START_URL="${CHROME_START_URL:-https://www.instagram.com/}"

is_chrome_pid_ours() {
  local pid="$1"
  [[ -n "$pid" && "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null || return 1

  local cmdline=""
  cmdline="$(ps -ww -p "$pid" -o command= 2>/dev/null || true)"
  [[ -n "$cmdline" ]] || return 1

  local padded="${cmdline} "
  local resolved_profile=""
  resolved_profile="$(cd -P "$CHROME_PROFILE_DIR" 2>/dev/null && pwd || true)"
  local mac_alias=""
  if [[ "$resolved_profile" == /private/* ]]; then
    mac_alias="${resolved_profile#/private}"
  fi

  local candidate target
  for candidate in "$CHROME_PROFILE_DIR" "$resolved_profile" "$mac_alias"; do
    target="${candidate%/}"
    [[ -n "$target" ]] || continue
    if [[ \
      "$padded" == *"--user-data-dir=${target} "* \
      || "$padded" == *"--user-data-dir=${target}/ "* \
      || "$padded" == *"--user-data-dir=\"${target}\" "* \
      || "$padded" == *"--user-data-dir='${target}' "* \
      || "$padded" == *"--user-data-dir ${target} "* \
    ]]; then
      return 0
    fi
  done

  return 1
}

# 1. Check existing PID file (must match dedicated CHROME_PROFILE_DIR)
if [[ -f "$CHROME_PID_FILE" ]]; then
  existing_pid="$(tr -d '[:space:]' < "$CHROME_PID_FILE" 2>/dev/null || true)"
  if is_chrome_pid_ours "$existing_pid"; then
    echo "Dedicated Chrome is already running (PID $existing_pid, profile: $CHROME_PROFILE_DIR)."
    exit 0
  fi
  rm -f "$CHROME_PID_FILE"
fi

# 2. Check if CDP endpoint is already responding
if curl -sf --max-time 1 "http://${CHROME_CDP_HOST}:${CHROME_CDP_PORT}/json/version" >/dev/null 2>&1; then
  echo "Dedicated Chrome CDP is already running on http://${CHROME_CDP_HOST}:${CHROME_CDP_PORT}."
  exit 0
fi

# 3. Validate Chrome binary
if [[ ! -x "$CHROME_BIN" ]]; then
  echo "ERROR: Chrome binary not found or not executable at: $CHROME_BIN" >&2
  echo "  Set CHROME_BIN to the path of your Google Chrome executable." >&2
  exit 1
fi

mkdir -p "$CHROME_PROFILE_DIR" "$(dirname "$CHROME_PID_FILE")" "$(dirname "$CHROME_LOG_FILE")"

echo "Launching dedicated persistent Chrome (profile: $CHROME_PROFILE_DIR, CDP: http://${CHROME_CDP_HOST}:${CHROME_CDP_PORT})..."
nohup "$CHROME_BIN" \
  --remote-debugging-port="$CHROME_CDP_PORT" \
  --remote-debugging-address="$CHROME_CDP_HOST" \
  --user-data-dir="$CHROME_PROFILE_DIR" \
  --no-first-run \
  --no-default-browser-check \
  --window-size=1280,900 \
  "$CHROME_START_URL" >>"$CHROME_LOG_FILE" 2>&1 </dev/null &

chrome_pid=$!
printf '%s\n' "$chrome_pid" > "$CHROME_PID_FILE"
echo "Launched dedicated Chrome (PID $chrome_pid, pidfile: $CHROME_PID_FILE)."
exit 0
