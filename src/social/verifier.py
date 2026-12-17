"""Pre-stage verification for event calendars, image EXIF dates, and IG @handles."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
import re
from typing import Any

from PIL import Image, UnidentifiedImageError
import yaml

from src.browser.guards import GuardError
from src.social.caption_builder import (
    extract_caption_hashtags,
    extract_caption_mentions,
    normalize_hashtags,
)
from src.social.exif_reader import inspect_image_exif

_EXIF_IFD_TAG = 0x8769
_EXIF_DATETIME_ORIGINAL = 36867
_EXIF_DATETIME = 306
_EXIF_DATE_RE = re.compile(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})(?:\s+\d{2}:\d{2}:\d{2})?")

_EVENT_CODE_HASHTAG_RE = re.compile(
    r"^(?:[A-Za-z]{1,8}[0-9]{1,4}|(?:ff|cwt|pf)[0-9]{1,4})$",
    re.IGNORECASE,
)

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp"}

_NOT_FOUND_MARKERS = (
    "sorry, this page isn't available",
    "page isn't available",
    "profile isn't available",
    "このページはご利用いただけません",
    "很抱歉，此頁面無法使用",
    "此頁面無法使用",
)


@dataclass
class VerificationReport:
    """Structured pre-stage verification output across calendar, EXIF, and @handles."""

    verified: bool
    calendar_status: str
    exif_status: str
    handle_check_status: str
    auth_required: bool = False
    auth_payload: dict[str, Any] | None = None
    calendar_detail: dict[str, Any] = field(default_factory=dict)
    exif_results: list[dict[str, Any]] = field(default_factory=list)
    handle_results: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    severe_issues: list[str] = field(default_factory=list)
    carousel_aspect_warning: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation of the report."""
        return asdict(self)

    def summary(self) -> dict[str, Any]:
        """Return a compact summary suitable for logs and schedule metadata."""
        return {
            "verified": self.verified,
            "calendar_status": self.calendar_status,
            "exif_status": self.exif_status,
            "handle_check_status": self.handle_check_status,
            "auth_required": self.auth_required,
            "warning_count": len(self.warnings),
            "severe_issue_count": len(self.severe_issues),
            "warnings": list(self.warnings),
            "severe_issues": list(self.severe_issues),
            "carousel_aspect_warning": self.carousel_aspect_warning,
        }


