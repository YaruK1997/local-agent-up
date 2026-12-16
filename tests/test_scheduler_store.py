"""Unit and concurrency tests for scheduler models, timezone handling, and ScheduleStore."""

from __future__ import annotations

import json
import stat
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from src.browser.guards import GuardError
from src.config import AppConfig, load_config
from src.scheduler.models import JobStatus, parse_iso_datetime, parse_schedule_time
from src.scheduler.store import ScheduleStore


def test_t_r1_ac_06_and_ac_07_pending_approval_and_single_use_token(tmp_path: Path) -> None:
    """T-R1-AC-06 & T-R1-AC-07: Create PENDING_APPROVAL job, approve once via confirm_token, reject reuse."""
    queue_path = tmp_path / "runtime" / "schedule_queue.json"
    store = ScheduleStore(queue_path)
    store.ensure_initialized()

    future_dt = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=2)).isoformat()
    job = store.create_pending_job(
        media_paths=["/tmp/inbox/pic.jpg"],
        caption="Scheduled post #coffee",
        schedule_at=future_dt,
        hashtags=["#coffee"],
        mentions=["@alice"],
        preview_screenshot_path="/tmp/shots/preview.png",
    )
    assert job.status == JobStatus.PENDING_APPROVAL
    assert job.confirm_token is not None and job.confirm_token.startswith("sch_")
    assert store.has_token(job.confirm_token) is True

    approved = store.approve_by_token(job.confirm_token)
    assert approved.status == JobStatus.SCHEDULED
    assert approved.confirm_token is None
    assert store.has_token(job.confirm_token) is False

    # Token reuse must fail
    with pytest.raises(GuardError):
        store.approve_by_token(job.confirm_token)
    with pytest.raises(GuardError):
        store.approve_by_token("")


def test_t_r2_ec_02_naive_schedule_at_applies_default_timezone() -> None:
    """T-R2-EC-02: Naive ISO-8601 schedule_at attaches default_timezone (Asia/Taipei)."""
    now = datetime(2026, 12, 16, 10, 0, tzinfo=ZoneInfo("Asia/Taipei"))
    parsed = parse_schedule_time("2026-12-16T12:30:00", default_timezone="Asia/Taipei", now=now)
    assert parsed.tzinfo == ZoneInfo("Asia/Taipei")
    assert parsed.isoformat() == "2026-12-16T12:30:00+08:00"

    utc_parsed = parse_schedule_time("2026-12-16T05:00:00Z", default_timezone="Asia/Taipei", now=now)
    assert utc_parsed.utcoffset() == timedelta(0)

    naive_now = datetime(2026, 12, 16, 10, 0)
    parsed_naive_now = parse_schedule_time("2026-12-16T12:30:00", now=naive_now)
    assert parsed_naive_now.tzinfo == ZoneInfo("Asia/Taipei")


