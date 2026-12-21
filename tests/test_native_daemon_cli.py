"""Offline deterministic tests for v0.6.1 project-scoped native Metal & PID-based
agy-daemon control plane, agy-local read-only Fail-Fast launcher (4-state /health),
start_chrome.sh personal Chrome isolation & macOS alias handling,
setup_mac.sh & deprecated install_global.sh wrapper (zero global writes & --cleanup-global),
config PROJECT_ROOT resolution & overrides, offline social_inspect_media vs CDP guidance,
flock concurrency, 10-tool MCP budget, and documentation consistency.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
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
from PIL import Image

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
PROJECT_SCRIPTS = (
    "setup_mac.sh",
    "install_global.sh",
    "agy-daemon",
    "agy-local",
    "start_chrome.sh",
)

EXPECTED_ALLOW_TOOLS = [
    "mcp(social_browser/social_read)",
    "mcp(social_browser/social_inspect_media)",
    "mcp(social_browser/browser_open)",
    "mcp(social_browser/browser_snapshot)",
    "mcp(social_browser/browser_screenshot)",
]
EXPECTED_ASK_TOOLS = [
    "mcp(social_browser/browser_act)",
    "mcp(social_browser/browser_upload)",
    "mcp(social_browser/social_stage_post)",
    "mcp(social_browser/social_publish_staged)",
    "mcp(social_browser/social_schedule_manage)",
]


class _StubHealthHandler(BaseHTTPRequestHandler):
    """Configurable local HTTP handler for offline bridge/llama /health simulation."""

    status_code = 200
    raw_body: bytes = b'{"bridge": "ok", "llama_server": "ok"}'

    def do_GET(self) -> None:  # noqa: N802
        body = self.raw_body
        self.send_response(self.status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _start_health_server(
    status_code: int = 200,
    payload: Any | None = None,
    *,
    raw_body: bytes | None = None,
) -> tuple[ThreadingHTTPServer, str, threading.Thread]:
    if raw_body is None:
        encoded = json.dumps(
            payload if payload is not None else {"bridge": "ok", "llama_server": "ok"}
        ).encode("utf-8")
    else:
        encoded = raw_body
    handler_cls = type(
        "_BoundStubHealthHandler",
        (_StubHealthHandler,),
        {"status_code": status_code, "raw_body": encoded},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}/health", thread


def _stage_fake_repo(tmp_path: Path, name: str = "repo") -> Path:
    """Copy project-scoped scripts into an isolated fake repo so tests never touch REPO_ROOT."""
    fake_repo = tmp_path / name
    scripts_dir = fake_repo / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for script_name in PROJECT_SCRIPTS:
        src = REPO_ROOT / "scripts" / script_name
        dst = scripts_dir / script_name
        shutil.copy2(src, dst)
        dst.chmod(0o755)
    return fake_repo.resolve()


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
        "LOCAL_AGENT_VENV_PYTHON",
        "LOCAL_AGENT_SETTINGS",
        "LOCAL_AGENT_REPO_ROOT",
        "LEGACY_GLOBAL_HOME",
        "HF_HOME",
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
        "AGY_SETTINGS",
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


def _write_mock_chrome_launcher(path: Path, pid_record: Path) -> Path:
    """Spawn a sleeping background process without opening CDP, recording its PID for cleanup."""
    script = f"""#!/usr/bin/env bash
set -euo pipefail
nohup "{sys.executable}" -c "import time; time.sleep(30)" >/dev/null 2>&1 &
cpid=$!
printf '%s\\n' "$cpid" > "$CHROME_PID_FILE"
printf '%s\\n' "$cpid" > "{pid_record}"
echo "mock chrome started without CDP (PID $cpid)"
exit 0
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
# 2. EC-01 / EC-02 / EC-04 / AC-03 / NFR-01: Default $REPO_ROOT & .runtime/
# ---------------------------------------------------------------------------