def _coerce_date(value: date | datetime | str) -> date:
    """Convert a date, datetime, or ISO YYYY-MM-DD string into a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise GuardError(f"Invalid event date {value!r}: {exc}") from exc
    raise GuardError(f"Unsupported event date type: {type(value).__name__}")


def _validate_calendar_mapping(data: Any, source: str = "events_calendar") -> dict[str, Any]:
    """Validate that loaded calendar data is a dict with an 'events' mapping."""
    if not isinstance(data, dict):
        raise GuardError(f"{source} must be a YAML mapping, got {type(data).__name__}.")
    events = data.get("events")
    if not isinstance(events, dict):
        raise GuardError(f"{source} must contain an 'events' mapping.")
    return data


def load_events_calendar(path: Path | str) -> dict[str, Any]:
    """Load and validate an events calendar YAML file; raise GuardError if missing or corrupt."""
    cal_path = Path(path).expanduser()
    if not cal_path.exists() or not cal_path.is_file():
        raise GuardError(f"Events calendar file not found: {cal_path}")
    try:
        raw_text = cal_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise GuardError(f"Failed to load events calendar {cal_path}: {exc}") from exc
    return _validate_calendar_mapping(data, source=str(cal_path))


def load_known_handles(path: Path | str | None) -> dict[str, Any]:
    """Load optional known handles YAML; return {} if None/missing, raise GuardError if corrupt."""
    if path is None:
        return {}
    handles_path = Path(path).expanduser()
    if not handles_path.exists():
        return {}
    if not handles_path.is_file():
        raise GuardError(f"Known handles path is not a file: {handles_path}")
    try:
        raw_text = handles_path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise GuardError(f"Failed to load known handles {handles_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise GuardError(
            f"Known handles file {handles_path} must be a YAML mapping, got {type(data).__name__}."
        )
    return data


def verify_event_calendar_and_hashtags(
    calendar_data: dict[str, Any],
    event_code: str,
    day_num: int,
    event_date: date,
    hashtags: list[str],
) -> dict[str, Any]:
    """Cross-check event_code, Day{day_num}, date, and event hashtags against calendar_data."""
    cal = _validate_calendar_mapping(calendar_data)
    events: dict[str, Any] = cal["events"]
    target_date = _coerce_date(event_date)
    code_clean = (event_code or "").strip()
    day_key = f"Day{day_num}"
    normalized_tags = normalize_hashtags(hashtags)
    expected_tag = f"#{code_clean.lower()}" if code_clean else ""

    matched_key: str | None = None
    event_entry: Any = None
    for key, val in events.items():
        if str(key).strip().lower() == code_clean.lower():
            matched_key = str(key)
            event_entry = val
            break

    if matched_key is None or not isinstance(event_entry, dict):
        warning = (
            f"Event code {code_clean!r} was not found in events calendar; "
            "please verify the event date manually."
        )
        return {
            "calendar_status": "unknown_event",
            "event_code": code_clean,
            "matched_event_key": None,
            "day_num": day_num,
            "day_key": day_key,
            "expected_date": None,
            "actual_date": target_date.isoformat(),
            "expected_hashtag": expected_tag or None,
            "hashtags": normalized_tags,
            "conflicting_hashtags": [],
            "missing_event_hashtag": False,
            "warnings": [warning],
            "severe_issues": [],
        }

    warnings: list[str] = []
    severe_issues: list[str] = []
    dates_map = event_entry.get("dates")
    expected_date_str: str | None = None

    if not isinstance(dates_map, dict):
        severe_issues.append(
            f"Calendar entry for {matched_key} has invalid or missing 'dates' mapping."
        )
    else:
        raw_expected = dates_map.get(day_key)
        if raw_expected is None:
            for k, v in dates_map.items():
                if str(k).strip().lower() == day_key.lower():
                    raw_expected = v
                    break
        if raw_expected is None:
            severe_issues.append(
                f"{matched_key} does not define {day_key} in events calendar."
            )
        else:
            expected_date_str = _coerce_date(raw_expected).isoformat()
            if expected_date_str != target_date.isoformat():
                severe_issues.append(
                    f"Event date mismatch for {matched_key} {day_key}: "
                    f"expected {expected_date_str}, got {target_date.isoformat()}."
                )

    lower_tags = [tag.lower() for tag in normalized_tags]
    missing_event_hashtag = bool(expected_tag) and expected_tag not in lower_tags
    if missing_event_hashtag:
        severe_issues.append(
            f"Missing required event hashtag {expected_tag} for {matched_key}."
        )

    conflicting_hashtags: list[str] = []
    for tag in normalized_tags:
        bare = tag.lstrip("#")
        if _EVENT_CODE_HASHTAG_RE.match(bare) and bare.lower() != code_clean.lower():
            conflicting_hashtags.append(tag)

    if conflicting_hashtags:
        severe_issues.append(
            f"Conflicting event hashtag(s) {conflicting_hashtags} for event {matched_key} "
            f"(expected {expected_tag})."
        )

    calendar_status = "mismatch" if severe_issues else "matched"
    return {
        "calendar_status": calendar_status,
        "event_code": code_clean,
        "matched_event_key": matched_key,
        "day_num": day_num,
        "day_key": day_key,
        "expected_date": expected_date_str,
        "actual_date": target_date.isoformat(),
        "expected_hashtag": expected_tag or None,
        "hashtags": normalized_tags,
        "conflicting_hashtags": conflicting_hashtags,
        "missing_event_hashtag": missing_event_hashtag,
        "warnings": warnings,
        "severe_issues": severe_issues,
    }


def _decode_exif_value(raw: Any) -> str | None:
    """Decode an EXIF string/bytes tag into a clean stripped string."""
    if raw is None:
        return None
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="ignore")
    else:
        text = str(raw)
    cleaned = text.replace("\x00", "").strip()
    return cleaned or None


def _parse_exif_date(raw_dt: str | None) -> date | None:
    """Parse 'YYYY:MM:DD HH:MM:SS' or 'YYYY:MM:DD' into a date, or return None."""
    if not raw_dt:
        return None
    match = _EXIF_DATE_RE.match(raw_dt)
    if not match:
        return None
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def read_image_exif_date(image_path: Path | str) -> dict[str, Any]:
    """Read EXIF DateTimeOriginal (or DateTime) from an image without crashing on non-images."""
    path = Path(image_path)
    if not path.exists() or not path.is_file():
        return {
            "file": str(path),
            "exif_status": "missing",
            "captured_date": None,
            "raw_datetime": None,
        }
    if path.suffix.lower() not in _IMAGE_EXTENSIONS:
        return {
            "file": str(path),
            "exif_status": "missing",
            "captured_date": None,
            "raw_datetime": None,
        }

    try:
        with Image.open(path) as img:
            exif = img.getexif()
    except (UnidentifiedImageError, OSError, ValueError):
        return {
            "file": str(path),
            "exif_status": "unreadable",
            "captured_date": None,
            "raw_datetime": None,
        }

    if not exif:
        return {
            "file": str(path),
            "exif_status": "missing",
            "captured_date": None,
            "raw_datetime": None,
        }

    raw_dt: str | None = None
    try:
        exif_ifd = exif.get_ifd(_EXIF_IFD_TAG)
    except Exception:
        exif_ifd = {}

    if isinstance(exif_ifd, dict) or hasattr(exif_ifd, "get"):
        raw_dt = _decode_exif_value(exif_ifd.get(_EXIF_DATETIME_ORIGINAL))
    if raw_dt is None:
        raw_dt = _decode_exif_value(exif.get(_EXIF_DATETIME_ORIGINAL))
    if raw_dt is None:
        raw_dt = _decode_exif_value(exif.get(_EXIF_DATETIME))

    parsed = _parse_exif_date(raw_dt)
    if parsed is None:
        return {
            "file": str(path),
            "exif_status": "missing",
            "captured_date": None,
            "raw_datetime": raw_dt,
        }

    return {
        "file": str(path),
        "exif_status": "present",
        "captured_date": parsed.isoformat(),
        "raw_datetime": raw_dt,
    }


def verify_media_exif_against_date(
    media_paths: list[Path | str],
    event_date: date,
    max_day_diff: int = 1,
) -> dict[str, Any]:
    """Compare media EXIF capture dates against the target event_date."""
    target_date = _coerce_date(event_date)
    warnings: list[str] = []
    severe_issues: list[str] = []
    results: list[dict[str, Any]] = []

    if not media_paths:
        return {
            "exif_status": "missing",
            "exif_results": [],
            "warnings": ["No media files provided for EXIF date verification."],
            "severe_issues": [],
        }

    present_count = 0
    for media_path in media_paths:
        entry = dict(read_image_exif_date(media_path))
        cap_iso = entry.get("captured_date")
        if cap_iso:
            present_count += 1
            cap_date = date.fromisoformat(cap_iso)
            day_diff = abs((cap_date - target_date).days)
            entry["day_diff"] = day_diff
            if day_diff > max_day_diff:
                entry["exif_status"] = "mismatch"
                severe_issues.append(
                    f"EXIF date mismatch for {Path(entry['file']).name}: "
                    f"captured {cap_iso}, expected {target_date.isoformat()} "
                    f"(diff {day_diff}d > {max_day_diff}d)."
                )
            else:
                entry["exif_status"] = "matched"
        results.append(entry)

    if severe_issues:
        overall_status = "mismatch"
    elif present_count > 0:
        overall_status = "matched"
    else:
        overall_status = "missing"
        warnings.append(
            "EXIF DateTimeOriginal missing from media; photo date check skipped without blocking."
        )

    return {
        "exif_status": overall_status,
        "exif_results": results,
        "warnings": warnings,
        "severe_issues": severe_issues,
    }


def check_carousel_aspect_ratios(media_paths: list[Path | str]) -> dict[str, Any]:
    """Detect mixed portrait/landscape photos in a carousel using GPS-stripped EXIF geometry."""
    orientations: list[str] = []
    details: list[dict[str, Any]] = []

    for media_path in media_paths or []:
        info = inspect_image_exif(media_path, include_camera_exif=False)
        orient = info.get("orientation")
        if isinstance(orient, str):
            orientations.append(orient)
        details.append(
            {
                "file": info["file"],
                "width": info["width"],
                "height": info["height"],
                "aspect_ratio": info["aspect_ratio"],
                "orientation": orient,
                "gps_stripped": True,
            }
        )

    has_mixed = (
        len(media_paths or []) > 1
        and "portrait" in orientations
        and "landscape" in orientations
    )
    warning: str | None = (
        "Mixed portrait and landscape photos detected in carousel; "
        "Instagram will crop subsequent slides to match the first slide's aspect ratio."
        if has_mixed
        else None
    )
    return {
        "carousel_aspect_warning": warning,
        "orientations": orientations,
        "details": details,
    }


def _normalize_known_handles_map(known_handles: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize known_handles dict keys to lowercase handle without '@'."""
    if not known_handles or not isinstance(known_handles, dict):
        return {}
    raw_map = known_handles.get("handles")
    source = raw_map if isinstance(raw_map, dict) else known_handles
    return {
        str(k).strip().lstrip("@").lower(): v
        for k, v in source.items()
        if str(k).strip().lstrip("@")
    }


