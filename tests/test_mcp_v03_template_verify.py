"""Integration tests for v0.3.0 MCP template/verification, scheduler preservation, and config (v0.3.0)."""

from __future__ import annotations

import json
import stat
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

import src.mcp_social_server as srv
from src.browser.guards import MediaGuard, PublishApprovalStore
from src.config import AppConfig, VerificationConfig
from src.scheduler.models import JobStatus
from src.scheduler.store import ScheduleStore
from src.scheduler.worker import ScheduleWorker

REPO_ROOT = Path(__file__).resolve().parent.parent


class _StubV3Adapter:
    platform_name = "instagram"

    def __init__(self, *, auth_status: str = "authenticated", handle_404: bool = False) -> None:
        self.auth_status = auth_status
        self.handle_404 = handle_404
        self.staged_calls: list[dict[str, Any]] = []
        self.published_tokens: list[str] = []

    async def check_session(self) -> dict[str, Any]:
        return {"platform": "instagram", "status": self.auth_status}

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        if self.auth_status != "authenticated":
            return {
                "platform": "instagram",
                "status": self.auth_status,
                "url": "https://www.instagram.com/accounts/login/",
                "message": "Login required",
            }
        if self.handle_404:
            return {
                "platform": "instagram",
                "target": target,
                "profile_exists": False,
                "not_found": True,
                "header_summary": "Sorry, this page isn't available.",
            }
        return {
            "platform": "instagram",
            "target": target,
            "profile_exists": True,
            "not_found": False,
            "display_name": target.lstrip("@"),
            "bio_summary": "Cosplayer",
            "header_summary": f"{target} Cosplayer",
        }

    async def stage_post(self, **kwargs: Any) -> dict[str, Any]:
        self.staged_calls.append(kwargs)
        return {
            "platform": "instagram",
            "status": "staged_pending_confirmation",
            "confirm_token": f"pub_v3_{len(self.staged_calls)}",
            "caption_preview": kwargs.get("caption", ""),
            "collaborator": kwargs.get("collaborator"),
            "collaborator_status": "invited" if kwargs.get("collaborator") else None,
            "screenshot_path": "/tmp/v3_preview.png",
        }

    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        self.published_tokens.append(confirm_token)
        return {"platform": "instagram", "status": "published", "confirm_token": confirm_token}


def _configure_v3_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    exif_dt: str | None = "2026:08:23 15:00:00",
    auth_status: str = "authenticated",
    handle_404: bool = False,
    strict_verify: bool = False,
) -> tuple[Path, _StubV3Adapter, ScheduleStore]:
    inbox = tmp_path / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    img_path = inbox / "cosplay.jpg"
    img = Image.new("RGB", (120, 120), color=(210, 170, 200))
    if exif_dt is not None:
        exif = Image.Exif()
        exif[36867] = exif_dt
        img.save(img_path, format="JPEG", exif=exif)
    else:
        img.save(img_path, format="JPEG")

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(tmp_path / "shots")
    cfg.scheduler.queue_file = str(tmp_path / "runtime" / "schedule_queue.json")
    cfg.verification = VerificationConfig(
        templates_dir=str(REPO_ROOT / "templates"),
        events_calendar_path=str(REPO_ROOT / "config" / "events_calendar.yaml"),
        known_handles_path=None,
        verify_before_stage=True,
        strict_verify=strict_verify,
        exif_max_day_diff=1,
        handle_check_timeout_sec=5.0,
    )

    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    adapter = _StubV3Adapter(auth_status=auth_status, handle_404=handle_404)

    monkeypatch.setattr(srv, "cfg", cfg)
    monkeypatch.setattr(srv, "schedule_store", store)
    monkeypatch.setattr(srv, "approvals", PublishApprovalStore())
    monkeypatch.setattr(srv, "adapters", {"instagram": adapter})
    monkeypatch.setattr(srv.controller, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "media_guard", MediaGuard(cfg))
    return img_path, adapter, store


