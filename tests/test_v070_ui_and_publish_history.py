"""Offline deterministic test suite for v0.7.0:
SHA-256 read-only publish_history ledger, dedup integration in inbox_discovery /
draft_builder / mcp_social_server / ScheduleWorker, UIConfig loopback validation,
FastAPI review Web UI (:8095) with token/Host/Origin/MediaGuard/two-stage publish,
pure-native HTML/JS safety checks, and agy-daemon UI lifecycle.

Covers AC-01..AC-08 and EC-01..EC-16 with 100% tmp_path isolation
(0 real Chrome, 0 network, 0 writes to ./media_inbox/, ./chrome-profile/, or ./.runtime/).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import threading
import time
from typing import Any
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
import pytest
import yaml

import src.mcp_social_server as srv
from src.browser.guards import GuardError, MediaGuard, PublishApprovalStore
from src.config import AppConfig, SocialConfig, UIConfig, load_config
from src.platforms.base import SocialPlatformAdapter
from src.scheduler.models import JobStatus
from src.scheduler.store import ScheduleStore
from src.scheduler.worker import ScheduleWorker
from src.social.caption_builder import MAX_CAPTION_LENGTH
from src.social.draft_builder import (
    MAX_BATCH_META_BYTES,
    build_batch_draft,
    render_draft_markdown,
)
from src.social.inbox_discovery import discover_inbox_batches
from src.social.publish_history import (
    DEFAULT_CHUNK_SIZE,
    PublishHistoryStore,
    compute_batch_fingerprint,
    compute_file_sha256,
)
from src.ui.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
CALENDAR_PATH = REPO_ROOT / "config" / "events_calendar.yaml"
TEMPLATES_DIR = REPO_ROOT / "templates"
INDEX_HTML_PATH = REPO_ROOT / "src" / "ui" / "templates" / "index.html"
DAEMON_SCRIPT = REPO_ROOT / "scripts" / "agy-daemon"


# ---------------------------------------------------------------------------
# Helpers (100% tmp_path isolated)
# ---------------------------------------------------------------------------


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _save_jpeg(
    path: Path,
    size: tuple[int, int] = (120, 80),
    *,
    color: tuple[int, int, int] = (120, 150, 190),
    exif_date: str | None = None,
    with_gps: bool = False,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color=color)
    if exif_date is not None or with_gps:
        exif = Image.Exif()
        if exif_date is not None:
            exif[0x8769] = {0x9003: exif_date}
        if with_gps:
            exif[0x8825] = {
                1: "N",
                2: (25.0, 2.0, 0.0),
                3: "E",
                4: (121.0, 33.0, 0.0),
            }
        img.save(path, format="JPEG", exif=exif)
    else:
        img.save(path, format="JPEG")
    return path


def _save_png(
    path: Path,
    size: tuple[int, int] = (80, 80),
    *,
    mode: str = "RGB",
    color: tuple[int, ...] = (40, 120, 200),
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new(mode, size, color=color)
    img.save(path, format="PNG")
    return path


def _make_isolated_cfg(tmp_path: Path, *, ui_port: int = 8095) -> AppConfig:
    inbox = tmp_path / "media_inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "screenshots").mkdir(parents=True, exist_ok=True)

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(runtime / "screenshots")
    cfg.social.publish_history_file = str(runtime / "publish_history.json")
    cfg.scheduler.queue_file = str(runtime / "schedule_queue.json")
    cfg.scheduler.pid_file = str(runtime / "scheduler.pid")
    cfg.verification.templates_dir = str(TEMPLATES_DIR)
    cfg.verification.events_calendar_path = str(CALENDAR_PATH)
    cfg.verification.known_handles_path = None
    cfg.ui = UIConfig(
        host="127.0.0.1",
        port=ui_port,
        token_file=str(runtime / "ui.token"),
        pid_file=str(runtime / "ui.pid"),
    )
    return cfg


def _forbid_chrome(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Unexpected Chrome/CDP call in offline test")

    monkeypatch.setattr(srv.controller, "connect", _boom)
    monkeypatch.setattr(srv.controller, "is_cdp_reachable", _boom)
    monkeypatch.setattr(srv.controller, "navigate", _boom)
    monkeypatch.setattr(srv.controller, "screenshot", _boom)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _FakeAdapter(SocialPlatformAdapter):
    platform_name = "instagram"

    def __init__(self) -> None:
        self.session_payload: dict[str, Any] = {
            "platform": "instagram",
            "status": "authenticated",
        }
        self.stage_payload: dict[str, Any] = {
            "platform": "instagram",
            "status": "staged_pending_confirmation",
            "confirm_token": "pub_v070_tok_1",
            "resolved_mentions": [],
            "unresolved_mentions": [],
        }
        self.publish_payload: dict[str, Any] = {
            "platform": "instagram",
            "status": "published",
        }
        self.stage_calls: list[dict[str, Any]] = []
        self.publish_calls: list[str] = []

    async def check_session(self) -> dict[str, Any]:
        return dict(self.session_payload)

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        return {"target": target, "limit": limit}

    async def stage_post(self, **kwargs: Any) -> dict[str, Any]:
        self.stage_calls.append(dict(kwargs))
        return dict(self.stage_payload)

    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        self.publish_calls.append(confirm_token)
        return dict(self.publish_payload)


def _patch_mcp_env(
    monkeypatch: pytest.MonkeyPatch,
    cfg: AppConfig,
    adapter: _FakeAdapter | None = None,
) -> tuple[ScheduleStore, PublishHistoryStore, _FakeAdapter]:
    fake_adapter = adapter or _FakeAdapter()
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    history_store = PublishHistoryStore(cfg.social.resolved_publish_history_file())
    monkeypatch.setattr(srv, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "media_guard", MediaGuard(cfg))
    monkeypatch.setattr(srv, "schedule_store", store)
    monkeypatch.setattr(srv, "publish_history_store", history_store)
    monkeypatch.setattr(srv, "approvals", PublishApprovalStore(ttl_seconds=900))
    monkeypatch.setattr(srv, "adapters", {"instagram": fake_adapter})
    srv._staged_history_meta.clear()
    return store, history_store, fake_adapter


# ---------------------------------------------------------------------------
# 1. publish_history.py (AC-01, AC-02, EC-01, EC-04, EC-09, EC-11, EC-16)
# ---------------------------------------------------------------------------


def test_ac01_ec01_ec04_ec16_compute_fingerprint_order_independent_streaming_and_readonly(
    tmp_path: Path,
) -> None:
    """AC-01, EC-01, EC-04, EC-16: Empty list, >64KB chunked SHA-256, order independence, zero mutation."""
    # EC-01: empty list
    assert compute_batch_fingerprint([]) == ("", [])

    # Invalid chunk_size
    dummy = tmp_path / "dummy.bin"
    dummy.write_bytes(b"hello")
    with pytest.raises(ValueError, match="chunk_size"):
        compute_file_sha256(dummy, chunk_size=0)
    with pytest.raises(ValueError, match="chunk_size"):
        compute_file_sha256(dummy, chunk_size=-10)

    # EC-04: >64KB streaming file matches direct SHA-256
    large_file = tmp_path / "large.jpg"
    large_bytes = (b"A" * DEFAULT_CHUNK_SIZE) + (b"B" * (DEFAULT_CHUNK_SIZE + 1234))
    large_file.write_bytes(large_bytes)
    expected_large = hashlib.sha256(large_bytes).hexdigest()
    assert compute_file_sha256(large_file, chunk_size=DEFAULT_CHUNK_SIZE) == expected_large

    # AC-01: order-independent batch fingerprint + EC-16 original file immutability
    img_a = _save_jpeg(tmp_path / "inbox" / "a.jpg", color=(10, 20, 30))
    img_b = _save_jpeg(tmp_path / "inbox" / "b.jpg", color=(40, 50, 60))
    img_c = large_file

    before_stats = {
        p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (img_a, img_b, img_c)
    }

    fp_abc, hashes_abc = compute_batch_fingerprint([img_a, img_b, img_c])
    fp_cba, hashes_cba = compute_batch_fingerprint([img_c, img_a, img_b])

    assert fp_abc == fp_cba
    assert len(fp_abc) == 64
    assert hashes_abc == hashes_cba
    assert hashes_abc == sorted(hashes_abc)
    assert expected_large in hashes_abc

    for p, (orig_bytes, orig_mtime) in before_stats.items():
        assert p.read_bytes() == orig_bytes
        assert p.stat().st_mtime_ns == orig_mtime


def test_ac02_ec01_ec11_ec16_publish_history_store_atomic_0600_dedup_and_promote(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-02, EC-01, EC-11, EC-16: Missing ledger, 0600 mode, validation, dedup, PUBLISHED>SCHEDULED, filters."""
    ledger_path = tmp_path / "runtime" / "publish_history.json"
    store = PublishHistoryStore(ledger_path)
    assert store.get_history_file() == ledger_path

    # EC-01: missing ledger safe defaults
    assert store.list_entries() == []
    assert store.lookup_fingerprint("nonexistent") is None
    assert store.lookup_fingerprint("") is None
    assert store.is_already_posted("nonexistent") is False

    # Validation errors
    with pytest.raises(ValueError, match="fingerprint"):
        store.record_publish(fingerprint="   ", status="PUBLISHED")
    with pytest.raises(ValueError, match="Invalid status"):
        store.record_publish(fingerprint="fp1", status="DRAFT")

    # Record SCHEDULED entry -> mode 0600
    e_sched = store.record_publish(
        fingerprint="fp_1",
        file_hashes=["h2", "h1"],
        batch_id="coser/1",
        account="alice",
        platform="instagram",
        status="SCHEDULED",
        schedule_mode="ig_native",
        schedule_at="2026-12-30T20:00:00+08:00",
        timestamp="2026-12-23T01:00:00+00:00",
    )
    assert e_sched["file_hashes"] == ["h1", "h2"]
    assert _mode(ledger_path) == 0o600
    assert _mode(store.lock_path) == 0o600
    assert store.is_already_posted("fp_1") is True

    # EC-11: idempotent update with same (fingerprint, status, platform, batch_id)
    store.record_publish(
        fingerprint="fp_1",
        batch_id="coser/1",
        account="alice_updated",
        platform="instagram",
        status="SCHEDULED",
        schedule_mode="ig_native",
        schedule_at="2026-12-30T21:00:00+08:00",
        timestamp="2026-12-23T02:00:00+00:00",
    )
    assert len(store.list_entries()) == 1
    assert store.lookup_fingerprint("fp_1")["account"] == "alice_updated"

    # EC-11: idempotent update by job_id
    store.record_publish(
        fingerprint="fp_job",
        batch_id="b_job",
        status="PUBLISHED",
        job_id="job_1",
        timestamp="2026-12-23T03:00:00+00:00",
    )
    store.record_publish(
        fingerprint="fp_job",
        file_hashes=["hj1"],
        batch_id="b_job",
        status="PUBLISHED",
        job_id="job_1",
        timestamp="2026-12-23T04:00:00+00:00",
    )
    assert len([e for e in store.list_entries() if e["fingerprint"] == "fp_job"]) == 1
    assert store.lookup_fingerprint("fp_job")["file_hashes"] == ["hj1"]

    # PUBLISHED promotes over SCHEDULED even with earlier timestamp
    store.record_publish(
        fingerprint="fp_1",
        file_hashes=["h1", "h2"],
        batch_id="coser/1",
        account="alice",
        platform="instagram",
        status="PUBLISHED",
        schedule_mode="local_queue",
        timestamp="2026-12-23T00:30:00+00:00",
    )
    best = store.lookup_fingerprint("fp_1")
    assert best is not None
    assert best["status"] == "PUBLISHED"

    # list_entries filters & ordering
    assert len(store.list_entries(status="SCHEDULED")) == 1
    assert len(store.list_entries(status="PUBLISHED")) == 2
    assert len(store.list_entries(platform="threads")) == 0
    assert len(store.list_entries(platform="instagram")) == 3

    # Atomic replace failure cleans up .tmp file
    def _boom_replace(src: Any, dst: Any) -> None:
        raise OSError("simulated disk error")

    monkeypatch.setattr(os, "replace", _boom_replace)
    with pytest.raises(OSError, match="simulated disk error"):
        store.record_publish(fingerprint="fp_fail", status="PUBLISHED")
    assert list(ledger_path.parent.glob("*.tmp")) == []