def _extract_known_aliases(entry: Any) -> list[str]:
    """Collect comparable alias strings from a known_handles entry."""
    if isinstance(entry, str):
        return [entry.strip()] if entry.strip() else []
    if not isinstance(entry, dict):
        return []
    candidates: list[str] = []
    for key in ("display_name", "name", "coser_name", "character"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
    aliases = entry.get("aliases")
    if isinstance(aliases, list):
        for item in aliases:
            if isinstance(item, str) and item.strip():
                candidates.append(item.strip())
    return candidates


def _extract_display_name(handle: str, res: dict[str, Any]) -> str | None:
    """Extract a display name from profile read response."""
    explicit = res.get("display_name")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    header = str(res.get("header_summary") or "").strip()
    if not header:
        return None
    first_line = header.splitlines()[0].strip()
    return first_line[:120] if first_line else handle


def _is_not_found_response(res: dict[str, Any]) -> bool:
    """Detect whether an Instagram profile read response indicates 404/unavailable."""
    if res.get("not_found") is True or res.get("profile_exists") is False:
        return True
    chunks = [
        str(res.get("header_summary") or ""),
        str(res.get("body_excerpt") or ""),
        str(res.get("message") or ""),
        str(res.get("title") or ""),
    ]
    combined = " ".join(chunks).lower()
    return any(marker in combined for marker in _NOT_FOUND_MARKERS)


async def verify_handles(
    handles: list[str],
    reader: Any,
    known_handles: dict[str, Any] | None = None,
    timeout_sec: float = 5.0,
) -> dict[str, Any]:
    """Verify @handles exist via reader.read_content, surfacing auth prompts and 404s."""
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in handles or []:
        clean = str(raw).strip().lstrip("@").strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(clean)

    if not deduped or reader is None:
        warnings = (
            ["Handle verification skipped because no browser reader was provided."]
            if deduped and reader is None
            else []
        )
        return {
            "handle_check_status": "skipped",
            "auth_required": False,
            "auth_payload": None,
            "handle_results": [],
            "warnings": warnings,
            "severe_issues": [],
        }

    known_map = _normalize_known_handles_map(known_handles)
    results: list[dict[str, Any]] = []
    warnings: list[str] = []
    severe_issues: list[str] = []

    for handle in deduped:
        try:
            res = await asyncio.wait_for(
                reader.read_content(target=f"@{handle}", limit=1),
                timeout=timeout_sec,
            )
        except Exception as exc:
            results.append(
                {
                    "handle": handle,
                    "status": "timeout_unverified",
                    "verified_exists": False,
                    "display_name": None,
                    "bio_summary": None,
                    "known_alias_match": None,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            warnings.append(
                f"Handle @{handle} pre-check timed out or failed ({type(exc).__name__}); "
                "cannot confirm profile exists."
            )
            continue

        if not isinstance(res, dict):
            results.append(
                {
                    "handle": handle,
                    "status": "unverified",
                    "verified_exists": False,
                    "display_name": None,
                    "bio_summary": None,
                    "known_alias_match": None,
                }
            )
            warnings.append(f"Handle @{handle} returned unexpected response type.")
            continue

        status_val = str(res.get("status") or "").strip().lower()
        if status_val in ("login_required", "human_verification_required"):
            return {
                "handle_check_status": "auth_required",
                "auth_required": True,
                "auth_payload": res,
                "handle_results": results,
                "warnings": warnings,
                "severe_issues": severe_issues,
            }

        if _is_not_found_response(res):
            results.append(
                {
                    "handle": handle,
                    "status": "not_found",
                    "verified_exists": False,
                    "display_name": None,
                    "bio_summary": None,
                    "known_alias_match": None,
                }
            )
            severe_issues.append(
                f"Instagram account @{handle} was not found or is unavailable."
            )
            continue

        display_name = _extract_display_name(handle, res)
        bio_raw = res.get("bio_summary")
        bio_summary = str(bio_raw).strip() if isinstance(bio_raw, str) and bio_raw.strip() else None
        header_summary = str(res.get("header_summary") or "").strip()
        posts = res.get("posts")
        has_profile_signals = (
            res.get("profile_exists") is True
            or bool(header_summary)
            or bool(display_name)
            or (isinstance(posts, list) and len(posts) > 0)
        )

        known_alias_match: bool | None = None
        known_entry = known_map.get(handle.lower())
        if known_entry is not None:
            aliases = _extract_known_aliases(known_entry)
            if aliases:
                haystack = " ".join(
                    part for part in (display_name or "", bio_summary or "", header_summary) if part
                ).lower()
                known_alias_match = any(alias.lower() in haystack for alias in aliases)
                if not known_alias_match:
                    warnings.append(
                        f"Handle @{handle} profile info did not match known alias(es) {aliases}."
                    )

        if has_profile_signals:
            results.append(
                {
                    "handle": handle,
                    "status": "verified",
                    "verified_exists": True,
                    "display_name": display_name,
                    "bio_summary": bio_summary,
                    "known_alias_match": known_alias_match,
                }
            )
        else:
            results.append(
                {
                    "handle": handle,
                    "status": "unverified",
                    "verified_exists": False,
                    "display_name": display_name,
                    "bio_summary": bio_summary,
                    "known_alias_match": known_alias_match,
                }
            )
            warnings.append(f"Handle @{handle} loaded without verifiable profile signals.")

    statuses = [item["status"] for item in results]
    if any(s == "not_found" for s in statuses):
        overall_status = "not_found"
    elif statuses and all(s == "verified" for s in statuses):
        overall_status = "verified"
    elif any(s == "timeout_unverified" for s in statuses):
        overall_status = "timeout_unverified"
    elif any(s == "unverified" for s in statuses):
        overall_status = "unverified"
    else:
        overall_status = "skipped"

    return {
        "handle_check_status": overall_status,
        "auth_required": False,
        "auth_payload": None,
        "handle_results": results,
        "warnings": warnings,
        "severe_issues": severe_issues,
    }


async def run_pre_stage_verification(
    event_code: str | None = None,
    day_num: int | None = None,
    event_date: date | str | None = None,
    hashtags: list[str] | None = None,
    media_paths: list[Path | str] | None = None,
    handles: list[str] | None = None,
    reader: Any = None,
    events_calendar_path: Path | str | None = None,
    calendar_data: dict[str, Any] | None = None,
    known_handles_path: Path | str | None = None,
    known_handles: dict[str, Any] | None = None,
    exif_max_day_diff: int = 1,
    handle_check_timeout_sec: float = 5.0,
    strict_verify: bool = False,
    caption: str | None = None,
    photo_tag_handles: list[str] | None = None,
) -> VerificationReport:
    """Run calendar, EXIF, and @handle verification before staging a post."""
    warnings: list[str] = []
    severe_issues: list[str] = []

    parsed_event_date = _coerce_date(event_date) if event_date is not None else None

    effective_hashtags = list(hashtags) if hashtags is not None else []
    if caption:
        effective_hashtags = normalize_hashtags(
            effective_hashtags + extract_caption_hashtags(caption)
        )

    effective_handles = list(handles) if handles is not None else []
    if caption:
        effective_handles.extend(extract_caption_mentions(caption))
    if photo_tag_handles:
        effective_handles.extend(photo_tag_handles)

    # Load explicit calendar/known_handles up front so corrupt files always raise GuardError (EC-09).
    loaded_calendar: dict[str, Any] | None = None
    if calendar_data is not None:
        loaded_calendar = _validate_calendar_mapping(calendar_data)
    elif events_calendar_path is not None or (
        event_code is not None and day_num is not None and parsed_event_date is not None
    ):
        loaded_calendar = load_events_calendar(
            events_calendar_path or Path("config/events_calendar.yaml")
        )

    loaded_known_handles = (
        known_handles if known_handles is not None else load_known_handles(known_handles_path)
    )

    if event_code is not None and day_num is not None and parsed_event_date is not None:
        assert loaded_calendar is not None
        cal_res = verify_event_calendar_and_hashtags(
            calendar_data=loaded_calendar,
            event_code=event_code,
            day_num=day_num,
            event_date=parsed_event_date,
            hashtags=effective_hashtags,
        )
        calendar_status = cal_res["calendar_status"]
        calendar_detail = cal_res
        warnings.extend(cal_res["warnings"])
        severe_issues.extend(cal_res["severe_issues"])
    else:
        calendar_status = "skipped"
        calendar_detail = {}

    if media_paths and parsed_event_date is not None:
        exif_res = verify_media_exif_against_date(
            media_paths=media_paths,
            event_date=parsed_event_date,
            max_day_diff=exif_max_day_diff,
        )
        exif_status = exif_res["exif_status"]
        exif_results = exif_res["exif_results"]
        warnings.extend(exif_res["warnings"])
        severe_issues.extend(exif_res["severe_issues"])
    else:
        exif_status = "skipped"
        exif_results = []

    carousel_aspect_warning: str | None = None
    if media_paths:
        aspect_res = check_carousel_aspect_ratios(media_paths)
        carousel_aspect_warning = aspect_res["carousel_aspect_warning"]
        if carousel_aspect_warning:
            warnings.append(carousel_aspect_warning)

    handle_res = await verify_handles(
        handles=effective_handles,
        reader=reader,
        known_handles=loaded_known_handles,
        timeout_sec=handle_check_timeout_sec,
    )
    handle_check_status = handle_res["handle_check_status"]
    auth_required = bool(handle_res["auth_required"])
    auth_payload = handle_res["auth_payload"]
    handle_results = handle_res["handle_results"]
    warnings.extend(handle_res["warnings"])
    severe_issues.extend(handle_res["severe_issues"])

    if auth_required:
        return VerificationReport(
            verified=False,
            calendar_status=calendar_status,
            exif_status=exif_status,
            handle_check_status=handle_check_status,
            auth_required=True,
            auth_payload=auth_payload,
            calendar_detail=calendar_detail,
            exif_results=exif_results,
            handle_results=handle_results,
            warnings=warnings,
            severe_issues=severe_issues,
            carousel_aspect_warning=carousel_aspect_warning,
        )

    any_checked = any(
        status != "skipped" for status in (calendar_status, exif_status, handle_check_status)
    )
    verified = (
        any_checked
        and not severe_issues
        and calendar_status in ("matched", "skipped")
        and exif_status in ("matched", "missing", "skipped")
        and handle_check_status in ("verified", "skipped")
    )

    report = VerificationReport(
        verified=verified,
        calendar_status=calendar_status,
        exif_status=exif_status,
        handle_check_status=handle_check_status,
        auth_required=False,
        auth_payload=None,
        calendar_detail=calendar_detail,
        exif_results=exif_results,
        handle_results=handle_results,
        warnings=warnings,
        severe_issues=severe_issues,
        carousel_aspect_warning=carousel_aspect_warning,
    )

    if strict_verify and severe_issues:
        raise GuardError("; ".join(severe_issues))

    return report


verify_before_stage = run_pre_stage_verification
