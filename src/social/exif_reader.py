"""EXIF metadata and image geometry reader with mandatory GPS privacy stripping."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import Any

from PIL import ExifTags, Image, UnidentifiedImageError
import yaml

DEFAULT_EVENTS_CALENDAR = (
    Path(__file__).resolve().parent.parent.parent / "config" / "events_calendar.yaml"
)

_IMAGE_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp"}
)
_EXIF_DATE_RE = re.compile(
    r"^(\d{4})[:\-](\d{2})[:\-](\d{2})(?:\s+\d{2}:\d{2}:\d{2})?"
)
_MONTH_ABBR_BY_NUM: dict[int, str] = {
    1: "Jan.",
    2: "Feb.",
    3: "Mar.",
    4: "Apr.",
    5: "May.",
    6: "Jun.",
    7: "Jul.",
    8: "Aug.",
    9: "Sep.",
    10: "Oct.",
    11: "Nov.",
    12: "Dec.",
}

# Standard EXIF tag IDs
_TAG_ORIENTATION = 274
_TAG_MAKE = 271
_TAG_MODEL = 272
_TAG_DATETIME = 306
_TAG_EXPOSURE_TIME = 33434
_TAG_F_NUMBER = 33437
_TAG_ISO = 34855
_TAG_DATETIME_ORIGINAL = 36867
_TAG_DATETIME_DIGITIZED = 36868
_TAG_FOCAL_LENGTH = 37386
_TAG_LENS_MODEL = 42036
_TAG_GPS_INFO = 34853  # 0x8825 — ALWAYS stripped for privacy (EC-19)

# Build reverse lookup via ExifTags.TAGS for clarity while keeping numeric fallbacks.
_TAG_NAME_BY_ID: dict[int, str] = dict(ExifTags.TAGS)
_EXIF_IFD_ID: int = int(getattr(ExifTags.IFD, "Exif", 0x8769))


def _decode_str(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="ignore")
    else:
        text = str(raw)
    cleaned = text.replace("\x00", "").strip()
    return cleaned or None


def _to_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, tuple) and len(raw) == 2:
        num, den = raw
        try:
            den_f = float(den)
            return float(num) / den_f if den_f != 0 else None
        except (TypeError, ValueError):
            return None
    try:
        return float(raw)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _format_exposure_time(raw: Any) -> str | float | None:
    val = _to_float(raw)
    if val is None or val <= 0:
        return None
    if val < 1.0:
        denom = round(1.0 / val)
        if denom >= 1:
            return f"1/{denom}"
    return round(val, 4)


def _to_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (list, tuple)) and raw:
        raw = raw[0]
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_exif_datetime(raw_dt: str | None) -> date | None:
    if not raw_dt:
        return None
    match = _EXIF_DATE_RE.match(raw_dt)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _lookup_event_by_date(
    iso_date: str | None,
    calendar_path: Path | str | None,
) -> tuple[dict[str, Any] | None, str]:
    """Reverse-lookup an event matching iso_date in events_calendar.yaml."""
    if not iso_date:
        return None, "unavailable"

    cal_file = (
        Path(calendar_path).expanduser()
        if calendar_path is not None
        else DEFAULT_EVENTS_CALENDAR
    )
    if not cal_file.exists() or not cal_file.is_file():
        return None, "unavailable"

    try:
        data = yaml.safe_load(cal_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None, "unavailable"

    if not isinstance(data, dict) or not isinstance(data.get("events"), dict):
        return None, "unavailable"

    events: dict[str, Any] = data["events"]
    for event_code, entry in events.items():
        if not isinstance(entry, dict):
            continue
        dates_map = entry.get("dates")
        if not isinstance(dates_map, dict):
            continue
        for day_key, raw_date in dates_map.items():
            if str(raw_date).strip() == iso_date:
                day_match = re.search(r"(\d+)", str(day_key))
                day_num = int(day_match.group(1)) if day_match else 1
                return (
                    {
                        "event_code": str(event_code),
                        "day_num": day_num,
                        "event_name": str(entry.get("name") or event_code),
                    },
                    "matched",
                )

    return None, "no_event_on_date"


def _empty_result(path: Path, exif_status: str) -> dict[str, Any]:
    return {
        "file": str(path),
        "exif_status": exif_status,
        "gps_stripped": True,
        "datetime_original": None,
        "year": None,
        "month_abbr": None,
        "day": None,
        "iso_date": None,
        "width": None,
        "height": None,
        "aspect_ratio": None,
        "orientation": None,
        "camera_make": None,
        "camera_model": None,
        "lens_model": None,
        "focal_length": None,
        "f_number": None,
        "exposure_time": None,
        "iso": None,
        "matched_event": None,
        "calendar_status": "unavailable",
    }


def inspect_image_exif(
    image_path: Path | str,
    calendar_path: Path | str | None = None,
    include_camera_exif: bool = True,
) -> dict[str, Any]:
    """Read image geometry, capture date, camera EXIF, and matched event without GPS data.

    Always strips GPSInfo (EC-19) and returns JSON-safe Python primitives only.
    Never raises on missing or corrupted image files.
    """
    path = Path(image_path)
    if not path.exists() or not path.is_file():
        return _empty_result(path, "missing")

    if path.suffix.lower() not in _IMAGE_EXTENSIONS:
        return _empty_result(path, "missing")

    try:
        with Image.open(path) as img:
            width, height = img.size
            exif = img.getexif()
    except (UnidentifiedImageError, OSError, ValueError):
        return _empty_result(path, "corrupted")

    exif_ifd: dict[int, Any] = {}
    if exif:
        try:
            raw_ifd = exif.get_ifd(_EXIF_IFD_ID)
            if isinstance(raw_ifd, dict):
                exif_ifd = {
                    k: v
                    for k, v in raw_ifd.items()
                    if k != _TAG_GPS_INFO
                    and not _TAG_NAME_BY_ID.get(k, "").startswith("GPS")
                }
        except Exception:
            exif_ifd = {}

    # Respect EXIF Orientation tags 5, 6, 7, 8 (90/270-degree rotations swap width & height).
    orientation_tag = _to_int(exif.get(_TAG_ORIENTATION)) if exif else None
    if orientation_tag in {5, 6, 7, 8}:
        width, height = height, width

    aspect_ratio = round(width / height, 3) if height > 0 else None
    if height > width:
        orientation = "portrait"
    elif width > height:
        orientation = "landscape"
    else:
        orientation = "square"

    # Extract capture datetime with priority: DateTimeOriginal -> DateTimeDigitized -> DateTime
    raw_dt: str | None = None
    for tag_id in (_TAG_DATETIME_ORIGINAL, _TAG_DATETIME_DIGITIZED, _TAG_DATETIME):
        candidate = exif_ifd.get(tag_id) if tag_id in exif_ifd else (exif.get(tag_id) if exif else None)
        decoded = _decode_str(candidate)
        if decoded:
            raw_dt = decoded
            break

    parsed_date = _parse_exif_datetime(raw_dt)
    year = parsed_date.year if parsed_date else None
    month_abbr = _MONTH_ABBR_BY_NUM[parsed_date.month] if parsed_date else None
    day = parsed_date.day if parsed_date else None
    iso_date = parsed_date.isoformat() if parsed_date else None

    camera_make: str | None = None
    camera_model: str | None = None
    lens_model: str | None = None
    focal_length: float | None = None
    f_number: float | None = None
    exposure_time: str | float | None = None
    iso_val: int | None = None

    if include_camera_exif and (exif or exif_ifd):
        camera_make = _decode_str(exif.get(_TAG_MAKE)) if exif else None
        camera_model = _decode_str(exif.get(_TAG_MODEL)) if exif else None
        lens_model = _decode_str(
            exif_ifd.get(_TAG_LENS_MODEL)
            if _TAG_LENS_MODEL in exif_ifd
            else (exif.get(_TAG_LENS_MODEL) if exif else None)
        )
        raw_fl = (
            exif_ifd.get(_TAG_FOCAL_LENGTH)
            if _TAG_FOCAL_LENGTH in exif_ifd
            else (exif.get(_TAG_FOCAL_LENGTH) if exif else None)
        )
        fl_val = _to_float(raw_fl)
        focal_length = round(fl_val, 2) if fl_val is not None else None

        raw_fn = (
            exif_ifd.get(_TAG_F_NUMBER)
            if _TAG_F_NUMBER in exif_ifd
            else (exif.get(_TAG_F_NUMBER) if exif else None)
        )
        fn_val = _to_float(raw_fn)
        f_number = round(fn_val, 2) if fn_val is not None else None

        raw_et = (
            exif_ifd.get(_TAG_EXPOSURE_TIME)
            if _TAG_EXPOSURE_TIME in exif_ifd
            else (exif.get(_TAG_EXPOSURE_TIME) if exif else None)
        )
        exposure_time = _format_exposure_time(raw_et)

        raw_iso = (
            exif_ifd.get(_TAG_ISO)
            if _TAG_ISO in exif_ifd
            else (exif.get(_TAG_ISO) if exif else None)
        )
        iso_val = _to_int(raw_iso)

    has_camera_meta = any(
        v is not None
        for v in (
            camera_make,
            camera_model,
            lens_model,
            focal_length,
            f_number,
            exposure_time,
            iso_val,
        )
    )
    exif_status = "present" if (parsed_date is not None or has_camera_meta) else "missing"

    matched_event, calendar_status = _lookup_event_by_date(iso_date, calendar_path)

    return {
        "file": str(path),
        "exif_status": exif_status,
        "gps_stripped": True,
        "datetime_original": raw_dt,
        "year": year,
        "month_abbr": month_abbr,
        "day": day,
        "iso_date": iso_date,
        "width": width,
        "height": height,
        "aspect_ratio": aspect_ratio,
        "orientation": orientation,
        "camera_make": camera_make,
        "camera_model": camera_model,
        "lens_model": lens_model,
        "focal_length": focal_length,
        "f_number": f_number,
        "exposure_time": exposure_time,
        "iso": iso_val,
        "matched_event": matched_event,
        "calendar_status": calendar_status,
    }
