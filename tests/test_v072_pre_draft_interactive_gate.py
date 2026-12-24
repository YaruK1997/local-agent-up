"""Regression tests for v0.7.2 pre-draft interactive required_prompts gate."""

from __future__ import annotations

import json
from pathlib import Path
import stat
from typing import Any

from PIL import Image
import pytest
import yaml

from src.config import AppConfig
import src.mcp_social_server as srv
from src.social.draft_builder import build_batch_draft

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


def _make_isolated_cfg(tmp_path: Path, *, known_handles_path: Path | None = None) -> AppConfig:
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
    cfg.verification.known_handles_path = str(known_handles_path) if known_handles_path else None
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
async def test_required_prompts_missing_known_handle_and_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    known_file = tmp_path / "known_handles.local.yaml"
    known_file.write_text(
        yaml.safe_dump(
            {
                "handles": {
                    "ether_cos": {
                        "display_name": "乙醚",
                        "aliases": ["ether"],
                    }
                }
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    cfg = _make_isolated_cfg(tmp_path, known_handles_path=known_file)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "乙醚" / "1" / "A7401408.jpg")

    # 1. social_inspect_media emits required_prompts for missing coser_handle with known suggestion
    res = json.loads(
        await srv.social_inspect_media(
            path="乙醚/1",
            include_draft_preview=True,
            auto_search_ig=False,
        )
    )
    assert res["status"] == "ok"
    draft_preview = res["batches"][0]["draft_preview"]
    prompts = draft_preview["required_prompts"]
    assert len(prompts) == 1
    assert prompts[0]["field"] == "coser_handle"
    assert prompts[0]["reason"] == "missing_required"
    assert prompts[0]["current_value"] is None
    assert prompts[0]["suggested_value"] == "ether_cos"
    assert prompts[0]["example"]

    # 2. Conflict between explicit override and EXIF emits conflict_with_auto
    conflict_draft = build_batch_draft(
        media_paths=[str(photo)],
        batch_id="乙醚/1",
        explicit_overrides={"coser_handle": "ether_cos", "day": 20},
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert conflict_draft["missing_fields"] == []
    conflict_prompts = conflict_draft["required_prompts"]
    assert any(
        p["field"] == "day"
        and p["reason"] == "conflict_with_auto"
        and p["current_value"] == 20
        and p["suggested_value"] == 12
        for p in conflict_prompts
    )

    # 3. Complete & conflict-free draft emits empty required_prompts
    clean_draft = build_batch_draft(
        media_paths=[str(photo)],
        batch_id="乙醚/1",
        explicit_overrides={"coser_handle": "ether_cos"},
        calendar_path=CALENDAR_PATH,
        templates_dir=TEMPLATES_DIR,
    )
    assert clean_draft["missing_fields"] == []
    assert clean_draft["required_prompts"] == []


@pytest.mark.asyncio
async def test_require_complete_blocks_incomplete_draft_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coserG" / "1" / "IMG_001.jpg")
    drafts_dir = cfg.scheduler.resolved_queue_file().parent / "drafts"

    raw = await srv.social_stage_post(
        media_paths=[str(photo)],
        template_id="ig_cosplay_event_v1",
        dry_run=True,
        require_complete=True,
    )
    res = json.loads(raw)
    assert res["status"] == "needs_input"
    assert res["dry_run"] is True
    assert res["draft_saved"] is False
    assert res["ready_to_stage"] is False
    assert "coser_handle" in res["missing_fields"]
    assert any(p["field"] == "coser_handle" and p["reason"] == "missing_required" for p in res["required_prompts"])
    assert not drafts_dir.exists() or list(drafts_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_require_complete_false_keeps_backward_compatibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coserB" / "1" / "IMG_002.jpg")

    res = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            dry_run=True,
            require_complete=False,
        )
    )
    assert res["status"] == "draft_saved"
    assert res["draft_saved"] is True
    assert res["draft_status"] == "needs_input"
    assert "coser_handle" in res["missing_fields"]
    assert any(p["field"] == "coser_handle" for p in res["required_prompts"])
    assert Path(res["draft_files"]["json_path"]).exists()


@pytest.mark.asyncio
async def test_require_complete_true_saves_complete_0600_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _make_isolated_cfg(tmp_path)
    _patch_mcp_cfg(monkeypatch, cfg)
    _forbid_chrome(monkeypatch)

    photo = _save_jpeg(Path(cfg.social.media_inbox_dir) / "coserOK" / "1" / "IMG_003.jpg")

    res = json.loads(
        await srv.social_stage_post(
            media_paths=[str(photo)],
            template_id="ig_cosplay_event_v1",
            coser_handle="alice_cos",
            dry_run=True,
            require_complete=True,
        )
    )
    assert res["status"] == "draft_saved", res
    assert res["draft_saved"] is True
    assert res["missing_fields"] == []
    assert res["required_prompts"] == []
    assert "<TODO_COSER_HANDLE>" not in res["draft"]["draft_caption"]
    json_path = Path(res["draft_files"]["json_path"])
    md_path = Path(res["draft_files"]["md_path"])
    assert stat.S_IMODE(json_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(md_path.stat().st_mode) == 0o600


@pytest.mark.asyncio
async def test_mcp_10_tool_budget_and_description_limit() -> None:
    tools = await srv.mcp.list_tools()
    assert len(tools) == 10
    for tool in tools:
        desc = (tool.description or "").strip()
        assert len(desc) <= 320, f"Tool {tool.name} description too long: {len(desc)}"
