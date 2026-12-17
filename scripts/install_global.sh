#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
LOCAL_BIN_DIR="${LOCAL_BIN_DIR:-${LOCAL_BIN:-$HOME/.local/bin}}"
GEMINI_CONFIG_DIR="${GEMINI_CONFIG_DIR:-$HOME/.gemini/config}"
GEMINI_SKILLS_DIR="${GEMINI_SKILLS_DIR:-$HOME/.gemini/skills}"
SKIP_VENV_INSTALL="${SKIP_VENV_INSTALL:-0}"

BIN_DIR="$LOCAL_AGENT_HOME/bin"
VENV_DIR="$LOCAL_AGENT_HOME/venv"
LOGS_DIR="$LOCAL_AGENT_HOME/runtime/logs"
SHOTS_DIR="$LOCAL_AGENT_HOME/runtime/screenshots"
INBOX_DIR="$LOCAL_AGENT_HOME/media_inbox"
PROFILE_DIR="$LOCAL_AGENT_HOME/chrome-profile"
TEMPLATES_DIR="$LOCAL_AGENT_HOME/templates"
CONFIG_DIR="$LOCAL_AGENT_HOME/config"
QUEUE_FILE="$LOCAL_AGENT_HOME/runtime/schedule_queue.json"
CONFIG_FILE="$LOCAL_AGENT_HOME/config.yaml"

FORCE=0

usage() {
  cat <<'EOF'
Usage: install_global.sh [--force] [-h|--help]

Installs Local Agent Up into ~/.local-agent-up (native Metal llama.cpp + Python 3.12 venv + visible Chrome CDP).

Options:
  --force      Overwrite existing ~/.local-agent-up/config.yaml
  -h, --help   Show this help message

Environment:
  LOCAL_AGENT_HOME   Base home directory (default: $HOME/.local-agent-up)
  LOCAL_BIN_DIR      CLI symlink directory (default: $HOME/.local/bin)
  GEMINI_CONFIG_DIR  Gemini config directory (default: $HOME/.gemini/config)
  GEMINI_SKILLS_DIR  Gemini skills directory (default: $HOME/.gemini/skills)
  SKIP_VENV_INSTALL  Set to 1 to skip Python venv creation and pip install
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force)
      FORCE=1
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

find_host_python() {
  if command -v python3.12 >/dev/null 2>&1; then
    command -v python3.12
  elif command -v python3 >/dev/null 2>&1; then
    command -v python3
  elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
    printf '%s' "$REPO_ROOT/.venv/bin/python"
  else
    return 1
  fi
}

echo "==> [1/6] Preparing global directories under $LOCAL_AGENT_HOME ..."
mkdir -p \
  "$BIN_DIR" \
  "$CONFIG_DIR" \
  "$TEMPLATES_DIR" \
  "$INBOX_DIR" \
  "$PROFILE_DIR" \
  "$LOGS_DIR" \
  "$SHOTS_DIR" \
  "$LOCAL_BIN_DIR" \
  "$GEMINI_CONFIG_DIR" \
  "$GEMINI_SKILLS_DIR/social-browser" \
  "$GEMINI_CONFIG_DIR/skills/social-browser"

# Non-destructive schedule queue initialization with strict 0600 permissions
if [[ ! -f "$QUEUE_FILE" ]]; then
  printf '{"version":1,"jobs":[]}\n' > "$QUEUE_FILE"
fi
chmod 600 "$QUEUE_FILE"

echo "==> [2/6] Setting up Python 3.12 runtime in $VENV_DIR (non-editable) ..."
if [[ "$SKIP_VENV_INSTALL" == "1" ]]; then
  echo "    SKIP_VENV_INSTALL=1: skipping venv creation and package installation."
else
  HOST_PYTHON="$(find_host_python)" || {
    echo "ERROR: python3.12 or python3 is required to create $VENV_DIR." >&2
    exit 1
  }

  if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    "$HOST_PYTHON" -m venv "$VENV_DIR"
  fi

  if [[ -x "$VENV_DIR/bin/pip" ]]; then
    "$VENV_DIR/bin/pip" install "$REPO_ROOT"
  elif command -v uv >/dev/null 2>&1; then
    uv pip install --python "$VENV_DIR/bin/python" --reinstall "$REPO_ROOT"
  else
    "$VENV_DIR/bin/python" -m ensurepip --upgrade
    "$VENV_DIR/bin/pip" install "$REPO_ROOT"
  fi
fi

PYTHON_BIN=""
if [[ -x "$VENV_DIR/bin/python" ]]; then
  PYTHON_BIN="$VENV_DIR/bin/python"
elif PYTHON_BIN="$(find_host_python)"; then
  :
else
  echo "ERROR: No Python interpreter found to render config and merge mcp_config.json." >&2
  exit 1
fi

