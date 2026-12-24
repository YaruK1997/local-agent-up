#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -P "$SCRIPT_DIR/.." && pwd)"
LOCAL_BIN_DIR="${LOCAL_BIN_DIR:-$HOME/.local/bin}"
LEGACY_GLOBAL_HOME="${LEGACY_GLOBAL_HOME:-$HOME/.local-agent-up}"
HF_HOME="${HF_HOME:-$HOME/.cache/huggingface}"

SKIP_VENV=0
CLEANUP_GLOBAL=0

usage() {
  cat <<'EOF'
Usage: setup_mac.sh [--skip-venv] [--cleanup-global] [-h|--help]

Initializes a project-scoped Local Agent Up environment inside this repository.
Zero files are written under ~/.local-agent-up/, ~/.local/bin/, or ~/.gemini/.

Options:
  --skip-venv       Skip uv check, .venv creation, and package installation
  --cleanup-global  Safely remove legacy symlinks in LOCAL_BIN_DIR pointing into
                    this repo or LEGACY_GLOBAL_HOME (never deletes user data or model cache)
  -h, --help        Show this help message

Environment:
  LOCAL_BIN_DIR       Directory checked by --cleanup-global (default: $HOME/.local/bin)
  LEGACY_GLOBAL_HOME  Legacy global dir checked by --cleanup-global (default: $HOME/.local-agent-up)
  HF_HOME             Hugging Face cache path reported as preserved (default: $HOME/.cache/huggingface)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-venv)
      SKIP_VENV=1
      shift
      ;;
    --cleanup-global)
      CLEANUP_GLOBAL=1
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

find_python() {
  if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
    printf '%s' "$REPO_ROOT/.venv/bin/python"
  elif command -v python3.12 >/dev/null 2>&1; then
    command -v python3.12
  elif command -v python3 >/dev/null 2>&1; then
    command -v python3
  else
    return 1
  fi
}

echo "=== [1/4] Preparing project-scoped directories under $REPO_ROOT ==="
mkdir -p \
  "$REPO_ROOT/.runtime/logs" \
  "$REPO_ROOT/.runtime/screenshots" \
  "$REPO_ROOT/chrome-profile" \
  "$REPO_ROOT/media_inbox" \
  "$REPO_ROOT/.agents"

QUEUE_FILE="$REPO_ROOT/.runtime/schedule_queue.json"
if [[ ! -f "$QUEUE_FILE" ]]; then
  (umask 077 && printf '{"jobs": []}\n' > "$QUEUE_FILE")
fi
if [[ ! -L "$QUEUE_FILE" ]]; then
  chmod 600 "$QUEUE_FILE"
fi

echo "=== [2/4] Setting up project virtualenv (.venv) ==="
if [[ "$SKIP_VENV" -eq 1 ]]; then
  echo "    --skip-venv: skipping uv check, .venv creation, and package installation."
else
  if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
    echo "    Reusing existing virtualenv: $REPO_ROOT/.venv"
  else
    if ! command -v uv >/dev/null 2>&1; then
      echo "ERROR: 'uv' is required to create $REPO_ROOT/.venv (install uv or pass --skip-venv)." >&2
      exit 1
    fi
    (
      cd "$REPO_ROOT"
      uv venv --python 3.12 "$REPO_ROOT/.venv"
      uv pip install --python "$REPO_ROOT/.venv/bin/python" -e ".[dev]"
    )
  fi
fi

PYTHON_BIN="$(find_python)" || {
  echo "ERROR: No Python interpreter found to generate project config files." >&2
  exit 1
}

echo "=== [3/4] Writing project-scoped runtime & MCP config (mode 0600) ==="
SETTINGS_FILE="$REPO_ROOT/.runtime/agy-local-settings.json"
MCP_CONFIG_FILE="$REPO_ROOT/.agents/mcp_config.json"

"$PYTHON_BIN" - "$REPO_ROOT" "$SETTINGS_FILE" "$MCP_CONFIG_FILE" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

repo_root = Path(sys.argv[1])
settings_path = Path(sys.argv[2])
mcp_config_path = Path(sys.argv[3])

ALLOW_TOOLS = [
    "mcp(social_browser/social_read)",
    "mcp(social_browser/social_inspect_media)",
    "mcp(social_browser/browser_open)",
    "mcp(social_browser/browser_snapshot)",
    "mcp(social_browser/browser_screenshot)",
]
ASK_TOOLS = [
    "mcp(social_browser/browser_act)",
    "mcp(social_browser/browser_upload)",
    "mcp(social_browser/social_stage_post)",
    "mcp(social_browser/social_publish_staged)",
    "mcp(social_browser/social_schedule_manage)",
]

DEFAULT_SETTINGS = {
    "modelProvider": "gemini",
    "model": "Local Gemma 4 E4B (llama.cpp)",
    "toolPermission": "request-review",
    "enableTerminalSandbox": False,
    "customModelsConfig": {
        "customModels": {
            "gemma-4-e4b-it": {
                "modelName": "gemini-api://127.0.0.1:8090/models/gemma-4-e4b-it",
                "label": "Local Gemma 4 E4B (llama.cpp)",
                "toolFormatterType": "TOOL_FORMATTER_TYPE_NONE",
                "modelFeatures": {
                    "supportsImages": True,
                    "supportsVideo": False,
                    "supportsPdf": False,
                    "supportsAudio": False,
                    "supportsToolCalls": True,
                    "supportsThinking": True,
                    "zeroShotCapable": True,
                },
            }
        }
    },
}


