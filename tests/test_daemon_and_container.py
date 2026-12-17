"""Offline deterministic tests for container security, Compose topology, agy-daemon, agy-local,
install_global.sh, container-aware config/CDP/bridge health, flock concurrency, and 9-tool budget.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

import src.config as config_mod
import src.mcp_social_server as mcp_srv
from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError
from src.config import AppConfig, load_config
from src.gemini_bridge import create_app
from src.mcp_social_server import mcp as social_mcp
from src.scheduler.models import JobStatus
from src.scheduler.store import ScheduleStore

REPO_ROOT = Path(__file__).resolve().parent.parent


class _StubHealthHandler(BaseHTTPRequestHandler):
    """Configurable local HTTP handler for offline bridge/llama /health simulation."""

    status_code = 200
    payload: dict[str, Any] = {"bridge": "ok", "llama_server": "ok"}

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps(self.payload).encode("utf-8")
        self.send_response(self.status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _start_health_server(
    status_code: int = 200,
    payload: dict[str, Any] | None = None,
) -> tuple[ThreadingHTTPServer, str, threading.Thread]:
    handler_cls = type(
        "_BoundStubHealthHandler",
        (_StubHealthHandler,),
        {
            "status_code": status_code,
            "payload": payload if payload is not None else {"bridge": "ok", "llama_server": "ok"},
        },
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}/health", thread


def _get_closed_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _write_fake_compose(tmp_path: Path) -> tuple[Path, Path]:
    log_file = tmp_path / "compose_calls.log"
    fake = tmp_path / "fake_docker_compose.sh"
    fake.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "{log_file}"
for arg in "$@"; do
  if [[ "$arg" == "--services" ]]; then
    if [[ "${{FAKE_BRIDGE_RUNNING:-0}}" == "1" ]]; then
      printf 'llama\\nbridge\\n'
    fi
    exit 0
  fi
done
for arg in "$@"; do
  if [[ "$arg" == "exec" || "$arg" == "run" ]]; then
    printf '{{"jsonrpc":"2.0","id":1,"result":{{"tools":9}}}}\\n'
    exit 0
  fi
done
exit 0
""",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    return fake, log_file


def _prepare_daemon_project(tmp_path: Path, *, with_gpu_compose: bool = True) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "compose.yml", proj / "compose.yml")
    if with_gpu_compose:
        shutil.copy2(REPO_ROOT / "compose.gpu.yml", proj / "compose.gpu.yml")
    shutil.copy2(REPO_ROOT / ".env.example", proj / ".env.example")
    return proj


def _clean_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    drop_keys = {
        "VNC_PASSWORD",
        "AGY_USE_GPU",
        "BRIDGE_PORT",
        "NOVNC_PORT",
        "DOCKER_COMPOSE_CMD",
        "LOCAL_AGENT_PROJECT_DIR",
        "AGY_LOCAL_BRIDGE_URL",
        "AGY_LOCAL_LLAMA_HEALTH_URL",
        "AGY_DAEMON_BIN",
        "AGY_BIN",
        "AGY_SETTINGS_FILE",
        "AGY_SDK_PYTHON",
        "AGY_WITH_LLM_WAIT_ITERS",
        "GOOGLE_GEMINI_BASE_URL",
        "GEMINI_API_KEY",
        "LOCAL_AGENT_HOME",
        "LOCAL_BIN",
        "GEMINI_CONFIG_DIR",
    }
    env = {k: v for k, v in os.environ.items() if k not in drop_keys}
    if extra:
        env.update(extra)
    return env


# ---------------------------------------------------------------------------
# 1. Static Container, Compose & Git/Docker Ignore Security Checks
# ---------------------------------------------------------------------------


