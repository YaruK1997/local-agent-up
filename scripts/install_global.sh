#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GLOBAL_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
BIN_DIR="$GLOBAL_HOME/bin"
VENV_DIR="$GLOBAL_HOME/venv"
LOGS_DIR="$GLOBAL_HOME/runtime/logs"
SHOTS_DIR="$GLOBAL_HOME/runtime/screenshots"
INBOX_DIR="$GLOBAL_HOME/media_inbox"
PROFILE_DIR="$GLOBAL_HOME/chrome-profile"
TEMPLATES_DIR="$GLOBAL_HOME/templates"
CONFIG_DIR="$GLOBAL_HOME/config"
LOCAL_BIN="$HOME/.local/bin"

FORCE=0
if [[ "${1:-}" == "--force" ]]; then
  FORCE=1
fi

echo "==> [1/5] Preparing global directories under $GLOBAL_HOME ..."
mkdir -p "$BIN_DIR" "$LOGS_DIR" "$SHOTS_DIR" "$INBOX_DIR" "$PROFILE_DIR" "$TEMPLATES_DIR" "$CONFIG_DIR" "$LOCAL_BIN"

echo "==> [2/5] Installing Python runtime into $VENV_DIR (non-editable) ..."
if [[ ! -d "$VENV_DIR" ]]; then
  uv venv --python 3.12 "$VENV_DIR"
fi
uv pip install --python "$VENV_DIR/bin/python" --reinstall "$ROOT_DIR"

echo "==> [3/5] Syncing templates, calendar & writing global config ..."
if compgen -G "$ROOT_DIR/templates/*.yaml" >/dev/null; then
  cp "$ROOT_DIR"/templates/*.yaml "$TEMPLATES_DIR/"
fi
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

echo "==> [4/5] Installing global launcher scripts into $BIN_DIR ..."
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

cat >"$BIN_DIR/agy-local" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

# Preserves the caller's current working directory so agy works in any project!
GLOBAL_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
BIN_DIR="$GLOBAL_HOME/bin"
LOGS_DIR="$GLOBAL_HOME/runtime/logs"
mkdir -p "$LOGS_DIR"

LLAMA_PORT="${LLAMA_PORT:-8080}"
LLAMA_WAIT_SECONDS="${LLAMA_WAIT_SECONDS:-1800}"
BRIDGE_PORT="${BRIDGE_PORT:-8090}"
CDP_PORT="${CHROME_CDP_PORT:-9222}"
AGY_BIN="${AGY_BIN:-$(command -v agy || echo "$HOME/.gemini/bin/agy")}"

export LOCAL_AGENT_CONFIG="${LOCAL_AGENT_CONFIG:-$GLOBAL_HOME/config.yaml}"

MODE="agy"
if [[ "${1:-}" == "--sdk" ]]; then
  MODE="sdk"
  shift
fi

llama_health_code() {
  curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:${LLAMA_PORT}/health" || echo "000"
}

echo "==> [1/3] Checking llama-server (port $LLAMA_PORT)..."
LLAMA_CODE="$(llama_health_code)"
if [[ "$LLAMA_CODE" == "200" ]]; then
  echo "    llama-server already healthy."
else
  if [[ "$LLAMA_CODE" == "503" ]] || lsof -nP -iTCP:"${LLAMA_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "    Existing llama-server on port $LLAMA_PORT is still downloading/loading the model (HTTP $LLAMA_CODE); waiting..."
  else
    echo "    Starting llama-server in background (log: $LOGS_DIR/llama.log)..."
    nohup "$BIN_DIR/start_llama.sh" >"$LOGS_DIR/llama.log" 2>&1 &
    echo "    Waiting for Gemma 4 E4B (Q8_0) model load (first run downloads ~8.5 GB GGUF + mmproj)..."
  fi

  MAX_ITERS=$(( (LLAMA_WAIT_SECONDS + 1) / 2 ))
  for i in $(seq 1 "$MAX_ITERS"); do
    LLAMA_CODE="$(llama_health_code)"
    if [[ "$LLAMA_CODE" == "200" ]]; then
      echo "    llama-server is READY."
      break
    fi
    if (( i % 10 == 0 )); then
      echo "    Still loading (HTTP $LLAMA_CODE, ${i}x2s)... (tail -f $LOGS_DIR/llama.log to inspect)"
    fi
    sleep 2
  done
  if [[ "$LLAMA_CODE" != "200" ]]; then
    echo "ERROR: llama-server did not become healthy within ${LLAMA_WAIT_SECONDS}s (HTTP $LLAMA_CODE). Check $LOGS_DIR/llama.log" >&2
    exit 1
  fi
fi

echo "==> [2/3] Checking dedicated Chrome CDP (port $CDP_PORT)..."
"$BIN_DIR/start_chrome.sh"
"$BIN_DIR/start_scheduler.sh" >/dev/null 2>&1 || true

if [[ "$MODE" == "sdk" ]]; then
  echo "==> [3/3] Launching Antigravity SDK Local Agent (LocalOpenAIAgentConfig.lightweight)..."
  exec "$GLOBAL_HOME/venv/bin/python" -m src.agent_core "$@"
fi

echo "==> [3/3] Checking Gemini-to-OpenAI Bridge (port $BRIDGE_PORT)..."
if ! curl -sf "http://127.0.0.1:${BRIDGE_PORT}/health" >/dev/null 2>&1; then
  nohup "$BIN_DIR/start_bridge.sh" >"$LOGS_DIR/bridge.log" 2>&1 &
  for _ in $(seq 1 20); do
    if curl -sf "http://127.0.0.1:${BRIDGE_PORT}/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done
fi

if [[ ! -x "$AGY_BIN" ]]; then
  echo "WARNING: agy CLI not found; falling back to Antigravity SDK local REPL."
  exec "$GLOBAL_HOME/venv/bin/python" -m src.agent_core "$@"
fi

export GEMINI_API_KEY="local-llama-cpp"
export GOOGLE_GEMINI_BASE_URL="http://127.0.0.1:${BRIDGE_PORT}"

echo "Launching agy cli connected to local Gemma 4 E4B (http://127.0.0.1:${BRIDGE_PORT})..."
exec "$AGY_BIN" --settings "$GLOBAL_HOME/agy-local-settings.json" "$@"
EOF

chmod +x "$BIN_DIR/start_llama.sh" "$BIN_DIR/start_bridge.sh" "$BIN_DIR/start_chrome.sh" "$BIN_DIR/start_scheduler.sh" "$BIN_DIR/agy-local"

echo "==> [5/5] Creating symlinks & syncing global skill into $LOCAL_BIN ..."
ln -sf "$BIN_DIR/agy-local" "$LOCAL_BIN/agy-local"
ln -sf "$BIN_DIR/start_llama.sh" "$LOCAL_BIN/llama-local"
mkdir -p "$HOME/.gemini/config/skills/social-browser"
cp "$ROOT_DIR/.agents/skills/social-browser/SKILL.md" "$HOME/.gemini/config/skills/social-browser/SKILL.md"

echo "Global installation complete!"
echo "  Runtime home : $GLOBAL_HOME"
echo "  Global CLI   : $LOCAL_BIN/agy-local"
echo "  Llama server : $LOCAL_BIN/llama-local"
