#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GLOBAL_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
LOCAL_BIN="${LOCAL_BIN:-$HOME/.local/bin}"
GEMINI_CONFIG_DIR="${GEMINI_CONFIG_DIR:-$HOME/.gemini/config}"

BIN_DIR="$GLOBAL_HOME/bin"
VENV_DIR="$GLOBAL_HOME/venv"
LOGS_DIR="$GLOBAL_HOME/runtime/logs"
SHOTS_DIR="$GLOBAL_HOME/runtime/screenshots"
INBOX_DIR="$GLOBAL_HOME/media_inbox"
PROFILE_DIR="$GLOBAL_HOME/chrome-profile"
TEMPLATES_DIR="$GLOBAL_HOME/templates"
CONFIG_DIR="$GLOBAL_HOME/config"

DATA_DIR="$ROOT_DIR/data"
DATA_QUEUE_FILE="$DATA_DIR/runtime/schedule_queue.json"

FORCE=0
WITH_HOST_VENV=0

usage() {
  cat <<'EOF'
Usage: install_global.sh [--force] [--with-host-venv]

Options:
  --force           Overwrite existing ~/.local-agent-up/config.yaml
  --with-host-venv  Build host Python venv (~/.local-agent-up/venv) and legacy host launcher scripts
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force)
      FORCE=1
      shift
      ;;
    --with-host-venv)
      WITH_HOST_VENV=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: Unknown option '$1'" >&2
      usage >&2
      exit 2
      ;;
  esac
done

echo "==> [1/5] Initializing project ./data/* and global directories ..."
mkdir -p \
  "$DATA_DIR/models" \
  "$DATA_DIR/media_inbox" \
  "$DATA_DIR/runtime" \
  "$DATA_DIR/runtime/screenshots" \
  "$DATA_DIR/runtime/logs" \
  "$DATA_DIR/chrome-profile"

if [[ ! -f "$DATA_QUEUE_FILE" ]]; then
  printf '{"jobs": []}\n' > "$DATA_QUEUE_FILE"
fi
chmod 0600 "$DATA_QUEUE_FILE"

mkdir -p \
  "$LOGS_DIR" \
  "$SHOTS_DIR" \
  "$INBOX_DIR" \
  "$PROFILE_DIR" \
  "$TEMPLATES_DIR" \
  "$CONFIG_DIR" \
  "$LOCAL_BIN" \
  "$GEMINI_CONFIG_DIR/skills/social-browser"

echo "==> [2/5] Checking host Python venv mode ..."
if [[ "$WITH_HOST_VENV" -eq 1 ]]; then
  echo "    Building host venv into $VENV_DIR (--with-host-venv) ..."
  if [[ ! -d "$VENV_DIR" ]]; then
    uv venv --python 3.12 "$VENV_DIR"
  fi
  uv pip install --python "$VENV_DIR/bin/python" --reinstall "$ROOT_DIR"
else
  echo "    Lightweight global install (skipping host venv; pass --with-host-venv if needed)."
fi

