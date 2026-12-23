"""Integration tests for the 10-tool MCP server and social_schedule_manage."""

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
from src.config import AppConfig
from src.scheduler.models import JobStatus
from src.scheduler.store import ScheduleStore


class StubAdapter:
    platform_name = "instagram"

    def __init__(self) -> None:
        self.staged_calls: list[dict[str, Any]] = []
        self.published_tokens: list[str] = []

    async def check_session(self) -> dict[str, Any]:
        return {"platform": "instagram", "status": "authenticated"}

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        return {"platform": "instagram", "target": target, "limit": limit}

    async def stage_post(self, **kwargs: Any) -> dict[str, Any]:
        self.staged_calls.append(kwargs)
        return {
            "platform": "instagram",
            "status": "staged_pending_confirmation",
            "confirm_token": "pub_stub_123",
            "caption_preview": kwargs.get("caption", ""),
            "screenshot_path": "/tmp/stub.png",
        }

    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        self.published_tokens.append(confirm_token)
        return {"platform": "instagram", "status": "published", "confirm_token": confirm_token}


def _configure_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, StubAdapter, ScheduleStore]:
    inbox = tmp_path / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    img_path = inbox / "cafe.jpg"
    Image.new("RGB", (120, 120), color=(200, 140, 90)).save(img_path)

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(tmp_path / "shots")
    cfg.scheduler.queue_file = str(tmp_path / "runtime" / "schedule_queue.json")

    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    stub = StubAdapter()

    monkeypatch.setattr(srv, "cfg", cfg)
    monkeypatch.setattr(srv, "schedule_store", store)
    monkeypatch.setattr(srv, "approvals", PublishApprovalStore())
    monkeypatch.setattr(srv, "adapters", {"instagram": stub})
    monkeypatch.setattr(srv.controller, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "media_guard", MediaGuard(cfg))
    return img_path, stub, store


