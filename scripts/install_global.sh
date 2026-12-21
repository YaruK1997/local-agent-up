#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "[DEPRECATED] Global install has been removed in v0.6.1; delegating to ./scripts/setup_mac.sh (project-scoped only)." >&2
exec "$SCRIPT_DIR/setup_mac.sh" "$@"
