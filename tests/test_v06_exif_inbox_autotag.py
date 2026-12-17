"""Offline deterministic test suite for v0.6.0:
EXIF/media inspection MCP tool (`social_inspect_media`), `media_inbox/` subdir/grandchild
batch discovery & Coser IG search, carousel 10-item guard & aspect warnings,
EN/ZH-TW/JA photo auto-tagging, scheduler metadata preservation, and 10-tool MCP budget.

Covers AC-01..AC-09, EC-01..EC-19, and NFR-01..NFR-05 with zero network or live Chrome calls.
"""

from __future__ import annotations

import asyncio
import json
import stat
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml
from PIL import Image

import src.config as config_mod
import src.mcp_social_server as srv
import src.platforms.instagram as ig_mod
from src.browser.guards import GuardError, MediaGuard, PublishApprovalStore
from src.config import AppConfig, VerificationConfig, load_config
from src.platforms.instagram import (
    InstagramWebAdapter,
    _normalize_photo_tag_handles,
    _score_search_candidate,
)
from src.scheduler.models import JobStatus, ScheduleJob
from src.scheduler.store import ScheduleStore
from src.scheduler.worker import ScheduleWorker
from src.social.exif_reader import (
    _decode_str,
    _format_exposure_time,
    _parse_exif_datetime,
    _to_float,
    _to_int,
    inspect_image_exif,
)
from src.social.inbox_discovery import (
    discover_inbox_batches,
    extract_coser_query,
    match_known_handles,
)
from src.social.template_engine import render_template
from src.social.verifier import (
    check_carousel_aspect_ratios,
    run_pre_stage_verification,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CALENDAR_PATH = REPO_ROOT / "config" / "events_calendar.yaml"
TEMPLATES_DIR = REPO_ROOT / "templates"


# ---------------------------------------------------------------------------
# Synthetic image & mock Playwright helpers (100% offline, deterministic)
# ---------------------------------------------------------------------------


def _save_jpeg(
    path: Path,
    size: tuple[int, int] = (120, 80),
    *,
    exif_tags: dict[int, Any] | None = None,
    exif_ifd_tags: dict[int, Any] | None = None,
    gps_ifd: dict[int, Any] | None = None,
) -> Path:
    """Create a synthetic JPEG with optional EXIF, ExifIFD, and GPSInfo tags."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color=(180, 130, 160))
    if exif_tags or exif_ifd_tags or gps_ifd:
        exif = Image.Exif()
        for k, v in (exif_tags or {}).items():
            exif[k] = v
        if exif_ifd_tags:
            exif[0x8769] = exif_ifd_tags
        if gps_ifd:
            exif[0x8825] = gps_ifd
        img.save(path, format="JPEG", exif=exif)
    else:
        img.save(path, format="JPEG")
    return path


class _FakeLocator:
    """Minimal deterministic async Playwright Locator mock."""

    def __init__(
        self,
        *,
        visible: bool = True,
        texts: list[str] | None = None,
        bbox: dict[str, float] | None = None,
        wait_error: Exception | None = None,
        click_log: list[str] | None = None,
        fill_log: list[str] | None = None,
        name: str = "loc",
        child_map: dict[str, _FakeLocator] | None = None,
    ) -> None:
        self._visible = visible
        self._texts = list(texts) if texts is not None else ([""] if visible else [])
        self._bbox = bbox
        self._wait_error = wait_error
        self._click_log = click_log if click_log is not None else []
        self._fill_log = fill_log if fill_log is not None else []
        self._name = name
        self._child_map = child_map or {}

    @property
    def first(self) -> _FakeLocator:
        return self

    def nth(self, idx: int) -> _FakeLocator:
        text = self._texts[idx] if 0 <= idx < len(self._texts) else ""
        return _FakeLocator(
            visible=self._visible,
            texts=[text],
            bbox=self._bbox,
            click_log=self._click_log,
            fill_log=self._fill_log,
            name=f"{self._name}[{idx}]:{text}",
        )

    async def count(self) -> int:
        return len(self._texts) if self._visible else 0

    async def is_visible(self) -> bool:
        return self._visible and len(self._texts) > 0

    async def wait_for(self, state: str = "visible", timeout: int = 1000) -> None:
        if self._wait_error is not None:
            raise self._wait_error
        if not self._visible or not self._texts:
            raise TimeoutError(f"Locator {self._name} not visible")

    async def inner_text(self, timeout: int = 1000) -> str:
        return self._texts[0] if self._texts else ""

    async def bounding_box(self) -> dict[str, float] | None:
        return self._bbox

    async def click(self) -> None:
        self._click_log.append(self._name)

    async def fill(self, value: str) -> None:
        self._fill_log.append(value)

    def locator(self, selector: str) -> _FakeLocator:
        for key, loc in self._child_map.items():
            if key in selector:
                return loc
        return _FakeLocator(visible=False, texts=[], name=f"missing:{selector}")


class _FakeKeyboard:
    def __init__(self) -> None:
        self.inserted: list[str] = []
        self.pressed: list[str] = []

    async def insert_text(self, text: str) -> None:
        self.inserted.append(text)

    async def press(self, key: str) -> None:
        self.pressed.append(key)


class _FakeMouse:
    def __init__(self) -> None:
        self.clicks: list[tuple[float, float]] = []

    async def click(self, x: float, y: float) -> None:
        self.clicks.append((x, y))


class _FakePage:
    def __init__(
        self,
        *,
        url: str = "https://www.instagram.com/",
        locator_map: dict[str, _FakeLocator] | None = None,
        eval_result: Any = None,
        eval_error: Exception | None = None,
    ) -> None:
        self.url = url
        self._locator_map = locator_map or {}
        self._eval_result = eval_result
        self._eval_error = eval_error
        self.keyboard = _FakeKeyboard()
        self.mouse = _FakeMouse()
        self.goto_calls: list[str] = []

    async def goto(self, url: str, **kwargs: Any) -> None:
        self.goto_calls.append(url)
        self.url = url

    def locator(self, selector: str) -> _FakeLocator:
        for key, loc in self._locator_map.items():
            if key in selector:
                return loc
        return _FakeLocator(visible=False, texts=[], name=f"missing:{selector}")

    async def evaluate(self, script: str, arg: Any = None) -> Any:
        if self._eval_error is not None:
            raise self._eval_error
        return self._eval_result


class _StubV6Adapter:
    """Offline stub adapter supporting check_session, read_content, search_accounts, stage_post, publish_staged."""

    platform_name = "instagram"

    def __init__(
        self,
        *,
        auth_status: str = "authenticated",
        search_res: dict[str, Any] | None = None,
        handle_404: bool = False,
    ) -> None:
        self.auth_status = auth_status
        self.search_res = search_res
        self.handle_404 = handle_404
        self.search_calls: list[tuple[str, int]] = []
        self.staged_calls: list[dict[str, Any]] = []
        self.published_tokens: list[str] = []

    async def check_session(self) -> dict[str, Any]:
        return {"platform": "instagram", "status": self.auth_status}

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        if self.auth_status != "authenticated":
            return {"platform": "instagram", "status": self.auth_status}
        if self.handle_404:
            return {"platform": "instagram", "target": target, "profile_exists": False, "not_found": True}
        return {
            "platform": "instagram",
            "target": target,
            "profile_exists": True,
            "not_found": False,
            "display_name": target.lstrip("@"),
            "bio_summary": "Cosplayer",
            "header_summary": f"{target} Cosplayer",
        }

    async def search_accounts(self, query: str, limit: int = 5) -> dict[str, Any]:
        self.search_calls.append((query, limit))
        if self.search_res is not None:
            return dict(self.search_res)
        return {
            "platform": "instagram",
            "query": query,
            "search_status": "ok",
            "candidates": [
                {
                    "handle": "nozomi_cosp",
                    "display_name": "希美 Nozomi",
                    "subtitle": "Cosplayer",
                    "source": "ig_search",
                    "match_score": 0.95,
                },
                {
                    "handle": "nozomi_alt",
                    "display_name": "Nozomi Alt",
                    "subtitle": "Photo",
                    "source": "ig_search",
                    "match_score": 0.75,
                },
            ][:limit],
            "count": min(2, limit),
        }

    async def stage_post(self, **kwargs: Any) -> dict[str, Any]:
        self.staged_calls.append(kwargs)
        handles = kwargs.get("photo_tag_handles") or []
        return {
            "platform": "instagram",
            "status": "staged_pending_confirmation",
            "confirm_token": f"pub_v6_{len(self.staged_calls)}",
            "caption_preview": kwargs.get("caption", ""),
            "photo_tag_status": "tagged" if handles else "skipped",
            "tagged_handles": list(handles),
            "manual_required_handles": [],
            "photo_tag_scope": kwargs.get("photo_tag_scope", "first"),
            "screenshot_path": "/tmp/v6_preview.png",
        }

    async def publish_staged(self, confirm_token: str) -> dict[str, Any]:
        self.published_tokens.append(confirm_token)
        return {"platform": "instagram", "status": "published", "confirm_token": confirm_token}


# ---------------------------------------------------------------------------
# 1. AC-01 / EC-02 / EC-03 / EC-06: MediaGuard & SocialConfig validation
# ---------------------------------------------------------------------------


def test_ac01_ec02_ec03_ec06_media_guard_carousel_nested_paths_and_config_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-01 / EC-02 / EC-03 / EC-06:
    MediaGuard enforces 1..10 carousel items, allows nested subdir/grandchild paths,
    rejects empty list, >10 items, '..' traversal, and external symlinks;
    load_config rejects invalid SocialConfig bounds.
    """
    inbox = tmp_path / "media_inbox"
    sub = inbox / "FF47_D3_nozomi"
    grandchild = sub / "set1_frieren"
    grandchild.mkdir(parents=True)

    imgs = [_save_jpeg(grandchild / f"p{i:02d}.jpg") for i in range(11)]
    sub_img = _save_jpeg(sub / "cover.jpg")

    outside_img = _save_jpeg(tmp_path / "outside.jpg")
    ext_symlink = sub / "escape.jpg"
    ext_symlink.symlink_to(outside_img)

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    guard = MediaGuard(cfg)

    # EC-02: empty media_paths raises GuardError
    with pytest.raises(GuardError, match="At least one"):
        guard.validate_media_paths([])

    # AC-01: nested <subdir> and <subdir>/<grandchild> up to 10 items pass
    rel_10 = [f"FF47_D3_nozomi/set1_frieren/p{i:02d}.jpg" for i in range(10)]
    validated_10 = guard.validate_media_paths(rel_10)
    assert len(validated_10) == 10
    assert guard.validate_media_paths(["FF47_D3_nozomi/cover.jpg"]) == [sub_img.resolve()]

    # EC-03: 11 items raises GuardError
    rel_11 = [f"FF47_D3_nozomi/set1_frieren/p{i:02d}.jpg" for i in range(11)]
    with pytest.raises(GuardError, match="Too many media files"):
        guard.validate_media_paths(rel_11)

    # EC-06: '..' traversal, empty subpath, directory as media file, and external symlink rejected
    with pytest.raises(GuardError, match="traversal"):
        guard.validate_inbox_subpath("../outside.jpg")
    with pytest.raises(GuardError, match="traversal"):
        guard.validate_media_paths(["FF47_D3_nozomi/../../outside.jpg"])
    with pytest.raises(GuardError, match="outside allowed media_inbox"):
        guard.validate_inbox_subpath("FF47_D3_nozomi/escape.jpg")
    with pytest.raises(GuardError, match="outside allowed media_inbox"):
        guard.validate_media_paths([str(ext_symlink)])
    with pytest.raises(GuardError, match="must not be empty"):
        guard.validate_inbox_subpath("   ")
    with pytest.raises(GuardError, match="Media file not found"):
        guard.validate_media_paths(["FF47_D3_nozomi"])
    with pytest.raises(GuardError, match="not found"):
        guard.validate_inbox_subpath("FF47_D3_nozomi/missing.jpg")

    # Config bounds validation in load_config()
    monkeypatch.setattr(config_mod, "GLOBAL_CONFIG_PATH", tmp_path / "no_global.yaml")
    for key in ("LOCAL_AGENT_CONFIG", "LOCAL_AGENT_DATA_DIR"):
        monkeypatch.delenv(key, raising=False)

    bad_cases = [
        {"social": {"max_carousel_items": 0}},
        {"social": {"max_photo_tags": 0}},
        {"social": {"max_inbox_depth": 0}},
        {"social": {"default_photo_tag_scope": "bad"}},
    ]
    for idx, payload in enumerate(bad_cases):
        bad_cfg = tmp_path / f"bad_cfg_{idx}.yaml"
        bad_cfg.write_text(yaml.safe_dump(payload), encoding="utf-8")
        with pytest.raises(GuardError):
            load_config(bad_cfg)


# ---------------------------------------------------------------------------
# 2. AC-02 / EC-09 / EC-19: EXIF reader, GPS stripping, Orientation & calendar
# ---------------------------------------------------------------------------


def test_ac02_ec09_ec19_exif_reader_gps_stripped_orientation_camera_and_calendar(
    tmp_path: Path,
) -> None:
    """AC-02 / EC-09 / EC-19:
    inspect_image_exif extracts capture date, swaps width/height on Orientation=6,
    reads camera/lens/exposure/ISO tags, ALWAYS strips GPSInfo (gps_stripped=True),
    handles missing/corrupted files cleanly, and reverse-looks up events_calendar.yaml.
    """
    # Synthetic JPEG with Orientation=6, DateTimeOriginal, full camera EXIF, AND GPSInfo
    full_img = _save_jpeg(
        tmp_path / "ff47_shot.jpg",
        size=(160, 100),  # landscape before rotation -> 100x160 portrait after Orientation=6!
        exif_tags={
            274: 6,  # Orientation 90 deg CW -> swaps width & height
            271: "SONY",
            272: "ILCE-7M4",
            306: "2026:08:20 10:00:00",  # DateTime (lowest priority)
        },
        exif_ifd_tags={
            36867: "2026:08:23 15:30:00",  # DateTimeOriginal (FF47 Day3)
            36868: "2026:08:23 15:30:01",
            42036: "FE 85mm F1.4 GM",
            37386: 85.0,
            33437: 1.4,
            33434: 1 / 250,
            34855: 400,
        },
        gps_ifd={
            1: "N",
            2: (25.0, 4.0, 30.0),
            3: "E",
            4: (121.0, 31.0, 15.0),
        },
    )

    info = inspect_image_exif(full_img, calendar_path=CALENDAR_PATH, include_camera_exif=True)
    assert info["exif_status"] == "present"
    assert info["gps_stripped"] is True
    # EC-19: verify ZERO GPS keys or coordinates leaked
    serialized = json.dumps(info, ensure_ascii=False)
    assert "GPS" not in serialized
    assert "121" not in serialized
    assert "latitude" not in serialized.lower()
    assert "longitude" not in serialized.lower()

    assert info["year"] == 2026
    assert info["month_abbr"] == "Aug."
    assert info["day"] == 23
    assert info["iso_date"] == "2026-08-23"
    assert info["width"] == 100
    assert info["height"] == 160
    assert info["orientation"] == "portrait"
    assert info["aspect_ratio"] == 0.625
    assert info["camera_make"] == "SONY"
    assert info["camera_model"] == "ILCE-7M4"
    assert info["lens_model"] == "FE 85mm F1.4 GM"
    assert info["focal_length"] == 85.0
    assert info["f_number"] == 1.4
    assert info["exposure_time"] == "1/250"
    assert info["iso"] == 400
    assert info["calendar_status"] == "matched"
    assert info["matched_event"]["event_code"] == "FF47"
    assert info["matched_event"]["day_num"] == 3

    # include_camera_exif=False omits camera tags
    no_cam = inspect_image_exif(full_img, calendar_path=CALENDAR_PATH, include_camera_exif=False)
    assert no_cam["camera_make"] is None
    assert no_cam["lens_model"] is None
    assert no_cam["iso"] is None
    assert no_cam["iso_date"] == "2026-08-23"

    # Fallback DateTimeDigitized & DateTime + no_event_on_date + landscape/square
    dig_img = _save_jpeg(
        tmp_path / "digitized.jpg",
        size=(120, 80),
        exif_ifd_tags={36868: "2026:01:02 12:00:00"},
    )
    dig_info = inspect_image_exif(dig_img, calendar_path=CALENDAR_PATH)
    assert dig_info["iso_date"] == "2026-01-02"
    assert dig_info["orientation"] == "landscape"
    assert dig_info["calendar_status"] == "no_event_on_date"
    assert dig_info["matched_event"] is None

    dt_img = _save_jpeg(
        tmp_path / "datetime_only.jpg",
        size=(100, 100),
        exif_tags={306: "2026:08:23 09:00:00"},
    )
    dt_info = inspect_image_exif(dt_img, calendar_path=tmp_path / "missing_cal.yaml")
    assert dt_info["iso_date"] == "2026-08-23"
    assert dt_info["orientation"] == "square"
    assert dt_info["calendar_status"] == "unavailable"

    # Corrupt calendar YAML -> unavailable
    bad_cal = tmp_path / "bad_cal.yaml"
    bad_cal.write_text(":::[broken", encoding="utf-8")
    assert inspect_image_exif(dt_img, calendar_path=bad_cal)["calendar_status"] == "unavailable"
    empty_cal = tmp_path / "empty_cal.yaml"
    empty_cal.write_text("foo: bar\n", encoding="utf-8")
    assert inspect_image_exif(dt_img, calendar_path=empty_cal)["calendar_status"] == "unavailable"

    # EC-09: missing EXIF, corrupted file, missing file, non-image file
    plain_img = _save_jpeg(tmp_path / "no_exif.jpg", size=(100, 100))
    plain_info = inspect_image_exif(plain_img, calendar_path=CALENDAR_PATH)
    assert plain_info["exif_status"] == "missing"
    assert plain_info["gps_stripped"] is True

    corrupt_img = tmp_path / "corrupt.jpg"
    corrupt_img.write_bytes(b"not-a-real-jpeg-bytes")
    corrupt_info = inspect_image_exif(corrupt_img, calendar_path=CALENDAR_PATH)
    assert corrupt_info["exif_status"] == "corrupted"
    assert corrupt_info["gps_stripped"] is True

    assert inspect_image_exif(tmp_path / "does_not_exist.jpg")["exif_status"] == "missing"
    video_file = tmp_path / "clip.mp4"
    video_file.write_bytes(b"fake mp4")
    assert inspect_image_exif(video_file)["exif_status"] == "missing"

    # Helper edge cases for full branch coverage
    assert _decode_str(None) is None
    assert _decode_str(b"SONY\x00 ") == "SONY"
    assert _decode_str("   ") is None
    assert _to_float(True) is None
    assert _to_float((1, 0)) is None
    assert _to_float(("bad", 2)) is None
    assert _to_float("bad") is None
    assert _to_float("2.5") == 2.5
    assert _format_exposure_time(0) is None
    assert _format_exposure_time(2.5) == 2.5
    assert _to_int(False) is None
    assert _to_int([800]) == 800
    assert _to_int("bad") is None
    assert _parse_exif_datetime("invalid") is None
    assert _parse_exif_datetime("2026:02:30 10:00:00") is None


# ---------------------------------------------------------------------------
# 3. AC-03 / EC-02 / EC-06 / EC-10 / EC-15 / EC-17: Inbox Discovery & Batches
# ---------------------------------------------------------------------------


def test_ac03_ec02_ec06_ec10_ec15_ec17_inbox_discovery_batches_and_known_handles(
    tmp_path: Path,
) -> None:
    """AC-03 / EC-02 / EC-06 / EC-10 / EC-15 / EC-17:
    Verify coser query extraction (incl. empty_query), known_handles matching,
    subdir & grandchild batch ordering, empty_batch_skipped, max_depth_exceeded_warnings,
    carousel_aspect_warning, exceeds_carousel_limit, and external symlink / '..' GuardError.
    """
    # Query extraction
    q1 = extract_coser_query("20260823_FF47_D3_希美")
    assert q1["coser_search_query"] == "希美"
    assert q1["event_hint"] == "FF47"
    assert q1["day_hint"] == 3
    assert q1["search_status"] == "ok"

    q2 = extract_coser_query("2026-08-23_CWT73_Day2_nozomi_cosp")
    assert q2["coser_search_query"] == "nozomi cosp"
    assert q2["event_hint"] == "CWT73"
    assert q2["day_hint"] == 2

    # EC-15: stripping date & event yields empty_query
    q_empty = extract_coser_query("FF47_Day3")
    assert q_empty["coser_search_query"] == ""
    assert q_empty["search_status"] == "empty_query"
    assert q_empty["event_hint"] == "FF47"
    assert q_empty["day_hint"] == 3

    # known_handles matching
    known_file = tmp_path / "known_handles.yaml"
    known_file.write_text(
        yaml.safe_dump(
            {
                "handles": {
                    "@nozomi_cosp": {
                        "display_name": "希美 Nozomi",
                        "aliases": ["希美", "Nozomi"],
                        "character": "Frieren",
                    },
                    "miku_tw": "初音小咪",
                }
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    exact_hits = match_known_handles("希美", known_file)
    assert exact_hits and exact_hits[0]["handle"] == "nozomi_cosp"
    assert exact_hits[0]["match_type"] == "exact"
    partial_hits = match_known_handles("初音", known_file)
    assert partial_hits and partial_hits[0]["handle"] == "miku_tw"
    assert partial_hits[0]["match_type"] == "partial"
    assert match_known_handles("", known_file) == []
    assert match_known_handles("希美", tmp_path / "missing.yaml") == []

    bad_known = tmp_path / "bad_known.yaml"
    bad_known.write_text("- not-a-dict\n", encoding="utf-8")
    with pytest.raises(GuardError):
        match_known_handles("希美", bad_known)

    # Inbox tree with:
    # 1) single_coser/ (single subdir, portrait + landscape -> EC-10 carousel_aspect_warning)
    # 2) multi_nozomi/ with loose root image + 2 grandchild sets + 1 empty grandchild (EC-02)
    #    + 1 great-grandchild dir (EC-17)
    # 3) empty_subdir/ (EC-02)
    # 4) big_carousel/ with 11 images (exceeds_carousel_limit)
    inbox = tmp_path / "media_inbox"
    _save_jpeg(
        inbox / "FF47_D3_希美" / "loose.jpg",
        size=(80, 120),
        exif_ifd_tags={36867: "2026:08:23 14:00:00"},
    )
    _save_jpeg(inbox / "FF47_D3_希美" / "set1_a" / "a1.jpg", size=(80, 120))
    _save_jpeg(inbox / "FF47_D3_希美" / "set2_b" / "b1.jpg", size=(80, 120))
    (inbox / "FF47_D3_希美" / "set3_empty").mkdir(parents=True)
    (inbox / "FF47_D3_希美" / "set1_a" / "too_deep_great_grandchild").mkdir(parents=True)

    _save_jpeg(inbox / "single_mixed" / "portrait.jpg", size=(80, 120))
    _save_jpeg(inbox / "single_mixed" / "landscape.jpg", size=(120, 80))

    (inbox / "empty_subdir").mkdir(parents=True)
    for i in range(11):
        _save_jpeg(inbox / "big_carousel" / f"img_{i:02d}.jpg", size=(100, 100))

    report = discover_inbox_batches(
        inbox_dir=inbox,
        calendar_path=CALENDAR_PATH,
        known_handles_path=known_file,
    )
    batch_ids = [b["batch_id"] for b in report["batches"]]
    assert "FF47_D3_希美/_root" in batch_ids
    assert "FF47_D3_希美/set1_a" in batch_ids
    assert "FF47_D3_希美/set2_b" in batch_ids
    assert batch_ids.index("FF47_D3_希美/set1_a") < batch_ids.index("FF47_D3_希美/set2_b")
    assert "single_mixed" in batch_ids
    assert "big_carousel" in batch_ids

    # EC-02: empty grandchild & empty subdir skipped
    assert "FF47_D3_希美/set3_empty" in report["empty_batch_skipped"]
    assert "empty_subdir" in report["empty_batch_skipped"]

    # EC-17: great-grandchild reported in max_depth_exceeded_warnings
    assert "FF47_D3_希美/set1_a/too_deep_great_grandchild" in report["max_depth_exceeded_warnings"]

    # EC-10: mixed portrait + landscape warning
    mixed_batch = next(b for b in report["batches"] if b["batch_id"] == "single_mixed")
    assert mixed_batch["carousel_aspect_warning"] is not None

    # Exceeds carousel limit flag
    big_batch = next(b for b in report["batches"] if b["batch_id"] == "big_carousel")
    assert big_batch["exceeds_carousel_limit"] is True

    # Single file target & subdir target & max_depth=1
    single_file_rep = discover_inbox_batches(
        inbox_dir=inbox,
        target_path="FF47_D3_希美/loose.jpg",
        calendar_path=CALENDAR_PATH,
        known_handles_path=known_file,
    )
    assert single_file_rep["batch_count"] == 1
    assert single_file_rep["batches"][0]["matched_event"]["event_code"] == "FF47"

    depth1_rep = discover_inbox_batches(inbox_dir=inbox, target_path="FF47_D3_希美", max_depth=1)
    assert any("set1_a" in w for w in depth1_rep["max_depth_exceeded_warnings"])

    root_target_rep = discover_inbox_batches(inbox_dir=inbox, target_path=str(inbox))
    assert root_target_rep["batch_count"] == report["batch_count"]

    # Unsupported extension / missing target / missing inbox / '..' traversal / external symlink (EC-06)
    txt_file = inbox / "note.txt"
    txt_file.write_text("hi", encoding="utf-8")
    with pytest.raises(GuardError, match="Unsupported"):
        discover_inbox_batches(inbox_dir=inbox, target_path="note.txt")
    with pytest.raises(GuardError, match="not found"):
        discover_inbox_batches(inbox_dir=inbox, target_path="no_such_dir")
    with pytest.raises(GuardError, match="not found"):
        discover_inbox_batches(inbox_dir=tmp_path / "missing_inbox")
    with pytest.raises(GuardError, match="outside media_inbox"):
        discover_inbox_batches(inbox_dir=inbox, target_path="../outside")

    outside = _save_jpeg(tmp_path / "ext_leak.jpg")
    (inbox / "single_mixed" / "bad_link.jpg").symlink_to(outside)
    with pytest.raises(GuardError, match="outside media_inbox"):
        discover_inbox_batches(inbox_dir=inbox)


# ---------------------------------------------------------------------------
# 4. AC-05 / AC-06 / EC-01 / EC-05 / EC-08 / EC-09 / EC-10 / EC-11: Template & Verifier
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ac05_ac06_ec01_ec05_ec08_ec09_ec10_ec11_template_photo_tag_and_verifier(
    tmp_path: Path,
) -> None:
    """AC-05 / AC-06 / EC-01 / EC-05 / EC-08 / EC-09 / EC-10 / EC-11:
    Template defaults photo_tag_handle to coser_handle, explicit ''/None disables it,
    invalid handle raises GuardError; verifier checks mixed carousel aspect ratios,
    deduplicates photo_tag_handles, and surfaces timeout_unverified cleanly.
    """
    base_vars = {
        "year": 2026,
        "month_abbr": "Aug.",
        "day": 23,
        "event_code": "FF47",
        "day_num": 3,
        "coser_handle": "nozomi_cosp",
    }
    # AC-05: default photo_tag_handle mirrors coser_handle
    res_default = render_template("ig_cosplay_event_v1", base_vars, templates_dir=TEMPLATES_DIR)
    assert res_default.photo_tag_handle == "nozomi_cosp"

    # EC-01: explicit "" or None disables photo_tag_handle
    res_empty = render_template(
        "ig_cosplay_event_v1",
        {**base_vars, "photo_tag_handle": ""},
        templates_dir=TEMPLATES_DIR,
    )
    assert res_empty.photo_tag_handle is None

    res_none = render_template(
        "ig_cosplay_event_v1",
        {**base_vars, "photo_tag_handle": None},
        templates_dir=TEMPLATES_DIR,
    )
    assert res_none.photo_tag_handle is None

    # EC-05: invalid photo_tag_handle raises GuardError
    with pytest.raises(GuardError):
        render_template(
            "ig_cosplay_event_v1",
            {**base_vars, "photo_tag_handle": "bad..handle."},
            templates_dir=TEMPLATES_DIR,
        )

    # AC-06 / EC-09 / EC-10: check_carousel_aspect_ratios
    p_img = _save_jpeg(tmp_path / "p.jpg", size=(80, 120), exif_ifd_tags={36867: "2026:08:23 12:00:00"})
    l_img = _save_jpeg(tmp_path / "l.jpg", size=(120, 80), exif_ifd_tags={36867: "2026:08:23 12:05:00"})
    bad_img = tmp_path / "corrupt.jpg"
    bad_img.write_bytes(b"corrupted")

    mixed_res = check_carousel_aspect_ratios([p_img, l_img, bad_img])
    assert mixed_res["carousel_aspect_warning"] is not None
    assert all(d["gps_stripped"] is True for d in mixed_res["details"])

    same_res = check_carousel_aspect_ratios([p_img, p_img])
    assert same_res["carousel_aspect_warning"] is None

    # EC-11: run_pre_stage_verification deduplicates photo_tag_handles with caption handles
    class _CountingReader:
        def __init__(self) -> None:
            self.targets: list[str] = []

        async def read_content(self, target: str = "feed", limit: int = 1) -> dict[str, Any]:
            self.targets.append(target)
            return {
                "platform": "instagram",
                "target": target,
                "profile_exists": True,
                "display_name": target.lstrip("@"),
                "header_summary": f"{target} Cosplayer",
            }

    reader = _CountingReader()
    report = await run_pre_stage_verification(
        event_code="FF47",
        day_num=3,
        event_date="2026-08-23",
        hashtags=res_default.hashtags,
        media_paths=[p_img, l_img],
        handles=["@nozomi_cosp"],
        photo_tag_handles=["NOZOMI_COSP", "@extra_tag"],
        reader=reader,
        events_calendar_path=CALENDAR_PATH,
    )
    assert report.carousel_aspect_warning is not None
    assert report.summary()["carousel_aspect_warning"] is not None
    # nozomi_cosp checked only once despite appearing in both handles & photo_tag_handles
    assert [t.lower() for t in reader.targets] == ["@nozomi_cosp", "@extra_tag"]

    # EC-08: timeout during handle pre-check -> timeout_unverified
    class _SlowReader:
        async def read_content(self, target: str = "feed", limit: int = 1) -> dict[str, Any]:
            await asyncio.sleep(0.2)
            return {"profile_exists": True}

    slow_rep = await run_pre_stage_verification(
        handles=["@slow_user"],
        reader=_SlowReader(),
        handle_check_timeout_sec=0.02,
    )
    assert slow_rep.handle_check_status == "timeout_unverified"
    assert slow_rep.verified is False


# ---------------------------------------------------------------------------
# 5. AC-04 / AC-05 / EC-01 / EC-04..EC-08 / EC-11 / EC-13 / EC-15 / EC-16 / NFR-04:
#    InstagramWebAdapter photo auto-tagging & search_accounts (EN / ZH-TW / JA)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "placeholder_key"),
    [
        ("en", "Search"),
        ("zh", "搜尋"),
        ("ja", "検索"),
    ],
)
async def test_ac05_ec04_ec05_ec06_ec07_ec11_ec13_nfr04_ig_photo_tagging_trilingual(
    locale: str,
    placeholder_key: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-05 / EC-01 / EC-04 / EC-05 / EC-06 / EC-07 / EC-11 / EC-13 / NFR-04:
    Verify _normalize_photo_tag_handles (dedupe, >20 GuardError, invalid handle GuardError),
    invalid photo_tag_scope GuardError, EN/ZH-TW/JA exact-match photo tagging,
    carousel scope='all', timeout/no-match Escape -> manual_required, and disallowed tag handling.
    """
    async def _no_sleep(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(ig_mod, "human_jitter", _no_sleep)

    # EC-11: case-insensitive deduplication preserving order
    assert _normalize_photo_tag_handles(["@Nozomi_Cosp", "nozomi_cosp", "@yaru"]) == [
        "Nozomi_Cosp",
        "yaru",
    ]
    assert _normalize_photo_tag_handles([]) == []

    # EC-04: >20 handles raises GuardError
    with pytest.raises(GuardError, match="Too many photo_tag_handles"):
        _normalize_photo_tag_handles([f"user_{i}" for i in range(21)], max_tags=20)

    # EC-05: invalid handle raises GuardError
    for bad_handle in ("bad..user", "trailing.", "has space"):
        with pytest.raises(GuardError):
            _normalize_photo_tag_handles([bad_handle])

    # Build dummy controller + adapter
    cfg = AppConfig()
    adapter = InstagramWebAdapter(controller=type("C", (), {"cfg": cfg})(), approvals=PublishApprovalStore())

    # EC-06: invalid photo_tag_scope in stage_post raises GuardError before browser touch
    with pytest.raises(GuardError, match="Invalid photo_tag_scope"):
        await adapter.stage_post(
            media_paths=["a.jpg"],
            caption="hi",
            photo_tag_scope="second",
        )

    # EC-01: empty handles -> skipped
    page_empty = _FakePage()
    dialog_empty = _FakeLocator(visible=True, texts=["dialog"])
    skip_res = await adapter._apply_photo_tags(page_empty, dialog_empty, handles=[], scope="first")
    assert skip_res["photo_tag_status"] == "skipped"

    # EN / ZH-TW / JA exact match tagging + scope="all" across 2 slides
    clicks: list[str] = []
    preview_loc = _FakeLocator(
        visible=True,
        texts=["img"],
        bbox={"x": 100.0, "y": 200.0, "width": 400.0, "height": 500.0},
        click_log=clicks,
        name="preview",
    )
    search_loc = _FakeLocator(visible=True, texts=[""], click_log=clicks, name=f"search_{locale}")
    option_loc = _FakeLocator(
        visible=True,
        texts=["other_user\nOther", "nozomi_cosp\n希美 Nozomi"],
        click_log=clicks,
        name=f"opt_{locale}",
    )
    next_arrow = _FakeLocator(visible=True, texts=["Next"], click_log=clicks, name="carousel_next")

    dialog = _FakeLocator(
        visible=True,
        texts=["dialog"],
        child_map={
            "img": preview_loc,
            placeholder_key: search_loc,
            'role="option"': option_loc,
            'aria-label="Next"': next_arrow,
        },
    )
    page = _FakePage(locator_map={'role="option"': option_loc})

    tag_res = await adapter._apply_photo_tags(
        page=page,
        dialog=dialog,
        handles=["nozomi_cosp"],
        scope="all",
        slide_count=2,
        timeout_ms=200,
    )
    assert tag_res["photo_tag_status"] == "tagged"
    assert tag_res["tagged_handles"] == ["nozomi_cosp"]
    assert tag_res["manual_required_handles"] == []
    # Clicked center (100+200=300, 200+250=450) on both slides + clicked carousel next
    assert page.mouse.clicks == [(300.0, 450.0), (300.0, 450.0)]
    assert "carousel_next" in clicks

    # EC-07: timeout / no exact match -> Escape + manual_required
    nomatch_opt = _FakeLocator(visible=True, texts=["someone_else\nOther"], name="nomatch")
    dialog_nomatch = _FakeLocator(
        visible=True,
        texts=["dialog"],
        child_map={"img": preview_loc, placeholder_key: search_loc, 'role="option"': nomatch_opt},
    )
    page_nomatch = _FakePage(locator_map={'role="option"': nomatch_opt})
    nm_res = await adapter._apply_photo_tags(
        page=page_nomatch,
        dialog=dialog_nomatch,
        handles=["missing_user"],
        timeout_ms=100,
    )
    assert nm_res["photo_tag_status"] == "manual_required"
    assert nm_res["manual_required_handles"] == ["missing_user"]
    assert "Escape" in page_nomatch.keyboard.pressed

    # EC-13: target disallows tagging -> Escape + manual_required, never clicks Share
    disallowed_opt = _FakeLocator(
        visible=True,
        texts=["private_coser\nCan't be tagged"],
        click_log=clicks,
        name="disallowed",
    )
    dialog_dis = _FakeLocator(
        visible=True,
        texts=["dialog"],
        child_map={"img": preview_loc, placeholder_key: search_loc, 'role="option"': disallowed_opt},
    )
    page_dis = _FakePage(locator_map={'role="option"': disallowed_opt})
    dis_res = await adapter._apply_photo_tags(
        page=page_dis,
        dialog=dialog_dis,
        handles=["private_coser"],
        timeout_ms=100,
    )
    assert dis_res["photo_tag_status"] == "manual_required"
    assert "Escape" in page_dis.keyboard.pressed
    assert not any("disallowed" in c for c in clicks)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "nav_label"),
    [
        ("en", "Search"),
        ("zh", "搜尋"),
        ("ja", "検索"),
    ],
)
async def test_ac04_ec04_ec08_ec15_ec16_nfr04_ig_search_accounts_trilingual(
    locale: str,
    nav_label: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC-04 / EC-04 / EC-08 / EC-15 / EC-16 / NFR-04:
    Verify InstagramWebAdapter.search_accounts across EN/ZH-TW/JA, limit clamping 1..10,
    empty_query, login_required pause, timeout, and no_results.
    """
    async def _no_sleep(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(ig_mod, "human_jitter", _no_sleep)

    # Relevance scoring sanity
    assert _score_search_candidate("nozomi", "nozomi", "", "", 0) == 1.0
    assert _score_search_candidate("nozomi", "nozomi_cosp", "", "", 0) == 0.9
    assert _score_search_candidate("nozomi", "cosp_nozomi", "", "", 0) == 0.75
    assert _score_search_candidate("cosplay", "abc", "", "cosplay bio", 0) == 0.6
    assert _score_search_candidate("xyz", "abc", "", "", 2) == 0.4

    class _MockCtrl:
        def __init__(self, page: _FakePage) -> None:
            self.cfg = AppConfig()
            self._page = page

        async def connect(self) -> _FakePage:
            return self._page

    # 1) Trilingual happy path + limit clamped to 10 (EC-04)
    raw_candidates = [
        {"handle": "explore", "display_name": "Reserved", "subtitle": ""},  # filtered
        *[
            {"handle": f"nozomi_{i}", "display_name": f"希美 {i}", "subtitle": "Cosplayer"}
            for i in range(15)
        ],
    ]
    search_input = _FakeLocator(visible=True, texts=[""], name=f"input_{locale}")
    probe_loc = _FakeLocator(visible=True, texts=["nozomi_0"], name="probe")
    page_ok = _FakePage(
        locator_map={
            nav_label: search_input,
            'a[role="link"]': probe_loc,
        },
        eval_result=raw_candidates,
    )
    adapter = InstagramWebAdapter(controller=_MockCtrl(page_ok), approvals=PublishApprovalStore())

    async def _auth_ok() -> dict[str, Any]:
        return {"platform": "instagram", "status": "authenticated"}

    monkeypatch.setattr(adapter, "check_session", _auth_ok)

    res = await adapter.search_accounts("nozomi", limit=50, timeout_ms=300)
    assert res["search_status"] == "ok"
    assert res["count"] == 10  # EC-04 clamped to 10
    assert all(c["source"] == "ig_search" for c in res["candidates"])
    assert all(c["handle"] != "explore" for c in res["candidates"])

    # EC-15: empty query
    empty_res = await adapter.search_accounts("   ")
    assert empty_res["search_status"] == "empty_query"
    assert empty_res["count"] == 0

    # EC-16: login_required / 2FA pauses immediately
    async def _auth_needed() -> dict[str, Any]:
        return {
            "platform": "instagram",
            "status": "login_required",
            "screenshot_path": "/tmp/login.png",
            "message": "Please sign in.",
        }

    monkeypatch.setattr(adapter, "check_session", _auth_needed)
    paused = await adapter.search_accounts("nozomi")
    assert paused["search_status"] == "login_required"
    assert paused["count"] == 0
    assert paused["screenshot_path"] == "/tmp/login.png"

    # EC-08: timeout when evaluate raises TimeoutError
    monkeypatch.setattr(adapter, "check_session", _auth_ok)
    page_timeout = _FakePage(
        locator_map={nav_label: search_input, 'a[role="link"]': probe_loc},
        eval_error=TimeoutError("search timed out"),
    )
    adapter.controller = _MockCtrl(page_timeout)
    to_res = await adapter.search_accounts("nozomi", timeout_ms=200)
    assert to_res["search_status"] == "timeout"

    # no_results when evaluate returns []
    page_empty = _FakePage(
        locator_map={nav_label: search_input, 'a[role="link"]': probe_loc},
        eval_result=[],
    )
    adapter.controller = _MockCtrl(page_empty)
    nr_res = await adapter.search_accounts("nonexistent_xyz", timeout_ms=200)
    assert nr_res["search_status"] == "no_results"


# ---------------------------------------------------------------------------
# 6. AC-07 / EC-12 / EC-18: Scheduler models, 0600 store & multi-batch isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ac07_ec12_ec18_scheduler_photo_tags_roundtrip_and_batch_isolation(
    tmp_path: Path,
) -> None:
    """AC-07 / EC-12 / EC-18:
    ScheduleJob roundtrips photo_tag_handles, photo_tag_scope, batch_id (backward-compatible),
    ScheduleStore preserves 0600 permissions, ScheduleWorker forwards photo tags,
    and a failed batch never contaminates subsequent batches.
    """
    now_iso = datetime.now(ZoneInfo("Asia/Taipei")).isoformat()
    legacy_payload = {
        "job_id": "job_legacy",
        "media_paths": ["/tmp/a.jpg"],
        "caption": "legacy",
        "schedule_at": now_iso,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    legacy_job = ScheduleJob.from_dict(legacy_payload)
    assert legacy_job.photo_tag_handles == []
    assert legacy_job.photo_tag_scope == "first"
    assert legacy_job.batch_id is None

    v6_job = ScheduleJob.from_dict(
        {
            **legacy_payload,
            "job_id": "job_v6",
            "photo_tag_handles": ["nozomi_cosp"],
            "photo_tag_scope": "all",
            "batch_id": "FF47_D3_希美/set1",
        }
    )
    dumped = v6_job.to_dict()
    reloaded = ScheduleJob.from_dict(dumped)
    assert reloaded.photo_tag_handles == ["nozomi_cosp"]
    assert reloaded.photo_tag_scope == "all"
    assert reloaded.batch_id == "FF47_D3_希美/set1"

    # Multi-batch queue: Batch 1 missing media (fails), Batch 2 valid (publishes cleanly)
    inbox = tmp_path / "media_inbox"
    img_ok = _save_jpeg(inbox / "FF47_D3_希美" / "set2" / "ok.jpg")

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.scheduler.queue_file = str(tmp_path / "runtime" / "schedule_queue.json")
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())

    due_at = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(seconds=2)).isoformat()
    job_fail = store.create_pending_job(
        media_paths=[str(inbox / "FF47_D3_希美" / "set1" / "deleted.jpg")],
        caption="Batch 1 (missing media)",
        schedule_at=due_at,
    )
    job_ok = store.create_pending_job(
        media_paths=[str(img_ok)],
        caption="Batch 2 (valid)",
        schedule_at=due_at,
    )
    # Persist v0.6.0 fields via locked update and approve both
    with store._locked():
        jobs = store._load_jobs_unlocked()
        for j in jobs:
            if j.job_id == job_fail.job_id:
                j.batch_id = "FF47_D3_希美/set1"
            elif j.job_id == job_ok.job_id:
                j.photo_tag_handles = ["nozomi_cosp"]
                j.photo_tag_scope = "all"
                j.batch_id = "FF47_D3_希美/set2"
        store._save_jobs_unlocked(jobs)

    store.approve_by_token(job_fail.confirm_token or "")
    store.approve_by_token(job_ok.confirm_token or "")
    assert stat.S_IMODE(store.queue_path.stat().st_mode) == 0o600

    stub = _StubV6Adapter()
    future_now = datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(minutes=5)
    worker = ScheduleWorker(cfg, store, stub, now_fn=lambda: future_now)
    results = await worker.process_due_jobs_once()

    by_id = {r["job_id"]: r for r in results}
    assert by_id[job_fail.job_id]["status"] == JobStatus.FAILED_MEDIA_MISSING.value
    assert by_id[job_ok.job_id]["status"] == JobStatus.PUBLISHED.value
    assert len(stub.staged_calls) == 1
    assert stub.staged_calls[0]["photo_tag_handles"] == ["nozomi_cosp"]
    assert stub.staged_calls[0]["photo_tag_scope"] == "all"


# ---------------------------------------------------------------------------
# 7. AC-02 / AC-04 / AC-05 / AC-08 / AC-09 / EC-01 / EC-06 / EC-14 / EC-15 / EC-16 / EC-19 / NFR-01..02:
#    MCP server 10-tool contract, offline social_inspect_media, social_read search, social_stage_post
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ac02_ac04_ac05_ac08_ac09_ec14_ec19_nfr01_nfr02_mcp_10_tools_and_workflows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-02 / AC-04 / AC-05 / AC-08 / AC-09 / EC-01 / EC-06 / EC-14 / EC-15 / EC-16 / EC-19 / NFR-01 / NFR-02:
    Verify 10 MCP tools (<=10, all <=320 chars), offline social_inspect_media (0 Chrome connect),
    social_read search:/inbox_search: merging known_handles + IG search,
    social_stage_post photo_tag_handles default & explicit disable, and synced docs.
    """
    # AC-08 / EC-14 / NFR-01: 10 tools <= 10, all descriptions <= 320 chars
    tools = await srv.mcp.list_tools()
    assert len(tools) == 10
    assert any(t.name == "social_inspect_media" for t in tools)
    assert all(len((t.description or "").strip()) <= 320 for t in tools)

    inbox = tmp_path / "media_inbox"
    img1 = _save_jpeg(
        inbox / "FF47_D3_希美" / "p1.jpg",
        size=(80, 120),
        exif_ifd_tags={36867: "2026:08:23 15:00:00"},
        gps_ifd={1: "N", 2: (25.0, 0.0, 0.0)},
    )
    (inbox / "FF47_Day3").mkdir(parents=True)
    _save_jpeg(inbox / "FF47_Day3" / "empty_q.jpg", size=(100, 100))

    known_file = tmp_path / "known_handles.yaml"
    known_file.write_text(
        yaml.safe_dump({"handles": {"nozomi_cosp": {"display_name": "希美 Nozomi", "aliases": ["希美"]}}}, allow_unicode=True),
        encoding="utf-8",
    )

    cfg = AppConfig()
    cfg.social.media_inbox_dir = str(inbox)
    cfg.social.screenshots_dir = str(tmp_path / "shots")
    cfg.scheduler.queue_file = str(tmp_path / "runtime" / "schedule_queue.json")
    cfg.verification = VerificationConfig(
        templates_dir=str(TEMPLATES_DIR),
        events_calendar_path=str(CALENDAR_PATH),
        known_handles_path=str(known_file),
        verify_before_stage=True,
    )
    store = ScheduleStore(cfg.scheduler.resolved_queue_file())
    stub = _StubV6Adapter()

    connect_called = False

    async def _forbid_connect() -> Any:
        nonlocal connect_called
        connect_called = True
        raise AssertionError("social_inspect_media MUST NOT connect to Chrome!")

    monkeypatch.setattr(srv, "cfg", cfg)
    monkeypatch.setattr(srv, "schedule_store", store)
    monkeypatch.setattr(srv, "approvals", PublishApprovalStore())
    monkeypatch.setattr(srv, "adapters", {"instagram": stub})
    monkeypatch.setattr(srv.controller, "cfg", cfg)
    monkeypatch.setattr(srv.controller, "media_guard", MediaGuard(cfg))
    monkeypatch.setattr(srv.controller, "connect", _forbid_connect)

    # AC-02 / EC-19 / NFR-02: social_inspect_media single file & full inbox offline (0 Chrome, <= 1.0s)
    t0 = time.monotonic()
    single_res = json.loads(await srv.social_inspect_media(path="FF47_D3_希美/p1.jpg"))
    elapsed = time.monotonic() - t0
    assert connect_called is False
    assert elapsed <= 1.0
    assert single_res["status"] == "ok"
    assert single_res["mode"] == "single_file"
    assert single_res["gps_stripped"] is True
    assert single_res["exif"]["matched_event"]["event_code"] == "FF47"

    inbox_res = json.loads(await srv.social_inspect_media())
    assert connect_called is False
    assert inbox_res["status"] == "ok"
    assert inbox_res["mode"] == "inbox_batches"
    assert inbox_res["batch_count"] == 2

    subdir_res = json.loads(await srv.social_inspect_media(path="FF47_D3_希美"))
    assert subdir_res["status"] == "ok"
    assert subdir_res["batch_count"] == 1

    # EC-06 / EC-19: path traversal rejected
    trav_res = json.loads(await srv.social_inspect_media(path="../outside.jpg"))
    assert trav_res["status"] == "error"

    # AC-04: social_read inbox_search:<subdir> merges known_handles (first) + IG search (deduped)
    inbox_search = json.loads(await srv.social_read(target="inbox_search:FF47_D3_希美", limit=50))
    assert inbox_search["search_status"] == "ok"
    assert inbox_search["event_hint"] == "FF47"
    assert inbox_search["day_hint"] == 3
    assert inbox_search["candidates"][0]["handle"] == "nozomi_cosp"
    assert inbox_search["candidates"][0]["source"] == "known_handles"
    # nozomi_cosp deduped, nozomi_alt appended from ig_search
    assert [c["handle"] for c in inbox_search["candidates"]] == ["nozomi_cosp", "nozomi_alt"]
    assert stub.search_calls[-1][1] == 10  # clamped <= 10

    # search:<query>
    direct_search = json.loads(await srv.social_read(target="search:nozomi", limit=3))
    assert direct_search["search_status"] == "ok"

    # EC-15: inbox_search on date/event-only subdir -> empty_query
    empty_search = json.loads(await srv.social_read(target="inbox_search:FF47_Day3"))
    assert empty_search["search_status"] == "empty_query"
    assert empty_search["event_hint"] == "FF47"

    # EC-06: inbox_search path traversal rejected
    bad_inbox_search = json.loads(await srv.social_read(target="inbox_search:../etc"))
    assert bad_inbox_search["status"] == "error"

    # EC-16: login_required pauses search
    stub.search_res = {"platform": "instagram", "search_status": "login_required", "message": "Login"}
    paused_search = json.loads(await srv.social_read(target="search:nozomi"))
    assert paused_search["search_status"] == "login_required"
    assert paused_search["count"] == 0
    stub.search_res = None

    # AC-05 / EC-14: social_stage_post defaults photo_tag_handles from template coser_handle
    staged_default = json.loads(
        await srv.social_stage_post(
            media_paths=[str(img1.relative_to(inbox))],
            template_id="ig_cosplay_event_v1",
            template_vars={
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
            },
            batch_id="FF47_D3_希美",
        )
    )
    assert staged_default["status"] == "staged_pending_confirmation"
    assert staged_default["tagged_handles"] == ["nozomi_cosp"]
    assert staged_default["batch_id"] == "FF47_D3_希美"
    assert stub.staged_calls[-1]["photo_tag_handles"] == ["nozomi_cosp"]

    # EC-01: explicit photo_tag_handles=[] disables photo tagging
    staged_disabled = json.loads(
        await srv.social_stage_post(
            media_paths=[str(img1.relative_to(inbox))],
            template_id="ig_cosplay_event_v1",
            template_vars={
                "year": 2026,
                "month_abbr": "Aug.",
                "day": 23,
                "event_code": "FF47",
                "day_num": 3,
                "coser_handle": "nozomi_cosp",
            },
            photo_tag_handles=[],
        )
    )
    assert staged_disabled["photo_tag_status"] == "skipped"
    assert stub.staged_calls[-1]["photo_tag_handles"] == []

    # local_queue staging preserves photo_tag_handles, photo_tag_scope, batch_id & confirm_token
    future_at = (datetime.now(ZoneInfo("Asia/Taipei")) + timedelta(hours=2)).isoformat()
    staged_q = json.loads(
        await srv.social_stage_post(
            media_paths=[str(img1.relative_to(inbox))],
            caption="Queued post",
            schedule_at=future_at,
            schedule_mode="local_queue",
            photo_tag_handles=["@nozomi_cosp"],
            photo_tag_scope="all",
            batch_id="FF47_D3_希美/set1",
            verify_before_stage=False,
        )
    )
    assert staged_q["status"] == "staged_pending_confirmation"
    assert staged_q["photo_tag_handles"] == ["nozomi_cosp"]
    assert staged_q["photo_tag_scope"] == "all"
    assert staged_q["batch_id"] == "FF47_D3_希美/set1"

    # AC-09: Docs synced with social_inspect_media & 10-tool workflow
    for rel_doc in (
        ".agents/skills/social-browser/SKILL.md",
        "README.md",
        "docs/06_deployment_guide.md",
        "templates/ig_cosplay_event_post_prompt.md",
    ):
        text = (REPO_ROOT / rel_doc).read_text(encoding="utf-8")
        assert "social_inspect_media" in text, f"Missing social_inspect_media in {rel_doc}"
