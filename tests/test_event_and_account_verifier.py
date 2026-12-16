"""Offline deterministic tests for event calendar, EXIF, and @handle verifier (v0.3.0)."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from src.browser.guards import GuardError
from src.social.verifier import (
    load_events_calendar,
    load_known_handles,
    read_image_exif_date,
    run_pre_stage_verification,
    verify_event_calendar_and_hashtags,
    verify_handles,
    verify_media_exif_against_date,
)

REPO_CALENDAR = Path(__file__).resolve().parent.parent / "config" / "events_calendar.yaml"


def _save_jpeg(path: Path, exif_datetime_original: str | None = None) -> Path:
    img = Image.new("RGB", (64, 64), color=(120, 180, 220))
    if exif_datetime_original is not None:
        exif = Image.Exif()
        exif[36867] = exif_datetime_original
        img.save(path, format="JPEG", exif=exif)
    else:
        img.save(path, format="JPEG")
    return path


class _MockReader:
    def __init__(self, responses: dict[str, Any] | None = None, delay_sec: float = 0.0) -> None:
        self.responses = responses or {}
        self.delay_sec = delay_sec
        self.calls: list[str] = []

    async def read_content(self, target: str = "feed", limit: int = 5) -> dict[str, Any]:
        self.calls.append(target)
        if self.delay_sec > 0:
            await asyncio.sleep(self.delay_sec)
        resp = self.responses.get(target)
        if isinstance(resp, Exception):
            raise resp
        if resp is None:
            return {
                "platform": "instagram",
                "target": target,
                "profile_exists": True,
                "not_found": False,
                "display_name": target.lstrip("@"),
                "bio_summary": "Cosplayer",
                "header_summary": f"{target} Cosplayer",
            }
        return resp


@pytest.mark.asyncio
async def test_t_r1_ac_03_calendar_and_exif_matched(tmp_path: Path) -> None:
    """T-R1-AC-03: FF47 Day3 (2026-08-23) with matching EXIF returns matched and no warnings."""
    photo = _save_jpeg(tmp_path / "ff47.jpg", exif_datetime_original="2026:08:23 14:30:00")
    reader = _MockReader(
        {
            "@nozomi_cosp": {
                "platform": "instagram",
                "target": "@nozomi_cosp",
                "profile_exists": True,
                "not_found": False,
                "display_name": "Nozomi",
                "bio_summary": "FF47 Day3",
                "header_summary": "Nozomi FF47 Day3",
            }
        }
    )

    report = await run_pre_stage_verification(
        event_code="FF47",
        day_num=3,
        event_date=date(2026, 8, 23),
        hashtags=["#cosplay", "#ff47", "#コスプレ"],
        media_paths=[photo],
        handles=["@nozomi_cosp"],
        reader=reader,
        events_calendar_path=REPO_CALENDAR,
    )
    assert report.verified is True
    assert report.calendar_status == "matched"
    assert report.exif_status == "matched"
    assert report.handle_check_status == "verified"
    assert report.warnings == []
    assert report.severe_issues == []
    summary = report.summary()
    assert summary["verified"] is True
    assert summary["warning_count"] == 0


@pytest.mark.asyncio
async def test_t_r1_ac_04_calendar_hashtag_and_exif_mismatch(tmp_path: Path) -> None:
    """T-R1-AC-04: Date mismatch, cross-event hashtag, or EXIF mismatch flags severe_issues."""
    cal = load_events_calendar(REPO_CALENDAR)

    # Wrong date for FF47 Day3 (2026-08-24 instead of 2026-08-23)
    res_date = verify_event_calendar_and_hashtags(
        calendar_data=cal,
        event_code="FF47",
        day_num=3,
        event_date=date(2026, 8, 24),
        hashtags=["#cosplay", "#ff47"],
    )
    assert res_date["calendar_status"] == "mismatch"
    assert any("mismatch" in issue.lower() for issue in res_date["severe_issues"])

    # Cross-event hashtag #ff46 when event_code=FF48
    res_tag = verify_event_calendar_and_hashtags(
        calendar_data=cal,
        event_code="FF48",
        day_num=1,
        event_date=date(2027, 2, 5),
        hashtags=["#cosplay", "#ff48", "#ff46"],
    )
    assert res_tag["calendar_status"] == "mismatch"
    assert res_tag["conflicting_hashtags"] == ["#ff46"]

    # EXIF captured 13 days earlier (> exif_max_day_diff=1)
    old_photo = _save_jpeg(tmp_path / "old.jpg", exif_datetime_original="2026:08:10 11:00:00")
    exif_res = verify_media_exif_against_date([old_photo], date(2026, 8, 23), max_day_diff=1)
    assert exif_res["exif_status"] == "mismatch"
    assert len(exif_res["severe_issues"]) == 1

    # strict_verify=True raises GuardError
    with pytest.raises(GuardError, match="EXIF date mismatch"):
        await run_pre_stage_verification(
            event_code="FF47",
            day_num=3,
            event_date=date(2026, 8, 23),
            hashtags=["#ff47"],
            media_paths=[old_photo],
            handles=[],
            events_calendar_path=REPO_CALENDAR,
            strict_verify=True,
        )


@pytest.mark.asyncio
async def test_t_r1_ac_05_handle_existence_known_aliases_and_404(tmp_path: Path) -> None:
    """T-R1-AC-05: Verify @handle existence, known_handles alias matching, and 404 detection."""
    known_file = tmp_path / "known_handles.yaml"
    known_file.write_text(
        """