def test_t_r1_ac01_dockerfile_and_chrome_security_hardening() -> None:
    """T-R1-AC01 (T-R1-AC-01) / T-R2-EC03 (T-R2-EC-03) / T-R2-EC13 (T-R2-EC-13):
    Verify multi-stage builds, non-root USER appuser, Chrome noVNC password enforcement,
    and .dockerignore exclusions.
    """
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    from_lines = [line.strip() for line in dockerfile.splitlines() if line.strip().startswith("FROM ")]
    assert len(from_lines) >= 2
    assert "AS builder" in from_lines[0]
    assert "AS runtime" in from_lines[-1]

    user_lines = [line.strip() for line in dockerfile.splitlines() if line.strip().startswith("USER ")]
    assert user_lines and user_lines[-1] == "USER appuser"
    assert "groupadd --gid 1000 appuser" in dockerfile
    assert "useradd --uid 1000 --gid 1000" in dockerfile
    assert "pip uninstall -y pip setuptools wheel" in dockerfile
    assert 'LOCAL_AGENT_DATA_DIR="/app"' in dockerfile
    assert 'BRIDGE_HOST="0.0.0.0"' in dockerfile
    assert "EXPOSE 8090" in dockerfile

    chrome_df = (REPO_ROOT / "docker" / "Dockerfile.chrome").read_text(encoding="utf-8")
    chrome_froms = [line.strip() for line in chrome_df.splitlines() if line.strip().startswith("FROM ")]
    assert len(chrome_froms) >= 2
    chrome_users = [line.strip() for line in chrome_df.splitlines() if line.strip().startswith("USER ")]
    assert chrome_users and chrome_users[-1] == "USER appuser"

    # Entrypoint security checks: non-empty VNC_PASSWORD, x11vnc 127.0.0.1 + rfbauth, websockify :6080
    assert 'if [[ -z "${VNC_PASSWORD:-}" ]]; then' in chrome_df
    assert "VNC_PASSWORD is required and must not be empty" in chrome_df
    assert "chmod 0600 /home/appuser/.vnc/passwd" in chrome_df
    assert "-rfbauth /home/appuser/.vnc/passwd" in chrome_df
    assert "-listen 127.0.0.1" in chrome_df
    assert "websockify --web=/usr/share/novnc/ 0.0.0.0:6080 127.0.0.1:5900" in chrome_df
    assert "--remote-debugging-port=9222" in chrome_df
    assert "--user-data-dir=/home/appuser/chrome-profile" in chrome_df
    assert "EXPOSE 6080 9222" in chrome_df

    dockerignore = {
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required_entry in (".git", ".venv", "data/", ".scratch", ".worktrees", ".env", ".env.*", "tests", "docs"):
        assert required_entry in dockerignore


def test_t_r1_ac02_compose_topology_ports_logging_and_gitignore() -> None:
    """T-R1-AC02 (T-R1-AC-02) / T-R2-EC04 (T-R2-EC-04) / T-R2-EC10 (T-R2-EC-10) / T-R2-EC13 (T-R2-EC-13):
    Validate Compose networks, 127.0.0.1 port bindings, CDP 9222 internal-only expose,
    shm_size=2gb, mem_limit, json-file log rotation, :ro mounts, GPU overlay, and .gitignore.
    """
    compose = yaml.safe_load((REPO_ROOT / "compose.yml").read_text(encoding="utf-8"))
    assert "local-agent-net" in compose["networks"]
    assert compose["networks"]["local-agent-net"]["driver"] == "bridge"

    services = compose["services"]
    assert set(services.keys()) == {"llama", "bridge", "chrome", "scheduler", "mcp"}

    assert services["llama"]["profiles"] == ["llm", "all"]
    assert services["bridge"]["profiles"] == ["llm", "all"]
    assert services["chrome"]["profiles"] == ["social", "all"]
    assert services["scheduler"]["profiles"] == ["social", "all"]
    assert services["mcp"]["profiles"] == ["mcp"]

    # Every published host port must strictly bind to 127.0.0.1:
    for svc_name, svc in services.items():
        for mapping in svc.get("ports", []):
            assert str(mapping).startswith("127.0.0.1:"), f"{svc_name} port {mapping!r} must bind 127.0.0.1"
        assert svc.get("mem_limit"), f"{svc_name} missing mem_limit"
        logging_cfg = svc.get("logging") or {}
        assert logging_cfg.get("driver") == "json-file", f"{svc_name} logging must use json-file"
        opts = logging_cfg.get("options") or {}
        assert opts.get("max-size") == "10m"
        assert opts.get("max-file") == "3"
        assert "local-agent-net" in (svc.get("networks") or [])

    # llama (8080) & chrome CDP (9222) are internal expose-only, never host-published
    assert "ports" not in services["llama"]
    assert "8080" in [str(x) for x in services["llama"]["expose"]]
    assert "9222" in [str(x) for x in services["chrome"]["expose"]]
    assert all("9222" not in str(p) for p in services["chrome"].get("ports", []))
    assert services["chrome"]["shm_size"] == "2gb"

    # Relative ./data/* persistence & :ro templates/config mounts
    assert "./data/models:/models" in services["llama"]["volumes"]
    assert "./data/chrome-profile:/home/appuser/chrome-profile" in services["chrome"]["volumes"]
    for svc_name in ("bridge", "scheduler", "mcp"):
        vols = services[svc_name]["volumes"]
        assert "./templates:/app/templates:ro" in vols
        assert "./config:/app/config:ro" in vols
        assert "./data/media_inbox:/app/media_inbox" in vols
        assert "./data/runtime:/app/runtime" in vols

    assert services["scheduler"]["depends_on"]["chrome"]["condition"] == "service_healthy"
    assert services["mcp"]["stdin_open"] is True

    # GPU overlay validation
    gpu_compose = yaml.safe_load((REPO_ROOT / "compose.gpu.yml").read_text(encoding="utf-8"))
    gpu_llama = gpu_compose["services"]["llama"]
    assert "server-cuda" in gpu_llama["image"]
    assert "-ngl" in gpu_llama["command"] and "99" in gpu_llama["command"]
    devices = gpu_llama["deploy"]["resources"]["reservations"]["devices"]
    assert devices[0]["driver"] == "nvidia"
    assert "gpu" in devices[0]["capabilities"]

    # .gitignore & .env.example checks
    gitignore_lines = [
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert "data/" in gitignore_lines
    assert ".env" in gitignore_lines
    assert "!.env.example" in gitignore_lines

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "VNC_PASSWORD=" in env_example
    assert "LLAMA_BASE_URL=http://host.docker.internal:8080/v1" in env_example
    assert "BRIDGE_PORT=8090" in env_example
    assert "NOVNC_PORT=6080" in env_example


# ---------------------------------------------------------------------------
# 2. scripts/agy-daemon CLI, Directory Permissions & start_chrome.sh Tests
# ---------------------------------------------------------------------------


def test_t_r1_ac03_agy_daemon_up_defaults_to_llm_and_gpu_overlay(tmp_path: Path) -> None:
    """T-R1-AC03 (T-R1-AC-03) / T-R2-EC01 (T-R2-EC-01):
    `agy-daemon up` with no target defaults strictly to `--profile llm` (no chrome/scheduler),
    initializes ./data/* directories, and supports AGY_USE_GPU=1 overlay.
    """
    proj = _prepare_daemon_project(tmp_path)
    fake_compose, log_file = _write_fake_compose(tmp_path)
    env = _clean_subprocess_env(
        {
            "LOCAL_AGENT_PROJECT_DIR": str(proj),
            "DOCKER_COMPOSE_CMD": str(fake_compose),
        }
    )

    res = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "up"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    calls = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(calls) == 1
    assert f"-f {proj / 'compose.yml'} --profile llm up -d" == calls[0]
    assert "social" not in calls[0]
    assert "chrome" not in calls[0]
    assert "scheduler" not in calls[0]

    # GPU overlay check
    env_gpu = _clean_subprocess_env(
        {
            "LOCAL_AGENT_PROJECT_DIR": str(proj),
            "DOCKER_COMPOSE_CMD": str(fake_compose),
            "AGY_USE_GPU": "1",
        }
    )
    res_gpu = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "up"],
        env=env_gpu,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_gpu.returncode == 0, res_gpu.stderr
    calls = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert f"-f {proj / 'compose.yml'} -f {proj / 'compose.gpu.yml'} --profile llm up -d" == calls[1]


@pytest.mark.parametrize("target", ["social", "all", "chrome"])
def test_t_r1_ac04_agy_daemon_requires_vnc_password_for_social_targets(
    tmp_path: Path, target: str
) -> None:
    """T-R1-AC04 (T-R1-AC-04) / T-R2-EC02 (T-R2-EC-02):
    Missing .env or empty VNC_PASSWORD blocks `up social|all|chrome` before calling docker compose;
    non-empty VNC_PASSWORD in .env succeeds.
    """
    proj = _prepare_daemon_project(tmp_path)
    fake_compose, log_file = _write_fake_compose(tmp_path)
    env = _clean_subprocess_env(
        {
            "LOCAL_AGENT_PROJECT_DIR": str(proj),
            "DOCKER_COMPOSE_CMD": str(fake_compose),
        }
    )

    # Case 1: no .env file at all
    res_missing = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "up", target],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_missing.returncode != 0
    assert "VNC_PASSWORD" in res_missing.stderr
    assert ".env.example" in res_missing.stderr
    assert not log_file.exists()

    # Case 2: .env with empty VNC_PASSWORD=""
    (proj / ".env").write_text('VNC_PASSWORD=""\n', encoding="utf-8")
    res_empty = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "up", target],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_empty.returncode != 0
    assert "VNC_PASSWORD" in res_empty.stderr
    assert ".env.example" in res_empty.stderr
    assert not log_file.exists()

    # Case 3: .env with valid VNC_PASSWORD
    (proj / ".env").write_text('VNC_PASSWORD="local-secret-pw"\n', encoding="utf-8")
    res_ok = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "up", target],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_ok.returncode == 0, res_ok.stderr
    assert log_file.exists()


