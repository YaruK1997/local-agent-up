"""Offline deterministic tests for v0.5.0 native Metal & PID-based agy-daemon control plane,
agy-local read-only Fail-Fast launcher, start_chrome.sh personal Chrome isolation,
install_global.sh sandboxed installation, config/CDP/bridge health, flock concurrency,
10-tool MCP budget, and documentation consistency.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import stat
import subprocess
import sys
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
import src.gemini_bridge as bridge_mod
import src.mcp_social_server as mcp_srv
from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError
from src.config import AppConfig, load_config
from src.gemini_bridge import create_app
from src.mcp_social_server import mcp as social_mcp
from src.scheduler.models import JobStatus
from src.scheduler.store import ScheduleStore

REPO_ROOT = Path(__file__).resolve().parent.parent
AGY_DAEMON_BIN = str(REPO_ROOT / "scripts" / "agy-daemon")
AGY_LOCAL_BIN = str(REPO_ROOT / "scripts" / "agy-local")
START_CHROME_BIN = str(REPO_ROOT / "scripts" / "start_chrome.sh")
INSTALL_GLOBAL_BIN = str(REPO_ROOT / "scripts" / "install_global.sh")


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


def _get_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_pid_best_effort(pid: int) -> None:
    if not _is_pid_alive(pid):
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    for _ in range(20):
        if not _is_pid_alive(pid):
            return
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _clean_subprocess_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    drop_keys = {
        "LOCAL_AGENT_HOME",
        "LOCAL_AGENT_RUNTIME_DIR",
        "LOCAL_AGENT_MEDIA_INBOX",
        "LOCAL_AGENT_CONFIG",
        "LOCAL_AGENT_DATA_DIR",
        "LOCAL_AGENT_PYTHON",
        "LOCAL_AGENT_REPO_ROOT",
        "CHROME_PROFILE_DIR",
        "CHROME_PID_FILE",
        "CHROME_LOG_FILE",
        "CHROME_BIN",
        "CHROME_CDP_HOST",
        "CHROME_CDP_PORT",
        "LLAMA_HOST",
        "LLAMA_PORT",
        "LLAMA_BASE_URL",
        "LLAMA_START_SCRIPT",
        "LLAMA_START_TIMEOUT",
        "BRIDGE_HOST",
        "BRIDGE_PORT",
        "BRIDGE_START_SCRIPT",
        "BRIDGE_START_TIMEOUT",
        "CHROME_START_SCRIPT",
        "CHROME_START_TIMEOUT",
        "SCHEDULER_START_SCRIPT",
        "SCHEDULER_START_TIMEOUT",
        "DAEMON_STOP_TIMEOUT",
        "AGY_DAEMON_BIN",
        "AGY_LOCAL_BRIDGE_URL",
        "AGY_BIN",
        "AGY_SETTINGS_FILE",
        "AGY_SDK_PYTHON",
        "GOOGLE_GEMINI_BASE_URL",
        "GEMINI_API_BASE",
        "GEMINI_API_KEY",
        "OPENAI_API_BASE",
        "LOCAL_BIN_DIR",
        "LOCAL_BIN",
        "GEMINI_CONFIG_DIR",
        "GEMINI_SKILLS_DIR",
        "SKIP_VENV_INSTALL",
    }
    env = {k: v for k, v in os.environ.items() if k not in drop_keys}
    if extra:
        env.update(extra)
    return env


def _write_mock_http_service_script(
    path: Path,
    port: int,
    payload: dict[str, Any],
    *,
    status_code: int = 200,
    marker_file: Path | None = None,
) -> Path:
    """Create a fast, SIGTERM-responsive Python HTTP server script for mock llama/bridge."""
    marker_snippet = ""
    if marker_file is not None:
        marker_snippet = f"Path({str(marker_file)!r}).write_text('started\\n', encoding='utf-8')\n"

    script = f"""#!{sys.executable}
import json
import signal
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

{marker_snippet}
BODY = json.dumps({payload!r}).encode("utf-8")

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response({status_code})
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)

    def log_message(self, fmt, *args):
        return

class ReusableHTTPServer(HTTPServer):
    allow_reuse_address = True

def _stop(signum, frame):
    sys.exit(0)

signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)

print("mock service listening on 127.0.0.1:{port}", flush=True)
ReusableHTTPServer(("127.0.0.1", {port}), Handler).serve_forever()
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def _write_sentinel_script(path: Path, sentinel: Path) -> Path:
    path.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'invoked\\n' >> "{sentinel}"
exit 0
""",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def _write_sleeping_script(path: Path) -> Path:
    script = f"""#!{sys.executable}
import signal
import sys
import time

signal.signal(signal.SIGTERM, lambda s, f: sys.exit(0))
print("sleeping without opening port", flush=True)
while True:
    time.sleep(0.2)
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


# ---------------------------------------------------------------------------
# 1. AC-01: Docker Removal, Git Tag Preservation & .gitignore Integrity
# ---------------------------------------------------------------------------


