"""Flock-synchronized, atomic JSON queue store for scheduled posts."""

from __future__ import annotations

import fcntl
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from src.browser.guards import GuardError
from src.scheduler.models import (
    JobStatus,
    MentionMode,
    ScheduleJob,
    ScheduleMode,
    parse_iso_datetime,
)

_DEFAULT_TIMEZONE = "Asia/Taipei"
_QUEUE_FILE_MODE = 0o600


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScheduleStore:
    """Persistent schedule job store backed by an flock-guarded atomic JSON file."""

    def __init__(
        self,
        queue_path: Path | str,
        lock_path: Path | str | None = None,
    ) -> None:
        self.queue_path = Path(queue_path)
        self.lock_path = (
            Path(lock_path) if lock_path is not None else self.queue_path.with_suffix(".lock")
        )

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.lock_path, "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _save_jobs_unlocked(self, jobs: list[ScheduleJob]) -> None:
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"jobs": [job.model_dump(mode="json") for job in jobs]}
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.queue_path.parent,
                prefix=f".{self.queue_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(serialized)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.chmod(tmp_path, _QUEUE_FILE_MODE)
            os.replace(tmp_path, self.queue_path)
            os.chmod(self.queue_path, _QUEUE_FILE_MODE)
        except Exception:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    def _backup_corrupt_unlocked(self) -> None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        corrupt_path = Path(f"{self.queue_path}.corrupt.{ts}")
        if self.queue_path.exists():
            os.replace(self.queue_path, corrupt_path)
            os.chmod(corrupt_path, _QUEUE_FILE_MODE)
        self._save_jobs_unlocked([])

    def _load_jobs_unlocked(self) -> list[ScheduleJob]:
        if not self.queue_path.exists():
            return []

        try:
            raw_text = self.queue_path.read_text(encoding="utf-8")
            data = json.loads(raw_text)
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                raise ValueError("Schedule queue JSON must be an object with a 'jobs' list.")
            return [ScheduleJob.model_validate(item) for item in data["jobs"]]
        except (json.JSONDecodeError, UnicodeDecodeError, ValidationError, ValueError, TypeError):
            self._backup_corrupt_unlocked()
            return []

    def ensure_initialized(self) -> None:
        """Create an empty 0600 queue file if absent, or validate/recover an existing one."""
        with self._locked():
            if not self.queue_path.exists():
                self._save_jobs_unlocked([])
            else:
                self._load_jobs_unlocked()
                os.chmod(self.queue_path, _QUEUE_FILE_MODE)

    def create_pending_job(
        self,
        media_paths: list[str],
        caption: str,
        schedule_at: str,
        platform: str = "instagram",
        aspect_ratio: str = "original",
        alt_text: str | None = None,
        location: str | None = None,
        hashtags: list[str] | None = None,
        mentions: list[str] | None = None,
        mention_mode: MentionMode = "typeahead",
        schedule_mode: ScheduleMode = "local_queue",
        preview_screenshot_path: str | None = None,
        max_retries: int = 2,
        collaborator: str | None = None,
        verification_summary: dict[str, Any] | None = None,
    ) -> ScheduleJob:
        """Create and persist a new PENDING_APPROVAL job with a single-use confirm_token."""
        now_iso = _now_iso()
        job = ScheduleJob(
            job_id=f"job_{secrets.token_hex(6)}",
            platform=platform,
            media_paths=list(media_paths),
            caption=caption,
            aspect_ratio=aspect_ratio,
            alt_text=alt_text,
            location=location,
            hashtags=list(hashtags) if hashtags is not None else [],
            mentions=list(mentions) if mentions is not None else [],
            mention_mode=mention_mode,
            schedule_at=schedule_at,
            schedule_mode=schedule_mode,
            status=JobStatus.PENDING_APPROVAL,
            confirm_token=f"sch_{secrets.token_urlsafe(9)}",
            preview_screenshot_path=preview_screenshot_path,
            max_retries=max_retries,
            collaborator=collaborator,
            verification_summary=(
                dict(verification_summary) if verification_summary is not None else None
            ),
            created_at=now_iso,
            updated_at=now_iso,
        )
        with self._locked():
            jobs = self._load_jobs_unlocked()
            jobs.append(job)
            self._save_jobs_unlocked(jobs)
        return job.model_copy(deep=True)

    def approve_by_token(self, confirm_token: str) -> ScheduleJob:
        """Approve a PENDING_APPROVAL job by consuming its single-use confirm_token."""
        if not confirm_token:
            raise GuardError("Invalid or empty schedule confirm_token.")

        with self._locked():
            jobs = self._load_jobs_unlocked()
            for job in jobs:
                if (
                    job.status == JobStatus.PENDING_APPROVAL
                    and job.confirm_token == confirm_token
                ):
                    job.status = JobStatus.SCHEDULED
                    job.confirm_token = None
                    job.updated_at = _now_iso()
                    self._save_jobs_unlocked(jobs)
                    return job.model_copy(deep=True)

        raise GuardError("Invalid or already consumed schedule confirm_token.")

    def has_token(self, confirm_token: str) -> bool:
        """Return True if any PENDING_APPROVAL job currently holds confirm_token."""
        if not confirm_token:
            return False

        with self._locked():
            jobs = self._load_jobs_unlocked()
            return any(
                job.status == JobStatus.PENDING_APPROVAL and job.confirm_token == confirm_token
                for job in jobs
            )

    def list_jobs(self, status: JobStatus | str | None = None) -> list[ScheduleJob]:
        """List all jobs, optionally filtered by status."""
        target_status: JobStatus | None = None
        if status is not None:
            try:
                target_status = JobStatus(status)
            except ValueError:
                return []

        with self._locked():
            jobs = self._load_jobs_unlocked()
            if target_status is None:
                return [job.model_copy(deep=True) for job in jobs]
            return [job.model_copy(deep=True) for job in jobs if job.status == target_status]

    def get_job(self, job_id: str) -> ScheduleJob | None:
        """Return a copy of the job with job_id, or None if not found."""
        with self._locked():
            jobs = self._load_jobs_unlocked()
            for job in jobs:
                if job.job_id == job_id:
                    return job.model_copy(deep=True)
        return None

    def claim_due_jobs(self, now: datetime | None = None) -> list[ScheduleJob]:
        """Atomically transition due SCHEDULED jobs to RUNNING and return claimed copies."""
        tz = ZoneInfo(_DEFAULT_TIMEZONE)
        if now is not None:
            ref_now = now.replace(tzinfo=tz) if now.tzinfo is None else now
        else:
            ref_now = datetime.now(tz)

        with self._locked():
            jobs = self._load_jobs_unlocked()
            claimed: list[ScheduleJob] = []
            for job in jobs:
                if job.status != JobStatus.SCHEDULED:
                    continue
                scheduled_dt = parse_iso_datetime(
                    job.schedule_at, default_timezone=_DEFAULT_TIMEZONE
                )
                if scheduled_dt <= ref_now:
                    job.status = JobStatus.RUNNING
                    job.updated_at = _now_iso()
                    claimed.append(job.model_copy(deep=True))

            if claimed:
                self._save_jobs_unlocked(jobs)
            return claimed

    def update_job_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        last_error: str | None = None,
        retry_count: int | None = None,
        published_at: str | None = None,
        resolved_mentions: list[str] | None = None,
        unresolved_mentions: list[str] | None = None,
    ) -> ScheduleJob:
        """Update a job's status and execution metadata atomically."""
        target_status = JobStatus(status)
        with self._locked():
            jobs = self._load_jobs_unlocked()
            for job in jobs:
                if job.job_id != job_id:
                    continue
                job.status = target_status
                job.updated_at = _now_iso()
                if last_error is not None:
                    job.last_error = last_error
                elif target_status == JobStatus.PUBLISHED:
                    job.last_error = None
                if retry_count is not None:
                    job.retry_count = retry_count
                if published_at is not None:
                    job.published_at = published_at
                if resolved_mentions is not None:
                    job.resolved_mentions = list(resolved_mentions)
                if unresolved_mentions is not None:
                    job.unresolved_mentions = list(unresolved_mentions)
                self._save_jobs_unlocked(jobs)
                return job.model_copy(deep=True)

        raise GuardError(f"Unknown job_id: {job_id}")

    def cancel_job(self, job_id: str) -> ScheduleJob:
        """Cancel a PENDING_APPROVAL or SCHEDULED job; reject other states or unknown IDs."""
        with self._locked():
            jobs = self._load_jobs_unlocked()
            for job in jobs:
                if job.job_id != job_id:
                    continue
                if job.status not in (JobStatus.PENDING_APPROVAL, JobStatus.SCHEDULED):
                    raise GuardError(
                        f"Cannot cancel job {job_id!r} in status {job.status.value}."
                    )
                job.status = JobStatus.CANCELLED
                job.confirm_token = None
                job.updated_at = _now_iso()
                self._save_jobs_unlocked(jobs)
                return job.model_copy(deep=True)

        raise GuardError(f"Unknown job_id: {job_id}")

    def retry_job(self, job_id: str) -> ScheduleJob:
        """Reset a failed or auth-paused job back to SCHEDULED."""
        retryable = (
            JobStatus.FAILED,
            JobStatus.FAILED_MEDIA_MISSING,
            JobStatus.PAUSED_AUTH_REQUIRED,
        )
        with self._locked():
            jobs = self._load_jobs_unlocked()
            for job in jobs:
                if job.job_id != job_id:
                    continue
                if job.status not in retryable:
                    raise GuardError(
                        f"Cannot retry job {job_id!r} in status {job.status.value}."
                    )
                job.status = JobStatus.SCHEDULED
                job.retry_count = 0
                job.last_error = None
                job.updated_at = _now_iso()
                self._save_jobs_unlocked(jobs)
                return job.model_copy(deep=True)

        raise GuardError(f"Unknown job_id: {job_id}")