def test_ec01_ec02_ec04_daemon_default_repo_root_runtime_init_and_gitignore(
    tmp_path: Path,
) -> None:
    """EC-01 / EC-02 / EC-04 / AC-03 / NFR-01:
    With LOCAL_AGENT_HOME unset, agy-daemon resolves to $REPO_ROOT (never ~/.local-agent-up/),
    `up` defaults to llm (0 Chrome, 0 scheduler), initializes .runtime/ (0700) and
    .runtime/schedule_queue.json (0600, non-destructive tightening), and keeps all runtime
    artifacts inside <REPO_ROOT>/.runtime/ (ignored by .gitignore) without polluting CWD.
    """
    fake_repo = _stage_fake_repo(tmp_path)
    daemon_bin = str(fake_repo / "scripts" / "agy-daemon")
    sandbox_home = tmp_path / "sandbox_home"
    sandbox_home.mkdir()
    random_cwd = tmp_path / "user_project_cwd"
    random_cwd.mkdir()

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

    # Deliberately leave LOCAL_AGENT_HOME and LOCAL_AGENT_REPO_ROOT unset
    env = _clean_subprocess_env(
        {
            "HOME": str(sandbox_home),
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
            [daemon_bin, "up"],
            cwd=random_cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_up.returncode == 0, f"stdout={res_up.stdout}\nstderr={res_up.stderr}"

        # EC-01: Must NOT touch or create ~/.local-agent-up/
        assert not (sandbox_home / ".local-agent-up").exists()

        runtime_dir = fake_repo / ".runtime"
        logs_dir = runtime_dir / "logs"
        shots_dir = runtime_dir / "screenshots"
        queue_file = runtime_dir / "schedule_queue.json"

        # EC-02: .runtime/ keeps 0700 (+x), schedule_queue.json initialized with mode 0600
        assert runtime_dir.is_dir()
        assert stat.S_IMODE(runtime_dir.stat().st_mode) == 0o700
        assert logs_dir.is_dir()
        assert shots_dir.is_dir()
        assert queue_file.is_file()
        assert stat.S_IMODE(queue_file.stat().st_mode) == 0o600
        assert json.loads(queue_file.read_text(encoding="utf-8")) == {"version": 1, "jobs": []}

        # EC-01: ONLY llama + bridge started (0 Chrome, 0 scheduler)
        llama_pid = int((runtime_dir / "llama.pid").read_text(encoding="utf-8").strip())
        bridge_pid = int((runtime_dir / "bridge.pid").read_text(encoding="utf-8").strip())
        assert _is_pid_alive(llama_pid)
        assert _is_pid_alive(bridge_pid)
        assert not (runtime_dir / "chrome.pid").exists()
        assert not (runtime_dir / "scheduler.pid").exists()
        assert not chrome_sentinel.exists()
        assert not scheduler_sentinel.exists()

        # EC-04: Logs/PIDs stay in <REPO_ROOT>/.runtime/; CWD untouched; ignored by .gitignore
        assert (logs_dir / "llama.log").is_file()
        assert (logs_dir / "bridge.log").is_file()
        assert list(random_cwd.iterdir()) == []
        for rel_path in (
            ".runtime/logs/bridge.log",
            ".runtime/screenshots/preview.png",
            ".runtime/bridge.pid",
            ".runtime/schedule_queue.json",
        ):
            ignore_res = subprocess.run(
                ["git", "check-ignore", "-q", rel_path],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            assert ignore_res.returncode == 0, f"Expected .gitignore to ignore {rel_path}"

        # EC-02: Non-destructive chmod 0644 -> 0600 tightening on existing schedule_queue.json
        custom_queue = '{"version":1,"jobs":[{"job_id":"keep-1"}]}\n'
        queue_file.write_text(custom_queue, encoding="utf-8")
        queue_file.chmod(0o644)
        st = subprocess.run([daemon_bin, "status"], env=env, capture_output=True, text=True, check=False)
        assert st.returncode == 0
        assert stat.S_IMODE(queue_file.stat().st_mode) == 0o600
        assert queue_file.read_text(encoding="utf-8") == custom_queue
    finally:
        subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 3. EC-03: Service Startup Timeout / Failure Reporting for All 4 Services
# ---------------------------------------------------------------------------


def test_ec03_daemon_start_timeout_reports_error_and_log_path(tmp_path: Path) -> None:
    """EC-03: Startup timeout/failure for llama, bridge, chrome, and scheduler
    returns a non-zero exit code and reports .runtime/logs/<svc>.log path.
    """
    fake_repo = _stage_fake_repo(tmp_path)
    daemon_bin = str(fake_repo / "scripts" / "agy-daemon")
    sandbox_home = tmp_path / "sandbox_home"
    sandbox_home.mkdir()
    mock_sleep = _write_sleeping_script(tmp_path / "sleep_forever.py")
    chrome_pid_record = tmp_path / "mock_chrome_pid.txt"
    mock_chrome = _write_mock_chrome_launcher(tmp_path / "mock_chrome_nocdp.sh", chrome_pid_record)
    mock_scheduler_fail = tmp_path / "mock_scheduler_fail.sh"
    mock_scheduler_fail.write_text(
        "#!/usr/bin/env bash\necho 'scheduler fatal boot' >&2\nexit 1\n",
        encoding="utf-8",
    )
    mock_scheduler_fail.chmod(0o755)

    env = _clean_subprocess_env(
        {
            "HOME": str(sandbox_home),
            "BRIDGE_PORT": str(_get_free_loopback_port()),
            "LLAMA_PORT": str(_get_free_loopback_port()),
            "CHROME_CDP_PORT": str(_get_free_loopback_port()),
            "BRIDGE_START_SCRIPT": str(mock_sleep),
            "LLAMA_START_SCRIPT": str(mock_sleep),
            "CHROME_START_SCRIPT": str(mock_chrome),
            "SCHEDULER_START_SCRIPT": str(mock_scheduler_fail),
            "BRIDGE_START_TIMEOUT": "1",
            "LLAMA_START_TIMEOUT": "1",
            "CHROME_START_TIMEOUT": "1",
            "SCHEDULER_START_TIMEOUT": "1",
        }
    )

    try:
        for svc in ("bridge", "llama", "chrome"):
            res = subprocess.run(
                [daemon_bin, "up", svc],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            log_path = fake_repo / ".runtime" / "logs" / f"{svc}.log"
            assert res.returncode != 0, f"Expected non-zero for {svc}"
            assert "Timed out" in res.stderr, f"Missing timeout text for {svc}: {res.stderr}"
            assert str(log_path) in res.stderr, f"Missing log path for {svc}: {res.stderr}"
            assert log_path.is_file()

        res_sched = subprocess.run(
            [daemon_bin, "up", "scheduler"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        sched_log = fake_repo / ".runtime" / "logs" / "scheduler.log"
        assert res_sched.returncode != 0
        assert "exited unexpectedly" in res_sched.stderr
        assert str(sched_log) in res_sched.stderr
        assert sched_log.is_file()
    finally:
        if chrome_pid_record.exists():
            raw_pid = chrome_pid_record.read_text(encoding="utf-8").strip()
            if raw_pid.isdigit():
                _kill_pid_best_effort(int(raw_pid))
        subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 4. EC-05 / AC-03: Invalid Subcommands/Targets/Flags, status, restart, logs, mcp
# ---------------------------------------------------------------------------


def test_ec05_daemon_and_setup_invalid_args_and_mcp_stdio(tmp_path: Path) -> None:
    """EC-05 / AC-03:
    Unknown agy-daemon subcommands/targets and unknown setup_mac.sh flags return non-zero
    with Usage; status, restart, logs, and mcp (zero stdout noise, 10 tools) work cleanly.
    """
    fake_repo = _stage_fake_repo(tmp_path)
    daemon_bin = str(fake_repo / "scripts" / "agy-daemon")
    setup_bin = str(fake_repo / "scripts" / "setup_mac.sh")
    sandbox_home = tmp_path / "sandbox_home"
    sandbox_home.mkdir()

    bridge_port = _get_free_loopback_port()
    mock_bridge = _write_mock_http_service_script(
        tmp_path / "start_bridge.sh", bridge_port, {"bridge": "ok", "llama_server": "ok"}
    )
    stub_mcp_python = tmp_path / "stub_mcp_python.sh"
    stub_mcp_python.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
printf '{"jsonrpc":"2.0","id":1,"result":{"tools":10,"config":"%s","runtime":"%s"}}\\n' \
  "${LOCAL_AGENT_CONFIG:-}" "${LOCAL_AGENT_RUNTIME_DIR:-}"
""",
        encoding="utf-8",
    )
    stub_mcp_python.chmod(0o755)

    env = _clean_subprocess_env(
        {
            "HOME": str(sandbox_home),
            "LLAMA_PORT": str(_get_free_loopback_port()),
            "BRIDGE_PORT": str(bridge_port),
            "CHROME_CDP_PORT": str(_get_free_loopback_port()),
            "BRIDGE_START_SCRIPT": str(mock_bridge),
            "BRIDGE_START_TIMEOUT": "5",
            "LOCAL_AGENT_VENV_PYTHON": str(stub_mcp_python),
        }
    )

    try:
        # EC-05: invalid agy-daemon subcommands / targets -> non-zero + Usage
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
                [daemon_bin, *bad_args],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert bad.returncode != 0, f"Expected non-zero for {bad_args}"
            assert "Usage:" in bad.stderr
            assert "./scripts/agy-daemon" in bad.stderr
            assert "agy-daemon up" in bad.stderr

        # EC-05: invalid setup_mac.sh flag -> exit code 2 + Usage
        bad_setup = subprocess.run(
            [setup_bin, "--bogus-flag"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert bad_setup.returncode == 2
        assert "Usage: setup_mac.sh" in bad_setup.stderr

        # Start bridge, check status & logs
        assert subprocess.run([daemon_bin, "up", "bridge"], env=env, capture_output=True, text=True).returncode == 0
        pid_before = int((fake_repo / ".runtime" / "bridge.pid").read_text(encoding="utf-8").strip())

        st = subprocess.run([daemon_bin, "status"], env=env, capture_output=True, text=True, check=False)
        assert st.returncode == 0
        assert "bridge" in st.stdout and "RUNNING" in st.stdout
        assert "llama" in st.stdout and "chrome" in st.stdout and "scheduler" in st.stdout
        assert "mode: 0600" in st.stdout

        # restart bridge -> new PID
        rst = subprocess.run([daemon_bin, "restart", "bridge"], env=env, capture_output=True, text=True, check=False)
        assert rst.returncode == 0, rst.stderr
        pid_after = int((fake_repo / ".runtime" / "bridge.pid").read_text(encoding="utf-8").strip())
        assert pid_after != pid_before
        assert _is_pid_alive(pid_after)
        assert not _is_pid_alive(pid_before)

        # logs bridge / all / chrome (missing)
        lg = subprocess.run([daemon_bin, "logs", "bridge", "-n", "5"], env=env, capture_output=True, text=True, check=False)
        assert lg.returncode == 0
        assert "mock service listening" in lg.stdout

        lg_all = subprocess.run([daemon_bin, "logs", "all", "-n", "5"], env=env, capture_output=True, text=True, check=False)
        assert lg_all.returncode == 0

        lg_missing = subprocess.run([daemon_bin, "logs", "chrome"], env=env, capture_output=True, text=True, check=False)
        assert lg_missing.returncode == 0
        assert "does not exist yet" in lg_missing.stdout

        # mcp subcommand -> zero stdout noise, 10 tools, project-scoped env defaults
        mcp_res = subprocess.run([daemon_bin, "mcp"], env=env, capture_output=True, text=True, check=False)
        assert mcp_res.returncode == 0, mcp_res.stderr
        payload = json.loads(mcp_res.stdout)
        assert mcp_res.stdout.count("\n") == 1
        assert payload["result"]["tools"] == 10
        assert Path(payload["result"]["config"]) == fake_repo / "config" / "settings.yaml"
        assert Path(payload["result"]["runtime"]) == fake_repo / ".runtime"
    finally:
        subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 5. EC-09 / EC-11: Stale PID Auto-Clean, Idempotency & start_chrome.sh
# ---------------------------------------------------------------------------


def test_ec09_ec11_stale_pid_idempotency_and_start_chrome(tmp_path: Path) -> None:
    """EC-09 / EC-11:
    Stale .runtime/*.pid files are auto-cleaned across status/up/down;
    repeated `agy-daemon up`/`down` and `scripts/start_chrome.sh` are 100% idempotent.
    """
    fake_repo = _stage_fake_repo(tmp_path)
    daemon_bin = str(fake_repo / "scripts" / "agy-daemon")
    start_chrome_bin = str(fake_repo / "scripts" / "start_chrome.sh")
    sandbox_home = tmp_path / "sandbox_home"
    sandbox_home.mkdir()
    runtime_dir = fake_repo / ".runtime"
    profile_dir = fake_repo / "chrome-profile"
    runtime_dir.mkdir(parents=True)
    profile_dir.mkdir(parents=True)

    dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_proc.wait(timeout=5)
    stale_pid = dead_proc.pid

    llama_port = _get_free_loopback_port()
    bridge_port = _get_free_loopback_port()
    cdp_port = _get_free_loopback_port()

    mock_llama = _write_mock_http_service_script(tmp_path / "start_llama.sh", llama_port, {"status": "ok"})
    mock_bridge = _write_mock_http_service_script(
        tmp_path / "start_bridge.sh", bridge_port, {"bridge": "ok", "llama_server": "ok"}
    )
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
            "HOME": str(sandbox_home),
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
        for svc in ("llama", "bridge", "chrome", "scheduler"):
            (runtime_dir / f"{svc}.pid").write_text(f"{stale_pid}\n", encoding="utf-8")
        st = subprocess.run([daemon_bin, "status"], env=env, capture_output=True, text=True, check=False)
        assert st.returncode == 0
        for svc in ("llama", "bridge", "chrome", "scheduler"):
            assert not (runtime_dir / f"{svc}.pid").exists()

        # EC-09: down cleans stale PID files
        for svc in ("llama", "bridge", "chrome", "scheduler"):
            (runtime_dir / f"{svc}.pid").write_text(f"{stale_pid}\n", encoding="utf-8")
        dn_stale = subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)
        assert dn_stale.returncode == 0
        for svc in ("llama", "bridge", "chrome", "scheduler"):
            assert not (runtime_dir / f"{svc}.pid").exists()

        # EC-09 + EC-11: up cleans stale PID files and is idempotent when called twice
        (runtime_dir / "llama.pid").write_text(f"{stale_pid}\n", encoding="utf-8")
        (runtime_dir / "bridge.pid").write_text(f"{stale_pid}\n", encoding="utf-8")
        up1 = subprocess.run([daemon_bin, "up"], env=env, capture_output=True, text=True, check=False)
        assert up1.returncode == 0, up1.stderr
        llama_pid_1 = int((runtime_dir / "llama.pid").read_text(encoding="utf-8").strip())
        bridge_pid_1 = int((runtime_dir / "bridge.pid").read_text(encoding="utf-8").strip())

        up2 = subprocess.run([daemon_bin, "up"], env=env, capture_output=True, text=True, check=False)
        assert up2.returncode == 0, up2.stderr
        assert "Already running" in up2.stdout
        assert int((runtime_dir / "llama.pid").read_text(encoding="utf-8").strip()) == llama_pid_1
        assert int((runtime_dir / "bridge.pid").read_text(encoding="utf-8").strip()) == bridge_pid_1

        # EC-11: idempotent start_chrome.sh (twice, zero duplicate spawn)
        ch1 = subprocess.run([start_chrome_bin], env=env, capture_output=True, text=True, check=False)
        assert ch1.returncode == 0, ch1.stderr
        chrome_pid_1 = int((runtime_dir / "chrome.pid").read_text(encoding="utf-8").strip())
        assert _is_pid_alive(chrome_pid_1)

        ch2 = subprocess.run([start_chrome_bin], env=env, capture_output=True, text=True, check=False)
        assert ch2.returncode == 0, ch2.stderr
        assert "already running" in ch2.stdout.lower()
        assert int((runtime_dir / "chrome.pid").read_text(encoding="utf-8").strip()) == chrome_pid_1

        # EC-11: idempotent down (twice)
        dn1 = subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)
        assert dn1.returncode == 0, dn1.stderr
        assert not _is_pid_alive(llama_pid_1)
        assert not _is_pid_alive(bridge_pid_1)
        assert not _is_pid_alive(chrome_pid_1)

        dn2 = subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)
        assert dn2.returncode == 0, dn2.stderr
        assert "Already stopped" in dn2.stdout
    finally:
        subprocess.run([daemon_bin, "down"], env=env, capture_output=True, text=True, check=False)


# ---------------------------------------------------------------------------
# 6. EC-13 / NFR-02: Personal Chrome Isolation, Prefix Collision & macOS Alias
# ---------------------------------------------------------------------------


def test_ec13_personal_chrome_isolation_and_mac_alias(tmp_path: Path) -> None:
    """EC-13 / NFR-02:
    `agy-daemon down chrome` / `down all` and `start_chrome.sh` `is_chrome_pid_ours()` strictly
    isolate personal Chrome (including prefix-suffix collisions like chrome-profile-personal)
    while matching macOS /private/* aliases and symlinks.
    """
    fake_repo = _stage_fake_repo(tmp_path)
    daemon_bin = str(fake_repo / "scripts" / "agy-daemon")
    start_chrome_bin = str(fake_repo / "scripts" / "start_chrome.sh")
    sandbox_home = tmp_path / "sandbox_home"
    sandbox_home.mkdir()
    runtime_dir = fake_repo / ".runtime"
    profile_dir = fake_repo / "chrome-profile"
    runtime_dir.mkdir(parents=True)
    profile_dir.mkdir(parents=True)
    resolved_profile = profile_dir.resolve()
    profile_symlink = tmp_path / "profile_symlink"
    profile_symlink.symlink_to(resolved_profile)

    mock_chrome_bin = tmp_path / "mock_chrome_bin.py"
    mock_chrome_bin.write_text(
        f"""#!{sys.executable}
import signal, sys, time
signal.signal(signal.SIGTERM, lambda s, f: sys.exit(0))
while True:
    time.sleep(0.2)
""",
        encoding="utf-8",
    )
    mock_chrome_bin.chmod(0o755)

    env = _clean_subprocess_env(
        {
            "HOME": str(sandbox_home),
            "CHROME_PROFILE_DIR": str(profile_dir),
            "CHROME_CDP_PORT": str(_get_free_loopback_port()),
            "CHROME_BIN": str(mock_chrome_bin),
        }
    )

    personal_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)", "--user-data-dir=/tmp/personal-browser-profile"]
    )
    prefix_proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)", f"--user-data-dir={resolved_profile}-personal"]
    )
    dedicated_proc: subprocess.Popen[Any] | None = None
    alias_proc: subprocess.Popen[Any] | None = None
    bridge_proc: subprocess.Popen[Any] | None = None
    spawned_chrome_pid: int | None = None
    try:
        # Part A: Unrelated personal Chrome -> NOT killed by down chrome
        (runtime_dir / "chrome.pid").write_text(f"{personal_proc.pid}\n", encoding="utf-8")
        res_personal = subprocess.run([daemon_bin, "down", "chrome"], env=env, capture_output=True, text=True, check=False)
        assert res_personal.returncode == 0
        assert "does not match" in res_personal.stderr.lower() or "skipping kill" in res_personal.stderr.lower()
        assert not (runtime_dir / "chrome.pid").exists()
        assert _is_pid_alive(personal_proc.pid)

        # Part B: Prefix-suffix collision (chrome-profile-personal) -> NOT killed by down chrome or down all
        (runtime_dir / "chrome.pid").write_text(f"{prefix_proc.pid}\n", encoding="utf-8")
        res_prefix = subprocess.run([daemon_bin, "down", "chrome"], env=env, capture_output=True, text=True, check=False)
        assert res_prefix.returncode == 0
        assert not (runtime_dir / "chrome.pid").exists()
        assert _is_pid_alive(prefix_proc.pid)

        bridge_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        (runtime_dir / "bridge.pid").write_text(f"{bridge_proc.pid}\n", encoding="utf-8")
        (runtime_dir / "chrome.pid").write_text(f"{prefix_proc.pid}\n", encoding="utf-8")
        res_down_all = subprocess.run([daemon_bin, "down", "all"], env=env, capture_output=True, text=True, check=False)
        assert res_down_all.returncode == 0
        bridge_proc.wait(timeout=5)
        assert not _is_pid_alive(bridge_proc.pid)
        assert _is_pid_alive(prefix_proc.pid)

        # Part B2: start_chrome.sh must NOT treat prefix-suffix collision PID as ours
        (runtime_dir / "chrome.pid").write_text(f"{prefix_proc.pid}\n", encoding="utf-8")
        res_sc = subprocess.run([start_chrome_bin], env=env, capture_output=True, text=True, check=False)
        assert res_sc.returncode == 0, res_sc.stderr
        spawned_chrome_pid = int((runtime_dir / "chrome.pid").read_text(encoding="utf-8").strip())
        assert spawned_chrome_pid != prefix_proc.pid
        assert _is_pid_alive(prefix_proc.pid)
        _kill_pid_best_effort(spawned_chrome_pid)
        spawned_chrome_pid = None

        # Part C: Dedicated Chrome WITH exact --user-data-dir -> terminated gracefully
        dedicated_proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", f"--user-data-dir={resolved_profile}"]
        )
        (runtime_dir / "chrome.pid").write_text(f"{dedicated_proc.pid}\n", encoding="utf-8")
        res_dedicated = subprocess.run([daemon_bin, "down", "chrome"], env=env, capture_output=True, text=True, check=False)
        assert res_dedicated.returncode == 0
        assert not (runtime_dir / "chrome.pid").exists()
        dedicated_proc.wait(timeout=5)
        assert not _is_pid_alive(dedicated_proc.pid)

        # Part D: start_chrome.sh matches macOS /private/* alias & symlinked CHROME_PROFILE_DIR
        alias_str = str(resolved_profile)
        if alias_str.startswith("/private/"):
            alias_str = alias_str[len("/private") :]
        alias_proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", f"--user-data-dir={alias_str}"]
        )
        (runtime_dir / "chrome.pid").write_text(f"{alias_proc.pid}\n", encoding="utf-8")
        env_sym = {**env, "CHROME_PROFILE_DIR": str(profile_symlink)}
        res_alias = subprocess.run([start_chrome_bin], env=env_sym, capture_output=True, text=True, check=False)
        assert res_alias.returncode == 0, res_alias.stderr
        assert "already running" in res_alias.stdout.lower()
        assert int((runtime_dir / "chrome.pid").read_text(encoding="utf-8").strip()) == alias_proc.pid
    finally:
        for proc in (personal_proc, prefix_proc, dedicated_proc, alias_proc, bridge_proc):
            if proc is not None:
                _kill_pid_best_effort(proc.pid)
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        if spawned_chrome_pid is not None:
            _kill_pid_best_effort(spawned_chrome_pid)


# ---------------------------------------------------------------------------
# 7. EC-07 / AC-03 / NFR-02: `agy-local` 4-State /health (<= 0.5s) & Modes
# ---------------------------------------------------------------------------


def test_ec07_agy_local_health_4_states_and_modes(tmp_path: Path) -> None:
    """EC-07 / AC-03 / NFR-02:
    Verify <= 0.5s read-only loopback health probe covering all 4 states:
    (1) HTTP 200 ok (bridge=ok or status=ok with llama_server=ok),
    (2) HTTP 503 or status/llama_server='loading' -> LOADING (rc=1),
    (3) refused / unreachable -> unreachable + 'agy-daemon up' (rc=1),
    (4) malformed JSON / missing llama_server / null / unknown status 'error' -> unhealthy (rc=1),
    plus 0 Chrome launches, --with-llm, --with-social, --sdk, --help-local, and arg passthrough.
    """
    fake_repo = _stage_fake_repo(tmp_path)
    agy_local_bin = str(fake_repo / "scripts" / "agy-local")
    sandbox_home = tmp_path / "sandbox_home"
    sandbox_home.mkdir()

    agy_log = tmp_path / "agy_calls.log"
    stub_agy = tmp_path / "stub_agy.sh"
    stub_agy.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
printf 'AGY|%s|%s|%s|%s\\n' \
  "${{LOCAL_AGENT_HOME:-}}" "${{LOCAL_AGENT_CONFIG:-}}" "${{GEMINI_API_KEY:-}}" "$*" >> "{agy_log}"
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

    settings_file = fake_repo / ".runtime" / "agy-local-settings.json"
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text("{}", encoding="utf-8")

    base_env = {
        "HOME": str(sandbox_home),
        "AGY_BIN": str(stub_agy),
        "AGY_SDK_PYTHON": str(stub_sdk),
        "AGY_DAEMON_BIN": str(stub_daemon),
    }

    # State 3A: Refused / unreachable loopback port -> rc=1, <= 0.5s, "agy-daemon up"
    closed_port = _get_free_loopback_port()
    env_down = _clean_subprocess_env({**base_env, "AGY_LOCAL_BRIDGE_URL": f"http://127.0.0.1:{closed_port}/health"})
    t0 = time.monotonic()
    r_down = subprocess.run([agy_local_bin], env=env_down, capture_output=True, text=True, check=False)
    assert time.monotonic() - t0 <= 0.5
    assert r_down.returncode == 1
    assert "unreachable" in r_down.stderr.lower()
    assert "agy-daemon up" in r_down.stderr
    assert not agy_log.exists()
    assert not daemon_log.exists()

    # Parameterized error/loading/unhealthy HTTP states
    failure_cases: list[tuple[int, Any | None, bytes | None, str]] = [
        (503, {"status": "loading"}, None, "LOADING"),
        (200, {"status": "loading"}, None, "LOADING"),
        (200, {"bridge": "ok", "llama_server": "loading"}, None, "LOADING"),
        (200, {"bridge": "ok", "llama_server": "unreachable"}, None, "agy-daemon up"),
        (200, None, b"{malformed-json", "unhealthy"),
        (200, {"status": "ok"}, None, "unhealthy"),  # missing llama_server
        (200, {"status": "ok", "llama_server": None}, None, "unhealthy"),
        (200, {"status": "error", "llama_server": "ok"}, None, "unhealthy"),
        (200, {"bridge": "ok", "llama_server": "error"}, None, "unhealthy"),
        (200, [], None, "unhealthy"),
        (500, {"status": "error"}, None, "unhealthy"),
    ]
    for status_code, payload, raw_body, expected_substr in failure_cases:
        srv, url, th = _start_health_server(status_code, payload, raw_body=raw_body)
        try:
            env_case = _clean_subprocess_env({**base_env, "AGY_LOCAL_BRIDGE_URL": url})
            t0 = time.monotonic()
            res = subprocess.run([agy_local_bin], env=env_case, capture_output=True, text=True, check=False)
            elapsed = time.monotonic() - t0
            assert elapsed <= 0.5, f"Expected <= 0.5s for {status_code}/{payload or raw_body}, took {elapsed:.3f}s"
            assert res.returncode == 1, f"Expected rc=1 for {status_code}/{payload or raw_body}"
            assert expected_substr.lower() in res.stderr.lower(), f"Missing {expected_substr!r} in {res.stderr!r}"
            assert not agy_log.exists()
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)

    # State 1A: HTTP 200 {"bridge":"ok","llama_server":"ok"} -> rc=0
    srv_ok1, url_ok1, th_ok1 = _start_health_server(200, {"bridge": "ok", "llama_server": "ok"})
    try:
        env_ok1 = _clean_subprocess_env({**base_env, "AGY_LOCAL_BRIDGE_URL": url_ok1})
        t0 = time.monotonic()
        r_ok1 = subprocess.run([agy_local_bin, "--", "--prompt", "hi"], env=env_ok1, capture_output=True, text=True, check=False)
        assert time.monotonic() - t0 <= 0.5
        assert r_ok1.returncode == 0, r_ok1.stderr
        line1 = agy_log.read_text(encoding="utf-8").splitlines()[-1]
        assert f"AGY|{fake_repo}|{fake_repo / 'config' / 'settings.yaml'}|local-llama-cpp|" in line1
        assert f"--settings {settings_file} --prompt hi" in line1
    finally:
        srv_ok1.shutdown()
        srv_ok1.server_close()
        th_ok1.join(timeout=2)

    # State 1B: HTTP 200 {"status":"ok","llama_server":"ok"} -> rc=0 + modes
    srv_ok2, url_ok2, th_ok2 = _start_health_server(200, {"status": "ok", "llama_server": "ok"})
    try:
        env_ok2 = _clean_subprocess_env({**base_env, "AGY_LOCAL_BRIDGE_URL": url_ok2})
        r_help = subprocess.run([agy_local_bin, "--help-local"], env=env_ok2, capture_output=True, text=True, check=False)
        assert r_help.returncode == 0
        assert "Usage: ./scripts/agy-local" in r_help.stdout

        r_with = subprocess.run(
            [agy_local_bin, "--with-llm", "--with-social", "chat"],
            env=env_ok2,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_with.returncode == 0, r_with.stderr
        d_lines = daemon_log.read_text(encoding="utf-8").splitlines()
        assert "DAEMON|up llm" in d_lines
        assert "DAEMON|up social" in d_lines

        r_sdk = subprocess.run([agy_local_bin, "--sdk", "--once"], env=env_ok2, capture_output=True, text=True, check=False)
        assert r_sdk.returncode == 0, r_sdk.stderr
        assert sdk_log.read_text(encoding="utf-8").strip() == "SDK|-m src.agent_core --once"
    finally:
        srv_ok2.shutdown()
        srv_ok2.server_close()
        th_ok2.join(timeout=2)


# ---------------------------------------------------------------------------
# 8. EC-08 / AC-07 / NFR-02: CDP Down Guidance, Offline inspect & Bridge /health
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ec08_cdp_unreachable_guidance_offline_inspect_and_bridge_health(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EC-08 / AC-07 / NFR-02:
    When CDP is down, ChromeCDPController and social_read guide `agy-daemon up social`
    (0 auto Chrome launch), while social_inspect_media works completely offline (0 Chrome,
    gps_stripped=True, <= 1.0s). Also verifies bridge /health 200/503/ConnectError mapping.
    """
    cfg = AppConfig()
    cfg.browser.cdp_host = "127.0.0.1"
    cfg.browser.cdp_port = 9222
    ctrl = ChromeCDPController(cfg)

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

    # social_read(target="session") with CDP unreachable guides "agy-daemon up social"
    monkeypatch.setattr(mcp_srv.controller, "is_cdp_reachable", _unreachable)
    read_raw = await mcp_srv.social_read(target="session", platform="instagram")
    read_res = json.loads(read_raw)
    assert read_res["status"] == "error"
    assert "agy-daemon up social" in read_res["error"]

    # social_inspect_media works completely offline (0 Chrome, gps_stripped=True, <= 1.0s)
    offline_inbox = tmp_path / "media_inbox"
    offline_inbox.mkdir()
    sample_jpg = offline_inbox / "sample.jpg"
    img = Image.new("RGB", (64, 48), color=(100, 150, 200))
    exif = img.getexif()
    exif[36867] = "2026:08:23 14:00:00"  # DateTimeOriginal
    exif[34853] = {1: "N", 2: (25, 3, 0), 3: "E", 4: (121, 37, 0)}  # GPSInfo
    img.save(sample_jpg, format="JPEG", exif=exif.tobytes())

    offline_cfg = AppConfig()
    offline_cfg.social.media_inbox_dir = str(offline_inbox)
    monkeypatch.setattr(mcp_srv, "cfg", offline_cfg)

    async def _forbid_chrome_connect(self: Any) -> Any:
        raise AssertionError("social_inspect_media must NEVER connect to Chrome CDP")

    monkeypatch.setattr(ChromeCDPController, "connect", _forbid_chrome_connect)
    t0 = time.monotonic()
    inspect_res = json.loads(await mcp_srv.social_inspect_media(path="sample.jpg"))
    assert time.monotonic() - t0 <= 1.0
    assert inspect_res["status"] == "ok"
    assert inspect_res["gps_stripped"] is True
    assert inspect_res["exif"]["gps_stripped"] is True
    exif_without_flag = {k: v for k, v in inspect_res["exif"].items() if k != "gps_stripped"}
    assert "gps" not in json.dumps(exif_without_flag).lower()

    # Bridge /health state mapping
    app = create_app(AppConfig())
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
# 9. AC-04 / EC-06: Config PROJECT_ROOT Resolution, Env Precedence & Guards
# ---------------------------------------------------------------------------


def test_ac04_ec06_config_project_root_resolution_and_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-04 / EC-06:
    Verify config/settings.yaml relative defaults, ALL 7 resolved_* methods resolve against
    PROJECT_ROOT even from a different CWD, legacy ~/.local-agent-up/config.yaml never hijacks
    load_config(), missing LOCAL_AGENT_CONFIG warns and falls back, LOCAL_AGENT_RUNTIME_DIR
    beats LOCAL_AGENT_DATA_DIR for the 3 runtime paths, and GuardError rejects bad URLs/ports.
    """
    fake_home = tmp_path / "home"
    legacy_cfg = fake_home / ".local-agent-up" / "config.yaml"
    legacy_cfg.parent.mkdir(parents=True)
    legacy_cfg.write_text("llama:\n  port: 9999\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", legacy_cfg)

    for key in (
        "LOCAL_AGENT_CONFIG",
        "LOCAL_AGENT_DATA_DIR",
        "LOCAL_AGENT_RUNTIME_DIR",
        "LOCAL_AGENT_MEDIA_INBOX",
        "CHROME_PROFILE_DIR",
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

    # Confirm settings.yaml defaults on disk
    settings_yaml = yaml.safe_load((REPO_ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))
    assert settings_yaml["browser"]["profile_dir"] == "./chrome-profile"
    assert settings_yaml["social"]["media_inbox_dir"] == "./media_inbox"
    assert settings_yaml["social"]["screenshots_dir"] == "./.runtime/screenshots"
    assert settings_yaml["scheduler"]["queue_file"] == "./.runtime/schedule_queue.json"
    assert settings_yaml["scheduler"]["pid_file"] == "./.runtime/scheduler.pid"
    assert settings_yaml["verification"]["templates_dir"] == "./templates"
    assert settings_yaml["verification"]["events_calendar_path"] == "./config/events_calendar.yaml"

    # Load from a totally different CWD; legacy ~/.local-agent-up/config.yaml must NOT hijack
    other_cwd = tmp_path / "other_cwd"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)

    cfg_default = load_config()
    assert cfg_default.llama.host == "127.0.0.1"
    assert cfg_default.llama.port == 8080  # NOT 9999 from legacy_cfg
    assert cfg_default.bridge.host == "127.0.0.1"
    assert cfg_default.browser.cdp_host == "127.0.0.1"

    # ALL 7 resolved_* methods resolve relative to PROJECT_ROOT (not other_cwd)
    proj = config_mod.PROJECT_ROOT
    assert cfg_default.browser.resolved_profile_dir == (proj / "chrome-profile").resolve()
    assert cfg_default.social.resolved_media_inbox() == (proj / "media_inbox").resolve()
    assert cfg_default.social.resolved_screenshots_dir() == (proj / ".runtime" / "screenshots").resolve()
    assert cfg_default.scheduler.resolved_queue_file() == (proj / ".runtime" / "schedule_queue.json").resolve()
    assert cfg_default.scheduler.resolved_pid_file() == (proj / ".runtime" / "scheduler.pid").resolve()
    assert cfg_default.verification.resolved_templates_dir() == (proj / "templates").resolve()
    assert cfg_default.verification.resolved_events_calendar_path() == (proj / "config" / "events_calendar.yaml").resolve()

    # Missing LOCAL_AGENT_CONFIG warns and falls back to DEFAULT_CONFIG_PATH
    missing_cfg = tmp_path / "does_not_exist.yaml"
    monkeypatch.setenv("LOCAL_AGENT_CONFIG", str(missing_cfg))
    with caplog.at_level(logging.WARNING, logger="src.config"):
        cfg_fallback = load_config()
    assert cfg_fallback.llama.port == 8080
    assert any("falling back" in rec.message.lower() for rec in caplog.records)
    monkeypatch.delenv("LOCAL_AGENT_CONFIG", raising=False)

    # LOCAL_AGENT_RUNTIME_DIR overrides LOCAL_AGENT_DATA_DIR for the 3 runtime paths
    abs_data = tmp_path / "native_data"
    abs_runtime = tmp_path / "custom_runtime"
    monkeypatch.setenv("LOCAL_AGENT_DATA_DIR", str(abs_data))
    monkeypatch.setenv("LOCAL_AGENT_RUNTIME_DIR", str(abs_runtime))
    cfg_rt = load_config()
    assert Path(cfg_rt.social.media_inbox_dir) == abs_data.resolve() / "media_inbox"
    assert Path(cfg_rt.browser.profile_dir) == abs_data.resolve() / "chrome-profile"
    assert Path(cfg_rt.social.screenshots_dir) == abs_runtime.resolve() / "screenshots"
    assert Path(cfg_rt.scheduler.queue_file) == abs_runtime.resolve() / "schedule_queue.json"
    assert Path(cfg_rt.scheduler.pid_file) == abs_runtime.resolve() / "scheduler.pid"

    # LOCAL_AGENT_MEDIA_INBOX & CHROME_PROFILE_DIR override independently
    custom_inbox = tmp_path / "my_inbox"
    custom_profile = tmp_path / "my_profile"
    monkeypatch.setenv("LOCAL_AGENT_MEDIA_INBOX", str(custom_inbox))
    monkeypatch.setenv("CHROME_PROFILE_DIR", str(custom_profile))
    cfg_indep = load_config()
    assert Path(cfg_indep.social.media_inbox_dir) == custom_inbox.resolve()
    assert Path(cfg_indep.browser.profile_dir) == custom_profile.resolve()

    # Service endpoint overrides & EC-06 GuardError validation
    monkeypatch.setenv("LLAMA_HOST", "127.0.0.1")
    monkeypatch.setenv("LLAMA_PORT", "8081")
    monkeypatch.setenv("LLAMA_BASE_URL", "http://127.0.0.1:8081/v1/")
    monkeypatch.setenv("BRIDGE_HOST", "127.0.0.1")
    monkeypatch.setenv("BRIDGE_PORT", "8091")
    monkeypatch.setenv("CHROME_CDP_HOST", "127.0.0.1")
    monkeypatch.setenv("CHROME_CDP_PORT", "9223")
    cfg_svc = load_config()
    assert cfg_svc.llama.base_url == "http://127.0.0.1:8081/v1"
    assert cfg_svc.llama.health_url == "http://127.0.0.1:8081/health"
    assert cfg_svc.bridge.port == 8091
    assert cfg_svc.browser.cdp_url == "http://127.0.0.1:9223"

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
# 10. EC-10 / EC-14 / EC-02 / AC-01 / AC-02 / NFR-01: setup_mac.sh & cleanup
# ---------------------------------------------------------------------------


def test_ec10_ec14_ec02_setup_mac_wrapper_and_cleanup_global(tmp_path: Path) -> None:
    """EC-10 / EC-14 / EC-02 / AC-01 / AC-02 / NFR-01:
    setup_mac.sh --skip-venv (and deprecated install_global.sh --skip-venv wrapper) writes
    ZERO files under fake ~/.local-agent-up, ~/.local/bin, ~/.gemini; preserves existing
    chrome-profile/, media_inbox/, schedule_queue.json (tightening 0644->0600, skipping symlinks),
    config/settings.yaml, and unrelated MCP servers; writes 0600 agy-local-settings.json (5 allow /
    5 ask) and .agents/mcp_config.json (cwd + LOCAL_AGENT_CONFIG); --cleanup-global removes ONLY
    legacy/repo symlinks (incl. dangling) while preserving user data & HF cache; missing uv fails.
    """
    fake_repo = _stage_fake_repo(tmp_path, "proj")
    setup_bin = str(fake_repo / "scripts" / "setup_mac.sh")
    wrapper_bin = str(fake_repo / "scripts" / "install_global.sh")

    sandbox_home = tmp_path / "home"
    legacy_home = sandbox_home / ".local-agent-up"
    local_bin = sandbox_home / ".local" / "bin"
    gemini_cfg_dir = sandbox_home / ".gemini" / "config"
    gemini_skills_dir = sandbox_home / ".gemini" / "skills"
    hf_home = sandbox_home / ".cache" / "huggingface"
    sandbox_home.mkdir()

    # Pre-seed project files (with 0644 queue & existing unrelated MCP server)
    (fake_repo / "chrome-profile").mkdir()
    profile_sentinel = fake_repo / "chrome-profile" / "Cookies"
    profile_sentinel.write_text("keep-cookies", encoding="utf-8")
    (fake_repo / "media_inbox").mkdir()
    media_sentinel = fake_repo / "media_inbox" / "photo.jpg"
    media_sentinel.write_bytes(b"\xff\xd8\xff\xe0keep")
    (fake_repo / "config").mkdir()
    cfg_sentinel = fake_repo / "config" / "settings.yaml"
    custom_cfg = "# keep user config\nllama:\n  port: 8088\n"
    cfg_sentinel.write_text(custom_cfg, encoding="utf-8")
    (fake_repo / ".runtime").mkdir()
    queue_path = fake_repo / ".runtime" / "schedule_queue.json"
    custom_queue = '{"version":1,"jobs":[{"job_id":"keep-job-1"}]}\n'
    queue_path.write_text(custom_queue, encoding="utf-8")
    queue_path.chmod(0o644)

    (fake_repo / ".agents").mkdir()
    mcp_cfg_path = fake_repo / ".agents" / "mcp_config.json"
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
            "LOCAL_BIN_DIR": str(local_bin),
            "LEGACY_GLOBAL_HOME": str(legacy_home),
            "HF_HOME": str(hf_home),
        }
    )

    # First run: setup_mac.sh --skip-venv
    res1 = subprocess.run([setup_bin, "--skip-venv"], env=env, capture_output=True, text=True, check=False)
    assert res1.returncode == 0, f"stdout={res1.stdout}\nstderr={res1.stderr}"

    # Zero global writes
    assert not legacy_home.exists()
    assert not local_bin.exists()
    assert not (gemini_cfg_dir / "mcp_config.json").exists()
    assert not gemini_skills_dir.exists()

    # EC-10 / EC-02: Existing project data preserved; schedule_queue.json tightened 0644 -> 0600
    assert profile_sentinel.read_text(encoding="utf-8") == "keep-cookies"
    assert media_sentinel.read_bytes() == b"\xff\xd8\xff\xe0keep"
    assert cfg_sentinel.read_text(encoding="utf-8") == custom_cfg
    assert queue_path.read_text(encoding="utf-8") == custom_queue
    assert stat.S_IMODE(queue_path.stat().st_mode) == 0o600

    # EC-14: .runtime/agy-local-settings.json (0600), exact 5 allow & 5 ask
    settings_path = fake_repo / ".runtime" / "agy-local-settings.json"
    assert settings_path.is_file()
    assert stat.S_IMODE(settings_path.stat().st_mode) == 0o600
    settings_data = json.loads(settings_path.read_text(encoding="utf-8"))
    assert settings_data["permissions"]["allow"] == EXPECTED_ALLOW_TOOLS
    assert settings_data["permissions"]["ask"] == EXPECTED_ASK_TOOLS
    assert "mcp(social_browser/social_inspect_media)" in settings_data["permissions"]["allow"]

    # EC-14: .agents/mcp_config.json (0600), preserves other_server, sets cwd & LOCAL_AGENT_CONFIG
    assert stat.S_IMODE(mcp_cfg_path.stat().st_mode) == 0o600
    merged = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
    assert merged["extraMeta"] == "keep-me"
    assert merged["mcpServers"]["other_server"] == {
        "command": "/usr/bin/env",
        "args": ["python3", "other.py"],
    }
    assert merged["mcpServers"]["social_browser"] == {
        "command": str(fake_repo / ".venv" / "bin" / "python"),
        "args": ["-m", "src.mcp_social_server"],
        "cwd": str(fake_repo),
        "env": {"LOCAL_AGENT_CONFIG": str(fake_repo / "config" / "settings.yaml")},
    }

    # Second run via deprecated install_global.sh --skip-venv wrapper
    res_wrap = subprocess.run([wrapper_bin, "--skip-venv"], env=env, capture_output=True, text=True, check=False)
    assert res_wrap.returncode == 0, res_wrap.stderr
    assert "[DEPRECATED]" in res_wrap.stderr
    assert "setup_mac.sh" in res_wrap.stderr
    assert not legacy_home.exists()
    assert not local_bin.exists()
    assert queue_path.read_text(encoding="utf-8") == custom_queue

    # EC-02: Symlinked schedule_queue.json is skipped (external target mode stays 0644)
    fake_repo_sym = _stage_fake_repo(tmp_path, "proj_sym")
    (fake_repo_sym / ".runtime").mkdir()
    ext_target = tmp_path / "external_queue.json"
    ext_target.write_text('{"jobs": []}\n', encoding="utf-8")
    ext_target.chmod(0o644)
    (fake_repo_sym / ".runtime" / "schedule_queue.json").symlink_to(ext_target)
    res_sym = subprocess.run(
        [str(fake_repo_sym / "scripts" / "setup_mac.sh"), "--skip-venv"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_sym.returncode == 0, res_sym.stderr
    assert stat.S_IMODE(ext_target.stat().st_mode) == 0o644

    # --cleanup-global with MISSING LOCAL_BIN_DIR -> rc=0 safely
    res_clean_missing = subprocess.run(
        [setup_bin, "--skip-venv", "--cleanup-global"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_clean_missing.returncode == 0, res_clean_missing.stderr

    # --cleanup-global removes ONLY symlinks targeting repo or LEGACY_GLOBAL_HOME (incl. dangling)
    local_bin.mkdir(parents=True)
    external_tool = tmp_path / "external_tool"
    external_tool.write_text("#!/bin/sh\necho ext\n", encoding="utf-8")
    external_tool.chmod(0o755)

    (local_bin / "agy-daemon").symlink_to(fake_repo / "scripts" / "agy-daemon")
    (local_bin / "agy-local").symlink_to(legacy_home / "missing_dangling_bin")
    (local_bin / "llama-local").symlink_to(external_tool)

    # Create legacy user data & HF cache that MUST NEVER be deleted
    legacy_profile = legacy_home / "chrome-profile"
    legacy_profile.mkdir(parents=True)
    (legacy_profile / "Session").write_text("legacy-ig-session", encoding="utf-8")
    legacy_queue = legacy_home / "runtime" / "schedule_queue.json"
    legacy_queue.parent.mkdir(parents=True)
    legacy_queue.write_text('{"jobs": [{"job_id": "legacy"}]}\n', encoding="utf-8")
    hf_home.mkdir(parents=True)
    (hf_home / "model.gguf").write_bytes(b"weights")

    res_clean = subprocess.run(
        [setup_bin, "--skip-venv", "--cleanup-global"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_clean.returncode == 0, res_clean.stderr
    assert not (local_bin / "agy-daemon").exists() and not (local_bin / "agy-daemon").is_symlink()
    assert not (local_bin / "agy-local").exists() and not (local_bin / "agy-local").is_symlink()
    assert (local_bin / "llama-local").is_symlink()
    assert (local_bin / "llama-local").resolve() == external_tool.resolve()
    assert (legacy_profile / "Session").read_text(encoding="utf-8") == "legacy-ig-session"
    assert legacy_queue.read_text(encoding="utf-8") == '{"jobs": [{"job_id": "legacy"}]}\n'
    assert (hf_home / "model.gguf").read_bytes() == b"weights"
    assert "chrome-profile" in res_clean.stdout
    assert "huggingface" in res_clean.stdout.lower()
    assert "migration hint" in res_clean.stdout.lower()

    # Non-symlink regular file & dangling repo symlink check
    (local_bin / "agy-daemon").write_text("#!/bin/sh\necho keep-regular\n", encoding="utf-8")
    (local_bin / "agy-local").symlink_to(fake_repo / "scripts" / "deleted_script")
    res_clean2 = subprocess.run(
        [setup_bin, "--skip-venv", "--cleanup-global"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_clean2.returncode == 0, res_clean2.stderr
    assert (local_bin / "agy-daemon").is_file() and not (local_bin / "agy-daemon").is_symlink()
    assert not (local_bin / "agy-local").is_symlink()

    # Missing `uv` without --skip-venv exits non-zero
    fake_repo_nouv = _stage_fake_repo(tmp_path, "proj_nouv")
    no_uv_bin = tmp_path / "no_uv_bin"
    no_uv_bin.mkdir()
    for tool in ("bash", "mkdir", "chmod", "dirname"):
        found = shutil.which(tool)
        if found:
            (no_uv_bin / tool).symlink_to(found)
    env_nouv = _clean_subprocess_env({"HOME": str(sandbox_home), "PATH": str(no_uv_bin)})
    res_nouv = subprocess.run(
        [str(fake_repo_nouv / "scripts" / "setup_mac.sh")],
        env=env_nouv,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_nouv.returncode != 0
    assert "uv" in res_nouv.stderr.lower()


# ---------------------------------------------------------------------------
# 11. EC-12: Concurrent ScheduleStore flock Integrity & 0600 Mode
# ---------------------------------------------------------------------------


def test_ec12_schedule_store_concurrent_flock_and_0600_mode(tmp_path: Path) -> None:
    """EC-12:
    Concurrent multi-threaded (>= 2 writers) reads/writes on .runtime/schedule_queue.json
    use fcntl.flock without corrupting JSON, lose zero updates, leave no temporary files,
    and preserve strict 0o600 permissions.
    """
    queue_path = tmp_path / ".runtime" / "schedule_queue.json"
    store = ScheduleStore(queue_path)
    store.ensure_initialized()

    tz = ZoneInfo("Asia/Taipei")
    base_future = datetime.now(tz) + timedelta(hours=3)
    worker_count = 10

    def _create_and_approve(idx: int) -> str:
        job = store.create_pending_job(
            media_paths=[str(tmp_path / "media_inbox" / f"pic_{idx}.jpg")],
            caption=f"Concurrent post #{idx}",
            schedule_at=(base_future + timedelta(minutes=idx)).isoformat(),
            hashtags=["#cosplay"],
            mentions=[],
            preview_screenshot_path=str(tmp_path / ".runtime" / "screenshots" / f"prev_{idx}.png"),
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
    assert not list((tmp_path / ".runtime").glob("*.tmp"))


# ---------------------------------------------------------------------------
# 12. EC-14 / AC-09 / AC-08: 10 MCP Tools, confirm_token & 5-Doc Sync
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ec14_ac09_mcp_10_tools_confirm_token_and_project_scoped_docs() -> None:
    """EC-14 / AC-09 / AC-08:
    Verify MCP server exposes exactly 10 tools (<= 10, including social_inspect_media,
    each description <= 320 chars), retains two-phase confirm_token gating on
    social_publish_staged, and all 5 docs match v0.6.1 project-scoped markers while
    preserving AGENTS.md roadmap discipline and containing zero 127.0.0.1:6080 / noVNC.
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
    assert "confirm_token" in (schema.get("properties") or {})
    assert "confirm_token" in (schema.get("required") or [])
    assert hasattr(mcp_srv, "approvals")

    # AC-09: AGENTS.md
    agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for marker in (
        "./scripts/agy-local",
        "./media_inbox/",
        'ServerName="social_browser"',
        "docs/08_roadmap_and_plans.md",
        "docs/00_*_plan.md",
        "social_inspect_media",
    ):
        assert marker in agents_md, f"AGENTS.md missing marker: {marker}"
    assert "~/.local-agent-up/" not in agents_md
    assert "~/.local/bin/" not in agents_md
    assert "127.0.0.1:6080" not in agents_md
    assert "novnc" not in agents_md.lower()

    # AC-09: README.md & docs/06_deployment_guide.md
    for rel_doc in ("README.md", "docs/06_deployment_guide.md"):
        text = (REPO_ROOT / rel_doc).read_text(encoding="utf-8")
        for marker in (
            "./scripts/setup_mac.sh",
            "--cleanup-global",
            "./scripts/agy-daemon",
            "./scripts/agy-local",
            "./media_inbox/",
            ".agents/mcp_config.json",
            "social_inspect_media",
            "permissions.allow",
            "permissions.ask",
            'ServerName="social_browser"',
            "agy-daemon up social",
            "cp -a ~/.local-agent-up/chrome-profile",
        ):
            assert marker in text, f"{rel_doc} missing marker: {marker}"
        assert "127.0.0.1:6080" not in text
        assert "novnc" not in text.lower()

    # AC-09: .agents/skills/social-browser/SKILL.md
    skill_md = (REPO_ROOT / ".agents/skills/social-browser/SKILL.md").read_text(encoding="utf-8")
    for marker in (
        "./scripts/agy-daemon",
        "./media_inbox/",
        "social_inspect_media",
        'ServerName="social_browser"',
        "agy-daemon up social",
    ):
        assert marker in skill_md, f"SKILL.md missing marker: {marker}"
    assert "127.0.0.1:6080" not in skill_md
    assert "novnc" not in skill_md.lower()

    # AC-09: templates/ig_cosplay_event_post_prompt.md
    prompt_md = (REPO_ROOT / "templates/ig_cosplay_event_post_prompt.md").read_text(encoding="utf-8")
    for marker in ("./media_inbox/", "social_inspect_media", 'ServerName="social_browser"'):
        assert marker in prompt_md, f"Prompt template missing marker: {marker}"