def test_t_r1_ac01_docker_files_removed_git_tag_and_gitignore() -> None:
    """T-R1-AC01 (AC-01):
    Verify Docker artifacts are removed, immutable git tag cp/CP-5-20261217_031133 is preserved,
    and .gitignore still protects sensitive/runtime paths.
    """
    removed_files = [
        "Dockerfile",
        "docker/Dockerfile.chrome",
        ".dockerignore",
        "compose.yml",
        "compose.gpu.yml",
        ".env.example",
    ]
    for rel in removed_files:
        assert not (REPO_ROOT / rel).exists(), f"Docker artifact should be removed: {rel}"

    tag_res = subprocess.run(
        ["git", "tag", "-l", "cp/CP-5-20261217_031133"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert tag_res.returncode == 0
    assert tag_res.stdout.strip() == "cp/CP-5-20261217_031133"

    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (
        ".env",
        ".runtime/",
        "chrome-profile/",
        "*.gguf",
        "data/",
        "media_inbox/*",
        ".scratch/",
        ".worktrees/",
    ):
        assert pattern in gitignore, f"Missing .gitignore rule: {pattern}"


# ---------------------------------------------------------------------------
# 2. AC-02 / EC-01 / EC-02 / EC-04: Default `agy-daemon up` & Runtime Isolation
# ---------------------------------------------------------------------------


def test_t_r1_ac02_ec01_ec02_ec04_daemon_up_default_llm_and_runtime_isolation(tmp_path: Path) -> None:
    """T-R1-AC02 (AC-02) / T-R2-EC01 (EC-01) / T-R2-EC02 (EC-02) / T-R2-EC04 (EC-04):
    `agy-daemon up` with no args starts ONLY llama + bridge (0 Chrome, 0 scheduler),
    auto-initializes runtime/{logs,screenshots} and schedule_queue.json (0600),
    and writes logs exclusively under $LOCAL_AGENT_HOME/runtime/logs without polluting CWD.
    """
    home_dir = tmp_path / "sandbox_home"
    agent_home = home_dir / ".local-agent-up"
    random_cwd = tmp_path / "user_project_cwd"
    random_cwd.mkdir(parents=True)

    llama_port = _get_free_loopback_port()
    bridge_port = _get_free_loopback_port()
    cdp_port = _get_free_loopback_port()

    mock_bin = tmp_path / "mock_bin"
    mock_bin.mkdir()
    mock_llama = _write_mock_http_service_script(
        mock_bin / "start_llama.sh", llama_port, {"status": "ok"}
    )
    mock_bridge = _write_mock_http_service_script(
        mock_bin / "start_bridge.sh", bridge_port, {"bridge": "ok", "llama_server": "ok"}
    )
    chrome_sentinel = tmp_path / "chrome_invoked.flag"
    scheduler_sentinel = tmp_path / "scheduler_invoked.flag"
    mock_chrome = _write_sentinel_script(mock_bin / "start_chrome.sh", chrome_sentinel)
    mock_scheduler = _write_sentinel_script(mock_bin / "start_scheduler.sh", scheduler_sentinel)

    env = _clean_subprocess_env(
        {
            "HOME": str(home_dir),
            "LOCAL_AGENT_HOME": str(agent_home),
            "LLAMA_PORT": str(llama_port),
            "BRIDGE_PORT": str(bridge_port),
            "CHROME_CDP_PORT": str(cdp_port),
            "LLAMA_START_SCRIPT": str(mock_llama),
            "BRIDGE_START_SCRIPT": str(mock_bridge),
            "CHROME_START_SCRIPT": str(mock_chrome),
            "SCHEDULER_START_SCRIPT": str(mock_scheduler),
            "LLAMA_START_TIMEOUT": "5",
            "BRIDGE_START_TIMEOUT": "5",
        }
    )

    try:
        res_up = subprocess.run(
            [AGY_DAEMON_BIN, "up"],
            cwd=random_cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_up.returncode == 0, f"stdout={res_up.stdout}\nstderr={res_up.stderr}"

        runtime_dir = agent_home / "runtime"
        logs_dir = runtime_dir / "logs"
        shots_dir = runtime_dir / "screenshots"
        queue_file = runtime_dir / "schedule_queue.json"

        # EC-02: runtime directories & schedule_queue.json (0600) initialized
        assert logs_dir.is_dir()
        assert shots_dir.is_dir()
        assert queue_file.is_file()
        assert stat.S_IMODE(queue_file.stat().st_mode) == 0o600
        assert json.loads(queue_file.read_text(encoding="utf-8")) == {"version": 1, "jobs": []}

        # AC-02 / EC-01: ONLY llama + bridge started (0 Chrome, 0 scheduler)
        llama_pid = int((runtime_dir / "llama.pid").read_text(encoding="utf-8").strip())
        bridge_pid = int((runtime_dir / "bridge.pid").read_text(encoding="utf-8").strip())
        assert _is_pid_alive(llama_pid)
        assert _is_pid_alive(bridge_pid)
        assert not (runtime_dir / "chrome.pid").exists()
        assert not (runtime_dir / "scheduler.pid").exists()
        assert not chrome_sentinel.exists()
        assert not scheduler_sentinel.exists()

        # EC-04: Logs go into $LOCAL_AGENT_HOME/runtime/logs; CWD is untouched
        assert (logs_dir / "llama.log").is_file()
        assert (logs_dir / "bridge.log").is_file()
        assert list(random_cwd.iterdir()) == []
    finally:
        subprocess.run([AGY_DAEMON_BIN, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 3. EC-03: Startup Timeout Reporting with Non-Zero Exit & Log Path
# ---------------------------------------------------------------------------


def test_t_r2_ec03_daemon_start_timeout_reports_error_and_log_path(tmp_path: Path) -> None:
    """T-R2-EC03 (EC-03):
    When a service exceeds its startup timeout without opening its health port,
    `agy-daemon up` exits non-zero and prints the log file path without hanging.
    """
    home_dir = tmp_path / "sandbox_home"
    agent_home = home_dir / ".local-agent-up"
    mock_sleep = _write_sleeping_script(tmp_path / "sleep_forever.py")

    bridge_port = _get_free_loopback_port()
    llama_port = _get_free_loopback_port()
    env = _clean_subprocess_env(
        {
            "HOME": str(home_dir),
            "LOCAL_AGENT_HOME": str(agent_home),
            "BRIDGE_PORT": str(bridge_port),
            "LLAMA_PORT": str(llama_port),
            "BRIDGE_START_SCRIPT": str(mock_sleep),
            "LLAMA_START_SCRIPT": str(mock_sleep),
            "BRIDGE_START_TIMEOUT": "1",
            "LLAMA_START_TIMEOUT": "1",
        }
    )

    try:
        res_bridge = subprocess.run(
            [AGY_DAEMON_BIN, "up", "bridge"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_bridge.returncode != 0
        assert "Timed out" in res_bridge.stderr
        assert str(agent_home / "runtime" / "logs" / "bridge.log") in res_bridge.stderr

        res_llama = subprocess.run(
            [AGY_DAEMON_BIN, "up", "llama"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_llama.returncode != 0
        assert "Timed out" in res_llama.stderr
        assert str(agent_home / "runtime" / "logs" / "llama.log") in res_llama.stderr
    finally:
        subprocess.run([AGY_DAEMON_BIN, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 4. AC-04 / EC-05: Invalid Subcommands/Targets, status, restart, logs, mcp
# ---------------------------------------------------------------------------


def test_t_r1_ac04_ec05_daemon_commands_invalid_args_and_mcp_stdio(tmp_path: Path) -> None:
    """T-R1-AC04 (AC-04) / T-R2-EC05 (EC-05):
    Invalid subcommands/targets return non-zero with Usage; status, restart, logs,
    and mcp (zero stdout noise) behave cleanly.
    """
    home_dir = tmp_path / "sandbox_home"
    agent_home = home_dir / ".local-agent-up"
    bridge_port = _get_free_loopback_port()
    llama_port = _get_free_loopback_port()
    cdp_port = _get_free_loopback_port()

    mock_bridge = _write_mock_http_service_script(
        tmp_path / "start_bridge.sh", bridge_port, {"bridge": "ok", "llama_server": "ok"}
    )
    stub_mcp_python = tmp_path / "stub_mcp_python.sh"
    stub_mcp_python.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
printf '{"jsonrpc":"2.0","id":1,"result":{"tools":9}}\\n'
""",
        encoding="utf-8",
    )
    stub_mcp_python.chmod(0o755)

    env = _clean_subprocess_env(
        {
            "HOME": str(home_dir),
            "LOCAL_AGENT_HOME": str(agent_home),
            "LLAMA_PORT": str(llama_port),
            "BRIDGE_PORT": str(bridge_port),
            "CHROME_CDP_PORT": str(cdp_port),
            "BRIDGE_START_SCRIPT": str(mock_bridge),
            "BRIDGE_START_TIMEOUT": "5",
            "LOCAL_AGENT_PYTHON": str(stub_mcp_python),
        }
    )

    try:
        # EC-05: invalid subcommands / targets -> non-zero + Usage
        for bad_args in (
            [],
            ["nonexistent"],
            ["up", "badtarget"],
            ["down", "badtarget"],
            ["restart", "badtarget"],
            ["logs", "badsvc"],
            ["up", "llm", "extra"],
        ):
            bad = subprocess.run(
                [AGY_DAEMON_BIN, *bad_args],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert bad.returncode != 0, f"Expected non-zero for {bad_args}"
            assert "Usage:" in bad.stderr

        # Start bridge, check status & logs
        assert subprocess.run([AGY_DAEMON_BIN, "up", "bridge"], env=env, capture_output=True, text=True).returncode == 0
        pid_before = int((agent_home / "runtime" / "bridge.pid").read_text(encoding="utf-8").strip())

        st = subprocess.run([AGY_DAEMON_BIN, "status"], env=env, capture_output=True, text=True, check=False)
        assert st.returncode == 0
        assert "bridge" in st.stdout and "RUNNING" in st.stdout
        assert "llama" in st.stdout and "chrome" in st.stdout and "scheduler" in st.stdout
        assert "mode: 0600" in st.stdout

        # restart bridge -> new PID
        rst = subprocess.run([AGY_DAEMON_BIN, "restart", "bridge"], env=env, capture_output=True, text=True, check=False)
        assert rst.returncode == 0, rst.stderr
        pid_after = int((agent_home / "runtime" / "bridge.pid").read_text(encoding="utf-8").strip())
        assert pid_after != pid_before
        assert _is_pid_alive(pid_after)
        assert not _is_pid_alive(pid_before)

        # logs bridge / all / chrome (non-existent)
        lg = subprocess.run([AGY_DAEMON_BIN, "logs", "bridge", "-n", "5"], env=env, capture_output=True, text=True, check=False)
        assert lg.returncode == 0
        assert "mock service listening" in lg.stdout

        lg_all = subprocess.run([AGY_DAEMON_BIN, "logs", "all", "-n", "5"], env=env, capture_output=True, text=True, check=False)
        assert lg_all.returncode == 0

        lg_missing = subprocess.run([AGY_DAEMON_BIN, "logs", "chrome"], env=env, capture_output=True, text=True, check=False)
        assert lg_missing.returncode == 0
        assert "does not exist yet" in lg_missing.stdout

        # mcp subcommand -> zero stdout noise before JSON-RPC payload
        mcp_res = subprocess.run([AGY_DAEMON_BIN, "mcp"], env=env, capture_output=True, text=True, check=False)
        assert mcp_res.returncode == 0, mcp_res.stderr
        assert mcp_res.stdout == '{"jsonrpc":"2.0","id":1,"result":{"tools":9}}\n'
    finally:
        subprocess.run([AGY_DAEMON_BIN, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 5. AC-03 / AC-05 / EC-09 / EC-11: Stale PID Auto-Clean, Idempotency & start_chrome.sh
# ---------------------------------------------------------------------------


def test_t_r1_ac03_ac05_ec09_ec11_stale_pid_idempotency_and_start_chrome(tmp_path: Path) -> None:
    """T-R1-AC03 (AC-03) / T-R1-AC05 (AC-05) / T-R2-EC09 (EC-09) / T-R2-EC11 (EC-11):
    Stale PID files are auto-cleaned on status/up/down; repeated `agy-daemon up`/`down`
    and `scripts/start_chrome.sh` are 100% idempotent without duplicate spawns.
    """
    home_dir = tmp_path / "sandbox_home"
    agent_home = home_dir / ".local-agent-up"
    runtime_dir = agent_home / "runtime"
    profile_dir = agent_home / "chrome-profile"
    runtime_dir.mkdir(parents=True)
    profile_dir.mkdir(parents=True)

    # Create a guaranteed-dead PID
    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_proc.wait(timeout=5)
    stale_pid = dead_proc.pid

    for svc in ("llama", "bridge", "chrome", "scheduler"):
        (runtime_dir / f"{svc}.pid").write_text(f"{stale_pid}\n", encoding="utf-8")

    llama_port = _get_free_loopback_port()
    bridge_port = _get_free_loopback_port()
    cdp_port = _get_free_loopback_port()

    mock_llama = _write_mock_http_service_script(tmp_path / "start_llama.sh", llama_port, {"status": "ok"})
    mock_bridge = _write_mock_http_service_script(
        tmp_path / "start_bridge.sh", bridge_port, {"bridge": "ok", "llama_server": "ok"}
    )

    # Mock Chrome binary that stays alive with its CLI args (including --user-data-dir=...)
    mock_chrome_bin = tmp_path / "mock_chrome_bin.py"
    mock_chrome_bin.write_text(
        f"""#!{sys.executable}
import signal
import sys
import time

signal.signal(signal.SIGTERM, lambda s, f: sys.exit(0))
while True:
    time.sleep(0.2)
""",
        encoding="utf-8",
    )
    mock_chrome_bin.chmod(0o755)

    env = _clean_subprocess_env(
        {
            "HOME": str(home_dir),
            "LOCAL_AGENT_HOME": str(agent_home),
            "CHROME_PROFILE_DIR": str(profile_dir),
            "LLAMA_PORT": str(llama_port),
            "BRIDGE_PORT": str(bridge_port),
            "CHROME_CDP_PORT": str(cdp_port),
            "LLAMA_START_SCRIPT": str(mock_llama),
            "BRIDGE_START_SCRIPT": str(mock_bridge),
            "CHROME_BIN": str(mock_chrome_bin),
            "LLAMA_START_TIMEOUT": "5",
            "BRIDGE_START_TIMEOUT": "5",
        }
    )

    try:
        # EC-09: status cleans all stale PID files
        st = subprocess.run([AGY_DAEMON_BIN, "status"], env=env, capture_output=True, text=True, check=False)
        assert st.returncode == 0
        for svc in ("llama", "bridge", "chrome", "scheduler"):
            assert not (runtime_dir / f"{svc}.pid").exists()

        # EC-11: idempotent `agy-daemon up` (twice)
        up1 = subprocess.run([AGY_DAEMON_BIN, "up"], env=env, capture_output=True, text=True, check=False)
        assert up1.returncode == 0, up1.stderr
        llama_pid_1 = int((runtime_dir / "llama.pid").read_text(encoding="utf-8").strip())
        bridge_pid_1 = int((runtime_dir / "bridge.pid").read_text(encoding="utf-8").strip())

        up2 = subprocess.run([AGY_DAEMON_BIN, "up"], env=env, capture_output=True, text=True, check=False)
        assert up2.returncode == 0, up2.stderr
        assert "Already running" in up2.stdout
        assert int((runtime_dir / "llama.pid").read_text(encoding="utf-8").strip()) == llama_pid_1
        assert int((runtime_dir / "bridge.pid").read_text(encoding="utf-8").strip()) == bridge_pid_1

        # AC-05 / EC-11: idempotent `scripts/start_chrome.sh` (twice, no duplicate spawn)
        ch1 = subprocess.run([START_CHROME_BIN], env=env, capture_output=True, text=True, check=False)
        assert ch1.returncode == 0, ch1.stderr
        chrome_pid_1 = int((runtime_dir / "chrome.pid").read_text(encoding="utf-8").strip())
        assert _is_pid_alive(chrome_pid_1)

        ch2 = subprocess.run([START_CHROME_BIN], env=env, capture_output=True, text=True, check=False)
        assert ch2.returncode == 0, ch2.stderr
        assert "already running" in ch2.stdout.lower()
        assert int((runtime_dir / "chrome.pid").read_text(encoding="utf-8").strip()) == chrome_pid_1

        # AC-03 / EC-11: idempotent `agy-daemon down` (twice)
        dn1 = subprocess.run([AGY_DAEMON_BIN, "down"], env=env, capture_output=True, text=True, check=False)
        assert dn1.returncode == 0, dn1.stderr
        assert not _is_pid_alive(llama_pid_1)
        assert not _is_pid_alive(bridge_pid_1)
        assert not _is_pid_alive(chrome_pid_1)

        dn2 = subprocess.run([AGY_DAEMON_BIN, "down"], env=env, capture_output=True, text=True, check=False)
        assert dn2.returncode == 0, dn2.stderr
        assert "Already stopped" in dn2.stdout
    finally:
        subprocess.run([AGY_DAEMON_BIN, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 6. EC-13 / NFR-02: Personal Chrome Isolation Safety Lock
# ---------------------------------------------------------------------------


def test_t_r2_ec13_nfr02_personal_chrome_isolation(tmp_path: Path) -> None:
    """T-R2-EC13 (EC-13) / NFR-02:
    `agy-daemon down chrome` MUST refuse to terminate any process whose command line
    does not contain the dedicated CHROME_PROFILE_DIR (protecting personal Chrome),
    while gracefully terminating a dedicated Chrome process that DOES match.
    """
    home_dir = tmp_path / "sandbox_home"
    agent_home = home_dir / ".local-agent-up"
    runtime_dir = agent_home / "runtime"
    profile_dir = agent_home / "chrome-profile"
    runtime_dir.mkdir(parents=True)
    profile_dir.mkdir(parents=True)

    env = _clean_subprocess_env(
        {
            "HOME": str(home_dir),
            "LOCAL_AGENT_HOME": str(agent_home),
            "CHROME_PROFILE_DIR": str(profile_dir),
        }
    )

    # Part A: Dummy "personal Chrome" WITHOUT chrome-profile in cmdline
    personal_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)", "--user-data-dir=/tmp/personal-browser-profile"]
    )
    dedicated_proc: subprocess.Popen[Any] | None = None
    try:
        (runtime_dir / "chrome.pid").write_text(f"{personal_proc.pid}\n", encoding="utf-8")

        res_personal = subprocess.run(
            [AGY_DAEMON_BIN, "down", "chrome"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_personal.returncode == 0
        assert "skipping kill" in res_personal.stderr.lower() or "does not match" in res_personal.stderr.lower()
        assert not (runtime_dir / "chrome.pid").exists()
        # Personal Chrome process MUST STILL BE ALIVE!
        assert _is_pid_alive(personal_proc.pid)

        # Part B: Dummy dedicated Chrome WITH --user-data-dir=<CHROME_PROFILE_DIR>
        dedicated_proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", f"--user-data-dir={profile_dir}"]
        )
        (runtime_dir / "chrome.pid").write_text(f"{dedicated_proc.pid}\n", encoding="utf-8")

        res_dedicated = subprocess.run(
            [AGY_DAEMON_BIN, "down", "chrome"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_dedicated.returncode == 0
        assert not (runtime_dir / "chrome.pid").exists()
        dedicated_proc.wait(timeout=5)
        assert not _is_pid_alive(dedicated_proc.pid)
    finally:
        _kill_pid_best_effort(personal_proc.pid)
        try:
            personal_proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        if dedicated_proc is not None:
            _kill_pid_best_effort(dedicated_proc.pid)
            try:
                dedicated_proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass


# ---------------------------------------------------------------------------
# 7. AC-06 / EC-07 / NFR-01: `agy-local` Read-Only Fail-Fast <= 0.5s & Modes
# ---------------------------------------------------------------------------


def test_t_r1_ac06_ec07_nfr01_agy_local_fail_fast_and_modes(tmp_path: Path) -> None:
    """T-R1-AC06 (AC-06) / T-R2-EC07 (EC-07) / NFR-01:
    Verify <= 0.5s read-only Fail-Fast for unreachable, HTTP 503, llama_server='loading',
    and llama_server='unreachable' (0 Chrome launch), plus arg passthrough, --with-llm,
    --with-social, and --sdk.
    """
    agy_log = tmp_path / "agy_calls.log"
    stub_agy = tmp_path / "stub_agy.sh"
    stub_agy.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'AGY|%s|%s|%s\\n' "${{GEMINI_API_KEY:-}}" "${{GOOGLE_GEMINI_BASE_URL:-}}" "$*" >> "{agy_log}"
""",
        encoding="utf-8",
    )
    stub_agy.chmod(0o755)

    sdk_log = tmp_path / "sdk_calls.log"
    stub_sdk = tmp_path / "stub_sdk.sh"
    stub_sdk.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'SDK|%s\\n' "$*" >> "{sdk_log}"
""",
        encoding="utf-8",
    )
    stub_sdk.chmod(0o755)

    daemon_log = tmp_path / "daemon_calls.log"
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

    # 1) Unreachable bridge (closed loopback port) -> <= 0.5s Fail-Fast, 0 daemon/agy calls
    closed_port = _get_free_loopback_port()
    env_down = _clean_subprocess_env(
        {
            "AGY_LOCAL_BRIDGE_URL": f"http://127.0.0.1:{closed_port}/health",
            "AGY_BIN": str(stub_agy),
            "AGY_SETTINGS_FILE": str(settings_file),
            "AGY_DAEMON_BIN": str(stub_daemon),
        }
    )
    t0 = time.monotonic()
    r_down = subprocess.run([AGY_LOCAL_BIN], env=env_down, capture_output=True, text=True, check=False)
    elapsed_down = time.monotonic() - t0
    assert r_down.returncode != 0
    assert elapsed_down <= 0.5, f"Expected <= 0.5s Fail-Fast, took {elapsed_down:.3f}s"
    assert "agy-daemon up" in r_down.stderr
    assert not agy_log.exists()
    assert not daemon_log.exists()

    # 2) HTTP 503 -> <= 0.5s Fail-Fast with LOADING message
    srv_503, url_503, th_503 = _start_health_server(503, {"status": "loading"})
    try:
        env_503 = _clean_subprocess_env(
            {
                "AGY_LOCAL_BRIDGE_URL": url_503,
                "AGY_BIN": str(stub_agy),
                "AGY_SETTINGS_FILE": str(settings_file),
                "AGY_DAEMON_BIN": str(stub_daemon),
            }
        )
        t0 = time.monotonic()
        r_503 = subprocess.run([AGY_LOCAL_BIN], env=env_503, capture_output=True, text=True, check=False)
        elapsed_503 = time.monotonic() - t0
        assert r_503.returncode != 0
        assert elapsed_503 <= 0.5, f"Expected <= 0.5s Fail-Fast, took {elapsed_503:.3f}s"
        assert "LOADING" in r_503.stderr
        assert not agy_log.exists()
    finally:
        srv_503.shutdown()
        srv_503.server_close()
        th_503.join(timeout=2)

    # 3) HTTP 200 with llama_server="loading" -> <= 0.5s Fail-Fast with LOADING
    srv_load, url_load, th_load = _start_health_server(200, {"bridge": "ok", "llama_server": "loading"})
    try:
        env_load = _clean_subprocess_env(
            {
                "AGY_LOCAL_BRIDGE_URL": url_load,
                "AGY_BIN": str(stub_agy),
                "AGY_SETTINGS_FILE": str(settings_file),
            }
        )
        t0 = time.monotonic()
        r_load = subprocess.run([AGY_LOCAL_BIN], env=env_load, capture_output=True, text=True, check=False)
        elapsed_load = time.monotonic() - t0
        assert r_load.returncode != 0
        assert elapsed_load <= 0.5, f"Expected <= 0.5s Fail-Fast, took {elapsed_load:.3f}s"
        assert "LOADING" in r_load.stderr
        assert not agy_log.exists()
    finally:
        srv_load.shutdown()
        srv_load.server_close()
        th_load.join(timeout=2)

    # 4) HTTP 200 ok -> passthrough, --with-llm, --with-social, --sdk, --help-local
    srv_ok, url_ok, th_ok = _start_health_server(200, {"bridge": "ok", "llama_server": "ok"})
    try:
        env_ok = _clean_subprocess_env(
            {
                "AGY_LOCAL_BRIDGE_URL": url_ok,
                "AGY_BIN": str(stub_agy),
                "AGY_SDK_PYTHON": str(stub_sdk),
                "AGY_SETTINGS_FILE": str(settings_file),
                "AGY_DAEMON_BIN": str(stub_daemon),
            }
        )

        r_help = subprocess.run([AGY_LOCAL_BIN, "--help-local"], env=env_ok, capture_output=True, text=True, check=False)
        assert r_help.returncode == 0
        assert "Usage: agy-local" in r_help.stdout

        r_pass = subprocess.run(
            [AGY_LOCAL_BIN, "--", "--prompt", "hello world"],
            env=env_ok,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_pass.returncode == 0, r_pass.stderr
        agy_lines = agy_log.read_text(encoding="utf-8").splitlines()
        assert len(agy_lines) == 1
        assert f"--settings {settings_file} --prompt hello world" in agy_lines[0]
        assert "local-llama-cpp" in agy_lines[0]

        r_with = subprocess.run(
            [AGY_LOCAL_BIN, "--with-llm", "--with-social", "chat"],
            env=env_ok,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_with.returncode == 0, r_with.stderr
        d_lines = daemon_log.read_text(encoding="utf-8").splitlines()
        assert "DAEMON|up llm" in d_lines
        assert "DAEMON|up social" in d_lines

        r_sdk = subprocess.run(
            [AGY_LOCAL_BIN, "--sdk", "--once"],
            env=env_ok,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_sdk.returncode == 0, r_sdk.stderr
        assert sdk_log.read_text(encoding="utf-8").strip() == "SDK|-m src.agent_core --once"
    finally:
        srv_ok.shutdown()
        srv_ok.server_close()
        th_ok.join(timeout=2)


# ---------------------------------------------------------------------------
# 8. AC-07 / EC-08: ChromeCDPController Unreachable Guidance & Bridge /health
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_t_r1_ac07_ec08_cdp_unreachable_guidance_and_bridge_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-R1-AC07 (AC-07) / T-R2-EC08 (EC-08):
    Unreachable CDP raises RuntimeError guiding `agy-daemon up social` and visible local Chrome
    (NO 6080 / noVNC), without auto-launching Chrome; bridge /health maps 200->ok, 503->loading,
    ConnectError->unreachable.
    """
    cfg = AppConfig()
    cfg.browser.cdp_host = "127.0.0.1"
    cfg.browser.cdp_port = 9222
    ctrl = ChromeCDPController(cfg)

    # IPv4 / localhost skips gethostbyname; hostname resolves to IPv4 and falls back cleanly on OSError
    cfg_host = AppConfig()
    cfg_host.browser.cdp_host = "local-chrome"
    cfg_host.browser.cdp_port = 9222
    ctrl_host = ChromeCDPController(cfg_host)
    monkeypatch.setattr(socket, "gethostbyname", lambda h: "127.0.0.1" if h == "local-chrome" else h)
    assert ctrl_host._resolve_cdp_url() == "http://127.0.0.1:9222"

    def _raise_gai(host: str) -> str:
        raise OSError("dns failure")

    monkeypatch.setattr(socket, "gethostbyname", _raise_gai)
    assert ctrl_host._resolve_cdp_url() == "http://local-chrome:9222"
    assert ctrl._resolve_cdp_url() == "http://127.0.0.1:9222"

    # Unreachable CDP -> actionable native local Chrome error, zero auto-launch, zero 6080/noVNC
    async def _unreachable() -> bool:
        return False

    monkeypatch.setattr(ctrl, "is_cdp_reachable", _unreachable)
    with pytest.raises(RuntimeError) as exc_info:
        await ctrl.connect()
    msg = str(exc_info.value)
    assert "agy-daemon up social" in msg
    assert "visible local Chrome" in msg or "本機專用 Chrome" in msg
    assert "6080" not in msg
    assert "novnc" not in msg.lower()

    # Bridge /health state mapping
    bridge_cfg = AppConfig()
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

    monkeypatch.setattr(bridge_mod.httpx, "AsyncClient", _make_async_client_cls(200))
    r_ok = client.get("/health")
    assert r_ok.status_code == 200
    assert r_ok.json()["llama_server"] == "ok"

    monkeypatch.setattr(bridge_mod.httpx, "AsyncClient", _make_async_client_cls(503))
    r_load = client.get("/health")
    assert r_load.status_code == 200
    assert r_load.json()["llama_server"] == "loading"

    monkeypatch.setattr(
        bridge_mod.httpx,
        "AsyncClient",
        _make_async_client_cls(httpx.ConnectError("connection refused")),
    )
    r_err = client.get("/health")
    assert r_err.status_code == 200
    assert r_err.json()["llama_server"] == "unreachable"


# ---------------------------------------------------------------------------
# 9. AC-08 / EC-06: Config Env Overrides & GuardError Validation
# ---------------------------------------------------------------------------


def test_t_r1_ac08_ec06_config_env_overrides_and_guard_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC08 (AC-08) / T-R2-EC06 (EC-06):
    Verify native 127.0.0.1 defaults, env overrides (LOCAL_AGENT_DATA_DIR, LLAMA_*, BRIDGE_*,
    CHROME_CDP_*), and GuardError for invalid scheme, credentials, host, or port.
    """
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", tmp_path / "missing_global.yaml")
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

    cfg_default = load_config()
    assert cfg_default.llama.host == "127.0.0.1"
    assert cfg_default.bridge.host == "127.0.0.1"
    assert cfg_default.browser.cdp_host == "127.0.0.1"

    abs_data = tmp_path / "native_data"
    monkeypatch.setenv("LOCAL_AGENT_DATA_DIR", str(abs_data))
    monkeypatch.setenv("LLAMA_HOST", "127.0.0.1")
    monkeypatch.setenv("LLAMA_PORT", "8081")
    monkeypatch.setenv("LLAMA_BASE_URL", "http://127.0.0.1:8081/v1/")
    monkeypatch.setenv("BRIDGE_HOST", "127.0.0.1")
    monkeypatch.setenv("BRIDGE_PORT", "8091")
    monkeypatch.setenv("CHROME_CDP_HOST", "127.0.0.1")
    monkeypatch.setenv("CHROME_CDP_PORT", "9223")

    cfg_override = load_config()
    assert Path(cfg_override.social.media_inbox_dir) == abs_data.resolve() / "media_inbox"
    assert Path(cfg_override.social.screenshots_dir) == abs_data.resolve() / "runtime" / "screenshots"
    assert Path(cfg_override.scheduler.queue_file) == abs_data.resolve() / "runtime" / "schedule_queue.json"
    assert cfg_override.llama.base_url == "http://127.0.0.1:8081/v1"
    assert cfg_override.llama.health_url == "http://127.0.0.1:8081/health"
    assert cfg_override.bridge.port == 8091
    assert cfg_override.browser.cdp_url == "http://127.0.0.1:9223"

    monkeypatch.delenv("LLAMA_BASE_URL", raising=False)

    for bad_host in ("http://127.0.0.1", "bad host", "127.0.0.1/v1", "user@127.0.0.1", "   "):
        monkeypatch.setenv("LLAMA_HOST", bad_host)
        with pytest.raises(GuardError):
            load_config()
    monkeypatch.setenv("LLAMA_HOST", "127.0.0.1")

    for bad_url in (
        "ftp://127.0.0.1:8080/v1",
        "javascript:alert(1)",
        "http://user:pass@127.0.0.1:8080/v1",
        "http://:8080/v1",
        "http://127.0.0.1:badport/v1",
        "   ",
    ):
        monkeypatch.setenv("LLAMA_BASE_URL", bad_url)
        with pytest.raises(GuardError):
            load_config()
    monkeypatch.delenv("LLAMA_BASE_URL", raising=False)

    for port_env in ("LLAMA_PORT", "BRIDGE_PORT", "CHROME_CDP_PORT"):
        for bad_port in ("0", "65536", "notaport", "   "):
            monkeypatch.setenv(port_env, bad_port)
            with pytest.raises(GuardError):
                load_config()
        monkeypatch.setenv(port_env, "8080")


# ---------------------------------------------------------------------------
# 10. AC-09 / EC-10: Sandboxed install_global.sh & Non-Destructive Re-Run
# ---------------------------------------------------------------------------


def test_t_r1_ac09_ec10_install_global_sandbox_and_non_destructive_rerun(tmp_path: Path) -> None:
    """T-R1-AC09 (AC-09) / T-R2-EC10 (EC-10):
    Sandboxed `scripts/install_global.sh` (HOME=tmp_path, SKIP_VENV_INSTALL=1) installs symlinks,
    bin/start_*.sh, 0600 mcp_config.json (merging existing servers and pointing social_browser to
    $LOCAL_AGENT_HOME/venv/bin/python -m src.mcp_social_server), syncs 2026 events_calendar.yaml
    and SKILL.md, and preserves pre-existing chrome-profile, schedule_queue.json, and config.yaml.
    """
    sandbox_home = tmp_path / "home"
    agent_home = sandbox_home / ".local-agent-up"
    local_bin = sandbox_home / ".local" / "bin"
    gemini_cfg_dir = sandbox_home / ".gemini" / "config"
    gemini_skills_dir = sandbox_home / ".gemini" / "skills"
    gemini_cfg_dir.mkdir(parents=True)

    # Pre-seed mcp_config.json with an existing server to verify safe merge
    mcp_cfg_path = gemini_cfg_dir / "mcp_config.json"
    mcp_cfg_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "other_server": {"command": "/usr/bin/env", "args": ["python3", "other.py"]},
                    "social_browser": {"command": "legacy_cmd", "args": ["mcp"]},
                },
                "extraMeta": "keep-me",
            }
        ),
        encoding="utf-8",
    )

    env = _clean_subprocess_env(
        {
            "HOME": str(sandbox_home),
            "LOCAL_AGENT_HOME": str(agent_home),
            "LOCAL_BIN_DIR": str(local_bin),
            "GEMINI_CONFIG_DIR": str(gemini_cfg_dir),
            "GEMINI_SKILLS_DIR": str(gemini_skills_dir),
            "SKIP_VENV_INSTALL": "1",
        }
    )

    res1 = subprocess.run([INSTALL_GLOBAL_BIN], env=env, capture_output=True, text=True, check=False)
    assert res1.returncode == 0, f"stdout={res1.stdout}\nstderr={res1.stderr}"

    # Verify symlinks
    assert (local_bin / "agy-daemon").is_symlink()
    assert (local_bin / "agy-daemon").resolve() == (REPO_ROOT / "scripts" / "agy-daemon").resolve()
    assert (local_bin / "agy-local").is_symlink()
    assert (local_bin / "agy-local").resolve() == (REPO_ROOT / "scripts" / "agy-local").resolve()
    assert (local_bin / "llama-local").is_symlink()
    assert (local_bin / "llama-local").resolve() == (agent_home / "bin" / "start_llama.sh").resolve()

    # Verify bin/start_*.sh executables
    for script_name in ("start_llama.sh", "start_bridge.sh", "start_chrome.sh", "start_scheduler.sh"):
        p = agent_home / "bin" / script_name
        assert p.is_file() and os.access(p, os.X_OK), f"Missing or non-executable: {p}"

    # Verify mcp_config.json (0600, merged, points to venv python -m src.mcp_social_server)
    assert stat.S_IMODE(mcp_cfg_path.stat().st_mode) == 0o600
    merged = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
    assert merged["extraMeta"] == "keep-me"
    assert merged["mcpServers"]["other_server"] == {
        "command": "/usr/bin/env",
        "args": ["python3", "other.py"],
    }
    assert merged["mcpServers"]["social_browser"] == {
        "command": str(agent_home / "venv" / "bin" / "python"),
        "args": ["-m", "src.mcp_social_server"],
        "env": {"LOCAL_AGENT_CONFIG": str(agent_home / "config.yaml")},
    }

    # Verify 2026 events_calendar.yaml & SKILL.md synced
    cal_path = agent_home / "config" / "events_calendar.yaml"
    assert cal_path.is_file()
    cal_data = yaml.safe_load(cal_path.read_text(encoding="utf-8"))
    events = cal_data.get("events", {})
    assert isinstance(events, dict) and len(events) >= 21
    assert any(
        "2026" in str(d)
        for ev in events.values()
        for d in (ev.get("dates") or {}).values()
    )

    expected_skill = (REPO_ROOT / ".agents" / "skills" / "social-browser" / "SKILL.md").read_text(encoding="utf-8")
    assert (gemini_skills_dir / "social-browser" / "SKILL.md").read_text(encoding="utf-8") == expected_skill
    assert (gemini_cfg_dir / "skills" / "social-browser" / "SKILL.md").read_text(encoding="utf-8") == expected_skill

    # EC-10: Pre-existing chrome-profile, schedule_queue.json, and config.yaml preserved on re-run
    profile_sentinel = agent_home / "chrome-profile" / "Default_Cookies_Sentinel"
    profile_sentinel.write_text("do-not-wipe", encoding="utf-8")
    queue_path = agent_home / "runtime" / "schedule_queue.json"
    custom_queue = '{"version":1,"jobs":[{"job_id":"keep-job-1"}]}\n'
    queue_path.write_text(custom_queue, encoding="utf-8")
    cfg_path = agent_home / "config.yaml"
    custom_cfg = "# custom user config\nllama:\n  port: 8088\n"
    cfg_path.write_text(custom_cfg, encoding="utf-8")

    res2 = subprocess.run([INSTALL_GLOBAL_BIN], env=env, capture_output=True, text=True, check=False)
    assert res2.returncode == 0, res2.stderr
    assert profile_sentinel.read_text(encoding="utf-8") == "do-not-wipe"
    assert queue_path.read_text(encoding="utf-8") == custom_queue
    assert stat.S_IMODE(queue_path.stat().st_mode) == 0o600
    assert cfg_path.read_text(encoding="utf-8") == custom_cfg


# ---------------------------------------------------------------------------
# 11. EC-12: Concurrent ScheduleStore flock Integrity & 0600 Mode
# ---------------------------------------------------------------------------


def test_t_r2_ec12_schedule_store_concurrent_flock_and_0600_mode(tmp_path: Path) -> None:
    """T-R2-EC12 (EC-12):
    Concurrent multi-threaded reads/writes on ScheduleStore use fcntl.flock without corrupting JSON,
    lose zero updates, leave no temporary files, and preserve strict 0o600 permissions.
    """
    queue_path = tmp_path / "runtime" / "schedule_queue.json"
    store = ScheduleStore(queue_path)
    store.ensure_initialized()

    tz = ZoneInfo("Asia/Taipei")
    base_future = datetime.now(tz) + timedelta(hours=3)
    worker_count = 10

    def _create_and_approve(idx: int) -> str:
        job = store.create_pending_job(
            media_paths=[f"/tmp/media_inbox/pic_{idx}.jpg"],
            caption=f"Concurrent post #{idx}",
            schedule_at=(base_future + timedelta(minutes=idx)).isoformat(),
            hashtags=["#cosplay"],
            mentions=[],
            preview_screenshot_path=f"/tmp/runtime/screenshots/prev_{idx}.png",
        )
        assert job.confirm_token is not None
        approved = store.approve_by_token(job.confirm_token)
        assert approved.status == JobStatus.SCHEDULED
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


# ---------------------------------------------------------------------------
# 12. AC-10 / EC-14: 10 MCP Tools, confirm_token Gating & Zero noVNC in Docs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_t_r1_ac10_ec14_mcp_9_tool_budget_confirm_token_and_docs_no_novnc() -> None:
    """T-R1-AC10 (AC-10) / T-R2-EC14 (EC-14):
    Verify MCP server exposes exactly 10 tools (<= 10, including social_inspect_media,
    each description <= 320 chars), retains two-phase confirm_token gating on
    social_publish_staged, and SKILL.md / README.md / docs/06_deployment_guide.md
    contain zero 127.0.0.1:6080 or noVNC references.
    """
    tools = await social_mcp.list_tools()
    assert len(tools) == 10
    names = sorted(t.name for t in tools)
    assert names == [
        "browser_act",
        "browser_open",
        "browser_screenshot",
        "browser_snapshot",
        "browser_upload",
        "social_inspect_media",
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
    assert hasattr(mcp_srv, "approvals")

    for rel_doc in (
        ".agents/skills/social-browser/SKILL.md",
        "README.md",
        "docs/06_deployment_guide.md",
    ):
        text = (REPO_ROOT / rel_doc).read_text(encoding="utf-8")
        assert "127.0.0.1:6080" not in text, f"Found stale 127.0.0.1:6080 in {rel_doc}"
        assert "novnc" not in text.lower(), f"Found stale noVNC in {rel_doc}"
        assert "agy-daemon up social" in text, f"Missing native 'agy-daemon up social' guidance in {rel_doc}"