echo "==> [3/5] Syncing templates, calendar & writing global settings ..."
for tmpl in "$ROOT_DIR"/templates/*.yaml; do
  if [[ -e "$tmpl" ]]; then
    cp "$tmpl" "$TEMPLATES_DIR/"
  fi
done
if [[ -f "$ROOT_DIR/config/events_calendar.yaml" ]]; then
  cp "$ROOT_DIR/config/events_calendar.yaml" "$CONFIG_DIR/events_calendar.yaml"
fi

if [[ ! -f "$GLOBAL_HOME/config.yaml" || "$FORCE" -eq 1 ]]; then
  cat >"$GLOBAL_HOME/config.yaml" <<'EOF'
# Global Local Agent Up Configuration
# Designed for Apple M3 (24GB Unified Memory) + llama.cpp + Gemma 4 E4B (Q8_0) + agy cli

llama:
  host: "127.0.0.1"
  port: 8080
  hf_repo: "ggml-org/gemma-4-E4B-it-GGUF:Q8_0"
  model_alias: "gemma-4-e4b-it"
  ctx_size: 32768
  n_gpu_layers: 99
  batch_size: 2048
  ubatch_size: 2048
  image_max_tokens: 1120
  temperature: 0.2
  enable_jinja: true
  enable_vision: true

bridge:
  host: "127.0.0.1"
  port: 8090
  slim_system_prompt: true
  max_system_chars: 3200
  max_tools: 12
  priority_tool_prefixes:
    - "browser_"
    - "social_"
    - "mcp_social_browser_"
    - "mcp_"
    - "call_mcp_tool"
    - "read_file"
    - "view_file"
    - "list_dir"
    - "list_directory"
    - "write_file"
    - "run_command"

browser:
  mode: "dedicated_profile"
  cdp_host: "127.0.0.1"
  cdp_port: 9222
  profile_dir: "~/.local-agent-up/chrome-profile"
  chrome_executable: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  headless: false
  viewport:
    width: 1280
    height: 900
  allowed_domains:
    - "instagram.com"
    - "www.instagram.com"
    - "threads.net"
    - "www.threads.net"
    - "threads.com"
    - "www.threads.com"
    - "localhost"
    - "127.0.0.1"

social:
  default_platform: "instagram"
  media_inbox_dir: "~/.local-agent-up/media_inbox"
  allowed_media_extensions:
    - ".jpg"
    - ".jpeg"
    - ".png"
    - ".webp"
    - ".heic"
    - ".mp4"
    - ".mov"
  max_media_size_mb: 100
  publish_approval_required: true
  action_delay_min_sec: 0.6
  action_delay_max_sec: 1.5
  screenshots_dir: "~/.local-agent-up/runtime/screenshots"

scheduler:
  enabled: true
  default_mode: "local_queue"
  default_timezone: "Asia/Taipei"
  poll_interval_sec: 15
  max_retries: 2
  retry_backoff_sec: 30
  queue_file: "~/.local-agent-up/runtime/schedule_queue.json"
  pid_file: "~/.local-agent-up/runtime/scheduler.pid"

verification:
  templates_dir: "~/.local-agent-up/templates"
  events_calendar_path: "~/.local-agent-up/config/events_calendar.yaml"
  known_handles_path: null
  verify_before_stage: true
  strict_verify: false
  exif_max_day_diff: 1
  handle_check_timeout_sec: 5.0
EOF
  echo "    Wrote $GLOBAL_HOME/config.yaml"
else
  echo "    Keeping existing $GLOBAL_HOME/config.yaml (pass --force to overwrite)"
fi

cat >"$GLOBAL_HOME/agy-local-settings.json" <<'EOF'
{
  "modelProvider": "gemini",
  "model": "Local Gemma 4 E4B (llama.cpp)",
  "toolPermission": "request-review",
  "enableTerminalSandbox": false,
  "permissions": {
    "allow": [
      "mcp(social_browser/social_read)",
      "mcp(social_browser/browser_open)",
      "mcp(social_browser/browser_snapshot)",
      "mcp(social_browser/browser_screenshot)"
    ],
    "ask": [
      "mcp(social_browser/browser_act)",
      "mcp(social_browser/browser_upload)",
      "mcp(social_browser/social_stage_post)",
      "mcp(social_browser/social_publish_staged)",
      "mcp(social_browser/social_schedule_manage)"
    ]
  },
  "customModelsConfig": {
    "customModels": {
      "gemma-4-e4b-it": {
        "modelName": "gemini-api://127.0.0.1:8090/models/gemma-4-e4b-it",
        "label": "Local Gemma 4 E4B (llama.cpp)",
        "toolFormatterType": "TOOL_FORMATTER_TYPE_NONE",
        "modelFeatures": {
          "supportsImages": true,
          "supportsVideo": false,
          "supportsPdf": false,
          "supportsAudio": false,
          "supportsToolCalls": true,
          "supportsThinking": true,
          "zeroShotCapable": true
        }
      }
    }
  }
}
EOF

if [[ "$WITH_HOST_VENV" -eq 1 ]]; then
  echo "    Installing legacy host launcher scripts into $BIN_DIR ..."
  mkdir -p "$BIN_DIR"
  cat >"$BIN_DIR/start_llama.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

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
EOF

  cat >"$BIN_DIR/start_bridge.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

GLOBAL_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
export LOCAL_AGENT_CONFIG="${LOCAL_AGENT_CONFIG:-$GLOBAL_HOME/config.yaml}"

exec "$GLOBAL_HOME/venv/bin/python" -m src.gemini_bridge
EOF

  cat >"$BIN_DIR/start_chrome.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

GLOBAL_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
CHROME_BIN="${CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
PROFILE_DIR="${CHROME_PROFILE_DIR:-$GLOBAL_HOME/chrome-profile}"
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
EOF

  cat >"$BIN_DIR/start_scheduler.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

GLOBAL_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
LOGS_DIR="$GLOBAL_HOME/runtime/logs"
PID_FILE="${SCHEDULER_PID_FILE:-$GLOBAL_HOME/runtime/scheduler.pid}"
export LOCAL_AGENT_CONFIG="${LOCAL_AGENT_CONFIG:-$GLOBAL_HOME/config.yaml}"

if [[ "${1:-}" == "--status" ]]; then
  exec "$GLOBAL_HOME/venv/bin/python" -m src.scheduler.worker --status
fi

if [[ -f "$PID_FILE" ]]; then
  EXISTING_PID="$(tr -d '[:space:]' < "$PID_FILE" || true)"
  if [[ -n "$EXISTING_PID" ]] && kill -0 "$EXISTING_PID" 2>/dev/null; then
    echo "Scheduler worker is already running (PID $EXISTING_PID)."
    exit 0
  fi
fi

mkdir -p "$LOGS_DIR" "$(dirname "$PID_FILE")"
nohup "$GLOBAL_HOME/venv/bin/python" -m src.scheduler.worker >"$LOGS_DIR/scheduler.log" 2>&1 &
echo "Started scheduler worker in background (log: $LOGS_DIR/scheduler.log)."
EOF

  chmod +x \
    "$BIN_DIR/start_llama.sh" \
    "$BIN_DIR/start_bridge.sh" \
    "$BIN_DIR/start_chrome.sh" \
    "$BIN_DIR/start_scheduler.sh"
fi

echo "==> [4/5] Linking global commands into $LOCAL_BIN ..."
ln -sf "$ROOT_DIR/scripts/agy-daemon" "$LOCAL_BIN/agy-daemon"
ln -sf "$ROOT_DIR/scripts/agy-local" "$LOCAL_BIN/agy-local"

echo "==> [5/5] Merging MCP config and syncing global skill ..."
PYTHON_BIN=""
if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  echo "ERROR: Neither $ROOT_DIR/.venv/bin/python nor python3 was found." >&2
  exit 1
fi

MCP_CONFIG_PATH="$GEMINI_CONFIG_DIR/mcp_config.json"
"$PYTHON_BIN" - "$MCP_CONFIG_PATH" "$LOCAL_BIN/agy-daemon" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

mcp_config_path = Path(sys.argv[1])
agy_daemon_cmd = sys.argv[2]

data = {}
if mcp_config_path.exists():
    raw = mcp_config_path.read_text(encoding="utf-8").strip()
    if raw:
        loaded = json.loads(raw)
        if not isinstance(loaded, dict):
            raise SystemExit(f"ERROR: {mcp_config_path} must contain a JSON object at top level.")
        data = loaded

servers = data.get("mcpServers")
if servers is None:
    servers = {}
elif not isinstance(servers, dict):
    raise SystemExit(f"ERROR: 'mcpServers' in {mcp_config_path} must be a JSON object.")

servers["social_browser"] = {
    "command": agy_daemon_cmd,
    "args": ["mcp"],
}
data["mcpServers"] = servers

mcp_config_path.parent.mkdir(parents=True, exist_ok=True)
fd, tmp_name = tempfile.mkstemp(prefix=".mcp_config.", suffix=".tmp", dir=str(mcp_config_path.parent))
try:
    os.chmod(tmp_name, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp_name, mcp_config_path)
    os.chmod(mcp_config_path, 0o600)
except Exception:
    if os.path.exists(tmp_name):
        os.unlink(tmp_name)
    raise
PY

cp "$ROOT_DIR/.agents/skills/social-browser/SKILL.md" "$GEMINI_CONFIG_DIR/skills/social-browser/SKILL.md"

echo "Global installation complete!"
echo "  Project data : $DATA_DIR"
echo "  Runtime home : $GLOBAL_HOME"
echo "  Daemon CLI   : $LOCAL_BIN/agy-daemon"
echo "  Local CLI    : $LOCAL_BIN/agy-local"
echo "  MCP config   : $MCP_CONFIG_PATH"
echo "  Skill file   : $GEMINI_CONFIG_DIR/skills/social-browser/SKILL.md"