def load_json_object(path: Path) -> dict:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    loaded = json.loads(raw)
    if not isinstance(loaded, dict):
        raise SystemExit(f"ERROR: {path} must contain a JSON object at top level.")
    return loaded


def write_json_atomic_600(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


settings_data = load_json_object(settings_path)
for key, default_val in DEFAULT_SETTINGS.items():
    settings_data.setdefault(key, default_val)

permissions = settings_data.get("permissions")
if permissions is None:
    permissions = {}
elif not isinstance(permissions, dict):
    raise SystemExit(f"ERROR: 'permissions' in {settings_path} must be a JSON object.")
permissions["allow"] = ALLOW_TOOLS
permissions["ask"] = ASK_TOOLS
settings_data["permissions"] = permissions
write_json_atomic_600(settings_path, settings_data)

mcp_data = load_json_object(mcp_config_path)
servers = mcp_data.get("mcpServers")
if servers is None:
    servers = {}
elif not isinstance(servers, dict):
    raise SystemExit(f"ERROR: 'mcpServers' in {mcp_config_path} must be a JSON object.")

servers["social_browser"] = {
    "command": str(repo_root / ".venv" / "bin" / "python"),
    "args": ["-m", "src.mcp_social_server"],
    "cwd": str(repo_root),
    "env": {
        "LOCAL_AGENT_CONFIG": str(repo_root / "config" / "settings.yaml"),
    },
}
mcp_data["mcpServers"] = servers
write_json_atomic_600(mcp_config_path, mcp_data)

plugin_dir = repo_root / ".agents" / "plugins" / "social-browser"
plugin_dir.mkdir(parents=True, exist_ok=True)
plugin_manifest_path = plugin_dir / "plugin.json"
if not plugin_manifest_path.exists():
    write_json_atomic_600(plugin_manifest_path, {"name": "social-browser", "version": "0.7.4"})
plugin_mcp_path = plugin_dir / "mcp_config.json"
plugin_mcp_data = load_json_object(plugin_mcp_path)
plugin_servers = plugin_mcp_data.get("mcpServers")
if plugin_servers is None:
    plugin_servers = {}
elif not isinstance(plugin_servers, dict):
    raise SystemExit(f"ERROR: 'mcpServers' in {plugin_mcp_path} must be a JSON object.")
plugin_servers["social_browser"] = servers["social_browser"]
plugin_mcp_data["mcpServers"] = plugin_servers
write_json_atomic_600(plugin_mcp_path, plugin_mcp_data)
PY

echo "=== [4/4] Finalizing ==="
if [[ "$CLEANUP_GLOBAL" -eq 1 ]]; then
  echo "    Running opt-in legacy symlink cleanup in $LOCAL_BIN_DIR ..."
  "$PYTHON_BIN" - "$REPO_ROOT" "$LEGACY_GLOBAL_HOME" "$LOCAL_BIN_DIR" "$HF_HOME" <<'PY'
import os
import sys
from pathlib import Path

raw_repo = Path(sys.argv[1])
raw_legacy = Path(sys.argv[2])
local_bin_dir = Path(sys.argv[3])
hf_home = sys.argv[4]

repo_root = raw_repo.resolve(strict=False)
legacy_home = raw_legacy.resolve(strict=False)


def is_inside(target: Path, base: Path) -> bool:
    try:
        target.relative_to(base)
        return True
    except ValueError:
        return False


if local_bin_dir.exists() or local_bin_dir.is_symlink():
    for name in ("agy-daemon", "agy-local", "llama-local"):
        link = local_bin_dir / name
        if not link.is_symlink():
            continue
        raw_target = os.readlink(link)
        raw_target_path = Path(raw_target)
        if raw_target_path.is_absolute():
            lexical_target = Path(os.path.normpath(str(raw_target_path)))
        else:
            lexical_target = Path(os.path.normpath(str(link.parent / raw_target_path)))
        resolved_target = lexical_target.resolve(strict=False)

        if (
            is_inside(resolved_target, repo_root)
            or is_inside(resolved_target, legacy_home)
            or is_inside(lexical_target, raw_repo)
            or is_inside(lexical_target, raw_legacy)
        ):
            link.unlink()
            print(f"    Removed legacy symlink: {link} -> {raw_target}")
        else:
            print(f"    Kept external symlink:  {link} -> {raw_target}")

print(f"    Preserved legacy data (chrome-profile, schedule_queue.json): {legacy_home}")
print(f"    Preserved Hugging Face model cache (~/.cache/huggingface): {hf_home}")
if (legacy_home / "chrome-profile").exists():
    print(
        f"    Migration hint: copy {legacy_home / 'chrome-profile'} to "
        f"{repo_root / 'chrome-profile'} manually if you want to reuse your login session."
    )
PY
fi

echo "Project-scoped setup complete!"
echo "  Settings : $SETTINGS_FILE (mode 0600)"
echo "  MCP cfg  : $MCP_CONFIG_FILE (mode 0600)"
echo "  Queue    : $QUEUE_FILE (mode 0600)"