handles:
  nozomi_cosp:
    display_name: "Nozomi"
    aliases: ["希", "Nozomi Cosplay"]
""",
        encoding="utf-8",
    )
    known = load_known_handles(known_file)

    reader = _MockReader(
        {
            "@nozomi_cosp": {
                "platform": "instagram",
                "target": "@nozomi_cosp",
                "profile_exists": True,
                "not_found": False,
                "display_name": "Nozomi Cosplay",
                "bio_summary": "Taipei cosplayer",
                "header_summary": "Nozomi Cosplay Taipei cosplayer",
            },
            "@ghost_404": {
                "platform": "instagram",
                "target": "@ghost_404",
                "profile_exists": False,
                "not_found": True,
                "header_summary": "Sorry, this page isn't available.",
            },
        }
    )

    res_ok = await verify_handles(["@nozomi_cosp", "nozomi_cosp"], reader, known_handles=known)
    assert res_ok["handle_check_status"] == "verified"
    assert res_ok["handle_results"][0]["verified_exists"] is True
    assert res_ok["handle_results"][0]["known_alias_match"] is True
    assert len(reader.calls) == 1  # deduplicated

    res_404 = await verify_handles(["@ghost_404"], reader, known_handles=known)
    assert res_404["handle_check_status"] == "not_found"
    assert res_404["handle_results"][0]["status"] == "not_found"
    assert len(res_404["severe_issues"]) == 1

    # Known alias mismatch generates warning, skipped when reader=None
    alias_mismatch = await verify_handles(
        ["@other_coser"],
        reader,
        known_handles={"other_coser": "Expected Name"},
    )
    assert alias_mismatch["handle_results"][0]["known_alias_match"] is False
    assert any("known alias" in w for w in alias_mismatch["warnings"])

    skipped = await verify_handles(["@nozomi_cosp"], reader=None)
    assert skipped["handle_check_status"] == "skipped"


def test_t_r2_ec_02_missing_exif_is_non_blocking(tmp_path: Path) -> None:
    """T-R2-EC-02: Images without EXIF DateTimeOriginal record exif_status='missing' without blocking."""
    no_exif = _save_jpeg(tmp_path / "no_exif.jpg", exif_datetime_original=None)
    video_stub = tmp_path / "clip.mp4"
    video_stub.write_bytes(b"mp4bytes")
    corrupt_img = tmp_path / "corrupt.jpg"
    corrupt_img.write_bytes(b"not-a-real-jpeg")

    single = read_image_exif_date(no_exif)
    assert single["exif_status"] == "missing"
    assert read_image_exif_date(video_stub)["exif_status"] == "missing"
    assert read_image_exif_date(tmp_path / "absent.jpg")["exif_status"] == "missing"
    assert read_image_exif_date(corrupt_img)["exif_status"] == "unreadable"

    # EXIF DateTime (tag 306) fallback
    dt306_img = tmp_path / "dt306.jpg"
    im306 = Image.new("RGB", (32, 32), color=(10, 20, 30))
    ex306 = Image.Exif()
    ex306[306] = "2026:08:22 10:00:00"
    im306.save(dt306_img, format="JPEG", exif=ex306)
    assert read_image_exif_date(dt306_img)["captured_date"] == "2026-08-22"

    agg = verify_media_exif_against_date([no_exif, video_stub], date(2026, 8, 23))
    assert agg["exif_status"] == "missing"
    assert agg["severe_issues"] == []
    assert len(agg["warnings"]) == 1
    assert verify_media_exif_against_date([], date(2026, 8, 23))["exif_status"] == "missing"


@pytest.mark.asyncio
async def test_t_r2_ec_07_handle_check_timeout_or_cdp_disconnect() -> None:
    """T-R2-EC-07: Timeout or CDP error marks timeout_unverified and never reports verified."""
    slow_reader = _MockReader(delay_sec=0.2)
    res_timeout = await verify_handles(["@nozomi_cosp"], slow_reader, timeout_sec=0.02)
    assert res_timeout["handle_check_status"] == "timeout_unverified"
    assert res_timeout["handle_results"][0]["verified_exists"] is False
    assert len(res_timeout["warnings"]) == 1

    err_reader = _MockReader({"@nozomi_cosp": RuntimeError("CDP closed")})
    res_err = await verify_handles(["@nozomi_cosp"], err_reader, timeout_sec=1.0)
    assert res_err["handle_check_status"] == "timeout_unverified"
    assert res_err["handle_results"][0]["verified_exists"] is False


def test_t_r2_ec_09_and_ec_10_corrupt_calendar_and_unknown_event(tmp_path: Path) -> None:
    """T-R2-EC-09 & T-R2-EC-10: Corrupt YAML raises GuardError; unknown event marks unknown_event."""
    bad_cal = tmp_path / "bad_cal.yaml"
    bad_cal.write_text("events: [unclosed", encoding="utf-8")
    with pytest.raises(GuardError):
        load_events_calendar(bad_cal)

    bad_cal.write_text("just_a_string", encoding="utf-8")
    with pytest.raises(GuardError, match="YAML mapping"):
        load_events_calendar(bad_cal)

    bad_known = tmp_path / "bad_known.yaml"
    bad_known.write_text("- list_not_mapping", encoding="utf-8")
    with pytest.raises(GuardError, match="YAML mapping"):
        load_known_handles(bad_known)

    cal = load_events_calendar(REPO_CALENDAR)
    unknown = verify_event_calendar_and_hashtags(
        calendar_data=cal,
        event_code="FF99",
        day_num=1,
        event_date=date(2030, 1, 1),
        hashtags=["#ff99"],
    )
    assert unknown["calendar_status"] == "unknown_event"
    assert len(unknown["warnings"]) == 1
    assert unknown["severe_issues"] == []


@pytest.mark.asyncio
async def test_t_r2_ec_13_and_ec_14_auth_pause_and_strict_verify(tmp_path: Path) -> None:
    """T-R2-EC-13 & T-R2-EC-14: Auth challenges pause immediately; severe issues surface or block in strict mode."""
    auth_reader = _MockReader(
        {
            "@nozomi_cosp": {
                "platform": "instagram",
                "status": "human_verification_required",
                "url": "https://www.instagram.com/challenge/",
                "message": "2FA required",
            }
        }
    )
    report_auth = await run_pre_stage_verification(
        event_code="FF47",
        day_num=3,
        event_date=date(2026, 8, 23),
        hashtags=["#ff47"],
        handles=["@nozomi_cosp"],
        reader=auth_reader,
        events_calendar_path=REPO_CALENDAR,
        strict_verify=True,
    )
    assert report_auth.auth_required is True
    assert report_auth.auth_payload is not None
    assert report_auth.auth_payload["status"] == "human_verification_required"

    # T-R2-EC-14: 404 handle returns severe_issues when strict_verify=False, raises when True
    not_found_reader = _MockReader(
        {
            "@missing_coser": {
                "platform": "instagram",
                "target": "@missing_coser",
                "header_summary": "このページはご利用いただけません",
            }
        }
    )
    report_non_strict = await run_pre_stage_verification(
        handles=["@missing_coser"],
        reader=not_found_reader,
        strict_verify=False,
    )
    assert report_non_strict.verified is False
    assert report_non_strict.handle_check_status == "not_found"
    assert len(report_non_strict.severe_issues) == 1

    with pytest.raises(GuardError, match="not found"):
        await run_pre_stage_verification(
            handles=["@missing_coser"],
            reader=not_found_reader,
            strict_verify=True,
        )