def test_t_r2_ec_06_invalid_past_and_ig_native_bounds_rejected() -> None:
    """T-R2-EC-06: Reject non-ISO, past/present timestamps, and ig_native outside [+20m, +75d]."""
    now = datetime(2026, 12, 16, 10, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    for bad in ["", "   ", "not-a-date", "2026-12-16"]:
        with pytest.raises(GuardError):
            parse_schedule_time(bad, now=now)

    with pytest.raises(GuardError):
        parse_iso_datetime("")

    with pytest.raises(GuardError, match="future"):
        parse_schedule_time("2026-12-16T09:59:00+08:00", now=now)
    with pytest.raises(GuardError, match="future"):
        parse_schedule_time("2026-12-16T10:00:00+08:00", now=now)

    # ig_native boundaries
    with pytest.raises(GuardError, match="20 minutes"):
        parse_schedule_time((now + timedelta(minutes=19)).isoformat(), now=now, mode="ig_native")
    with pytest.raises(GuardError, match="75 days"):
        parse_schedule_time((now + timedelta(days=75, minutes=1)).isoformat(), now=now, mode="ig_native")

    ok_min = parse_schedule_time((now + timedelta(minutes=20)).isoformat(), now=now, mode="ig_native")
    ok_max = parse_schedule_time((now + timedelta(days=75)).isoformat(), now=now, mode="ig_native")
    assert ok_min > now and ok_max > now


def test_t_r2_ec_10_atomic_0600_write_and_corrupt_json_backup(tmp_path: Path) -> None:
    """T-R2-EC-10: Queue file stays 0600; corrupt JSON is backed up to *.corrupt.{ts} and recovers empty."""
    queue_path = tmp_path / "schedule_queue.json"
    store = ScheduleStore(queue_path)
    store.ensure_initialized()
    assert stat.S_IMODE(queue_path.stat().st_mode) == 0o600

    queue_path.write_text("{broken json!!!", encoding="utf-8")
    jobs = store.list_jobs()
    assert jobs == []

    backups = list(tmp_path.glob("schedule_queue.json.corrupt.*"))
    assert len(backups) == 1
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600
    assert stat.S_IMODE(queue_path.stat().st_mode) == 0o600

    # Invalid top-level schema also backs up safely
    queue_path.write_text(json.dumps({"wrong": []}), encoding="utf-8")
    assert store.list_jobs() == []
    assert len(list(tmp_path.glob("schedule_queue.json.corrupt.*"))) == 2


def test_t_r2_ec_11_flock_atomic_claim_due_jobs_no_double_claim(tmp_path: Path) -> None:
    """T-R2-EC-11: Concurrent claim_due_jobs across threads claims each due job at most once."""
    queue_path = tmp_path / "schedule_queue.json"
    store = ScheduleStore(queue_path)
    now = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))

    due_at = (now - timedelta(minutes=1)).isoformat()
    future_at = (now + timedelta(hours=3)).isoformat()

    j_due = store.create_pending_job(["/tmp/a.jpg"], "due", due_at)
    store.approve_by_token(j_due.confirm_token or "")
    j_future = store.create_pending_job(["/tmp/b.jpg"], "future", future_at)
    store.approve_by_token(j_future.confirm_token or "")
    # Unapproved job must never be claimed even if due
    store.create_pending_job(["/tmp/c.jpg"], "unapproved", due_at)

    def _claim() -> list[str]:
        return [j.job_id for j in store.claim_due_jobs(now=now)]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: _claim(), range(6)))

    claimed_ids = [jid for batch in results for jid in batch]
    assert claimed_ids == [j_due.job_id]
    fetched = store.get_job(j_due.job_id)
    assert fetched is not None and fetched.status == JobStatus.RUNNING


def test_t_r2_ec_12_cancel_retry_and_state_guards(tmp_path: Path) -> None:
    """T-R2-EC-12: Reject cancelling RUNNING/PUBLISHED/CANCELLED/FAILED* jobs; allow retry from failed/paused."""
    store = ScheduleStore(tmp_path / "schedule_queue.json")
    now = datetime.now(ZoneInfo("Asia/Taipei"))

    j1 = store.create_pending_job(["/tmp/a.jpg"], "one", (now + timedelta(hours=1)).isoformat())
    cancelled = store.cancel_job(j1.job_id)
    assert cancelled.status == JobStatus.CANCELLED
    assert cancelled.confirm_token is None

    with pytest.raises(GuardError):
        store.cancel_job(j1.job_id)
    with pytest.raises(GuardError):
        store.cancel_job("job_missing")

    j2 = store.create_pending_job(["/tmp/b.jpg"], "two", (now - timedelta(minutes=1)).isoformat())
    store.approve_by_token(j2.confirm_token or "")
    store.claim_due_jobs(now=now)  # RUNNING
    with pytest.raises(GuardError):
        store.cancel_job(j2.job_id)

    store.update_job_status(j2.job_id, JobStatus.FAILED, retry_count=2, last_error="cdp timeout")
    with pytest.raises(GuardError):
        store.cancel_job(j2.job_id)

    retried = store.retry_job(j2.job_id)
    assert retried.status == JobStatus.SCHEDULED
    assert retried.retry_count == 0
    assert retried.last_error is None

    with pytest.raises(GuardError):
        store.retry_job(j2.job_id)
    with pytest.raises(GuardError):
        store.retry_job("job_missing")
    with pytest.raises(GuardError):
        store.update_job_status("job_missing", JobStatus.FAILED)

    assert store.list_jobs(JobStatus.SCHEDULED)[0].job_id == j2.job_id
    assert store.list_jobs("invalid_status") == []
    assert store.get_job("job_missing") is None


def test_scheduler_config_resolution(tmp_path: Path) -> None:
    """Verify SchedulerConfig defaults and relative/absolute path resolution."""
    cfg = load_config("config/settings.yaml")
    assert cfg.scheduler.poll_interval_sec <= 15
    assert cfg.scheduler.default_timezone == "Asia/Taipei"

    custom = AppConfig()
    custom.scheduler.queue_file = "rel/queue.json"
    custom.scheduler.pid_file = "rel/worker.pid"
    assert custom.scheduler.resolved_queue_file(tmp_path) == (tmp_path / "rel" / "queue.json").resolve()
    assert custom.scheduler.resolved_pid_file(tmp_path) == (tmp_path / "rel" / "worker.pid").resolve()