def test_ec09_ec16_publish_history_corrupt_json_backup_0600_and_recovery(
    tmp_path: Path,
) -> None:
    """EC-09, EC-16: Corrupt/invalid JSON backed up to .corrupt.<ts> (0600) and recovered cleanly."""
    ledger_path = tmp_path / "runtime" / "publish_history.json"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    store = PublishHistoryStore(ledger_path)

    # Case 1: invalid JSON syntax
    ledger_path.write_text("{corrupt json!!!", encoding="utf-8")
    assert store.list_entries() == []
    backups = sorted(ledger_path.parent.glob("publish_history.json.corrupt.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{corrupt json!!!"
    assert _mode(backups[0]) == 0o600
    assert _mode(ledger_path) == 0o600

    # Case 2: non-dict/invalid entries schema -> second backup with _1 suffix
    ledger_path.write_text(json.dumps({"entries": "not-a-list"}), encoding="utf-8")
    store.record_publish(fingerprint="fp_after_corrupt", status="PUBLISHED")
    backups = sorted(ledger_path.parent.glob("publish_history.json.corrupt.*"))
    assert len(backups) == 2
    assert all(_mode(b) == 0o600 for b in backups)
    assert store.is_already_posted("fp_after_corrupt") is True

    # Case 3: scalar root & list with non-dict element
    ledger_path.write_text(json.dumps("scalar"), encoding="utf-8")
    assert store.lookup_fingerprint("fp_after_corrupt") is None
    ledger_path.write_text(json.dumps([123]), encoding="utf-8")
    assert store.list_entries() == []

    # Case 4: valid legacy list root normalized cleanly
    ledger_path.write_text(
        json.dumps([{"fingerprint": "fp_legacy", "status": "PUBLISHED"}]),
        encoding="utf-8",
    )
    assert store.is_already_posted("fp_legacy") is True


def test_ec11_ec16_publish_history_multithread_flock_concurrency(tmp_path: Path) -> None:
    """EC-11, EC-16: Multi-thread concurrent record_publish() preserves every record with 0600 mode."""
    ledger_path = tmp_path / "runtime" / "publish_history.json"
    store = PublishHistoryStore(ledger_path)
    errors: list[Exception] = []

    def _worker(tid: int) -> None:
        try:
            for i in range(5):
                store.record_publish(
                    fingerprint=f"fp_{tid}_{i}",
                    batch_id=f"batch/{tid}/{i}",
                    status="PUBLISHED",
                    job_id=f"job_{tid}_{i}",
                )
            # Duplicate write must stay idempotent
            store.record_publish(
                fingerprint="fp_0_0",
                batch_id="batch/0/0",
                status="PUBLISHED",
                job_id="job_0_0",
            )
        except Exception as exc:  # pragma: no cover - assertion below checks empty
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(t,)) for t in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    entries = store.list_entries()
    assert len(entries) == 40
    assert _mode(ledger_path) == 0o600
    assert list(ledger_path.parent.glob("*.tmp")) == []


# ---------------------------------------------------------------------------
# 2. inbox_discovery.py + draft_builder.py (AC-03, EC-02, EC-10)
# ---------------------------------------------------------------------------


def test_ac03_ec10_inbox_discovery_already_posted_skip_and_include(
    tmp_path: Path,
) -> None:
    """AC-03, EC-10: discover_inbox_batches marks/skips posted batches and survives corrupt images."""
    cfg = _make_isolated_cfg(tmp_path)
    inbox = cfg.social.resolved_media_inbox()
    b1_img = _save_jpeg(inbox / "coserA" / "1" / "p1.jpg", color=(20, 30, 40), exif_date="2026:12:12 10:00:00")
    _save_jpeg(inbox / "coserA" / "2" / "p2.jpg", color=(80, 90, 100), exif_date="2026:12:12 11:00:00")
    # EC-10: corrupt image inside a batch must not block discovery
    corrupt_img = inbox / "coserA" / "2" / "corrupt.jpg"
    corrupt_img.write_bytes(b"not-a-valid-jpeg")

    fp1, hashes1 = compute_batch_fingerprint([b1_img])
    history = PublishHistoryStore(cfg.social.resolved_publish_history_file())
    history.record_publish(
        fingerprint=fp1,
        file_hashes=hashes1,
        batch_id="coserA/1",
        status="PUBLISHED",
    )

    # Default filter: include_already_posted=False skips coserA/1
    res_skip = discover_inbox_batches(
        inbox_dir=inbox,
        calendar_path=CALENDAR_PATH,
        history_store=history,
        include_already_posted=False,
    )
    assert res_skip["skipped_already_posted"] == ["coserA/1"]
    assert [b["batch_id"] for b in res_skip["batches"]] == ["coserA/2"]

    # Explicit include_already_posted=True returns both with metadata
    res_all = discover_inbox_batches(
        inbox_dir=inbox,
        calendar_path=CALENDAR_PATH,
        history_store=history,
        include_already_posted=True,
    )
    assert res_all["skipped_already_posted"] == []
    by_id = {b["batch_id"]: b for b in res_all["batches"]}
    assert by_id["coserA/1"]["already_posted"] is True
    assert by_id["coserA/1"]["fingerprint"] == fp1
    assert by_id["coserA/1"]["publish_history_entry"]["status"] == "PUBLISHED"
    assert by_id["coserA/2"]["already_posted"] is False

    # Single-file target_path also checks history_store
    single_res = discover_inbox_batches(
        inbox_dir=inbox,
        target_path="coserA/1/p1.jpg",
        calendar_path=CALENDAR_PATH,
        history_store=history,
        include_already_posted=True,
    )
    assert single_res["batches"][0]["already_posted"] is True


def test_ac03_ec02_draft_builder_already_posted_force_redraft_and_markdown(
    tmp_path: Path,
) -> None:
    """AC-03, EC-02: Draft marks already_posted, overrides with force_redraft=True, renders markdown."""
    img = _save_jpeg(tmp_path / "inbox" / "c1" / "p1.jpg", exif_date="2026:12:12 10:00:00")
    fp, _ = compute_batch_fingerprint([img])
    entry = {"fingerprint": fp, "status": "PUBLISHED", "batch_id": "c1"}

    # EC-02: missing coser_handle never crashes
    d_missing = build_batch_draft(
        batch={"batch_id": "c1", "media_paths": [str(img)]},
        templates_dir=TEMPLATES_DIR,
        calendar_path=CALENDAR_PATH,
    )
    assert d_missing["status"] == "needs_input"
    assert "coser_handle" in d_missing["missing_fields"]

    # Already posted without force_redraft
    d_skip = build_batch_draft(
        batch={"batch_id": "c1", "media_paths": [str(img)]},
        explicit_overrides={"coser_handle": "alice_cos"},
        templates_dir=TEMPLATES_DIR,
        calendar_path=CALENDAR_PATH,
        already_posted=True,
        fingerprint=fp,
        publish_history_entry=entry,
        force_redraft=False,
    )
    assert d_skip["status"] == "already_posted"
    assert d_skip["skipped_already_posted"] is True
    assert d_skip["ready_to_stage"] is False
    assert any("force_redraft=True" in w for w in d_skip["warnings"])

    # Already posted WITH force_redraft=True
    d_force = build_batch_draft(
        batch={"batch_id": "c1", "media_paths": [str(img)]},
        explicit_overrides={"coser_handle": "alice_cos"},
        templates_dir=TEMPLATES_DIR,
        calendar_path=CALENDAR_PATH,
        already_posted=True,
        fingerprint=fp,
        publish_history_entry=entry,
        force_redraft=True,
    )
    assert d_force["status"] == "ready"
    assert d_force["skipped_already_posted"] is False
    assert d_force["ready_to_stage"] is True
    assert any("overriding" in w for w in d_force["warnings"])

    md = render_draft_markdown(d_force)
    assert "Already posted" in md
    assert fp in md


# ---------------------------------------------------------------------------
# 3. mcp_social_server.py (AC-02, AC-03, AC-04, EC-07, EC-16)
# ---------------------------------------------------------------------------


def test_ac04_ec16_mcp_tool_count_and_description_budget() -> None:
    """AC-04, EC-16: MCP server exposes exactly 10 tools (<=10), each description <=320 chars."""
    tools = asyncio.run(srv.mcp.list_tools())
    assert len(tools) == 10
    for tool in tools:
        desc = tool.description or ""
        assert len(desc) <= 320, f"Tool {tool.name} description too long: {len(desc)}"


@pytest.mark.asyncio
async def test_ac03_ec07_mcp_social_inspect_media_offline_dedup_and_include_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-03, EC-07: Offline social_inspect_media skips posted batches by default and honors include_already_posted."""
    cfg = _make_isolated_cfg(tmp_path)
    _forbid_chrome(monkeypatch)
    _, history_store, _ = _patch_mcp_env(monkeypatch, cfg)

    inbox = cfg.social.resolved_media_inbox()
    posted_img = _save_jpeg(inbox / "coserX" / "1" / "a.jpg", color=(11, 22, 33))
    _save_jpeg(inbox / "coserX" / "2" / "b.jpg", color=(44, 55, 66))
    fp, hashes = compute_batch_fingerprint([posted_img])
    history_store.record_publish(
        fingerprint=fp,
        file_hashes=hashes,
        batch_id="coserX/1",
        status="PUBLISHED",
    )

    # Default include_already_posted=False
    raw_default = await srv.social_inspect_media(include_draft_preview=True)
    res_default = json.loads(raw_default)
    assert res_default["status"] == "ok"
    assert res_default["already_posted_skipped"] == 1
    assert [b["batch_id"] for b in res_default["batches"]] == ["coserX/2"]

    # Explicit include_already_posted=True (offline, 0 Chrome)
    raw_inc = await srv.social_inspect_media(
        include_draft_preview=True,
        include_already_posted=True,
    )
    res_inc = json.loads(raw_inc)
    assert res_inc["status"] == "ok"
    by_id = {b["batch_id"]: b for b in res_inc["batches"]}
    assert by_id["coserX/1"]["already_posted"] is True
    assert by_id["coserX/1"]["draft_preview"]["already_posted"] is True

    # Single-file mode
    single_skip = json.loads(
        await srv.social_inspect_media(path="coserX/1/a.jpg", include_already_posted=False)
    )
    assert single_skip["already_posted"] is True
    assert single_skip["already_posted_skipped"] == 1

    single_inc = json.loads(
        await srv.social_inspect_media(path="coserX/1/a.jpg", include_already_posted=True)
    )
    assert single_inc["already_posted"] is True
    assert "already_posted_skipped" not in single_inc


@pytest.mark.asyncio
async def test_ac02_ac03_ec16_mcp_stage_and_publish_history_recording_and_block(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-02, AC-03, EC-16: Duplicate stage blocked; PUBLISHED & ig_native SCHEDULED recorded; local_queue not premature."""
    cfg = _make_isolated_cfg(tmp_path)
    _store, history_store, adapter = _patch_mcp_env(monkeypatch, cfg)
    inbox = cfg.social.resolved_media_inbox()
    img1 = _save_jpeg(inbox / "coserM" / "1.jpg", color=(1, 2, 3), exif_date="2026:12:12 10:00:00")
    img2 = _save_jpeg(inbox / "coserM" / "2.jpg", color=(4, 5, 6), exif_date="2026:12:12 11:00:00")
    img3 = _save_jpeg(inbox / "coserM" / "3.jpg", color=(7, 8, 9), exif_date="2026:12:12 12:00:00")

    # 1. Stage + publish -> records PUBLISHED (mode 0600)
    adapter.stage_payload = {
        "platform": "instagram",
        "status": "staged_pending_confirmation",
        "confirm_token": "pub_live_1",
    }
    adapter.publish_payload = {
        "platform": "instagram",
        "status": "published",
        "media_files": [str(img1)],
    }
    st1 = json.loads(await srv.social_stage_post(media_paths=["coserM/1.jpg"], caption="hi", verify_before_stage=False))
    assert st1["confirm_token"] == "pub_live_1"
    pub1 = json.loads(await srv.social_publish_staged("pub_live_1"))
    assert pub1["publish_history_recorded"] is True
    fp1, _ = compute_batch_fingerprint([img1])
    assert history_store.lookup_fingerprint(fp1)["status"] == "PUBLISHED"
    assert _mode(history_store.history_file) == 0o600

    # 2. Duplicate dry_run & live stage blocked without force_redraft
    dup_dry = json.loads(await srv.social_stage_post(media_paths=["coserM/1.jpg"], dry_run=True))
    assert dup_dry["status"] == "already_posted"
    assert "confirm_token" not in dup_dry

    dup_live = json.loads(await srv.social_stage_post(media_paths=["coserM/1.jpg"], caption="dup", verify_before_stage=False))
    assert dup_live["status"] == "already_posted"
    assert "confirm_token" not in dup_live

    # force_redraft=True allows dry_run draft save (mode 0600)
    redraft = json.loads(
        await srv.social_stage_post(
            media_paths=["coserM/1.jpg"],
            dry_run=True,
            force_redraft=True,
            template_vars={"coser_handle": "alice_cos"},
        )
    )
    assert redraft["status"] == "draft_saved"
    assert _mode(Path(redraft["draft_files"]["json_path"])) == 0o600

    # 3. ig_native SCHEDULED -> records SCHEDULED
    adapter.stage_payload = {
        "platform": "instagram",
        "status": "staged_pending_confirmation",
        "confirm_token": "pub_ignative_1",
        "schedule_mode": "ig_native",
    }
    adapter.publish_payload = {
        "platform": "instagram",
        "status": "scheduled",
        "schedule_mode": "ig_native",
        "schedule_at": "2026-12-30T20:00:00+08:00",
    }
    await srv.social_stage_post(
        media_paths=["coserM/2.jpg"],
        caption="native sch",
        schedule_at="2026-12-30T20:00:00+08:00",
        schedule_mode="ig_native",
        verify_before_stage=False,
    )
    pub2 = json.loads(await srv.social_publish_staged("pub_ignative_1"))
    assert pub2["publish_history_recorded"] is True
    fp2, _ = compute_batch_fingerprint([img2])
    assert history_store.lookup_fingerprint(fp2)["status"] == "SCHEDULED"

    # 4. local_queue approval must NOT prematurely record PUBLISHED
    future_iso = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(days=2)).isoformat()
    st3 = json.loads(
        await srv.social_stage_post(
            media_paths=["coserM/3.jpg"],
            caption="local q",
            schedule_at=future_iso,
            schedule_mode="local_queue",
            verify_before_stage=False,
        )
    )
    pub3 = json.loads(await srv.social_publish_staged(st3["confirm_token"]))
    assert pub3["status"] == "scheduled"
    assert pub3["schedule_mode"] == "local_queue"
    fp3, _ = compute_batch_fingerprint([img3])
    assert history_store.is_already_posted(fp3) is False


