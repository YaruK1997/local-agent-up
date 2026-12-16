"""Unit tests for ScheduleWorker execution, retries, media checks, and auth pauses."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from src.config import AppConfig
from src.platforms.base import SocialPlatformAdapter
from src.scheduler.models import JobStatus
from src.scheduler.store import ScheduleStore
from src.scheduler.worker import ScheduleWorker, get_worker_status, main as worker_main


class FakeSocialAdapter(SocialPlatformAdapter):
    platform_name = "instagram"

    def __init__(self) -> None:
        self.session_payload: dict[str, Any] = {"platform": "instagram", "status": "authenticated"}
        self.stage_payload: dict[str, Any] = {
            "platform": "instagram",
            "status": "staged_pending_confirmation",
            "confirm_token": "pub_fake_1",
            "resolved_mentions": ["@alice"],
            "unresolved_mentions": [],
        }
        self.publish_payload: dict[str, Any] = {"platform": "instagram", "status": "published"}
        self.stage_error: Exception | None = None
        self.publish_error: Exception | None = None
        self.stage_calls: list[dict[str, Any]] = []
        self.publish_calls: list[str] = []

    async def check_session(self) -> dict[str, Any]:
        return dict(self.session_payload)

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        return {"target": target, "limit": limit}

    async def stage_post(
        self,
        media_paths: list[str],
        caption: str,
        aspect_ratio: str = "original",
        alt_text: str | None = None,
        location: str | None = None,
        hashtags: list[str] | None = None,
        hashtag_placement: str = "block",
        mentions: list[str] | None = None,
        mention_mode: str = "typeahead",
        schedule_at: str | None = None,
        schedule_mode: str = "local_queue",
    ) -> dict[str, Any]:
        self.stage_calls.append(
            {
                "media_paths": media_paths,
                "caption": caption,
                "mention_mode": mention_mode,
                "schedule_mode": schedule_mode,
            }
        )
        if self.stage_error is not None:
            raise self.stage_error
        return dict(self.stage_payload)

    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        self.publish_calls.append(confirm_token)
        if self.publish_error is not None:
            raise self.publish_error
        return dict(self.publish_payload)


def _setup_cfg_and_media(tmp_path: Path) -> tuple[AppConfig, Path]:
    inbox = tmp_path / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    media = inbox / "photo.jpg"
    media.write_bytes(b"\xff\xd8\xff\xe0dummy")

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.scheduler.queue_file = str(tmp_path / "runtime" / "schedule_queue.json")
    cfg.scheduler.pid_file = str(tmp_path / "runtime" / "scheduler.pid")
    cfg.scheduler.retry_backoff_sec = 1
    cfg.scheduler.poll_interval_sec = 1
    return cfg, media


@pytest.mark.asyncio
async def test_t_r1_ac_08_and_t_r2_ec_11_worker_publishes_due_job(tmp_path: Path) -> None:
    """T-R1-AC-08 & T-R2-EC-11: Worker claims due SCHEDULED job atomically and transitions to PUBLISHED."""
    cfg, media = _setup_cfg_and_media(tmp_path)
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    now = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    job = store.create_pending_job(
        media_paths=[str(media)],
        caption="Hello @alice #coffee",
        schedule_at=(now - timedelta(seconds=10)).isoformat(),
        mentions=["@alice"],
        hashtags=["#coffee"],
    )
    store.approve_by_token(job.confirm_token or "")

    adapter = FakeSocialAdapter()
    worker = ScheduleWorker(cfg, store, adapter, now_fn=lambda: now)
    results = await worker.process_due_jobs_once()

    assert len(results) == 1
    assert results[0]["status"] == JobStatus.PUBLISHED.value
    assert adapter.publish_calls == ["pub_fake_1"]

    stored = store.get_job(job.job_id)
    assert stored is not None
    assert stored.status == JobStatus.PUBLISHED
    assert stored.resolved_mentions == ["@alice"]
    assert stored.published_at == now.isoformat()

    # Subsequent poll finds nothing due
    assert await worker.process_due_jobs_once() == []


@pytest.mark.asyncio
async def test_t_r2_ec_08_worker_retries_up_to_2_then_marks_failed(tmp_path: Path) -> None:
    """T-R2-EC-08: Transient CDP/network failure retries with backoff up to max_retries=2, then FAILED."""
    cfg, media = _setup_cfg_and_media(tmp_path)
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    now = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    job = store.create_pending_job(
        media_paths=[str(media)],
        caption="Retry test",
        schedule_at=(now - timedelta(seconds=5)).isoformat(),
        max_retries=2,
    )
    store.approve_by_token(job.confirm_token or "")

    adapter = FakeSocialAdapter()
    adapter.stage_error = RuntimeError("CDP connection dropped")
    sleeps: list[float] = []

    async def fake_sleep(sec: float) -> None:
        sleeps.append(sec)

    worker = ScheduleWorker(cfg, store, adapter, now_fn=lambda: now, sleep_fn=fake_sleep)

    r1 = await worker.process_due_jobs_once()
    assert r1[0]["status"] == JobStatus.SCHEDULED.value
    assert r1[0]["retry_count"] == 1

    r2 = await worker.process_due_jobs_once()
    assert r2[0]["status"] == JobStatus.SCHEDULED.value
    assert r2[0]["retry_count"] == 2

    r3 = await worker.process_due_jobs_once()
    assert r3[0]["status"] == JobStatus.FAILED.value
    assert sleeps == [1.0, 2.0]
    stored = store.get_job(job.job_id)
    assert stored is not None and stored.status == JobStatus.FAILED
    assert "CDP connection dropped" in (stored.last_error or "")


@pytest.mark.asyncio
async def test_t_r2_ec_09_worker_marks_failed_media_missing_without_retry(tmp_path: Path) -> None:
    """T-R2-EC-09: Deleted/missing media before execution marks FAILED_MEDIA_MISSING without retry."""
    cfg, media = _setup_cfg_and_media(tmp_path)
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    now = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    job = store.create_pending_job(
        media_paths=[str(media)],
        caption="Missing media",
        schedule_at=(now - timedelta(seconds=5)).isoformat(),
    )
    store.approve_by_token(job.confirm_token or "")
    media.unlink()

    adapter = FakeSocialAdapter()
    worker = ScheduleWorker(cfg, store, adapter, now_fn=lambda: now)
    results = await worker.process_due_jobs_once()

    assert results[0]["status"] == JobStatus.FAILED_MEDIA_MISSING.value
    assert adapter.stage_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("auth_status", ["login_required", "human_verification_required"])
async def test_t_r2_ec_13_worker_pauses_on_login_or_2fa_never_bypasses(
    tmp_path: Path, auth_status: str
) -> None:
    """T-R2-EC-13: Login or 2FA challenge pauses job as PAUSED_AUTH_REQUIRED with zero bypass."""
    cfg, media = _setup_cfg_and_media(tmp_path)
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    now = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    job = store.create_pending_job(
        media_paths=[str(media)],
        caption="Auth pause",
        schedule_at=(now - timedelta(seconds=5)).isoformat(),
    )
    store.approve_by_token(job.confirm_token or "")

    adapter = FakeSocialAdapter()
    adapter.session_payload = {
        "platform": "instagram",
        "status": auth_status,
        "message": "Manual login/2FA required",
    }
    worker = ScheduleWorker(cfg, store, adapter, now_fn=lambda: now)
    results = await worker.process_due_jobs_once()

    assert results[0]["status"] == JobStatus.PAUSED_AUTH_REQUIRED.value
    assert adapter.stage_calls == []
    assert adapter.publish_calls == []


@pytest.mark.asyncio
async def test_worker_run_forever_and_status_cli(tmp_path: Path) -> None:
    """Verify run_forever PID lifecycle, get_worker_status, publish_error retry, and auth pauses."""
    cfg, media = _setup_cfg_and_media(tmp_path)
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    store.ensure_initialized()

    adapter = FakeSocialAdapter()
    stop_event = asyncio.Event()

    async def fake_sleep(_sec: float) -> None:
        stop_event.set()

    worker = ScheduleWorker(cfg, store, adapter, sleep_fn=fake_sleep)
    await worker.run_forever(stop_event=stop_event)
    assert not cfg.scheduler.resolved_pid_file().exists()

    status = get_worker_status(cfg)
    assert status["running"] is False
    assert status["queue_permissions"] == "0o600"
    assert status["poll_interval_sec"] <= 15

    # Active PID & invalid PID branches in get_worker_status
    import os
    pid_file = cfg.scheduler.resolved_pid_file()
    pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
    assert get_worker_status(cfg)["running"] is True
    pid_file.write_text("not-a-pid\n", encoding="utf-8")
    assert get_worker_status(cfg)["running"] is False
    pid_file.unlink(missing_ok=True)

    # Test stage_post returning human_verification_required and missing confirm_token
    now = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))
    j_auth = store.create_pending_job([str(media)], "auth stage", (now - timedelta(seconds=5)).isoformat())
    store.approve_by_token(j_auth.confirm_token or "")
    adapter.stage_payload = {"status": "human_verification_required", "message": "2FA challenge"}
    res_auth = await ScheduleWorker(cfg, store, adapter, now_fn=lambda: now).process_due_jobs_once()
    assert res_auth[0]["status"] == JobStatus.PAUSED_AUTH_REQUIRED.value

    j_notok = store.create_pending_job([str(media)], "no token", (now - timedelta(seconds=5)).isoformat(), max_retries=0)
    store.approve_by_token(j_notok.confirm_token or "")
    adapter.stage_payload = {"status": "staged_pending_confirmation"}
    res_notok = await ScheduleWorker(cfg, store, adapter, now_fn=lambda: now).process_due_jobs_once()
    assert res_notok[0]["status"] == JobStatus.FAILED.value

    # Test publish_error retry path
    j_pub_err = store.create_pending_job([str(media)], "pub err", (now - timedelta(seconds=5)).isoformat(), max_retries=1)
    store.approve_by_token(j_pub_err.confirm_token or "")
    adapter.stage_payload = {"status": "staged_pending_confirmation", "confirm_token": "pub_ok"}
    adapter.publish_error = RuntimeError("publish network error")
    res_pub_err = await ScheduleWorker(cfg, store, adapter, now_fn=lambda: now, sleep_fn=fake_sleep).process_due_jobs_once()
    assert res_pub_err[0]["status"] == JobStatus.SCHEDULED.value
    assert res_pub_err[0]["retry_count"] == 1


def test_worker_cli_status_and_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify --status and --once CLI entrypoints synchronously."""
    cfg, _ = _setup_cfg_and_media(tmp_path)
    ScheduleStore(cfg.scheduler.resolved_queue_file()).ensure_initialized()
    monkeypatch.setattr("src.scheduler.worker.load_config", lambda _path=None: cfg)
    assert worker_main(["--status"]) == 0
    assert worker_main(["--once"]) == 0