@pytest.mark.asyncio
async def test_t_r1_ac_08_and_ec_11_scheduler_preserves_caption_collab_and_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-08 & T-R2-EC-11: local_queue preserves rendered caption, verification_summary, and collaborator without re-rendering."""
    img_path, adapter, store = _configure_v3_server(tmp_path, monkeypatch)
    due_at = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(seconds=2)).isoformat()

    staged = json.loads(
        await srv.social_stage_post(
            media_paths=[img_path.name],
            template_id="ig_cosplay_event_v1",
            template_vars={
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
                "collaborator": "yaru_tsukumo",
            },
            schedule_at=due_at,
            schedule_mode="local_queue",
        )
    )
    assert staged["status"] == "staged_pending_confirmation"
    assert staged["collaborator"] == "yaru_tsukumo"
    assert staged["verification_report"]["verified"] is True
    assert stat.S_IMODE(store.queue_path.stat().st_mode) == 0o600

    # Approve into SCHEDULED
    approved = json.loads(await srv.social_publish_staged(confirm_token=staged["confirm_token"]))
    assert approved["status"] == "scheduled"

    job = store.get_job(staged["job_id"])
    assert job is not None
    assert job.collaborator == "yaru_tsukumo"
    assert job.verification_summary is not None
    assert job.verification_summary["calendar_status"] == "matched"

    # Worker executes due job using pre-rendered caption and forwarding collaborator
    future_now = datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(minutes=5)
    worker = ScheduleWorker(srv.cfg, store, adapter, now_fn=lambda: future_now)
    results = await worker.process_due_jobs_once()
    assert len(results) == 1
    assert results[0]["status"] == JobStatus.PUBLISHED.value
    assert adapter.staged_calls[0]["caption"] == staged["caption_preview"]
    assert adapter.staged_calls[0]["collaborator"] == "yaru_tsukumo"


@pytest.mark.asyncio
async def test_t_r1_ac_09_and_ac_10_mcp_9_tools_template_stage_and_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-09 & T-R1-AC-10: MCP keeps 10 tools (<=10, including social_inspect_media, <=320 chars), stages template post with verification_report, and requires explicit confirm."""
    tools = await srv.mcp.list_tools()
    assert len(tools) == 10
    assert any(t.name == "social_inspect_media" for t in tools)
    assert all(len((t.description or "").strip()) <= 320 for t in tools)

    img_path, adapter, _ = _configure_v3_server(tmp_path, monkeypatch)
    staged = json.loads(
        await srv.social_stage_post(
            media_paths=[img_path.name],
            template_id="ig_cosplay_event_v1",
            template_vars={
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
            },
            collaborator="yaru_tsukumo",
        )
    )
    assert staged["status"] == "staged_pending_confirmation"
    assert staged["confirm_token"].startswith("pub_v3_")
    assert staged["verification_report"]["calendar_status"] == "matched"
    assert staged["verification_report"]["exif_status"] == "matched"
    assert adapter.published_tokens == []

    pub = json.loads(await srv.social_publish_staged(confirm_token=staged["confirm_token"]))
    assert pub["status"] == "published"
    assert adapter.published_tokens == [staged["confirm_token"]]


@pytest.mark.asyncio
async def test_t_r2_ec_12_backward_compatible_without_template_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R2-EC-12: Omitting template_id preserves v0.2.0 social_stage_post behavior."""
    img_path, adapter, _ = _configure_v3_server(tmp_path, monkeypatch, exif_dt=None)
    res = json.loads(
        await srv.social_stage_post(
            media_paths=[img_path.name],
            caption="Plain v0.2.0 post",
            hashtags=["#coffee"],
            verify_before_stage=False,
        )
    )
    assert res["status"] == "staged_pending_confirmation"
    assert adapter.staged_calls[0]["caption"] == "Plain v0.2.0 post"
    assert adapter.staged_calls[0]["hashtags"] == ["#coffee"]
    assert adapter.staged_calls[0].get("collaborator") is None


@pytest.mark.asyncio
async def test_t_r2_ec_13_and_ec_14_mcp_auth_pause_and_strict_verify_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R2-EC-13 & T-R2-EC-14: MCP pauses on login_required during pre-check and blocks on severe_issues when strict_verify=True."""
    img_path, adapter, _ = _configure_v3_server(
        tmp_path, monkeypatch, auth_status="login_required"
    )
    auth_res = json.loads(
        await srv.social_stage_post(
            media_paths=[img_path.name],
            template_id="ig_cosplay_event_v1",
            template_vars={
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
            },
        )
    )
    assert auth_res["status"] == "login_required"
    assert adapter.staged_calls == []

    # T-R2-EC-14: strict_verify=True blocks staging when 404 or EXIF mismatch occurs
    img2, adapter2, _ = _configure_v3_server(
        tmp_path / "strict", monkeypatch, handle_404=True, strict_verify=True
    )
    err_res = json.loads(
        await srv.social_stage_post(
            media_paths=[img2.name],
            template_id="ig_cosplay_event_v1",
            template_vars={
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "missing_coser",
            },
        )
    )
    assert err_res["status"] == "error"
    assert adapter2.staged_calls == []


def test_verification_config_resolvers(tmp_path: Path) -> None:
    """Verify VerificationConfig fallback and explicit override resolution."""
    vc = VerificationConfig()
    assert vc.resolved_templates_dir(REPO_ROOT).name == "templates"
    assert vc.resolved_events_calendar_path(REPO_ROOT).name == "events_calendar.yaml"
    assert vc.resolved_known_handles_path(REPO_ROOT) is None

    custom_dir = tmp_path / "custom_tpl"
    custom_cal = tmp_path / "custom_cal.yaml"
    custom_known = tmp_path / "known.yaml"
    vc_custom = VerificationConfig(
        templates_dir=str(custom_dir),
        events_calendar_path=str(custom_cal),
        known_handles_path=str(custom_known),
    )
    assert vc_custom.resolved_templates_dir(REPO_ROOT) == custom_dir.resolve()
    assert vc_custom.resolved_events_calendar_path(REPO_ROOT) == custom_cal.resolve()
    assert vc_custom.resolved_known_handles_path(REPO_ROOT) == custom_known.resolve()