@pytest.mark.asyncio
async def test_t_r1_ac_10_mcp_9_tools_schema_and_schedule_manage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R1-AC-10: Strictly 10 MCP tools (<=10, including social_inspect_media) with <=320-char docstrings and full social_schedule_manage lifecycle."""
    tools = await srv.mcp.list_tools()
    assert len(tools) == 10
    assert any(t.name == "social_inspect_media" for t in tools)
    assert all(len((t.description or "").strip()) <= 320 for t in tools)

    img_path, stub, store = _configure_server(tmp_path, monkeypatch)
    future_at = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=2)).isoformat()

    # T-R1-AC-06: Stage local_queue scheduled post
    staged_raw = await srv.social_stage_post(
        media_paths=[img_path.name],
        caption="Morning brew",
        hashtags=["coffee", "##Taipei"],
        mentions=["alice.dev"],
        schedule_at=future_at,
        schedule_mode="local_queue",
    )
    staged = json.loads(staged_raw)
    assert staged["status"] == "staged_pending_confirmation"
    assert staged["schedule_mode"] == "local_queue"
    assert staged["confirm_token"].startswith("sch_")
    assert Path(staged["screenshot_path"]).is_file()
    assert stub.staged_calls == []
    assert stat.S_IMODE(store.queue_path.stat().st_mode) == 0o600

    # list masks confirm_token
    listed = json.loads(await srv.social_schedule_manage(action="list"))
    assert listed["count"] == 1
    assert listed["jobs"][0]["confirm_token"] == "[REDACTED]"

    # T-R1-AC-07 & T-R2-EC-12: Approve once, reject reuse
    pub = json.loads(await srv.social_publish_staged(confirm_token=staged["confirm_token"]))
    assert pub["status"] == "scheduled"
    assert pub["job_id"] == staged["job_id"]

    reused = json.loads(await srv.social_publish_staged(confirm_token=staged["confirm_token"]))
    assert reused["status"] == "error"

    # status (single + summary) & cancel
    st_summary = json.loads(await srv.social_schedule_manage(action="status"))
    assert st_summary["counts"]["SCHEDULED"] == 1
    st_one = json.loads(await srv.social_schedule_manage(action="status", job_id=staged["job_id"]))
    assert st_one["job"]["status"] == "SCHEDULED"

    cancelled = json.loads(await srv.social_schedule_manage(action="cancel", job_id=staged["job_id"]))
    assert cancelled["status"] == "cancelled"

    # T-R2-EC-12: Cancelling already cancelled fails cleanly
    cancel_again = json.loads(await srv.social_schedule_manage(action="cancel", job_id=staged["job_id"]))
    assert cancel_again["status"] == "error"

    # retry on FAILED job succeeds
    store.update_job_status(staged["job_id"], JobStatus.FAILED, last_error="network")
    retried = json.loads(await srv.social_schedule_manage(action="retry", job_id=staged["job_id"]))
    assert retried["status"] == "scheduled"

    bad_action = json.loads(await srv.social_schedule_manage(action="purge"))
    assert bad_action["status"] == "error"


@pytest.mark.asyncio
async def test_t_r1_ac_06_and_ac_07_backward_compatible_immediate_and_ig_native(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify backward-compatible immediate posting and ig_native delegation in MCP server."""
    img_path, stub, _ = _configure_server(tmp_path, monkeypatch)

    imm_stage = json.loads(
        await srv.social_stage_post(media_paths=[img_path.name], caption="Immediate post")
    )
    assert imm_stage["status"] == "staged_pending_confirmation"
    assert len(stub.staged_calls) == 1

    imm_pub = json.loads(await srv.social_publish_staged(confirm_token="pub_stub_123"))
    assert imm_pub["status"] == "published"
    assert stub.published_tokens == ["pub_stub_123"]

    future_at = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=3)).isoformat()
    native_stage = json.loads(
        await srv.social_stage_post(
            media_paths=[img_path.name],
            caption="Native schedule post",
            schedule_at=future_at,
            schedule_mode="ig_native",
            force_redraft=True,
        )
    )
    assert native_stage["status"] == "staged_pending_confirmation"
    assert len(stub.staged_calls) == 2
    assert stub.staged_calls[1]["schedule_mode"] == "ig_native"
    assert stub.staged_calls[1]["schedule_at"] == future_at

    session_res = json.loads(await srv.social_read(target="session"))
    assert session_res["status"] == "authenticated"
    feed_res = json.loads(await srv.social_read(target="feed", limit=2))
    assert feed_res["target"] == "feed"

    # Unsupported platform error handling
    err_res = json.loads(await srv.social_read(target="feed", platform="unknown"))
    assert err_res["status"] == "error"

    # Exercise browser_* MCP wrappers cleanly via mocked controller methods
    async def fake_navigate(url: str) -> dict[str, Any]:
        return {"url": url, "title": "IG"}

    async def fake_snapshot(max_nodes: int = 120) -> dict[str, Any]:
        return {"url": "https://www.instagram.com/", "title": "IG", "element_count": 1, "elements": ['[u1] button "Create"']}

    async def fake_act(action: str, uid: str | None = None, text: str | None = None) -> dict[str, Any]:
        return {"status": "ok", "action": action, "uid": uid}

    async def fake_upload(file_paths: list[str], uid: str | None = None) -> dict[str, Any]:
        return {"status": "uploaded_to_input", "files": file_paths}

    async def fake_screenshot(prefix: str = "browser") -> dict[str, Any]:
        return {"screenshot_path": str(img_path), "url": "https://www.instagram.com/", "title": "IG"}

    async def fake_analyze(path: Path | str, prompt: str) -> str:
        return f"analyzed:{Path(path).name}"

    monkeypatch.setattr(srv.controller, "navigate", fake_navigate)
    monkeypatch.setattr(srv.controller, "snapshot", fake_snapshot)
    monkeypatch.setattr(srv.controller, "act", fake_act)
    monkeypatch.setattr(srv.controller, "upload_files", fake_upload)
    monkeypatch.setattr(srv.controller, "screenshot", fake_screenshot)
    monkeypatch.setattr(srv.controller, "analyze_image_with_llama", fake_analyze)

    assert json.loads(await srv.browser_open("https://www.instagram.com/"))["status"] == "ok"
    assert "Interactive elements" in await srv.browser_snapshot(50)
    assert json.loads(await srv.browser_act("click", uid="u1"))["status"] == "ok"
    assert json.loads(await srv.browser_upload([img_path.name]))["status"] == "uploaded_to_input"
    assert json.loads(await srv.browser_screenshot(local_image_path=img_path.name, analyze_prompt="hi"))["vision_analysis"].startswith("analyzed:")
    assert json.loads(await srv.browser_screenshot(analyze_prompt="hi"))["status"] == "ok"