echo "==> [3/6] Syncing templates, 2026 events calendar & global config ..."
for tmpl in "$REPO_ROOT"/templates/*.yaml; do
  if [[ -e "$tmpl" ]]; then
    cp "$tmpl" "$TEMPLATES_DIR/"
  fi
done

if [[ -f "$REPO_ROOT/config/events_calendar.yaml" ]]; then
  cp "$REPO_ROOT/config/events_calendar.yaml" "$CONFIG_DIR/events_calendar.yaml"
fi

if [[ ! -f "$CONFIG_FILE" || "$FORCE" -eq 1 ]]; then
  "$PYTHON_BIN" - "$REPO_ROOT/config/settings.yaml" "$CONFIG_FILE" "$LOCAL_AGENT_HOME" <<'PY'
import re
import sys
from pathlib import Path

src_path = Path(sys.argv[1])
dst_path = Path(sys.argv[2])
home = sys.argv[3].rstrip("/")

replacements = {
    "profile_dir": f"{home}/chrome-profile",
    "media_inbox_dir": f"{home}/media_inbox",
    "screenshots_dir": f"{home}/runtime/screenshots",
    "queue_file": f"{home}/runtime/schedule_queue.json",
    "pid_file": f"{home}/runtime/scheduler.pid",
    "templates_dir": f"{home}/templates",
    "events_calendar_path": f"{home}/config/events_calendar.yaml",
}

if src_path.exists():
    lines = src_path.read_text(encoding="utf-8").splitlines()
    out_lines = []
    for line in lines:
        updated = line
        for key, value in replacements.items():
            pattern = rf'^(\s*{re.escape(key)}:\s*)"[^"]*"(.*)$'
            m = re.match(pattern, line)
            if m:
                updated = f'{m.group(1)}"{value}"{m.group(2)}'
                break
        out_lines.append(updated)
    dst_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
else:
    raise SystemExit(f"ERROR: Missing template config at {src_path}")
PY
  echo "    Wrote $CONFIG_FILE"
else
  echo "    Keeping existing $CONFIG_FILE (pass --force to overwrite)"
fi

cat >"$LOCAL_AGENT_HOME/agy-local-settings.json" <<'EOF'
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

echo "==> [4/6] Installing native service launchers into $BIN_DIR ..."
cat >"$BIN_DIR/start_llama.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
CONFIG_FILE="${LOCAL_AGENT_CONFIG:-$LOCAL_AGENT_HOME/config.yaml}"

DEFAULT_HF_REPO="ggml-org/gemma-4-E4B-it-GGUF:Q8_0"
if [[ -z "${LLAMA_HF_REPO:-}" && -f "$CONFIG_FILE" ]]; then
  PARSED_REPO="$(awk -F'"' '/^[[:space:]]*hf_repo:[[:space:]]*"/ {print $2; exit}' "$CONFIG_FILE" 2>/dev/null || true)"
  if [[ -n "$PARSED_REPO" ]]; then
    DEFAULT_HF_REPO="$PARSED_REPO"
  fi
fi

HF_REPO="${LLAMA_HF_REPO:-$DEFAULT_HF_REPO}"
ALIAS="${LLAMA_MODEL_ALIAS:-gemma-4-e4b-it}"
HOST="${LLAMA_HOST:-127.0.0.1}"
PORT="${LLAMA_PORT:-8080}"
CTX="${LLAMA_CTX_SIZE:-32768}"
IMG_MAX_TOKENS="${LLAMA_IMAGE_MAX_TOKENS:-1120}"

export HF_HOME="${HF_HOME:-$HOME/.cache/huggingface}"

echo "Starting llama-server ($HF_REPO) on http://$HOST:$PORT (Metal -ngl 99, --jinja, --mmproj-auto)..."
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

LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
export LOCAL_AGENT_CONFIG="${LOCAL_AGENT_CONFIG:-$LOCAL_AGENT_HOME/config.yaml}"

exec "$LOCAL_AGENT_HOME/venv/bin/python" -m src.gemini_bridge "$@"
EOF

cp "$REPO_ROOT/scripts/start_chrome.sh" "$BIN_DIR/start_chrome.sh"

cat >"$BIN_DIR/start_scheduler.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"
export LOCAL_AGENT_CONFIG="${LOCAL_AGENT_CONFIG:-$LOCAL_AGENT_HOME/config.yaml}"

exec "$LOCAL_AGENT_HOME/venv/bin/python" -m src.scheduler.worker "$@"
EOF

chmod +x \
  "$BIN_DIR/start_llama.sh" \
  "$BIN_DIR/start_bridge.sh" \
  "$BIN_DIR/start_chrome.sh" \
  "$BIN_DIR/start_scheduler.sh"

echo "==> [5/6] Creating global CLI symlinks in $LOCAL_BIN_DIR ..."
ln -sf "$REPO_ROOT/scripts/agy-daemon" "$LOCAL_BIN_DIR/agy-daemon"
ln -sf "$REPO_ROOT/scripts/agy-local" "$LOCAL_BIN_DIR/agy-local"
ln -sf "$BIN_DIR/start_llama.sh" "$LOCAL_BIN_DIR/llama-local"

echo "==> [6/6] Updating $GEMINI_CONFIG_DIR/mcp_config.json and syncing SKILL.md ..."
MCP_CONFIG_PATH="$GEMINI_CONFIG_DIR/mcp_config.json"
"$PYTHON_BIN" - "$MCP_CONFIG_PATH" "$VENV_DIR/bin/python" "$CONFIG_FILE" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

mcp_config_path = Path(sys.argv[1])
venv_python = sys.argv[2]
config_file = sys.argv[3]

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
    "command": venv_python,
    "args": ["-m", "src.mcp_social_server"],
    "env": {
        "LOCAL_AGENT_CONFIG": config_file,
    },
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

cp "$REPO_ROOT/.agents/skills/social-browser/SKILL.md" "$GEMINI_SKILLS_DIR/social-browser/SKILL.md"
cp "$REPO_ROOT/.agents/skills/social-browser/SKILL.md" "$GEMINI_CONFIG_DIR/skills/social-browser/SKILL.md"

echo "Global installation complete!"
echo "  Runtime home : $LOCAL_AGENT_HOME"
echo "  Python venv  : $VENV_DIR"
echo "  Daemon CLI   : $LOCAL_BIN_DIR/agy-daemon"
echo "  Local CLI    : $LOCAL_BIN_DIR/agy-local"
echo "  Llama server : $LOCAL_BIN_DIR/llama-local"
echo "  MCP config   : $MCP_CONFIG_PATH (mode 0600)"
echo "  Skill file   : $GEMINI_SKILLS_DIR/social-browser/SKILL.md"