# ---------------------------------------------------------------------------
# 4. scheduler/worker.py (AC-02, EC-16)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ac02_ec16_scheduler_worker_writes_published_to_isolated_history_store(
    tmp_path: Path,
) -> None:
    """AC-02, EC-16: ScheduleWorker writes PUBLISHED to isolated history_store (mode 0600)."""
    cfg = _make_isolated_cfg(tmp_path)
    img = _save_jpeg(cfg.social.resolved_media_inbox() / "w.jpg", color=(99, 88, 77))
    queue_file = tmp_path / "isolated_queue" / "schedule_queue.json"
    store = ScheduleStore(queue_file)
    explicit_history = PublishHistoryStore(tmp_path / "explicit_history.json")
    adapter = _FakeAdapter()
    now = datetime(2026, 12, 23, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    # Default isolation check: when store.queue_path != cfg.scheduler.resolved_queue_file()
    worker_default = ScheduleWorker(cfg, store, adapter, now_fn=lambda: now)
    assert worker_default.history_store.history_file == queue_file.parent / "publish_history.json"

    job = store.create_pending_job(
        media_paths=[str(img)],
        caption="worker post",
        schedule_at=(now - timedelta(minutes=5)).isoformat(),
        collaborator="yaru_tsukumo",
    )
    approved = store.approve_by_token(job.confirm_token)

    worker = ScheduleWorker(
        cfg,
        store,
        adapter,
        history_store=explicit_history,
        now_fn=lambda: now,
    )
    res = await worker._process_single_job(approved)
    assert res["status"] == JobStatus.PUBLISHED.value

    fp, _ = compute_batch_fingerprint([img])
    entry = explicit_history.lookup_fingerprint(fp)
    assert entry is not None
    assert entry["status"] == "PUBLISHED"
    assert entry["job_id"] == job.job_id
    assert entry["schedule_mode"] == "local_queue"
    assert _mode(explicit_history.history_file) == 0o600


# ---------------------------------------------------------------------------
# 5. config.py UIConfig & env overrides (EC-06, AC-05)
# ---------------------------------------------------------------------------


def test_ec06_ac05_ui_config_loopback_validation_and_env_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EC-06, AC-05: UIConfig rejects non-loopback hosts, bool/out-of-range ports; load_config env overrides work."""
    for bad_host in ("0.0.0.0", "192.168.1.10", "example.com", "8.8.8.8", ""):
        with pytest.raises((ValidationError, ValueError)):
            UIConfig(host=bad_host)

    for bad_port in (0, -1, 65536, 99999, True, False, "abc", 3.14):
        with pytest.raises((ValidationError, ValueError)):
            UIConfig(port=bad_port)  # type: ignore[arg-type]

    assert UIConfig(host="localhost", port="8096").port == 8096  # type: ignore[arg-type]
    ipv6_cfg = UIConfig(host="[::1]", port=8097)
    assert ipv6_cfg.host == "::1"
    assert ipv6_cfg.base_url == "http://[::1]:8097"
    assert ipv6_cfg.health_url == "http://[::1]:8097/health"

    # SocialConfig publish_history_file default & resolution
    sc = SocialConfig()
    assert sc.resolved_publish_history_file(tmp_path) == (
        tmp_path / ".runtime" / "publish_history.json"
    ).resolve()

    # Env overrides via load_config
    runtime_dir = tmp_path / "rt"
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LOCAL_AGENT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("LOCAL_AGENT_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("UI_HOST", "localhost")
    monkeypatch.setenv("UI_PORT", "8195")
    loaded = load_config()
    assert loaded.ui.host == "localhost"
    assert loaded.ui.port == 8195
    assert loaded.ui.token_file == str(runtime_dir.resolve() / "ui.token")
    assert loaded.social.publish_history_file == str(
        runtime_dir.resolve() / "publish_history.json"
    )

    monkeypatch.setenv("UI_HOST", "0.0.0.0")
    with pytest.raises(GuardError):
        load_config()

    monkeypatch.setenv("UI_HOST", "127.0.0.1")
    monkeypatch.setenv("UI_PORT", "70000")
    with pytest.raises(GuardError):
        load_config()


# ---------------------------------------------------------------------------
# 6. Web UI FastAPI app & index.html (AC-05..AC-07, EC-02..EC-08, EC-10, EC-13..EC-16)
# ---------------------------------------------------------------------------


def test_ac05_ec07_ec13_ec16_ui_health_token_lifecycle_csrf_and_html_safety(
    tmp_path: Path,
) -> None:
    """AC-05, EC-07, EC-13, EC-16: Loopback enforce, 0600 token lifecycle, 401/403 guards, zero CDN/innerHTML."""
    # Non-loopback host rejected even if constructed via model_construct
    bad_cfg = _make_isolated_cfg(tmp_path)
    bad_cfg.ui = UIConfig.model_construct(
        host="0.0.0.0",
        port=8095,
        token_file=str(tmp_path / "runtime" / "ui.token"),
        pid_file=str(tmp_path / "runtime" / "ui.pid"),
    )
    with pytest.raises(GuardError):
        create_app(bad_cfg)

    cfg = _make_isolated_cfg(tmp_path)
    token = "secret_ui_token_test_value_123456"
    token_file = cfg.ui.resolved_token_file()
    app = create_app(cfg, token=token, allow_testclient_host=True)

    with TestClient(app) as client:
        # EC-16: token file created with mode 0600
        assert token_file.exists()
        assert _mode(token_file) == 0o600
        assert token_file.read_text(encoding="utf-8").strip() == token

        # EC-07: /health 200 OK with security headers
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.headers["x-content-type-options"] == "nosniff"
        assert h.headers["x-frame-options"] == "DENY"
        assert h.headers["referrer-policy"] == "no-referrer"

        # Pure-native HTML safety checks: zero CDN, zero innerHTML/outerHTML/document.write, zero leaked token
        page = client.get("/")
        assert page.status_code == 200
        html = page.text
        assert token not in html
        for forbidden in (
            "http://",
            "https://",
            "innerHTML",
            "outerHTML",
            "document.write",
            "insertAdjacentHTML",
            "eval(",
            "new Function",
        ):
            assert forbidden not in html, f"Forbidden pattern found in index.html: {forbidden}"

        # Also check template on disk
        assert INDEX_HTML_PATH.read_text(encoding="utf-8") == html

        # EC-13: Missing / wrong X-UI-Token -> 401 across ALL /api/* endpoints
        protected = [
            ("GET", "/api/batches"),
            ("GET", "/api/status"),
            ("GET", "/api/media/thumbnail?path=a.jpg"),
            ("PUT", "/api/batches/a/meta"),
            ("POST", "/api/stage"),
            ("POST", "/api/publish"),
            ("GET", "/api/screenshots/a.png"),
        ]
        for method, url in protected:
            r_missing = client.request(method, url)
            assert r_missing.status_code == 401, f"{method} {url} missing token -> {r_missing.status_code}"
            r_wrong = client.request(method, url, headers={"X-UI-Token": "wrong-token"})
            assert r_wrong.status_code == 401, f"{method} {url} wrong token -> {r_wrong.status_code}"

        # EC-13: Evil Host & Evil Origin -> 403
        for evil_host in ("evil.example", "evil.example:8095", "bad host", "127.0.0.1:99999"):
            r_host = client.get("/health", headers={"Host": evil_host})
            assert r_host.status_code == 403, f"evil Host {evil_host!r} -> {r_host.status_code}"

        for evil_origin in (
            "https://evil.example",
            "null",
            "http://127.0.0.1:9999",
            "http://127.0.0.1:8095/evil",
        ):
            r_orig = client.get(
                "/api/status",
                headers={"X-UI-Token": token, "Origin": evil_origin},
            )
            assert r_orig.status_code == 403, f"evil Origin {evil_origin!r} -> {r_orig.status_code}"

        # Valid Origin with and without trailing slash -> allowed
        for good_origin in ("http://127.0.0.1:8095", "http://127.0.0.1:8095/"):
            r_ok = client.get(
                "/api/status",
                headers={"X-UI-Token": token, "Origin": good_origin},
            )
            assert r_ok.status_code == 200, f"good Origin {good_origin!r} -> {r_ok.status_code}"

    # Token file cleaned up after shutdown
    assert not token_file.exists()


def test_ec02_ac03_ec07_ui_batches_empty_missing_coser_and_dedup_toggles(
    tmp_path: Path,
) -> None:
    """EC-02, AC-03, EC-07: Empty/missing inbox & missing coser_handle return 200; dedup toggles work offline."""
    cfg = _make_isolated_cfg(tmp_path)
    token = "tok_batches"
    headers = {"X-UI-Token": token}
    app = create_app(cfg, token=token, allow_testclient_host=True)

    with TestClient(app) as client:
        # Empty inbox -> 200 JSON
        r_empty = client.get("/api/batches", headers=headers)
        assert r_empty.status_code == 200
        assert r_empty.json()["batch_count"] == 0

        # Add two batches (both missing coser_handle)
        inbox = cfg.social.resolved_media_inbox()
        img1 = _save_jpeg(inbox / "乙醚" / "1" / "p1.jpg", color=(10, 10, 10), exif_date="2026:12:12 10:00:00")
        _save_jpeg(inbox / "乙醚" / "2" / "p2.jpg", color=(20, 20, 20), exif_date="2026:12:12 11:00:00")
        fp1, hashes1 = compute_batch_fingerprint([img1])
        PublishHistoryStore(cfg.social.resolved_publish_history_file()).record_publish(
            fingerprint=fp1,
            file_hashes=hashes1,
            batch_id="乙醚/1",
            status="PUBLISHED",
        )

        # Default: skips posted batch; missing coser_handle returns needs_input (no 500)
        r_skip = client.get("/api/batches", headers=headers)
        assert r_skip.status_code == 200
        data_skip = r_skip.json()
        assert data_skip["already_posted_skipped"] == 1
        assert [b["batch_id"] for b in data_skip["batches"]] == ["乙醚/2"]
        assert data_skip["batches"][0]["draft"]["status"] == "needs_input"

        # include_already_posted=true shows posted batch
        r_inc = client.get(
            "/api/batches?include_already_posted=true&force_redraft=false",
            headers=headers,
        )
        assert r_inc.status_code == 200
        by_id = {b["batch_id"]: b for b in r_inc.json()["batches"]}
        assert by_id["乙醚/1"]["already_posted"] is True
        assert by_id["乙醚/1"]["draft"]["skipped_already_posted"] is True

        # force_redraft=true clears skipped_already_posted
        r_force = client.get(
            "/api/batches?include_already_posted=true&force_redraft=true",
            headers=headers,
        )
        assert r_force.status_code == 200
        by_id_f = {b["batch_id"]: b for b in r_force.json()["batches"]}
        assert by_id_f["乙醚/1"]["draft"]["skipped_already_posted"] is False

        # Missing inbox dir returns 200 with warning
        shutil.rmtree(inbox)
        r_missing = client.get("/api/batches", headers=headers)
        assert r_missing.status_code == 200
        assert r_missing.json()["batch_count"] == 0
        assert r_missing.json()["warnings"]


def test_ac06_ec10_ec14_ec16_ui_thumbnail_guards_and_gps_stripping(
    tmp_path: Path,
) -> None:
    """AC-06, EC-10, EC-14, EC-16: Thumbnail blocks traversal/symlinks, rejects corrupt/missing, strips GPS/EXIF."""
    cfg = _make_isolated_cfg(tmp_path)
    inbox = cfg.social.resolved_media_inbox()
    token = "tok_thumb"
    headers = {"X-UI-Token": token}

    gps_img = _save_jpeg(
        inbox / "coser" / "gps.jpg",
        size=(300, 200),
        exif_date="2026:12:12 12:00:00",
        with_gps=True,
    )
    rgba_png = _save_png(inbox / "coser" / "alpha.png", mode="RGBA", color=(100, 150, 200, 180))
    corrupt_img = inbox / "coser" / "corrupt.jpg"
    corrupt_img.write_bytes(b"corrupt-bytes")
    txt_file = inbox / "coser" / "notes.txt"
    txt_file.write_text("hello", encoding="utf-8")

    outside = tmp_path / "outside.jpg"
    _save_jpeg(outside)
    escape_link = inbox / "coser" / "escape.jpg"
    escape_link.symlink_to(outside)
    dangling_link = inbox / "coser" / "dangling.jpg"
    dangling_link.symlink_to(tmp_path / "does_not_exist.jpg")

    orig_bytes = gps_img.read_bytes()
    orig_mtime = gps_img.stat().st_mtime_ns

    app = create_app(cfg, token=token, allow_testclient_host=True)
    with TestClient(app) as client:
        # EC-14: traversal, encoded traversal, backslash, absolute, symlinks -> 400/403
        for bad_path in (
            "../outside.jpg",
            "%2e%2e/outside.jpg",
            "%252e%252e/outside.jpg",
            "coser\\gps.jpg",
            str(outside),
            "coser/escape.jpg",
            "coser/dangling.jpg",
        ):
            r = client.get("/api/media/thumbnail", params={"path": bad_path}, headers=headers)
            assert r.status_code in (400, 403), f"bad thumbnail path {bad_path!r} -> {r.status_code}"

        # EC-10: missing -> 404, dir/unsupported/corrupt -> 400
        assert (
            client.get("/api/media/thumbnail", params={"path": "coser/missing.jpg"}, headers=headers).status_code
            == 404
        )
        assert (
            client.get("/api/media/thumbnail", params={"path": "coser"}, headers=headers).status_code
            == 400
        )
        assert (
            client.get("/api/media/thumbnail", params={"path": "coser/notes.txt"}, headers=headers).status_code
            == 400
        )
        assert (
            client.get("/api/media/thumbnail", params={"path": "coser/corrupt.jpg"}, headers=headers).status_code
            == 400
        )

        # AC-06: valid GPS JPEG returns stripped JPEG thumbnail; original file untouched
        r_ok = client.get("/api/media/thumbnail", params={"path": "coser/gps.jpg"}, headers=headers)
        assert r_ok.status_code == 200
        assert r_ok.headers["content-type"] == "image/jpeg"
        thumb = Image.open(io.BytesIO(r_ok.content))
        assert len(thumb.getexif()) == 0
        assert 0x8825 not in thumb.getexif()
        assert gps_img.read_bytes() == orig_bytes
        assert gps_img.stat().st_mtime_ns == orig_mtime

        # RGBA PNG converts cleanly to JPEG
        r_png = client.get("/api/media/thumbnail", params={"path": "coser/alpha.png"}, headers=headers)
        assert r_png.status_code == 200
        assert r_png.headers["content-type"] == "image/jpeg"


def test_ac07_ec03_ec04_ec05_ec14_ec16_ui_meta_update_draft_and_batch_meta(
    tmp_path: Path,
) -> None:
    """AC-07, EC-03, EC-04, EC-05, EC-14, EC-16: Meta validation, >64KB reject, symlink reject, 0600 saves."""
    cfg = _make_isolated_cfg(tmp_path)
    inbox = cfg.social.resolved_media_inbox()
    _save_jpeg(inbox / "coserU" / "1" / "p1.jpg", exif_date="2026:12:12 10:00:00")
    token = "tok_meta"
    headers = {"X-UI-Token": token}
    app = create_app(cfg, token=token, allow_testclient_host=True)

    with TestClient(app) as client:
        # Invalid JSON / non-object
        assert (
            client.put(
                "/api/batches/coserU/1/meta",
                content="{bad",
                headers={**headers, "Content-Type": "application/json"},
            ).status_code
            == 400
        )
        assert (
            client.put("/api/batches/coserU/1/meta", json=["not", "dict"], headers=headers).status_code
            == 400
        )

        # EC-05: invalid target, unknown field, invalid coser_handle, photo_tag_scope, schedule_at
        bad_payloads = [
            {"target": "invalid_target"},
            {"unknown_field": "x"},
            {"coser_handle": "@badhandle"},
            {"photo_tag_scope": "second"},
            {"schedule_at": "not-a-date"},
            {"extra_hashtags": [f"#tag{i}" for i in range(35)]},  # EC-03
        ]
        for bad in bad_payloads:
            r = client.put("/api/batches/coserU/1/meta", json=bad, headers=headers)
            assert r.status_code in (400, 422), f"bad meta {bad!r} -> {r.status_code}"

        # Traversal & depth > 2
        assert (
            client.put("/api/batches/a/b/c/meta", json={"coser_handle": "alice"}, headers=headers).status_code
            == 400
        )

        # Valid target="draft" writes 0600 files into .runtime/drafts/
        r_draft = client.put(
            "/api/batches/coserU/1/meta",
            json={
                "target": "draft",
                "coser_handle": "alice_cos",
                "extra_hashtags": ["#cosplay", "#ff"],
                "photo_tag_scope": "all",
                "schedule_at": "2026-12-30T20:00:00+08:00",
            },
            headers=headers,
        )
        assert r_draft.status_code == 200
        draft_files = r_draft.json()["draft_files"]
        assert _mode(Path(draft_files["json_path"])) == 0o600
        assert _mode(Path(draft_files["md_path"])) == 0o600

        # Valid target="batch_meta" writes 0600 batch_meta.yaml
        r_bm = client.put(
            "/api/batches/coserU/1/meta",
            json={"target": "batch_meta", "coser_handle": "alice_cos"},
            headers=headers,
        )
        assert r_bm.status_code == 200
        saved_meta = Path(r_bm.json()["saved_path"])
        assert saved_meta.name == "batch_meta.yaml"
        assert _mode(saved_meta) == 0o600

        # EC-04: >65536B serialized batch_meta.yaml rejected
        huge_yaml = "x" * (MAX_BATCH_META_BYTES + 1024)
        with pytest.MonkeyPatch.context() as mp:
            import src.ui.app as ui_app_mod

            mp.setattr(ui_app_mod.yaml, "safe_dump", lambda *a, **kw: huge_yaml)
            r_huge = client.put(
                "/api/batches/coserU/1/meta",
                json={"target": "batch_meta", "coser_handle": "alice_cos"},
                headers=headers,
            )
            assert r_huge.status_code == 422

        # EC-14: symlink batch_meta.yaml refused
        saved_meta.unlink()
        outside_meta = tmp_path / "outside_meta.yaml"
        outside_meta.write_text("coser_handle: evil\n", encoding="utf-8")
        saved_meta.symlink_to(outside_meta)
        r_sym = client.put(
            "/api/batches/coserU/1/meta",
            json={"target": "batch_meta", "coser_handle": "alice_cos"},
            headers=headers,
        )
        assert r_sym.status_code in (400, 403)


def test_ac07_ec07_ui_status_all_five_states_offline(tmp_path: Path) -> None:
    """AC-07, EC-07: GET /api/status aggregates all 5 states offline without leaking confirm_token."""
    cfg = _make_isolated_cfg(tmp_path)
    img = _save_jpeg(cfg.social.resolved_media_inbox() / "s.jpg")
    queue_file = cfg.scheduler.resolved_queue_file()
    store = ScheduleStore(queue_file)
    now = datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(days=1)

    # Draft
    drafts_dir = queue_file.parent / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    (drafts_dir / "d1.json").write_text(
        json.dumps({"batch_id": "d1", "confirm_token": "MUST_STRIP"}), encoding="utf-8"
    )

    # PENDING_APPROVAL
    store.create_pending_job(media_paths=[str(img)], caption="pending", schedule_at=now.isoformat())

    # SCHEDULED (also present in publish_history with same job_id -> deduped)
    j_sch = store.create_pending_job(media_paths=[str(img)], caption="sched", schedule_at=now.isoformat())
    store.approve_by_token(j_sch.confirm_token)

    # PUBLISHED
    j_pub = store.create_pending_job(media_paths=[str(img)], caption="pub", schedule_at=now.isoformat())
    store.approve_by_token(j_pub.confirm_token)
    store.update_job_status(j_pub.job_id, JobStatus.PUBLISHED)

    # PAUSED_AUTH_REQUIRED
    j_auth = store.create_pending_job(media_paths=[str(img)], caption="auth", schedule_at=now.isoformat())
    store.approve_by_token(j_auth.confirm_token)
    store.update_job_status(j_auth.job_id, JobStatus.PAUSED_AUTH_REQUIRED, last_error="login needed")

    history = PublishHistoryStore(cfg.social.resolved_publish_history_file())
    history.record_publish(fingerprint="fp_sched_dup", job_id=j_sch.job_id, status="SCHEDULED")
    history.record_publish(fingerprint="fp_pub_hist", status="PUBLISHED", batch_id="hist_only")

    token = "tok_status"
    app = create_app(cfg, token=token, allow_testclient_host=True)
    with TestClient(app) as client:
        r = client.get("/api/status", headers={"X-UI-Token": token})
        assert r.status_code == 200
        body = r.json()
        counts = body["counts"]
        assert counts["DRAFT"] == 1
        assert counts["PENDING_APPROVAL"] == 1
        assert counts["SCHEDULED"] == 1
        assert counts["PUBLISHED"] == 2
        assert counts["PAUSED_AUTH_REQUIRED"] == 1
        assert "MUST_STRIP" not in json.dumps(body)


def test_ac07_ec03_ec08_ec15_ui_stage_and_two_stage_publish_redline(
    tmp_path: Path,
) -> None:
    """AC-07, EC-03, EC-08, EC-15: Stage limits, auth pause, strict confirmed===True & confirm_token redline."""
    cfg = _make_isolated_cfg(tmp_path)
    inbox = cfg.social.resolved_media_inbox()
    shots = cfg.social.resolved_screenshots_dir()
    preview_png = _save_png(shots / "preview_1.png")
    imgs = [_save_jpeg(inbox / "st" / f"{i}.jpg") for i in range(11)]
    rel_imgs = [f"st/{i}.jpg" for i in range(11)]

    stage_mode: dict[str, str] = {"mode": "ok"}
    publish_calls: list[dict[str, Any]] = []

    async def _stage_handler(**kwargs: Any) -> dict[str, Any]:
        if stage_mode["mode"] == "login_required":
            return {
                "status": "login_required",
                "confirm_token": "should_be_stripped",
                "message": "Please login",
            }
        return {
            "status": "staged_pending_confirmation",
            "confirm_token": "tok_single_use_999",
            "preview_screenshot": str(preview_png),
        }

    def _publish_handler(*, confirm_token: str, platform: str) -> dict[str, Any]:
        publish_calls.append({"confirm_token": confirm_token, "platform": platform})
        return {"status": "published", "platform": platform}

    token = "tok_stage"
    headers = {"X-UI-Token": token}
    app = create_app(
        cfg,
        token=token,
        stage_handler=_stage_handler,
        publish_handler=_publish_handler,
        allow_testclient_host=True,
    )

    with TestClient(app) as client:
        # EC-03: >10 media, caption >2200, hashtags >30
        assert (
            client.post("/api/stage", json={"media_paths": rel_imgs, "caption": "ok"}, headers=headers).status_code
            == 422
        )
        assert (
            client.post(
                "/api/stage",
                json={"media_paths": ["st/0.jpg"], "caption": "a" * (MAX_CAPTION_LENGTH + 1)},
                headers=headers,
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/stage",
                json={
                    "media_paths": ["st/0.jpg"],
                    "caption": "hi",
                    "extra_hashtags": [f"#t{i}" for i in range(31)],
                },
                headers=headers,
            ).status_code
            == 422
        )

        # EC-08: login_required -> PAUSED_AUTH_REQUIRED, confirm_token stripped, zero fake PUBLISHED
        stage_mode["mode"] = "login_required"
        r_auth = client.post(
            "/api/stage",
            json={"media_paths": ["st/0.jpg"], "caption": "hi"},
            headers=headers,
        )
        assert r_auth.status_code == 200
        assert r_auth.json()["status"] == "PAUSED_AUTH_REQUIRED"
        assert "confirm_token" not in r_auth.json()
        assert PublishHistoryStore(cfg.social.resolved_publish_history_file()).list_entries() == []

        # Normal stage returns preview_screenshot_url + confirm_token
        stage_mode["mode"] = "ok"
        r_stage = client.post(
            "/api/stage",
            json={"media_paths": ["st/0.jpg"], "caption": "hi"},
            headers=headers,
        )
        assert r_stage.status_code == 200
        st_data = r_stage.json()
        assert st_data["confirm_token"] == "tok_single_use_999"
        assert st_data["preview_screenshot_url"] == "/api/screenshots/preview_1.png"

        # EC-15: Missing confirm_token or confirmed != boolean True rejected; handler NOT called
        bad_pub_payloads = [
            {"confirm_token": "tok_single_use_999"},
            {"confirm_token": "tok_single_use_999", "confirmed": False},
            {"confirm_token": "tok_single_use_999", "confirmed": "true"},
            {"confirm_token": "tok_single_use_999", "confirmed": 1},
            {"confirm_token": "", "confirmed": True},
            {"confirmed": True},
        ]
        for bad in bad_pub_payloads:
            r_bad = client.post("/api/publish", json=bad, headers=headers)
            assert r_bad.status_code in (400, 403), f"bad publish {bad!r} -> {r_bad.status_code}"
        assert publish_calls == []

        # Valid confirm_token + confirmed=True calls publish_handler once
        r_pub = client.post(
            "/api/publish",
            json={
                "confirm_token": "tok_single_use_999",
                "confirmed": True,
                "platform": "instagram",
            },
            headers=headers,
        )
        assert r_pub.status_code == 200
        assert r_pub.json()["status"] == "published"
        assert publish_calls == [{"confirm_token": "tok_single_use_999", "platform": "instagram"}]


def test_ac06_ec14_ui_screenshots_guard_and_serve(tmp_path: Path) -> None:
    """AC-06, EC-14: Screenshots endpoint serves valid PNG and blocks traversal/symlinks/unsupported/missing."""
    cfg = _make_isolated_cfg(tmp_path)
    shots = cfg.social.resolved_screenshots_dir()
    _save_png(shots / "ok.png")
    (shots / "note.txt").write_text("hi", encoding="utf-8")
    outside_png = tmp_path / "outside.png"
    _save_png(outside_png)
    (shots / "sym.png").symlink_to(outside_png)

    token = "tok_shots"
    headers = {"X-UI-Token": token}
    app = create_app(cfg, token=token, allow_testclient_host=True)
    with TestClient(app) as client:
        r_ok = client.get("/api/screenshots/ok.png", headers=headers)
        assert r_ok.status_code == 200
        assert r_ok.headers["content-type"] == "image/png"

        assert client.get("/api/screenshots/missing.png", headers=headers).status_code == 404
        assert client.get("/api/screenshots/note.txt", headers=headers).status_code == 400
        assert client.get("/api/screenshots/sym.png", headers=headers).status_code == 403
        assert client.get("/api/screenshots/..evil.png", headers=headers).status_code == 403
        assert client.get("/api/screenshots/.hidden.png", headers=headers).status_code == 403
        assert client.get("/api/screenshots/%2e%2e%2foutside.png", headers=headers).status_code in (403, 404)


# ---------------------------------------------------------------------------
# 7. scripts/agy-daemon UI lifecycle (AC-08, EC-06, EC-12, EC-16)
# ---------------------------------------------------------------------------


def test_ac08_ec06_ec12_ec16_agy_daemon_ui_lifecycle_and_default_up_isolation(
    tmp_path: Path,
) -> None:
    """AC-08, EC-06, EC-12, EC-16: agy-daemon up ui / status / down ui idempotent, 0600 token, default up excludes ui/chrome."""
    fake_repo = tmp_path / "repo"
    scripts_dir = fake_repo / "scripts"
    venv_bin = fake_repo / ".venv" / "bin"
    runtime_dir = fake_repo / ".runtime"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    venv_bin.mkdir(parents=True, exist_ok=True)
    runtime_dir.mkdir(parents=True, exist_ok=True)

    daemon_copy = scripts_dir / "agy-daemon"
    shutil.copy2(DAEMON_SCRIPT, daemon_copy)
    daemon_copy.chmod(0o755)

    # Stub .venv/bin/python acting as a lightweight loopback /health server with 0600 ui.token lifecycle
    stub_py = venv_bin / "python"
    stub_py.write_text(
        """#!/usr/bin/env python3
import http.server
import os
from pathlib import Path
import signal
import sys

args = sys.argv[1:]
host = args[args.index("--host") + 1]
port = int(args[args.index("--port") + 1])
runtime = Path(os.environ["LOCAL_AGENT_RUNTIME_DIR"])
runtime.mkdir(parents=True, exist_ok=True)
token_file = runtime / "ui.token"
token_file.write_text("stub_daemon_token\\n", encoding="utf-8")
os.chmod(token_file, 0o600)

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()
    def log_message(self, format, *args):
        return

server = http.server.HTTPServer((host, port), Handler)

def _stop(signum, frame):
    token_file.unlink(missing_ok=True)
    server.server_close()
    sys.exit(0)

signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)
server.serve_forever()
""",
        encoding="utf-8",
    )
    stub_py.chmod(0o755)

    ui_port = _find_free_port()
    base_env = {
        **os.environ,
        "LOCAL_AGENT_REPO_ROOT": str(fake_repo),
        "LOCAL_AGENT_HOME": str(fake_repo),
        "LOCAL_AGENT_RUNTIME_DIR": str(runtime_dir),
        "UI_HOST": "127.0.0.1",
        "UI_PORT": str(ui_port),
        "UI_START_TIMEOUT": "10",
        "DAEMON_STOP_TIMEOUT": "5",
    }

    def _run(*cmd: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(daemon_copy), *cmd],
            cwd=str(fake_repo),
            env={**base_env, **(env_override or {})},
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    # AC-08: default up help & cmd_up never includes ui or chrome
    help_res = _run("help")
    assert help_res.returncode == 0
    assert "llm        LLM stack (llama + bridge; zero Chrome, zero UI)" in help_res.stdout
    daemon_text = daemon_copy.read_text(encoding="utf-8")
    assert "llm)       services=(llama bridge) ;;" in daemon_text
    assert "all)       services=(llama bridge chrome scheduler) ;;" in daemon_text

    try:
        # EC-06: non-loopback UI_HOST refused
        bad_host = _run("up", "ui", env_override={"UI_HOST": "0.0.0.0"})
        assert bad_host.returncode != 0
        assert "loopback" in bad_host.stderr.lower()
        assert not (runtime_dir / "ui.pid").exists()
        assert not (runtime_dir / "ui.token").exists()

        # AC-08: up ui starts cleanly, writes PID + 0600 token + serves /health 200
        up1 = _run("up", "ui")
        assert up1.returncode == 0, up1.stderr
        pid_file = runtime_dir / "ui.pid"
        token_file = runtime_dir / "ui.token"
        assert pid_file.exists()
        pid1 = int(pid_file.read_text(encoding="utf-8").strip())
        assert token_file.exists()
        assert _mode(token_file) == 0o600
        with urlopen(f"http://127.0.0.1:{ui_port}/health", timeout=2) as resp:
            assert resp.status == 200

        # EC-12: second up ui is idempotent (same PID)
        up2 = _run("up", "ui")
        assert up2.returncode == 0
        assert "Already running" in up2.stdout
        assert int(pid_file.read_text(encoding="utf-8").strip()) == pid1

        # status reports ui RUNNING and token mode 0600
        st = _run("status")
        assert st.returncode == 0
        assert "ui" in st.stdout
        assert "RUNNING" in st.stdout
        assert "0600" in st.stdout

        # AC-08: down ui stops PID and cleans ui.token & ui.pid
        down1 = _run("down", "ui")
        assert down1.returncode == 0, down1.stderr
        assert not pid_file.exists()
        assert not token_file.exists()
        with pytest.raises(ProcessLookupError):
            os.kill(pid1, 0)

        # EC-12: second down ui is idempotent
        down2 = _run("down", "ui")
        assert down2.returncode == 0
        assert "Already stopped" in down2.stdout
    finally:
        # Guarantee zero orphan stub process even if an assertion failed
        _run("down", "ui")
