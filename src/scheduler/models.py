"""Data models and timestamp validation for the local/native post scheduler."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from src.browser.guards import GuardError

ScheduleMode = Literal["local_queue", "ig_native"]
MentionMode = Literal["typeahead", "plain"]


class JobStatus(str, Enum):
    """Lifecycle states of a scheduled social media post job."""

    PENDING_APPROVAL = "PENDING_APPROVAL"
    SCHEDULED = "SCHEDULED"
    RUNNING = "RUNNING"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"
    FAILED_MEDIA_MISSING = "FAILED_MEDIA_MISSING"
    PAUSED_AUTH_REQUIRED = "PAUSED_AUTH_REQUIRED"
    CANCELLED = "CANCELLED"


class ScheduleJob(BaseModel):
    """Serializable schema for a scheduled post stored in the queue."""

    job_id: str
    platform: str = "instagram"
    media_paths: list[str]
    caption: str
    aspect_ratio: str = "original"
    alt_text: str | None = None
    location: str | None = None
    hashtags: list[str] = Field(default_factory=list)
    mentions: list[str] = Field(default_factory=list)
    mention_mode: MentionMode = "typeahead"
    schedule_at: str
    schedule_mode: ScheduleMode = "local_queue"
    status: JobStatus = JobStatus.PENDING_APPROVAL
    confirm_token: str | None = None
    preview_screenshot_path: str | None = None
    retry_count: int = 0
    max_retries: int = 2
    last_error: str | None = None
    created_at: str
    updated_at: str
    published_at: str | None = None
    resolved_mentions: list[str] = Field(default_factory=list)
    unresolved_mentions: list[str] = Field(default_factory=list)
    collaborator: str | None = None
    verification_summary: dict[str, Any] | None = None
    photo_tag_handles: list[str] = Field(default_factory=list)
    photo_tag_scope: str = "first"
    batch_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this scheduled job to a JSON-compatible dictionary."""
        return self.model_dump(mode="json")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScheduleJob:
        """Deserialize a ScheduleJob from a dict with backward-compatible defaults."""
        return cls.model_validate(data)


ScheduledPostJob = ScheduleJob


def _get_zoneinfo(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise GuardError(f"Invalid timezone: {tz_name!r}") from exc


def parse_iso_datetime(
    schedule_at: str,
    default_timezone: str = "Asia/Taipei",
) -> datetime:
    """Parse an ISO-8601 timestamp string into a timezone-aware datetime."""
    if not isinstance(schedule_at, str):
        raise GuardError("schedule_at must be an ISO-8601 string.")

    raw = schedule_at.strip()
    if not raw:
        raise GuardError("schedule_at must not be empty.")

    if raw.endswith(("Z", "z")):
        raw = f"{raw[:-1]}+00:00"

    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise GuardError(f"Invalid ISO-8601 schedule_at timestamp: {schedule_at!r}") from exc

    tz = _get_zoneinfo(default_timezone)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def parse_schedule_time(
    schedule_at: str,
    default_timezone: str = "Asia/Taipei",
    now: datetime | None = None,
    mode: ScheduleMode = "local_queue",
) -> datetime:
    """Validate and parse a future schedule timestamp according to the schedule mode."""
    dt = parse_iso_datetime(schedule_at, default_timezone=default_timezone)
    tz = _get_zoneinfo(default_timezone)

    if now is not None:
        ref_now = now.replace(tzinfo=tz) if now.tzinfo is None else now
    else:
        ref_now = datetime.now(tz)

    if dt <= ref_now:
        raise GuardError(
            f"schedule_at ({dt.isoformat()}) must be in the future relative to {ref_now.isoformat()}."
        )

    if mode == "ig_native":
        min_dt = ref_now + timedelta(minutes=20)
        max_dt = ref_now + timedelta(days=75)
        if dt < min_dt or dt > max_dt:
            raise GuardError(
                "ig_native schedule_at must be between +20 minutes and +75 days from now."
            )
    elif mode != "local_queue":
        raise GuardError(f"Unsupported schedule_mode: {mode!r}")

    return dt