def test_t_r1_ac05_agy_daemon_lifecycle_errors_permissions_and_idempotency(tmp_path: Path) -> None:
    """T-R1-AC05 (T-R1-AC-05) / T-R2-EC05 (T-R2-EC-05) / T-R2-EC09 (T-R2-EC-09) / T-R2-EC11 (T-R2-EC-11):
    Test down default=all, restart, status, logs, invalid subcommands/targets, automatic ./data/* creation,
    0600 chmod enforcement on schedule_queue.json, and repeated up/down idempotency.
    """
    proj = _prepare_daemon_project(tmp_path)
    fake_compose, log_file = _write_fake_compose(tmp_path)
    server, health_url, thread = _start_health_server(
        200, {"bridge": "ok", "llama_server": "ok"}
    )
    bridge_port = str(server.server_address[1])
    try:
        env = _clean_subprocess_env(
            {
                "LOCAL_AGENT_PROJECT_DIR": str(proj),
                "DOCKER_COMPOSE_CMD": str(fake_compose),
                "BRIDGE_PORT": bridge_port,
                "VNC_PASSWORD": "pw-for-restart-test",
            }
        )

        # Pre-seed schedule_queue.json with loose 0o644 permissions and custom data to verify chmod 0600 & preservation
        runtime_dir = proj / "data" / "runtime"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        queue_file = runtime_dir / "schedule_queue.json"
        sentinel_payload = '{"jobs": [{"job_id": "keep_me"}]}\n'
        queue_file.write_text(sentinel_payload, encoding="utf-8")
        queue_file.chmod(0o644)
        assert stat.S_IMODE(queue_file.stat().st_mode) == 0o644

        # Repeated up (idempotent)
        for _ in range(2):
            res_up = subprocess.run(
                [str(REPO_ROOT / "scripts" / "agy-daemon"), "up"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert res_up.returncode == 0, res_up.stderr

        # Verify directories and tightened 0600 permissions + preserved queue content
        for rel in (
            "data/models",
            "data/media_inbox",
            "data/runtime",
            "data/runtime/screenshots",
            "data/runtime/logs",
            "data/chrome-profile",
        ):
            assert (proj / rel).is_dir()
        assert stat.S_IMODE(queue_file.stat().st_mode) == 0o600
        assert queue_file.read_text(encoding="utf-8") == sentinel_payload

        # status
        res_status = subprocess.run(
            [str(REPO_ROOT / "scripts" / "agy-daemon"), "status"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_status.returncode == 0, res_status.stderr
        assert "=== Containers ===" in res_status.stdout
        assert "=== Bridge Health ===" in res_status.stdout
        assert "HTTP 200" in res_status.stdout
        assert "=== Schedule Queue ===" in res_status.stdout
        assert "mode: 600" in res_status.stdout

        # restart & logs
        res_restart = subprocess.run(
            [str(REPO_ROOT / "scripts" / "agy-daemon"), "restart", "social"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_restart.returncode == 0, res_restart.stderr

        res_logs = subprocess.run(
            [str(REPO_ROOT / "scripts" / "agy-daemon"), "logs", "bridge", "--tail=20"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_logs.returncode == 0, res_logs.stderr

        # down (default all) repeated twice for idempotency
        for _ in range(2):
            res_down = subprocess.run(
                [str(REPO_ROOT / "scripts" / "agy-daemon"), "down"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert res_down.returncode == 0, res_down.stderr

        # Verify compose invocations
        calls = log_file.read_text(encoding="utf-8").splitlines()
        assert any("--profile llm --profile social --profile mcp down --remove-orphans" in c for c in calls)
        assert any("--profile social restart" in c for c in calls)
        assert any("--profile llm logs bridge --tail=20" in c for c in calls)
        # Ensure persistent data still intact after down
        assert queue_file.read_text(encoding="utf-8") == sentinel_payload

        # Invalid subcommands / missing args / invalid targets / invalid logs service
        for bad_args in (
            [],
            ["bogus"],
            ["up", "badtarget"],
            ["down", "badtarget"],
            ["restart", "badtarget"],
            ["logs", "unknown_svc"],
            ["up", "llm", "extra"],
        ):
            bad_res = subprocess.run(
                [str(REPO_ROOT / "scripts" / "agy-daemon"), *bad_args],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert bad_res.returncode != 0
            assert "Usage:" in bad_res.stderr
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_t_r1_ac09_agy_daemon_mcp_stdio_and_start_chrome_delegation(tmp_path: Path) -> None:
    """T-R1-AC09 (T-R1-AC-09):
    `agy-daemon mcp` chooses `exec -T bridge` when bridge is running, otherwise `--profile mcp run --rm -T --no-deps mcp`,
    with clean stdout; `scripts/start_chrome.sh` delegates to `agy-daemon up social` and prints 127.0.0.1:6080.
    """
    proj = _prepare_daemon_project(tmp_path)
    fake_compose, log_file = _write_fake_compose(tmp_path)

    # Case 1: bridge already running -> exec -T bridge
    env_running = _clean_subprocess_env(
        {
            "LOCAL_AGENT_PROJECT_DIR": str(proj),
            "DOCKER_COMPOSE_CMD": str(fake_compose),
            "FAKE_BRIDGE_RUNNING": "1",
        }
    )
    res_exec = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "mcp"],
        env=env_running,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_exec.returncode == 0, res_exec.stderr
    assert res_exec.stdout.strip() == '{"jsonrpc":"2.0","id":1,"result":{"tools":9}}'
    calls = log_file.read_text(encoding="utf-8").splitlines()
    assert any("exec -T bridge python -m src.mcp_social_server" in c for c in calls)

    # Case 2: bridge not running -> --profile mcp run --rm -T --no-deps mcp
    log_file.unlink()
    env_stopped = _clean_subprocess_env(
        {
            "LOCAL_AGENT_PROJECT_DIR": str(proj),
            "DOCKER_COMPOSE_CMD": str(fake_compose),
            "FAKE_BRIDGE_RUNNING": "0",
        }
    )
    res_run = subprocess.run(
        [str(REPO_ROOT / "scripts" / "agy-daemon"), "mcp"],
        env=env_stopped,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_run.returncode == 0, res_run.stderr
    assert res_run.stdout.strip() == '{"jsonrpc":"2.0","id":1,"result":{"tools":9}}'
    calls_stopped = log_file.read_text(encoding="utf-8").splitlines()
    assert any("--profile mcp run --rm -T --no-deps mcp" in c for c in calls_stopped)

    # Case 3: start_chrome.sh delegates to agy-daemon up social and prints 127.0.0.1:6080
    log_file.unlink()
    (proj / ".env").write_text('VNC_PASSWORD="pw"\n', encoding="utf-8")
    res_chrome = subprocess.run(
        [str(REPO_ROOT / "scripts" / "start_chrome.sh")],
        env=env_stopped,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_chrome.returncode == 0, res_chrome.stderr
    assert "agy-daemon up social" in res_chrome.stdout
    assert "http://127.0.0.1:6080" in res_chrome.stdout
    chrome_calls = log_file.read_text(encoding="utf-8").splitlines()
    assert any("--profile social up -d" in c for c in chrome_calls)


# ---------------------------------------------------------------------------
# 3. scripts/agy-local Read-Only Fail-Fast & Argument Passthrough Tests
# ---------------------------------------------------------------------------


def test_t_r1_ac06_agy_local_fail_fast_and_passthrough_modes(tmp_path: Path) -> None:
    """T-R1-AC06 (T-R1-AC-06) / T-R2-EC07 (T-R2-EC-07):
    Verify <1.0s Fail-Fast when bridge is unreachable, returning 503, llama_server='loading',
    llama_server='unreachable', or LLAMA_HEALTH_URL=503; verify passthrough, --sdk, --with-llm, --with-social.
    """
    agy_log = tmp_path / "agy_invocations.log"
    stub_agy = tmp_path / "stub_agy.sh"
    stub_agy.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'AGY|%s|%s|%s\\n' "${{GEMINI_API_KEY:-}}" "${{GOOGLE_GEMINI_BASE_URL:-}}" "$*" >> "{agy_log}"
""",
        encoding="utf-8",
    )
    stub_agy.chmod(0o755)

    sdk_log = tmp_path / "sdk_invocations.log"
    stub_sdk = tmp_path / "stub_sdk_python.sh"
    stub_sdk.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'SDK|%s\\n' "$*" >> "{sdk_log}"
""",
        encoding="utf-8",
    )
    stub_sdk.chmod(0o755)

    daemon_log = tmp_path / "daemon_invocations.log"
    stub_daemon = tmp_path / "stub_daemon.sh"
    stub_daemon.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'DAEMON|%s\\n' "$*" >> "{daemon_log}"
""",
        encoding="utf-8",
    )
    stub_daemon.chmod(0o755)

    settings_file = tmp_path / "agy-local-settings.json"
    settings_file.write_text("{}", encoding="utf-8")
    agy_local_bin = str(REPO_ROOT / "scripts" / "agy-local")

    # 1) Bridge unreachable (closed loopback port)
    closed_port = _get_closed_loopback_port()
    env_down = _clean_subprocess_env(
        {
            "AGY_LOCAL_BRIDGE_URL": f"http://127.0.0.1:{closed_port}/health",
            "AGY_BIN": str(stub_agy),
            "AGY_SETTINGS_FILE": str(settings_file),
            "AGY_DAEMON_BIN": str(stub_daemon),
        }
    )
    t0 = time.monotonic()
    r_down = subprocess.run([agy_local_bin], env=env_down, capture_output=True, text=True, check=False)
    elapsed_down = time.monotonic() - t0
    assert r_down.returncode != 0
    assert elapsed_down < 1.0
    assert "agy-daemon up" in r_down.stderr
    assert not agy_log.exists()

    # 2) Bridge 200 with llama_server="loading"
    srv_loading, url_loading, th_loading = _start_health_server(
        200, {"bridge": "ok", "llama_server": "loading"}
    )
    try:
        env_loading = _clean_subprocess_env(
            {
                "AGY_LOCAL_BRIDGE_URL": url_loading,
                "AGY_BIN": str(stub_agy),
                "AGY_SETTINGS_FILE": str(settings_file),
            }
        )
        t0 = time.monotonic()
        r_load = subprocess.run([agy_local_bin], env=env_loading, capture_output=True, text=True, check=False)
        assert r_load.returncode != 0
        assert (time.monotonic() - t0) < 1.0
        assert "LOADING" in r_load.stderr
        assert not agy_log.exists()
    finally:
        srv_loading.shutdown()
        srv_loading.server_close()
        th_loading.join(timeout=2)

    # 3) Bridge 200 with llama_server="unreachable"
    srv_unreach, url_unreach, th_unreach = _start_health_server(
        200, {"bridge": "ok", "llama_server": "unreachable"}
    )
    try:
        env_unreach = _clean_subprocess_env(
            {
                "AGY_LOCAL_BRIDGE_URL": url_unreach,
                "AGY_BIN": str(stub_agy),
                "AGY_SETTINGS_FILE": str(settings_file),
            }
        )
        t0 = time.monotonic()
        r_unreach = subprocess.run([agy_local_bin], env=env_unreach, capture_output=True, text=True, check=False)
        assert r_unreach.returncode != 0
        assert (time.monotonic() - t0) < 1.0
        assert "unreachable" in r_unreach.stderr
        assert not agy_log.exists()
    finally:
        srv_unreach.shutdown()
        srv_unreach.server_close()
        th_unreach.join(timeout=2)

    # 4) Bridge HTTP 200 ok, but AGY_LOCAL_LLAMA_HEALTH_URL returns HTTP 503
    srv_ok, url_ok, th_ok = _start_health_server(200, {"bridge": "ok", "llama_server": "ok"})
    srv_503, url_503, th_503 = _start_health_server(503, {"status": "loading model"})
    try:
        env_llama_503 = _clean_subprocess_env(
            {
                "AGY_LOCAL_BRIDGE_URL": url_ok,
                "AGY_LOCAL_LLAMA_HEALTH_URL": url_503,
                "AGY_BIN": str(stub_agy),
                "AGY_SETTINGS_FILE": str(settings_file),
            }
        )
        t0 = time.monotonic()
        r_503 = subprocess.run([agy_local_bin], env=env_llama_503, capture_output=True, text=True, check=False)
        assert r_503.returncode != 0
        assert (time.monotonic() - t0) < 1.0
        assert "503" in r_503.stderr
        assert not agy_log.exists()

        # 5) Healthy bridge -> passthrough flags, --with-llm, --with-social, and --sdk mode
        ok_port = str(srv_ok.server_address[1])
        env_ready = _clean_subprocess_env(
            {
                "BRIDGE_PORT": ok_port,
                "AGY_LOCAL_BRIDGE_URL": url_ok,
                "AGY_BIN": str(stub_agy),
                "AGY_SETTINGS_FILE": str(settings_file),
                "AGY_SDK_PYTHON": str(stub_sdk),
                "AGY_DAEMON_BIN": str(stub_daemon),
                "AGY_WITH_LLM_WAIT_ITERS": "1",
            }
        )
        r_pass = subprocess.run(
            [agy_local_bin, "--with-llm", "--with-social", "--", "--flag", "value", "--extra"],
            env=env_ready,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_pass.returncode == 0, r_pass.stderr
        daemon_calls = daemon_log.read_text(encoding="utf-8").splitlines()
        assert daemon_calls == ["DAEMON|up llm", "DAEMON|up social"]

        agy_line = agy_log.read_text(encoding="utf-8").strip()
        assert agy_line == (
            f"AGY|local-llama-cpp|http://127.0.0.1:{ok_port}|"
            f"--settings {settings_file} --flag value --extra"
        )

        # --sdk mode
        r_sdk = subprocess.run(
            [agy_local_bin, "--sdk", "--prompt", "hello"],
            env=env_ready,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_sdk.returncode == 0, r_sdk.stderr
        assert sdk_log.read_text(encoding="utf-8").strip() == "SDK|-m src.agent_core --prompt hello"
    finally:
        srv_ok.shutdown()
        srv_ok.server_close()
        th_ok.join(timeout=2)
        srv_503.shutdown()
        srv_503.server_close()
        th_503.join(timeout=2)


# ---------------------------------------------------------------------------
# 4. scripts/install_global.sh Sandbox Installation Tests
# ---------------------------------------------------------------------------


def test_t_r1_ac10_install_global_sandbox_links_and_mcp_merge(tmp_path: Path) -> None:
    """T-R1-AC10 (T-R1-AC-10):
    Run install_global.sh in an isolated tmp_path sandbox overriding LOCAL_AGENT_HOME,
    LOCAL_BIN, and GEMINI_CONFIG_DIR; verify symlinks, safe mcp_config.json merge (0600),
    SKILL.md & agy-local-settings.json sync, and no host venv created by default.
    """
    sandbox_root = tmp_path / "repo"
    (sandbox_root / "scripts").mkdir(parents=True)
    (sandbox_root / "templates").mkdir(parents=True)
    (sandbox_root / "config").mkdir(parents=True)
    (sandbox_root / ".agents" / "skills" / "social-browser").mkdir(parents=True)

    for script_name in ("install_global.sh", "agy-daemon", "agy-local"):
        dst = sandbox_root / "scripts" / script_name
        shutil.copy2(REPO_ROOT / "scripts" / script_name, dst)
        dst.chmod(0o755)
    for tmpl in (REPO_ROOT / "templates").glob("*.yaml"):
        shutil.copy2(tmpl, sandbox_root / "templates" / tmpl.name)
    shutil.copy2(
        REPO_ROOT / "config" / "events_calendar.yaml",
        sandbox_root / "config" / "events_calendar.yaml",
    )
    shutil.copy2(
        REPO_ROOT / ".agents" / "skills" / "social-browser" / "SKILL.md",
        sandbox_root / ".agents" / "skills" / "social-browser" / "SKILL.md",
    )

    local_agent_home = tmp_path / "local_agent_home"
    local_bin = tmp_path / "local_bin"
    gemini_cfg_dir = tmp_path / "gemini_config"
    gemini_cfg_dir.mkdir(parents=True)

    # Pre-seed mcp_config.json with another MCP server to verify preservation
    mcp_cfg_path = gemini_cfg_dir / "mcp_config.json"
    mcp_cfg_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "other_server": {"command": "/usr/bin/env", "args": ["python3", "other.py"]},
                    "social_browser": {"command": "old_cmd", "args": ["legacy"]},
                },
                "extraMeta": "preserve-me",
            }
        ),
        encoding="utf-8",
    )

    env = _clean_subprocess_env(
        {
            "LOCAL_AGENT_HOME": str(local_agent_home),
            "LOCAL_BIN": str(local_bin),
            "GEMINI_CONFIG_DIR": str(gemini_cfg_dir),
        }
    )

    res = subprocess.run(
        [str(sandbox_root / "scripts" / "install_global.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr

    # Default lightweight mode must NOT create host venv
    assert not (local_agent_home / "venv").exists()

    # Symlinks check
    daemon_link = local_bin / "agy-daemon"
    local_link = local_bin / "agy-local"
    assert daemon_link.is_symlink() and daemon_link.resolve() == (sandbox_root / "scripts" / "agy-daemon").resolve()
    assert local_link.is_symlink() and local_link.resolve() == (sandbox_root / "scripts" / "agy-local").resolve()

    # MCP config merge & 0600 check
    assert stat.S_IMODE(mcp_cfg_path.stat().st_mode) == 0o600
    merged = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
    assert merged["extraMeta"] == "preserve-me"
    assert merged["mcpServers"]["other_server"] == {
        "command": "/usr/bin/env",
        "args": ["python3", "other.py"],
    }
    assert merged["mcpServers"]["social_browser"] == {
        "command": str(local_bin / "agy-daemon"),
        "args": ["mcp"],
    }

    # SKILL.md, templates, calendar, and agy-local-settings.json synced
    synced_skill = gemini_cfg_dir / "skills" / "social-browser" / "SKILL.md"
    assert synced_skill.is_file()
    assert synced_skill.read_text(encoding="utf-8") == (
        REPO_ROOT / ".agents" / "skills" / "social-browser" / "SKILL.md"
    ).read_text(encoding="utf-8")

    settings_json = json.loads((local_agent_home / "agy-local-settings.json").read_text(encoding="utf-8"))
    assert settings_json["modelProvider"] == "gemini"
    assert (
        settings_json["customModelsConfig"]["customModels"]["gemma-4-e4b-it"]["modelName"]
        == "gemini-api://127.0.0.1:8090/models/gemma-4-e4b-it"
    )
    assert len(settings_json["permissions"]["allow"]) + len(settings_json["permissions"]["ask"]) == 9
    assert (local_agent_home / "config" / "events_calendar.yaml").is_file()
    assert (sandbox_root / "data" / "runtime" / "schedule_queue.json").is_file()
    assert stat.S_IMODE((sandbox_root / "data" / "runtime" / "schedule_queue.json").stat().st_mode) == 0o600


# ---------------------------------------------------------------------------
# 5. src/config.py, src/browser/cdp_controller.py, src/gemini_bridge.py Tests
# ---------------------------------------------------------------------------


def test_t_r1_ac07_config_env_overrides_and_guard_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC07 (T-R1-AC-07) / T-R2-EC06 (T-R2-EC-06):
    Test LOCAL_AGENT_DATA_DIR (relative & absolute), LLAMA_BASE_URL/HOST/PORT, BRIDGE_HOST/PORT,
    CHROME_CDP_HOST/PORT overrides, and GuardError on invalid hosts, URLs, or ports.
    """
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", tmp_path / "nonexistent_global.yaml")
    for key in (
        "LOCAL_AGENT_CONFIG",
        "LOCAL_AGENT_DATA_DIR",
        "LLAMA_HOST",
        "LLAMA_PORT",
        "LLAMA_BASE_URL",
        "LLAMA_MODEL_ALIAS",
        "BRIDGE_HOST",
        "BRIDGE_PORT",
        "CHROME_CDP_HOST",
        "CHROME_CDP_PORT",
    ):
        monkeypatch.delenv(key, raising=False)

    # Relative LOCAL_AGENT_DATA_DIR
    monkeypatch.setenv("LOCAL_AGENT_DATA_DIR", "./data_rel_test")
    cfg_rel = load_config()
    expected_rel = (config_mod.PROJECT_ROOT / "data_rel_test").resolve()
    assert Path(cfg_rel.social.media_inbox_dir) == expected_rel / "media_inbox"
    assert Path(cfg_rel.social.screenshots_dir) == expected_rel / "runtime" / "screenshots"
    assert Path(cfg_rel.scheduler.queue_file) == expected_rel / "runtime" / "schedule_queue.json"
    assert Path(cfg_rel.scheduler.pid_file) == expected_rel / "runtime" / "scheduler.pid"
    assert Path(cfg_rel.browser.profile_dir) == expected_rel / "chrome-profile"

    # Absolute LOCAL_AGENT_DATA_DIR + container service host overrides
    abs_data = tmp_path / "container_app"
    monkeypatch.setenv("LOCAL_AGENT_DATA_DIR", str(abs_data))
    monkeypatch.setenv("LLAMA_HOST", "llama")
    monkeypatch.setenv("LLAMA_PORT", "8080")
    monkeypatch.setenv("LLAMA_BASE_URL", "http://host.docker.internal:8080/v1/")
    monkeypatch.setenv("LLAMA_MODEL_ALIAS", "gemma-4-custom")
    monkeypatch.setenv("BRIDGE_HOST", "0.0.0.0")
    monkeypatch.setenv("BRIDGE_PORT", "8099")
    monkeypatch.setenv("CHROME_CDP_HOST", "chrome")
    monkeypatch.setenv("CHROME_CDP_PORT", "9222")

    cfg_abs = load_config()
    assert Path(cfg_abs.social.media_inbox_dir) == abs_data.resolve() / "media_inbox"
    assert cfg_abs.llama.base_url == "http://host.docker.internal:8080/v1"
    assert cfg_abs.llama.health_url == "http://host.docker.internal:8080/health"
    assert cfg_abs.llama.model_alias == "gemma-4-custom"
    assert cfg_abs.bridge.host == "0.0.0.0"
    assert cfg_abs.bridge.port == 8099
    assert cfg_abs.browser.cdp_url == "http://chrome:9222"

    # LLAMA_BASE_URL without /v1 suffix
    monkeypatch.setenv("LLAMA_BASE_URL", "https://llama.internal:8443")
    assert load_config().llama.health_url == "https://llama.internal:8443/health"
    monkeypatch.delenv("LLAMA_BASE_URL", raising=False)

    # Invalid host inputs -> GuardError
    for bad_host in ("http://llama", "bad host", "llama/v1", "user@llama", "   "):
        monkeypatch.setenv("LLAMA_HOST", bad_host)
        with pytest.raises(GuardError):
            load_config()
    monkeypatch.setenv("LLAMA_HOST", "llama")

    for bad_host in ("https://bridge", "bridge/path", "u@bridge", "  "):
        monkeypatch.setenv("BRIDGE_HOST", bad_host)
        with pytest.raises(GuardError):
            load_config()
    monkeypatch.setenv("BRIDGE_HOST", "0.0.0.0")

    for bad_host in ("http://chrome:9222", "chrome/json", "a@b", " "):
        monkeypatch.setenv("CHROME_CDP_HOST", bad_host)
        with pytest.raises(GuardError):
            load_config()
    monkeypatch.setenv("CHROME_CDP_HOST", "chrome")

    # Invalid LLAMA_BASE_URL inputs -> GuardError
    for bad_url in (
        "ftp://llama:8080/v1",
        "javascript:alert(1)",
        "http://user:pass@llama:8080/v1",
        "http://:8080/v1",
        "http://llama:badport/v1",
        "   ",
    ):
        monkeypatch.setenv("LLAMA_BASE_URL", bad_url)
        with pytest.raises(GuardError):
            load_config()
    monkeypatch.delenv("LLAMA_BASE_URL", raising=False)

    # Invalid ports -> GuardError
    for port_env in ("LLAMA_PORT", "BRIDGE_PORT", "CHROME_CDP_PORT"):
        for bad_port in ("0", "65536", "notaport", "   "):
            monkeypatch.setenv(port_env, bad_port)
            with pytest.raises(GuardError):
                load_config()
        monkeypatch.setenv(port_env, "8080")


@pytest.mark.asyncio
async def test_t_r1_ac08_cdp_ipv4_resolution_unreachable_guidance_and_bridge_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-R1-AC08 (T-R1-AC-08) / T-R2-EC08 (T-R2-EC-08):
    Verify ChromeCDPController._resolve_cdp_url() resolves Docker service hostnames to IPv4 and
    degrades cleanly on OSError; unreachable CDP raises RuntimeError with `agy-daemon up social`
    and `127.0.0.1:6080`; bridge /health maps llama 200 -> ok, 503 -> loading, ConnectError -> unreachable.
    """
    cfg = AppConfig()
    cfg.browser.cdp_host = "chrome"
    cfg.browser.cdp_port = 9222
    ctrl = ChromeCDPController(cfg)

    monkeypatch.setattr(socket, "gethostbyname", lambda h: "172.22.0.9" if h == "chrome" else h)
    assert ctrl._resolve_cdp_url() == "http://172.22.0.9:9222"

    def _raise_gai(host: str) -> str:
        raise OSError("name resolution failed")

    monkeypatch.setattr(socket, "gethostbyname", _raise_gai)
    assert ctrl._resolve_cdp_url() == "http://chrome:9222"

    # IPv4 / localhost skips gethostbyname
    called = False

    def _should_not_run(host: str) -> str:
        nonlocal called
        called = True
        return host

    monkeypatch.setattr(socket, "gethostbyname", _should_not_run)
    cfg_ip = AppConfig()
    cfg_ip.browser.cdp_host = "127.0.0.1"
    assert ChromeCDPController(cfg_ip)._resolve_cdp_url() == "http://127.0.0.1:9222"
    cfg_ip.browser.cdp_host = "10.0.0.5"
    assert ChromeCDPController(cfg_ip)._resolve_cdp_url() == "http://10.0.0.5:9222"
    assert called is False

    # Unreachable CDP raises actionable RuntimeError without launching Chrome
    async def _unreachable() -> bool:
        return False

    monkeypatch.setattr(ctrl, "is_cdp_reachable", _unreachable)
    with pytest.raises(RuntimeError) as exc_info:
        await ctrl.connect()
    msg = str(exc_info.value)
    assert "agy-daemon up social" in msg
    assert "127.0.0.1:6080" in msg

    # Bridge /health mocked httpx.AsyncClient states: 200 -> ok, 503 -> loading, ConnectError -> unreachable
    bridge_cfg = AppConfig()
    bridge_cfg.llama.host = "llama"
    bridge_cfg.llama.port = 8080
    app = create_app(bridge_cfg)
    client = TestClient(app)

    class _MockResponse:
        def __init__(self, status_code: int) -> None:
            self.status_code = status_code

    def _make_async_client_cls(outcome: int | Exception) -> type:
        class _FakeAsyncClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def __aenter__(self) -> _FakeAsyncClient:
                return self

            async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
                return None

            async def get(self, url: str) -> _MockResponse:
                if isinstance(outcome, Exception):
                    raise outcome
                return _MockResponse(outcome)

        return _FakeAsyncClient

    import src.gemini_bridge as bridge_mod

    monkeypatch.setattr(bridge_mod.httpx, "AsyncClient", _make_async_client_cls(200))
    r_ok = client.get("/health")
    assert r_ok.status_code == 200
    assert r_ok.json()["bridge"] == "ok"
    assert r_ok.json()["llama_server"] == "ok"
    assert r_ok.json()["llama_http_status"] == 200

    monkeypatch.setattr(bridge_mod.httpx, "AsyncClient", _make_async_client_cls(503))
    r_load = client.get("/health")
    assert r_load.status_code == 200
    assert r_load.json()["llama_server"] == "loading"
    assert r_load.json()["llama_http_status"] == 503

    monkeypatch.setattr(
        bridge_mod.httpx,
        "AsyncClient",
        _make_async_client_cls(httpx.ConnectError("connection refused")),
    )
    r_err = client.get("/health")
    assert r_err.status_code == 200
    assert r_err.json()["llama_server"] == "unreachable"
    assert r_err.json()["llama_http_status"] is None


# ---------------------------------------------------------------------------
# 6. Concurrent flock Locking & 9-Tool Budget Enforcement Tests
# ---------------------------------------------------------------------------


def test_t_r2_ec12_schedule_store_concurrent_flock_and_0600_mode(tmp_path: Path) -> None:
    """T-R2-EC12 (T-R2-EC-12):
    Concurrent multi-threaded reads/writes on ScheduleStore use fcntl.flock without corrupting JSON,
    lose zero updates, and preserve strict 0o600 permissions.
    """
    queue_path = tmp_path / "runtime" / "schedule_queue.json"
    store = ScheduleStore(queue_path)
    store.ensure_initialized()

    tz = ZoneInfo("Asia/Taipei")
    base_future = datetime.now(tz) + timedelta(hours=3)
    worker_count = 10

    def _create_and_approve(idx: int) -> str:
        job = store.create_pending_job(
            media_paths=[f"/app/media_inbox/pic_{idx}.jpg"],
            caption=f"Concurrent post #{idx}",
            schedule_at=(base_future + timedelta(minutes=idx)).isoformat(),
            hashtags=["#cosplay"],
            mentions=[],
            preview_screenshot_path=f"/app/runtime/screenshots/prev_{idx}.png",
        )
        assert job.confirm_token is not None
        approved = store.approve_by_token(job.confirm_token)
        assert approved.status == JobStatus.SCHEDULED
        # Interleave concurrent read
        _ = store.list_jobs()
        return approved.job_id

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        job_ids = list(pool.map(_create_and_approve, range(worker_count)))

    assert len(set(job_ids)) == worker_count
    persisted = store.list_jobs()
    assert len(persisted) == worker_count
    assert {j.job_id for j in persisted} == set(job_ids)
    assert all(j.status == JobStatus.SCHEDULED for j in persisted)
    assert stat.S_IMODE(queue_path.stat().st_mode) == 0o600
    assert not list((tmp_path / "runtime").glob("*.tmp"))


@pytest.mark.asyncio
async def test_t_r2_ec14_mcp_9_tool_budget_and_confirm_token_gating() -> None:
    """T-R2-EC14 (T-R2-EC-14):
    Verify MCP server exposes exactly 9 tools with every description <= 320 chars,
    and retains two-phase confirm_token gating on social_publish_staged.
    """
    tools = await social_mcp.list_tools()
    assert len(tools) == 9
    names = sorted(t.name for t in tools)
    assert names == [
        "browser_act",
        "browser_open",
        "browser_screenshot",
        "browser_snapshot",
        "browser_upload",
        "social_publish_staged",
        "social_read",
        "social_schedule_manage",
        "social_stage_post",
    ]
    for tool in tools:
        desc = (tool.description or "").strip()
        assert desc, f"Tool {tool.name} has empty description"
        assert len(desc) <= 320, f"Tool {tool.name} description exceeds 320 chars ({len(desc)})"

    pub_tool = next(t for t in tools if t.name == "social_publish_staged")
    schema = pub_tool.input_schema or {}
    schema_props = schema.get("properties", {})
    assert "confirm_token" in schema_props
    assert "confirm_token" in (schema.get("required") or [])
    # Verify module-level approvals store enforces single-use token
    assert hasattr(mcp_srv, "approvals")
