"""Offline Instagram batch draft builder, two-tier batch_meta.yaml loader, and atomic draft store."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from src.browser.guards import GuardError
from src.social.caption_builder import MENTION_HANDLE_RE, build_caption
from src.social.exif_reader import inspect_image_exif
from src.social.inbox_discovery import match_known_handles
from src.social.template_engine import (
    DEFAULT_TEMPLATES_DIR,
    load_template,
    parse_english_month_abbr,
    render_template,
    validate_template_date,
)

BATCH_META_FILENAME = "batch_meta.yaml"
MAX_BATCH_META_BYTES = 65536
BATCH_META_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "template_id",
        "coser_handle",
        "year",
        "month_abbr",
        "day",
        "event_code",
        "day_num",
        "extra_hashtags",
        "collaborator",
        "photo_tag_handle",
        "photo_tag_scope",
        "aspect_ratio",
        "schedule_mode",
        "schedule_at",
        "schedule_start",
        "schedule_interval_hours",
    }
)

DEFAULT_TEMPLATE_ID = "ig_cosplay_event_v1"
DEFAULT_COLLABORATOR = "yaru_tsukumo"
DEFAULT_PHOTO_TAG_SCOPE = "first"
DEFAULT_ASPECT_RATIO = "original"
DEFAULT_SCHEDULE_MODE = "ig_native"
DEFAULT_TIMEZONE = "Asia/Taipei"
UNSET = object()

_EVENT_CODE_RE = re.compile(r"^[A-Za-z]{1,8}[0-9]{1,4}$")
_VALID_PHOTO_TAG_SCOPES = frozenset({"first", "all"})
_VALID_ASPECT_RATIOS = frozenset({"original", "1:1", "4:5", "16:9"})
_VALID_SCHEDULE_MODES = frozenset({"ig_native", "local_queue"})
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
_IMAGE_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp"}
)

_REQUIRED_FIELDS = (
    "coser_handle",
    "year",
    "month_abbr",
    "day",
    "event_code",
    "day_num",
)
_CONFLICT_CHECK_FIELDS = ("year", "month_abbr", "day", "event_code", "day_num")
_TODO_PLACEHOLDERS = {
    "coser_handle": "<TODO_COSER_HANDLE>",
    "year": "<TODO_YEAR>",
    "month_abbr": "<TODO_MONTH_ABBR>",
    "day": "<TODO_DAY>",
    "event_code": "<TODO_EVENT_CODE>",
    "day_num": "<TODO_DAY_NUM>",
}
_REQUIRED_FIELD_EXAMPLES = {
    "coser_handle": "alice_cos (no leading @)",
    "year": "2026",
    "month_abbr": "Dec.",
    "day": "12",
    "event_code": "CWT74",
    "day_num": "1",
}


def _assert_path_inside(candidate: Path, root: Path, label: str) -> Path:
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise GuardError(f"{label} {candidate} resolves outside {root}.") from exc
    return resolved


def _resolve_inbox_dir(raw: Path | str, inbox_root: Path, label: str, *, base: Path | None = None) -> Path:
    raw_path = Path(raw)
    if ".." in raw_path.parts:
        raise GuardError(f"Path traversal ('..') not allowed in {label}: {raw!r}")
    if raw_path.is_absolute():
        candidate = raw_path
    elif base is not None:
        base_rel_parts = base.relative_to(inbox_root).parts
        if (
            len(raw_path.parts) > len(base_rel_parts)
            and raw_path.parts[: len(base_rel_parts)] == base_rel_parts
        ):
            candidate = inbox_root / raw_path
        else:
            candidate = base / raw_path
    else:
        candidate = inbox_root / raw_path
    return _assert_path_inside(candidate, inbox_root, label)


def _get_tz(timezone_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise GuardError(f"Invalid timezone {timezone_name!r}: {exc}") from exc


def _parse_iso_datetime(raw: Any, timezone_name: str = DEFAULT_TIMEZONE) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise GuardError(f"Schedule timestamp must be a non-empty ISO-8601 string, got {raw!r}.")
    text = raw.strip()
    normalized = f"{text[:-1]}+00:00" if text.endswith(("Z", "z")) else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise GuardError(f"Invalid ISO-8601 timestamp {raw!r}: {exc}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_get_tz(timezone_name))
    return dt


def _validate_handle(value: Any, field_name: str, *, allow_empty: bool) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise GuardError(f"Field {field_name!r} must be a string or null.")
    if value == "":
        if allow_empty:
            return ""
        raise GuardError(f"Field {field_name!r} cannot be empty.")
    if value.startswith("@"):
        raise GuardError(f"Field {field_name!r} must not include leading '@': {value!r}")
    if ".." in value or value.endswith(".") or MENTION_HANDLE_RE.fullmatch(value) is None:
        raise GuardError(
            f"Invalid handle for {field_name!r}: {value!r} "
            f"(must match {MENTION_HANDLE_RE.pattern}, no '..', no trailing '.')."
        )
    return value


def _validate_strict_int(value: Any, field_name: str, min_val: int, max_val: int | None = None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise GuardError(f"Field {field_name!r} must be an integer, got {type(value).__name__}.")
    if value < min_val or (max_val is not None and value > max_val):
        bound = f"{min_val}..{max_val}" if max_val is not None else f">= {min_val}"
        raise GuardError(f"Field {field_name!r} value {value} out of allowed range ({bound}).")
    return value


def _validate_interval_hours(value: Any, field_name: str = "schedule_interval_hours") -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GuardError(f"Field {field_name!r} must be a finite positive number, got {type(value).__name__}.")
    val = float(value)
    if not math.isfinite(val) or val <= 0:
        raise GuardError(f"Field {field_name!r} must be finite and > 0, got {value!r}.")
    return val


def _validate_meta_field(
    key: str,
    value: Any,
    *,
    templates_dir: Path | str,
    timezone_name: str,
) -> Any:
    if key == "template_id":
        if not isinstance(value, str) or not value.strip():
            raise GuardError("Field 'template_id' must be a non-empty string.")
        tid = value.strip()
        load_template(tid, templates_dir=templates_dir)
        return tid
    if key == "coser_handle":
        return _validate_handle(value, key, allow_empty=False)
    if key in ("collaborator", "photo_tag_handle"):
        return _validate_handle(value, key, allow_empty=True)
    if key == "year":
        return _validate_strict_int(value, key, 1900, 2100)
    if key == "month_abbr":
        if value is None:
            return None
        parse_english_month_abbr(value)
        return value.strip()
    if key == "day":
        return _validate_strict_int(value, key, 1, 31)
    if key == "event_code":
        if value is None:
            return None
        if not isinstance(value, str) or _EVENT_CODE_RE.fullmatch(value) is None:
            raise GuardError(
                f"Field 'event_code' value {value!r} must match {_EVENT_CODE_RE.pattern}."
            )
        return value
    if key == "day_num":
        return _validate_strict_int(value, key, 1)
    if key == "extra_hashtags":
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise GuardError("Field 'extra_hashtags' must be a list of strings.")
        return list(value)
    if key == "photo_tag_scope":
        if not isinstance(value, str) or value not in _VALID_PHOTO_TAG_SCOPES:
            raise GuardError(f"Field 'photo_tag_scope' must be one of {sorted(_VALID_PHOTO_TAG_SCOPES)}.")
        return value
    if key == "aspect_ratio":
        if not isinstance(value, str) or value not in _VALID_ASPECT_RATIOS:
            raise GuardError(f"Field 'aspect_ratio' must be one of {sorted(_VALID_ASPECT_RATIOS)}.")
        return value
    if key == "schedule_mode":
        if not isinstance(value, str) or value not in _VALID_SCHEDULE_MODES:
            raise GuardError(f"Field 'schedule_mode' must be one of {sorted(_VALID_SCHEDULE_MODES)}.")
        return value
    if key in ("schedule_at", "schedule_start"):
        if value is None:
            return None
        _parse_iso_datetime(value, timezone_name)
        return value.strip()
    return _validate_interval_hours(value, key)


def _validate_meta_mapping(
    raw: dict[str, Any],
    *,
    source: str,
    templates_dir: Path | str,
    timezone_name: str,
    check_schedule_pair: bool = True,
) -> dict[str, Any]:
    unknown_keys = sorted(
        str(k) for k in raw if not isinstance(k, str) or k not in BATCH_META_ALLOWED_KEYS
    )
    if unknown_keys:
        raise GuardError(f"Unknown keys in {source}: {unknown_keys}")
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if value is UNSET:
            continue
        cleaned[key] = _validate_meta_field(
            key, value, templates_dir=templates_dir, timezone_name=timezone_name
        )
    if check_schedule_pair:
        _assert_schedule_pair_and_date(cleaned, source=source)
    return cleaned


def _assert_schedule_pair_and_date(meta: dict[str, Any], *, source: str) -> None:
    has_start = meta.get("schedule_start") is not None
    has_interval = meta.get("schedule_interval_hours") is not None
    if has_start != has_interval:
        raise GuardError(
            f"In {source}, 'schedule_start' and 'schedule_interval_hours' must be provided together."
        )
    y, m, d = meta.get("year"), meta.get("month_abbr"), meta.get("day")
    if y is not None and m is not None and d is not None:
        validate_template_date(y, m, d)


def _read_single_batch_meta(
    dir_path: Path,
    inbox_root: Path,
    *,
    templates_dir: Path | str,
    timezone_name: str,
) -> dict[str, Any]:
    meta_path = dir_path / BATCH_META_FILENAME
    resolved_meta = _assert_path_inside(meta_path, inbox_root, BATCH_META_FILENAME)
    if meta_path.is_symlink() and not resolved_meta.exists():
        raise GuardError(f"Dangling symlink for {BATCH_META_FILENAME}: {meta_path}")
    if not resolved_meta.exists():
        return {}
    if not resolved_meta.is_file():
        raise GuardError(f"{meta_path} must be a regular file.")
    size = resolved_meta.stat().st_size
    if size > MAX_BATCH_META_BYTES:
        raise GuardError(
            f"{meta_path} size ({size}B) exceeds MAX_BATCH_META_BYTES ({MAX_BATCH_META_BYTES}B)."
        )
    try:
        text = resolved_meta.read_text(encoding="utf-8")
        data = yaml.safe_load(text)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise GuardError(f"Failed to load {meta_path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise GuardError(f"{meta_path} root must be a YAML mapping.")
    return _validate_meta_mapping(
        data,
        source=str(meta_path),
        templates_dir=templates_dir,
        timezone_name=timezone_name,
        check_schedule_pair=False,
    )


def load_batch_meta(
    subdir: Path | str | None,
    grandchild: Path | str | None,
    inbox_root: Path | str,
    *,
    templates_dir: Path | str | None = None,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    """Load and merge parent (<subdir>) and child (<grandchild>) batch_meta.yaml files."""
    root = Path(inbox_root).resolve()
    tpl_dir = templates_dir if templates_dir is not None else DEFAULT_TEMPLATES_DIR
    merged: dict[str, Any] = {}

    parent_dir: Path | None = None
    if subdir is not None:
        parent_dir = _resolve_inbox_dir(subdir, root, "subdir")
        merged.update(
            _read_single_batch_meta(
                parent_dir, root, templates_dir=tpl_dir, timezone_name=timezone_name
            )
        )

    if grandchild is not None:
        child_dir = _resolve_inbox_dir(grandchild, root, "grandchild", base=parent_dir)
        if child_dir != parent_dir:
            merged.update(
                _read_single_batch_meta(
                    child_dir, root, templates_dir=tpl_dir, timezone_name=timezone_name
                )
            )

    _assert_schedule_pair_and_date(merged, source="merged batch_meta.yaml")
    return merged


def compute_staggered_schedule(
    schedule_start: str,
    interval_hours: float,
    batch_ids: list[str],
    *,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, str]:
    """Assign lexicographically staggered ISO-8601 schedule timestamps across batch IDs."""
    interval = _validate_interval_hours(interval_hours, "interval_hours")
    assert interval is not None
    start_dt = _parse_iso_datetime(schedule_start, timezone_name)
    ordered = sorted(set(batch_ids))
    return {
        bid: (start_dt + timedelta(hours=idx * interval)).isoformat()
        for idx, bid in enumerate(ordered)
    }


def build_draft_slug(batch_id: str, explicit_slug: str | None = None) -> str:
    """Validate and map batch_id or explicit_slug to a safe flat draft filename slug."""
    if explicit_slug is not None:
        if not isinstance(explicit_slug, str) or _CONTROL_CHAR_RE.search(explicit_slug):
            raise GuardError(f"Invalid explicit slug: {explicit_slug!r}")
        slug = explicit_slug.strip()
        if (
            not slug
            or slug in {".", ".."}
            or "/" in slug
            or "\\" in slug
            or ".." in slug
        ):
            raise GuardError(f"Invalid explicit slug: {explicit_slug!r}")
        return slug

    if not isinstance(batch_id, str) or _CONTROL_CHAR_RE.search(batch_id):
        raise GuardError(f"Invalid batch_id for slug: {batch_id!r}")
    cleaned = batch_id.strip()
    if not cleaned or cleaned.startswith("/") or "\\" in cleaned or ".." in cleaned:
        raise GuardError(f"Invalid batch_id for slug: {batch_id!r}")
    parts = cleaned.split("/")
    if any(not part or part in {".", ".."} for part in parts):
        raise GuardError(f"Invalid batch_id segment in {batch_id!r}")
    return "__".join(parts)


def _inspect_media_fallback(
    media_paths: list[str],
    calendar_path: Path | str | None,
    include_camera_exif: bool,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None, str | None]:
    exif_summary: list[dict[str, Any]] = []
    orientations: set[str] = set()
    matched_event: dict[str, Any] | None = None

    for raw_path in media_paths:
        path = Path(raw_path)
        if path.suffix.lower() not in _IMAGE_EXTENSIONS:
            continue
        try:
            info = inspect_image_exif(
                path,
                calendar_path=calendar_path,
                include_camera_exif=include_camera_exif,
            )
        except Exception as exc:
            warnings.append(f"Failed to read EXIF for {path.name}: {exc}")
            continue
        if info.get("exif_status") == "corrupted":
            warnings.append(f"Corrupted or unreadable image skipped for EXIF: {path.name}")
        exif_summary.append(info)
        orient = info.get("orientation")
        if orient in ("portrait", "landscape"):
            orientations.add(orient)
        if matched_event is None and info.get("matched_event") is not None:
            matched_event = info["matched_event"]

    aspect_warning: str | None = None
    if len(media_paths) > 1 and "portrait" in orientations and "landscape" in orientations:
        aspect_warning = (
            "Mixed portrait and landscape photos detected in carousel batch; "
            "Instagram will crop subsequent slides to match the first slide's aspect ratio."
        )
    return exif_summary, matched_event, aspect_warning


def _extract_auto_fields(
    exif_summary: list[dict[str, Any]],
    matched_event: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, str]]:
    auto: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for entry in exif_summary:
        if entry.get("year") is not None and entry.get("month_abbr") and entry.get("day") is not None:
            auto["year"] = entry["year"]
            auto["month_abbr"] = entry["month_abbr"]
            auto["day"] = entry["day"]
            sources["year"] = "exif"
            sources["month_abbr"] = "exif"
            sources["day"] = "exif"
            break
    if isinstance(matched_event, dict):
        if matched_event.get("event_code") is not None:
            auto["event_code"] = str(matched_event["event_code"])
            sources["event_code"] = "calendar"
        if matched_event.get("day_num") is not None:
            auto["day_num"] = matched_event["day_num"]
            sources["day_num"] = "calendar"
    return auto, sources


def _values_conflict(key: str, override_val: Any, auto_val: Any) -> bool:
    if key == "month_abbr":
        try:
            return parse_english_month_abbr(str(override_val)) != parse_english_month_abbr(
                str(auto_val)
            )
        except GuardError:
            return (
                str(override_val).strip().rstrip(".").lower()
                != str(auto_val).strip().rstrip(".").lower()
            )
    if key == "event_code":
        return str(override_val).strip().upper() != str(auto_val).strip().upper()
    return override_val != auto_val


def _render_placeholder_caption(
    template: dict[str, Any],
    fields: dict[str, Any],
    extra_hashtags: list[str],
    validation_errors: list[str],
) -> tuple[str, list[str]]:
    context: dict[str, Any] = {}
    for key in _REQUIRED_FIELDS:
        val = fields.get(key)
        context[key] = _TODO_PLACEHOLDERS[key] if val is None else val
    event_code = fields.get("event_code")
    context["event_code_lower"] = event_code.lower() if event_code else _TODO_PLACEHOLDERS["event_code"]

    body = _PLACEHOLDER_RE.sub(lambda m: str(context.get(m.group(1), f"{{{m.group(1)}}}")), template["body_template"]).strip()
    if "{" in body or "}" in body:
        validation_errors.append(f"Unresolved placeholder brace in draft body: {body!r}")

    raw_tags: list[str] = []
    for raw_tag in template.get("hashtags_template") or []:
        raw_tags.append(_PLACEHOLDER_RE.sub(lambda m: str(context.get(m.group(1), f"{{{m.group(1)}}}")), raw_tag))
    for tag in extra_hashtags:
        if "{" in tag or "}" in tag:
            validation_errors.append(f"Unresolved placeholder brace in extra_hashtags: {tag!r}")
        raw_tags.append(tag)

    render_settings = template.get("render_settings") or {}
    placement = str(render_settings.get("hashtag_placement", "block"))
    try:
        built = build_caption(caption=body, hashtags=raw_tags, hashtag_placement=placement)
    except GuardError as exc:
        validation_errors.append(str(exc))
        return body, []

    todo_marker = _TODO_PLACEHOLDERS["event_code"]
    display_caption = built.caption
    display_tags = list(built.hashtags)
    if event_code is None:
        clean_token = "#TODO_EVENT_CODE"
        display_caption = display_caption.replace(clean_token, f"#{todo_marker}")
        display_tags = [f"#{todo_marker}" if t == clean_token else t for t in display_tags]
    return display_caption, display_tags


def build_batch_draft(
    batch: dict[str, Any] | None = None,
    media_paths: list[str] | None = None,
    batch_id: str | None = None,
    batch_meta: dict[str, Any] | None = None,
    explicit_overrides: dict[str, Any] | None = None,
    known_handles_path: Path | str | None = None,
    calendar_path: Path | str | None = None,
    templates_dir: Path | str | None = None,
    stagger_schedule_at: str | None = None,
    max_carousel_items: int = 10,
    include_camera_exif: bool = True,
    timezone_name: str = DEFAULT_TIMEZONE,
    already_posted: bool = False,
    fingerprint: str | None = None,
    publish_history_entry: dict[str, Any] | None = None,
    force_redraft: bool = False,
) -> dict[str, Any]:
    """Build an offline IG draft dict enforcing 3-tier precedence, conflict checks, and caption limits."""
    tpl_dir = templates_dir if templates_dir is not None else DEFAULT_TEMPLATES_DIR
    meta_clean = (
        _validate_meta_mapping(
            batch_meta,
            source="batch_meta",
            templates_dir=tpl_dir,
            timezone_name=timezone_name,
        )
        if batch_meta is not None
        else {}
    )
    explicit_clean = (
        _validate_meta_mapping(
            explicit_overrides,
            source="explicit_overrides",
            templates_dir=tpl_dir,
            timezone_name=timezone_name,
        )
        if explicit_overrides is not None
        else {}
    )

    batch_dict = batch or {}
    resolved_batch_id = batch_id if batch_id is not None else str(batch_dict.get("batch_id") or "")
    resolved_media = list(media_paths) if media_paths is not None else list(batch_dict.get("media_paths") or [])

    warnings: list[str] = []
    validation_errors: list[str] = []
    exif_summary = list(batch_dict.get("exif_summary") or [])
    matched_event = batch_dict.get("matched_event")
    carousel_aspect_warning = batch_dict.get("carousel_aspect_warning")

    if not exif_summary and resolved_media:
        exif_summary, fallback_event, fallback_aspect = _inspect_media_fallback(
            resolved_media, calendar_path, include_camera_exif, warnings
        )
        if matched_event is None:
            matched_event = fallback_event
        if carousel_aspect_warning is None:
            carousel_aspect_warning = fallback_aspect

    template_id = (
        explicit_clean["template_id"]
        if "template_id" in explicit_clean
        else meta_clean.get("template_id", DEFAULT_TEMPLATE_ID)
    )
    template = load_template(template_id, templates_dir=tpl_dir)
    fields_spec = template.get("fields") or {}
    render_settings = template.get("render_settings") or {}

    auto_fields, auto_sources = _extract_auto_fields(exif_summary, matched_event)
    field_sources: dict[str, str] = {}

    def _pick(key: str, default: Any = None, default_source: str = "default") -> Any:
        if key in explicit_clean:
            field_sources[key] = "explicit"
            return explicit_clean[key]
        if key in meta_clean:
            field_sources[key] = "batch_meta"
            return meta_clean[key]
        if key in auto_fields:
            field_sources[key] = auto_sources[key]
            return auto_fields[key]
        field_sources[key] = default_source if default is not None else "unset"
        return default

    resolved_fields: dict[str, Any] = {
        key: _pick(key, None) for key in _REQUIRED_FIELDS
    }

    has_conflict = False
    conflict_items: list[tuple[str, Any, Any]] = []
    for key in _CONFLICT_CHECK_FIELDS:
        src = field_sources[key]
        if src in ("explicit", "batch_meta") and key in auto_fields and resolved_fields[key] is not None:
            if _values_conflict(key, resolved_fields[key], auto_fields[key]):
                has_conflict = True
                conflict_items.append((key, resolved_fields[key], auto_fields[key]))
                warnings.append(
                    f"Conflict on {key}: {src}={resolved_fields[key]!r} differs from "
                    f"auto-detected {auto_sources[key]}={auto_fields[key]!r}; keeping {src} value."
                )

    if (
        resolved_fields["year"] is not None
        and resolved_fields["month_abbr"] is not None
        and resolved_fields["day"] is not None
    ):
        try:
            validate_template_date(
                resolved_fields["year"],
                resolved_fields["month_abbr"],
                resolved_fields["day"],
            )
        except GuardError as exc:
            validation_errors.append(str(exc))

    known_candidates: list[dict[str, Any]] = []
    suggested_coser_handle: str | None = None
    needs_confirm = False
    if resolved_fields["coser_handle"] is None:
        if known_handles_path is not None:
            query = str(batch_dict.get("coser_search_query") or "")
            known_candidates = match_known_handles(query, known_handles_path)
        else:
            known_candidates = list(batch_dict.get("known_handle_candidates") or [])
        if known_candidates:
            suggested_coser_handle = str(known_candidates[0]["handle"]).lstrip("@")
            field_sources["suggested_coser_handle"] = "known_handles"
            needs_confirm = True

    tpl_collab_default = (fields_spec.get("collaborator") or {}).get("default", DEFAULT_COLLABORATOR)
    raw_collab = _pick("collaborator", tpl_collab_default)
    collaborator = raw_collab if raw_collab else None

    if "photo_tag_handle" in explicit_clean:
        raw_tag = explicit_clean["photo_tag_handle"]
        field_sources["photo_tag_handle"] = "explicit"
    elif "photo_tag_handle" in meta_clean:
        raw_tag = meta_clean["photo_tag_handle"]
        field_sources["photo_tag_handle"] = "batch_meta"
    else:
        raw_tag = resolved_fields["coser_handle"]
        field_sources["photo_tag_handle"] = "coser_handle" if raw_tag else "unset"
    photo_tag_handle = raw_tag if raw_tag else None

    photo_tag_scope = _pick("photo_tag_scope", DEFAULT_PHOTO_TAG_SCOPE)
    aspect_ratio = _pick("aspect_ratio", str(render_settings.get("aspect_ratio", DEFAULT_ASPECT_RATIO)))
    schedule_mode = _pick("schedule_mode", DEFAULT_SCHEDULE_MODE)
    schedule_start = _pick("schedule_start", None)
    schedule_interval_hours = _pick("schedule_interval_hours", None)

    if "schedule_at" in explicit_clean:
        schedule_at = explicit_clean["schedule_at"]
        field_sources["schedule_at"] = "explicit"
    elif "schedule_at" in meta_clean:
        schedule_at = meta_clean["schedule_at"]
        field_sources["schedule_at"] = "batch_meta"
    elif stagger_schedule_at is not None:
        _parse_iso_datetime(stagger_schedule_at, timezone_name)
        schedule_at = stagger_schedule_at.strip()
        field_sources["schedule_at"] = "staggered"
    else:
        schedule_at = None
        field_sources["schedule_at"] = "unset"

    extra_hashtags = list(
        explicit_clean["extra_hashtags"]
        if "extra_hashtags" in explicit_clean
        else meta_clean.get("extra_hashtags", [])
    )

    missing_fields = [key for key in _REQUIRED_FIELDS if resolved_fields[key] is None]
    required_prompts: list[dict[str, Any]] = [
        {
            "field": key,
            "reason": "missing_required",
            "current_value": None,
            "suggested_value": suggested_coser_handle if key == "coser_handle" else None,
            "example": _REQUIRED_FIELD_EXAMPLES.get(key, ""),
        }
        for key in missing_fields
    ]
    for key, cur_val, auto_val in conflict_items:
        required_prompts.append(
            {
                "field": key,
                "reason": "conflict_with_auto",
                "current_value": cur_val,
                "suggested_value": auto_val,
                "example": _REQUIRED_FIELD_EXAMPLES.get(key, ""),
            }
        )

    draft_caption = ""
    hashtags: list[str] = []
    if not missing_fields and not validation_errors:
        tpl_vars: dict[str, Any] = {
            "year": resolved_fields["year"],
            "month_abbr": resolved_fields["month_abbr"],
            "day": resolved_fields["day"],
            "event_code": resolved_fields["event_code"],
            "day_num": resolved_fields["day_num"],
            "coser_handle": resolved_fields["coser_handle"],
            "extra_hashtags": extra_hashtags,
            "collaborator": collaborator,
            "photo_tag_handle": photo_tag_handle,
        }
        try:
            rendered = render_template(
                template_id=template["template_id"],
                template_vars=tpl_vars,
                templates_dir=tpl_dir,
            )
            draft_caption = rendered.caption
            hashtags = rendered.hashtags
        except GuardError as exc:
            validation_errors.append(str(exc))
    else:
        draft_caption, hashtags = _render_placeholder_caption(
            template, resolved_fields, extra_hashtags, validation_errors
        )

    exceeds_carousel_limit = len(resolved_media) > max_carousel_items
    if exceeds_carousel_limit:
        warnings.append(
            f"Batch has {len(resolved_media)} media items, exceeding carousel limit of {max_carousel_items}."
        )
    if carousel_aspect_warning:
        warnings.append(carousel_aspect_warning)

    eff_fingerprint = (
        fingerprint if fingerprint is not None else batch_dict.get("fingerprint")
    )
    eff_history_entry = (
        publish_history_entry
        if publish_history_entry is not None
        else batch_dict.get("publish_history_entry")
    )
    eff_already_posted = bool(already_posted or batch_dict.get("already_posted"))

    if validation_errors:
        status = "invalid"
        ready_to_stage = False
    elif missing_fields:
        status = "needs_input"
        ready_to_stage = False
    elif exceeds_carousel_limit or has_conflict or needs_confirm:
        status = "needs_confirm"
        ready_to_stage = False
    else:
        status = "ready"
        ready_to_stage = True

    skipped_already_posted = False
    if eff_already_posted:
        if not force_redraft:
            skipped_already_posted = True
            ready_to_stage = False
            warnings.append(
                "Batch already posted/scheduled in publish_history; pass force_redraft=True to re-draft"
            )
            if status != "invalid":
                status = "already_posted"
        else:
            skipped_already_posted = False
            warnings.append(
                "force_redraft=True: overriding existing publish_history entry"
            )

    return {
        "batch_id": resolved_batch_id,
        "status": status,
        "ready_to_stage": ready_to_stage,
        "needs_confirm": needs_confirm,
        "already_posted": eff_already_posted,
        "fingerprint": eff_fingerprint,
        "publish_history_entry": eff_history_entry,
        "skipped_already_posted": skipped_already_posted,
        "template_id": template["template_id"],
        "media_paths": resolved_media,
        "media_count": len(resolved_media),
        "exceeds_carousel_limit": exceeds_carousel_limit,
        "carousel_aspect_warning": carousel_aspect_warning,
        "coser_handle": resolved_fields["coser_handle"],
        "suggested_coser_handle": suggested_coser_handle,
        "known_handle_candidates": known_candidates,
        "missing_fields": missing_fields,
        "required_prompts": required_prompts,
        "warnings": warnings,
        "validation_errors": validation_errors,
        "field_sources": field_sources,
        "fields": {
            "year": resolved_fields["year"],
            "month_abbr": resolved_fields["month_abbr"],
            "day": resolved_fields["day"],
            "event_code": resolved_fields["event_code"],
            "day_num": resolved_fields["day_num"],
            "collaborator": collaborator,
            "photo_tag_handle": photo_tag_handle,
            "photo_tag_scope": photo_tag_scope,
            "aspect_ratio": aspect_ratio,
        },
        "hashtags": hashtags,
        "extra_hashtags": extra_hashtags,
        "draft_caption": draft_caption,
        "schedule_mode": schedule_mode,
        "schedule_at": schedule_at,
        "schedule_start": schedule_start,
        "schedule_interval_hours": schedule_interval_hours,
    }


def render_draft_markdown(draft: dict[str, Any]) -> str:
    """Render a draft dictionary as a human-readable Markdown summary (never includes tokens)."""
    fields = draft.get("fields") or {}
    lines = [
        f"# Draft: {draft.get('batch_id', '')}",
        "",
        f"- **Status**: `{draft.get('status', '')}`",
        f"- **Ready to stage**: `{draft.get('ready_to_stage', False)}`",
        f"- **Needs confirm**: `{draft.get('needs_confirm', False)}`",
        f"- **Template**: `{draft.get('template_id', '')}`",
        f"- **Media count**: `{draft.get('media_count', 0)}`",
        f"- **Coser handle**: `{draft.get('coser_handle')}`",
        f"- **Suggested coser handle**: `{draft.get('suggested_coser_handle')}`",
        f"- **Event**: `{fields.get('year')} {fields.get('month_abbr')} {fields.get('day')} {fields.get('event_code')} Day{fields.get('day_num')}`",
        f"- **Collaborator**: `{fields.get('collaborator')}`",
        f"- **Photo tag**: `{fields.get('photo_tag_handle')}` (scope: `{fields.get('photo_tag_scope')}`)",
        f"- **Aspect ratio**: `{fields.get('aspect_ratio')}`",
        f"- **Schedule**: mode=`{draft.get('schedule_mode')}`, at=`{draft.get('schedule_at')}`",
    ]
    if draft.get("already_posted") or draft.get("fingerprint"):
        lines.append(f"- **Already posted**: `{draft.get('already_posted', False)}`")
        if draft.get("fingerprint"):
            lines.append(f"- **Fingerprint**: `{draft.get('fingerprint')}`")
    lines.append("")

    media_paths = draft.get("media_paths") or []
    if media_paths:
        lines.append("## Media")
        lines.extend(f"- `{path}`" for path in media_paths)
        lines.append("")

    for section_title, key in (
        ("Missing Fields", "missing_fields"),
        ("Warnings", "warnings"),
        ("Validation Errors", "validation_errors"),
    ):
        items = draft.get(key) or []
        if items:
            lines.append(f"## {section_title}")
            lines.extend(f"- {item}" for item in items)
            lines.append("")

    lines.extend(
        [
            "## Draft Caption",
            "```text",
            str(draft.get("draft_caption") or ""),
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def _atomic_write_text(target: Path, content: str) -> None:
    fd, tmp_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _strip_confirm_tokens(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_confirm_tokens(v) for k, v in value.items() if k != "confirm_token"}
    if isinstance(value, list):
        return [_strip_confirm_tokens(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_strip_confirm_tokens(item) for item in value)
    return value


def save_draft_bundle(
    draft: dict[str, Any],
    drafts_dir: Path | str,
    *,
    explicit_slug: str | None = None,
) -> dict[str, str]:
    """Atomically save <slug>.json and <slug>.md (mode 0600, no confirm_token) in drafts_dir."""
    slug = build_draft_slug(str(draft.get("batch_id") or ""), explicit_slug)
    base_dir = Path(drafts_dir).expanduser()
    base_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(base_dir, 0o700)
    root = base_dir.resolve()

    json_path = root / f"{slug}.json"
    md_path = root / f"{slug}.md"
    for target, label in ((json_path, "draft json"), (md_path, "draft md")):
        _assert_path_inside(target, root, label)
        if target.is_symlink():
            raise GuardError(f"Refusing to overwrite symlink draft target: {target}")

    clean_draft = _strip_confirm_tokens(draft)
    _atomic_write_text(json_path, json.dumps(clean_draft, ensure_ascii=False, indent=2) + "\n")
    _atomic_write_text(md_path, render_draft_markdown(clean_draft))
    return {
        "slug": slug,
        "json_path": str(json_path),
        "md_path": str(md_path),
    }


_SAVED_DRAFT_TOP_LEVEL_KEYS = (
    "coser_handle",
    "template_id",
    "extra_hashtags",
    "schedule_mode",
    "schedule_at",
    "schedule_start",
    "schedule_interval_hours",
)
_SAVED_DRAFT_NESTED_KEYS = (
    "year",
    "month_abbr",
    "day",
    "event_code",
    "day_num",
    "collaborator",
    "photo_tag_handle",
    "photo_tag_scope",
    "aspect_ratio",
)


def load_saved_draft_overrides(
    batch_id: str,
    drafts_dir: Path | str,
    *,
    templates_dir: Path | str | None = None,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, Any]:
    """Load user-supplied override fields from a saved `<slug>.json` draft safely.

    Only copies explicit/saved_draft fields (plus non-empty `coser_handle` and
    `extra_hashtags`) so auto-derived exif/calendar/default values are never frozen.
    """
    if not isinstance(batch_id, str) or not batch_id.strip():
        return {}
    try:
        slug = build_draft_slug(batch_id)
    except GuardError:
        return {}

    base_dir = Path(drafts_dir).expanduser()
    if not base_dir.exists() or not base_dir.is_dir():
        return {}
    root = base_dir.resolve()
    json_path = root / f"{slug}.json"
    try:
        _assert_path_inside(json_path, root, "draft json")
    except GuardError:
        return {}
    if json_path.is_symlink() or not json_path.exists() or not json_path.is_file():
        return {}
    try:
        resolved = json_path.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file():
            return {}
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}

    field_sources = data.get("field_sources") if isinstance(data.get("field_sources"), dict) else {}
    fields_map = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    extracted: dict[str, Any] = {}

    def _maybe_take(key: str, val: Any) -> None:
        if val is None:
            return
        src = field_sources.get(key)
        if src in ("explicit", "saved_draft"):
            extracted[key] = val
        elif key == "coser_handle" and isinstance(val, str) and val.strip() != "":
            extracted[key] = val
        elif key == "extra_hashtags" and isinstance(val, list) and len(val) > 0:
            extracted[key] = val

    for key in _SAVED_DRAFT_TOP_LEVEL_KEYS:
        if key in data:
            _maybe_take(key, data[key])
    for key in _SAVED_DRAFT_NESTED_KEYS:
        if key in fields_map:
            _maybe_take(key, fields_map[key])

    if not extracted:
        return {}

    tpl_dir = templates_dir if templates_dir is not None else DEFAULT_TEMPLATES_DIR
    try:
        return _validate_meta_mapping(
            extracted,
            source="saved_draft",
            templates_dir=tpl_dir,
            timezone_name=timezone_name,
        )
    except GuardError:
        return {}
