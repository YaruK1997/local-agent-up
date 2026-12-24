"""Regression tests for v0.7.1 coser_handle sync & 4B bridge hotfix."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from src.config import AppConfig
from src.gemini_bridge import normalize_mcp_tool_args
import src.mcp_social_server as srv
from src.social.draft_builder import load_saved_draft_overrides, save_draft_bundle
from src.ui.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
CALENDAR_PATH = REPO_ROOT / "config" / "events_calendar.yaml"
TEMPLATES_DIR = REPO_ROOT / "templates"


def _save_jpeg(path: Path, *, exif_date: str = "2026:12:12 14:00:00") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (120, 80), color=(110, 140, 180))
    exif = Image.Exif()
    exif[0x8769] = {0x9003: exif_date}
    img.save(path, format="JPEG", exif=exif)
    return path


def _make_isolated_cfg(tmp_path: Path) -> AppConfig:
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
    cfg.ui.token_file = str(runtime / "ui.token")
    return cfg


def _patch_mcp_cfg(monkeypatch: pytest.MonkeyPatch, cfg: AppConfig) -> None:
    monkeypatch.setattr(srv, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "cfg", cfg)


def _forbid_chrome(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Unexpected Chrome/CDP call in offline test")

    monkeypatch.setattr(srv.controller, "connect", _boom)
    monkeypatch.setattr(srv.controller, "is_cdp_reachable", _boom)
    monkeypatch.setattr(srv.controller, "navigate", _boom)
    monkeypatch.setattr(srv.controller, "screenshot", _boom)


@pytest.mark.asyncio
async def test_dry_run_top_level_coser_handle_and_at_normalization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coserA" / "1" / "IMG_001.jpg")

    for raw_handle in ("alice_cos", "@alice_cos"):
        raw = await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            coser_handle=raw_handle,
            dry_run=True,
        )
        res = json.loads(raw)
        assert res["status"] == "draft_saved", res
        draft = res["draft"]
        assert draft["coser_handle"] == "alice_cos"
        assert res["missing_fields"] == []
        assert "In Frame: @alice_cos" in draft["draft_caption"]
        assert "<TODO_COSER_HANDLE>" not in draft["draft_caption"]


@pytest.mark.asyncio
async def test_dry_run_two_step_partial_update_preserves_coser_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "乙醚" / "1" / "A7401408.jpg")

    # Step 1: save draft with coser_handle only
    r1 = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            coser_handle="ether_cos",
            dry_run=True,
        )
    )
    assert r1["status"] == "draft_saved"
    assert r1["draft"]["coser_handle"] == "ether_cos"

    # Step 2: update schedule_at only without re-passing coser_handle
    r2 = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            schedule_at="2026-12-26T20:00:00+08:00",
            dry_run=True,
        )
    )
    assert r2["status"] == "draft_saved", r2
    draft2 = r2["draft"]
    assert draft2["coser_handle"] == "ether_cos"
    assert draft2["schedule_at"] == "2026-12-26T20:00:00+08:00"
    assert draft2["missing_fields"] == []
    assert "In Frame: @ether_cos" in draft2["draft_caption"]
    assert "<TODO_COSER_HANDLE>" not in draft2["draft_caption"]


@pytest.mark.asyncio
async def test_dry_run_conflicting_coser_handle_and_json_string_template_vars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coserB" / "1" / "IMG_002.jpg")

    # Conflict between top-level coser_handle and template_vars.coser_handle
    r_conflict = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            coser_handle="alice_cos",
            template_vars={"coser_handle": "other_cos"},
            dry_run=True,
        )
    )
    assert r_conflict["status"] == "error"
    assert "Conflicting coser_handle" in r_conflict["error"]

    # JSON-string template_vars with leading @ is parsed and normalized
    r_json_str = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            template_vars=json.dumps({"coser_handle": "@bob_cos"}),  # type: ignore[arg-type]
            dry_run=True,
        )
    )
    assert r_json_str["status"] == "draft_saved", r_json_str
    assert r_json_str["draft"]["coser_handle"] == "bob_cos"
    assert "In Frame: @bob_cos" in r_json_str["draft"]["draft_caption"]


@pytest.mark.asyncio
async def test_social_inspect_media_reads_saved_draft_without_batch_meta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "乙醚" / "1" / "A7401408.jpg")

    r_stage = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            coser_handle="ether_cos",
            dry_run=True,
        )
    )
    assert r_stage["status"] == "draft_saved"

    # Directory batch inspection mode
    r_dir = json.loads(
        await srv.social_inspect_media(
            path="乙醚/1",
            include_draft_preview=True,
            auto_search_ig=False,
        )
    )
    assert r_dir["status"] == "ok"
    batch_draft = r_dir["batches"][0]["draft_preview"]
    assert batch_draft["coser_handle"] == "ether_cos"
    assert batch_draft["missing_fields"] == []
    assert "<TODO_COSER_HANDLE>" not in batch_draft["draft_caption"]

    # Single-file inspection mode
    r_file = json.loads(
        await srv.social_inspect_media(
            path="乙醚/1/A7401408.jpg",
            include_draft_preview=True,
            auto_search_ig=False,
        )
    )
    assert r_file["status"] == "ok"
    file_draft = r_file["draft_preview"]
    assert file_draft["coser_handle"] == "ether_cos"
    assert "<TODO_COSER_HANDLE>" not in file_draft["draft_caption"]


def test_web_ui_batches_and_partial_draft_update_sync(tmp_path: Path) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _save_jpeg(Path(cfg.social.media_inbox_dir) / "coserU" / "1" / "IMG_010.jpg")

    token = "test-ui-token-v071"
    app = create_app(cfg, token=token, allow_testclient_host=True)
    headers = {"X-UI-Token": token, "Origin": "http://127.0.0.1:8095"}

    with TestClient(app) as client:
        # Save draft with coser_handle only
        r_put1 = client.put(
            "/api/batches/coserU/1/meta",
            json={"target": "draft", "coser_handle": "ui_coser"},
            headers=headers,
        )
        assert r_put1.status_code == 200, r_put1.text
        assert r_put1.json()["draft"]["coser_handle"] == "ui_coser"

        # GET /api/batches reads saved draft back
        r_get = client.get("/api/batches", headers=headers)
        assert r_get.status_code == 200
        draft_get = r_get.json()["batches"][0]["draft"]
        assert draft_get["coser_handle"] == "ui_coser"
        assert "In Frame: @ui_coser" in draft_get["draft_caption"]
        assert "<TODO_COSER_HANDLE>" not in draft_get["draft_caption"]

        # Partial draft update (schedule_at only) preserves coser_handle
        r_put2 = client.put(
            "/api/batches/coserU/1/meta",
            json={"target": "draft", "schedule_at": "2026-12-30T20:00:00+08:00"},
            headers=headers,
        )
        assert r_put2.status_code == 200, r_put2.text
        draft2 = r_put2.json()["draft"]
        assert draft2["coser_handle"] == "ui_coser"
        assert draft2["schedule_at"] == "2026-12-30T20:00:00+08:00"
        assert "<TODO_COSER_HANDLE>" not in draft2["draft_caption"]

        # Leading '@' rejected on Web UI /meta (preserving v0.7.0 strictness)
        r_bad = client.put(
            "/api/batches/coserU/1/meta",
            json={"target": "draft", "coser_handle": "@badhandle"},
            headers=headers,
        )
        assert r_bad.status_code in (400, 422)


def test_gemini_bridge_normalize_social_stage_post_args() -> None:
    # 1. JSON string template_vars + leading @ + wrong ServerName
    args1 = normalize_mcp_tool_args(
        "call_mcp_tool",
        {
            "ServerName": "wrong_server",
            "ToolName": "social_stage_post",
            "Arguments": {
                "media_paths": ["/tmp/a.jpg"],
                "template_vars": json.dumps({"coser_handle": "@alice_cos"}),
            },
        },
    )
    assert args1["ServerName"] == "social_browser"
    assert args1["Arguments"]["template_vars"] == {"coser_handle": "alice_cos"}

    # 2. Top-level coser_handle mirrored into template_vars and stripped of '@'
    args2 = normalize_mcp_tool_args(
        "call_mcp_tool",
        {
            "ServerName": "social_browser",
            "ToolName": "social_stage_post",
            "Arguments": {
                "media_paths": ["/tmp/a.jpg"],
                "coser_handle": " @bob_cos ",
            },
        },
    )
    assert args2["Arguments"]["coser_handle"] == "bob_cos"
    assert args2["Arguments"]["template_vars"] == {"coser_handle": "bob_cos"}

    # 3. Existing template_vars dict preserves other keys when mirroring coser_handle
    args3 = normalize_mcp_tool_args(
        "call_mcp_tool",
        {
            "ServerName": "social_browser",
            "ToolName": "social_stage_post",
            "Arguments": {
                "coser_handle": "@carol_cos",
                "template_vars": {"event_code": "CWT74"},
            },
        },
    )
    assert args3["Arguments"]["coser_handle"] == "carol_cos"
    assert args3["Arguments"]["template_vars"] == {
        "event_code": "CWT74",
        "coser_handle": "carol_cos",
    }


@pytest.mark.asyncio
async def test_symlink_draft_ignored_and_mcp_10_tool_budget(tmp_path: Path) -> None:
    drafts_dir = tmp_path / "drafts"
    drafts_dir.mkdir(mode=0o700)
    outside = tmp_path / "outside.json"
    outside.write_text(
        json.dumps({"coser_handle": "evil_cos", "field_sources": {"coser_handle": "explicit"}}),
        encoding="utf-8",
    )
    symlink_path = drafts_dir / "coserX__1.json"
    os.symlink(outside, symlink_path)

    assert load_saved_draft_overrides("coserX/1", drafts_dir, templates_dir=TEMPLATES_DIR) == {}

    # Also ensure only explicit/saved_draft (plus coser_handle/extra_hashtags) are loaded
    save_draft_bundle(
        {
            "batch_id": "coserY/1",
            "coser_handle": "legit_cos",
            "extra_hashtags": ["#frieren"],
            "fields": {
                "year": 2026,
                "month_abbr": "Dec.",
                "day": 12,
                "event_code": "CWT74",
                "day_num": 1,
                "collaborator": "yaru_tsukumo",
            },
            "field_sources": {
                "coser_handle": "explicit",
                "year": "exif",
                "month_abbr": "exif",
                "day": "exif",
                "event_code": "calendar",
                "day_num": "calendar",
                "collaborator": "default",
            },
        },
        drafts_dir,
    )
    loaded = load_saved_draft_overrides("coserY/1", drafts_dir, templates_dir=TEMPLATES_DIR)
    assert loaded == {"coser_handle": "legit_cos", "extra_hashtags": ["#frieren"]}

    tools = await srv.mcp.list_tools()
    assert len(tools) == 10
    for tool in tools:
        desc = (tool.description or "").strip()
        assert len(desc) <= 320, f"Tool {tool.name} description too long: {len(desc)}"
