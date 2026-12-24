"""Loopback-only FastAPI review Web UI (:8095) with token/CSRF/MediaGuard and two-stage publish."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
import hmac
import inspect
import io
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from typing import Any
from urllib.parse import unquote, urlparse

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, ImageOps, UnidentifiedImageError
import yaml

from src.browser.guards import GuardError, MediaGuard
from src.config import AppConfig, load_config
from src.mcp_social_server import social_publish_staged, social_stage_post
from src.scheduler.store import ScheduleStore
from src.social.caption_builder import (
    MAX_CAPTION_LENGTH,
    MAX_HASHTAGS,
    normalize_hashtags,
)
from src.social.draft_builder import (
    BATCH_META_FILENAME,
    MAX_BATCH_META_BYTES,
    _assert_schedule_pair_and_date,
    _validate_meta_mapping,
    build_batch_draft,
    load_batch_meta,
    load_saved_draft_overrides,
    save_draft_bundle,
)
from src.social.inbox_discovery import discover_inbox_batches
from src.social.publish_history import PublishHistoryStore

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "index.html"
_THUMBNAIL_MAX_SIZE = (640, 640)
_IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_THUMB_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"})
_EDITABLE_META_FIELDS = frozenset(
    {
        "coser_handle",
        "extra_hashtags",
        "collaborator",
        "photo_tag_scope",
        "photo_tag_handle",
        "schedule_at",
        "schedule_mode",
        "aspect_ratio",
        "template_id",
        "year",
        "month_abbr",
        "day",
        "event_code",
        "day_num",
    }
)
_STAGE_ALLOWED_FIELDS = frozenset(
    {
        "media_paths",
        "caption",
        "batch_id",
        "dry_run",
        "force_redraft",
        "template_id",
        "template_vars",
        "coser_handle",
        "extra_hashtags",
        "collaborator",
        "photo_tag_handles",
        "photo_tag_scope",
        "schedule_at",
        "schedule_mode",
        "aspect_ratio",
        "hashtags",
        "mentions",
        "alt_text",
        "location",
        "platform",
    }
)
_AUTH_PAUSE_STATUSES = frozenset(
    {"login_required", "human_verification_required", "paused_auth_required"}
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_CAPTION_HASHTAG_RE = re.compile(r"(?:(?<=^)|(?<=[\s(\[{\"'「『（]))#(\w+)")

StageHandler = Callable[..., dict[str, Any] | str | Awaitable[dict[str, Any] | str]]
PublishHandler = Callable[..., dict[str, Any] | str | Awaitable[dict[str, Any] | str]]


def _assert_loopback_host(host: str) -> str:
    raw = str(host or "").strip()
    norm = raw[1:-1] if (raw.startswith("[") and raw.endswith("]")) else raw
    if norm.lower() not in _LOOPBACK_HOSTS:
        raise GuardError(
            f"UI host must be a loopback address ({sorted(_LOOPBACK_HOSTS)}), got {host!r}."
        )
    return norm


def _write_file_0600_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise GuardError(f"Refusing to write through symlink: {path}")
    old_umask = os.umask(0o077)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    finally:
        os.umask(old_umask)


def _write_token_0600(path: Path, token: str) -> None:
    _write_file_0600_atomic(path, f"{token}\n")


def _cleanup_token_file(path: Path, expected_token: str) -> None:
    try:
        if not path.exists() or path.is_symlink() or not path.is_file():
            return
        current = path.read_text(encoding="utf-8").strip()
        if current and hmac.compare_digest(current, expected_token):
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _parse_host_header(raw_host: str) -> tuple[str, int | None] | None:
    value = raw_host.strip()
    if not value or any(ch.isspace() for ch in value):
        return None
    if "/" in value or "@" in value or "\\" in value or "?" in value or "#" in value:
        return None
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return None
        hostname = value[1:end].lower()
        rest = value[end + 1 :]
        if not rest:
            return (hostname, None)
        if not rest.startswith(":"):
            return None
        port_str = rest[1:]
        if not port_str.isdigit():
            return None
        port = int(port_str)
        if not (1 <= port <= 65535):
            return None
        return (hostname, port)
    if value.count(":") > 1:
        return None
    if ":" in value:
        hostname, port_str = value.split(":", 1)
        if not hostname or not port_str.isdigit():
            return None
        port = int(port_str)
        if not (1 <= port <= 65535):
            return None
        return (hostname.lower(), port)
    return (value.lower(), None)


def _is_origin_allowed(
    origin: str,
    *,
    allowed_hosts: frozenset[str],
    configured_port: int,
    request_port: int | None,
) -> bool:
    raw = origin.strip()
    if not raw or raw.lower() == "null":
        return False
    parsed = urlparse(raw)
    if parsed.scheme != "http":
        return False
    if parsed.username or parsed.password or "@" in parsed.netloc:
        return False
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        return False
    host = (parsed.hostname or "").lower()
    if host not in allowed_hosts:
        return False
    try:
        origin_port = parsed.port
    except ValueError:
        return False
    allowed_ports: set[int | None] = {None, configured_port, request_port}
    if origin_port not in allowed_ports:
        return False
    return True


def _reject_bad_rel_text(raw: str, label: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise HTTPException(status_code=400, detail=f"{label} must be a non-empty string.")
    if _CONTROL_CHAR_RE.search(raw):
        raise HTTPException(status_code=400, detail=f"{label} contains control characters.")
    if "\\" in raw:
        raise HTTPException(status_code=400, detail=f"{label} must not contain backslashes.")
    decoded_once = unquote(raw)
    decoded_twice = unquote(decoded_once)
    for variant in (raw, decoded_once, decoded_twice):
        if "\x00" in variant or "\\" in variant:
            raise HTTPException(status_code=400, detail=f"Invalid {label}.")
        if variant.startswith("/"):
            raise HTTPException(status_code=400, detail=f"Absolute path not allowed in {label}.")
        if any(part == ".." for part in variant.split("/")):
            raise HTTPException(status_code=403, detail=f"Path traversal blocked in {label}.")
        if re.match(r"^[A-Za-z]:", variant):
            raise HTTPException(status_code=400, detail=f"Drive path not allowed in {label}.")
    cleaned = raw.strip()
    if cleaned.startswith("/") or any(part in ("", ".", "..") for part in cleaned.split("/")):
        raise HTTPException(status_code=400, detail=f"Invalid relative {label}.")
    return cleaned


def _validate_relative_inbox_path(
    raw: str,
    inbox_root: Path,
    *,
    must_exist: bool = True,
) -> Path:
    cleaned = _reject_bad_rel_text(raw, "media path")
    root = inbox_root.resolve()
    candidate = root / cleaned
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise HTTPException(
            status_code=403,
            detail="Path escapes media_inbox boundary.",
        ) from exc
    if candidate.is_symlink() and not resolved.exists():
        raise HTTPException(status_code=403, detail="Blocked dangling or escaping symlink.")
    if must_exist and not resolved.exists():
        raise HTTPException(status_code=404, detail="Media file not found.")
    return resolved


def _validate_batch_id(batch_id: str) -> str:
    return _reject_bad_rel_text(batch_id, "batch_id")


def _validate_screenshot_path(filename: str, screenshots_dir: Path) -> Path:
    if not isinstance(filename, str) or not filename.strip():
        raise HTTPException(status_code=400, detail="Invalid screenshot filename.")
    decoded = unquote(filename)
    for variant in (filename, decoded, unquote(decoded)):
        if (
            "\x00" in variant
            or "/" in variant
            or "\\" in variant
            or ".." in variant
            or variant in (".", "..")
            or variant.startswith(".")
        ):
            raise HTTPException(status_code=403, detail="Invalid screenshot filename.")
    root = screenshots_dir.resolve()
    candidate = root / filename
    resolved = candidate.resolve(strict=False)
    try:
        rel = resolved.relative_to(root)
    except ValueError as exc:
        raise HTTPException(
            status_code=403,
            detail="Screenshot path escapes screenshots directory.",
        ) from exc
    if len(rel.parts) != 1:
        raise HTTPException(status_code=403, detail="Screenshot must be a flat basename.")
    if resolved.suffix.lower() not in _IMAGE_MEDIA_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported screenshot extension.")
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    return resolved


def _strip_confirm_tokens(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_confirm_tokens(v) for k, v in obj.items() if k != "confirm_token"}
    if isinstance(obj, list):
        return [_strip_confirm_tokens(item) for item in obj]
    return obj


def _make_clean_thumbnail_jpeg(image_path: Path) -> bytes:
    """Open image read-only, strip ALL EXIF/GPS/metadata, and encode JPEG thumbnail."""
    with Image.open(image_path) as raw_img:
        transposed = ImageOps.exif_transpose(raw_img)
        if transposed.mode in ("RGBA", "LA") or (
            transposed.mode == "P" and "transparency" in transposed.info
        ):
            rgba = transposed.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.split()[-1])
            rgb_img = background
        else:
            rgb_img = transposed.convert("RGB")
        rgb_img.thumbnail(_THUMBNAIL_MAX_SIZE, Image.Resampling.LANCZOS)
        # Copy pixels into a brand-new RGB Image so zero EXIF/GPS/metadata chunks survive.
        clean = Image.new("RGB", rgb_img.size)
        clean.paste(rgb_img)
        buf = io.BytesIO()
        clean.save(buf, format="JPEG", quality=82)
        return buf.getvalue()


def _load_drafts(drafts_dir: Path) -> list[dict[str, Any]]:
    if not drafts_dir.exists() or not drafts_dir.is_dir():
        return []
    drafts: list[dict[str, Any]] = []
    root = drafts_dir.resolve()
    for path in sorted(drafts_dir.glob("*.json"), key=lambda p: p.name):
        try:
            if path.is_symlink():
                continue
            resolved = path.resolve()
            resolved.relative_to(root)
            if not resolved.is_file():
                continue
            data = json.loads(resolved.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            cleaned = _strip_confirm_tokens(data)
            cleaned.setdefault("slug", path.stem)
            drafts.append(cleaned)
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            continue
    return drafts


def _extract_caption_hashtags(caption: str) -> list[str]:
    if not caption:
        return []
    return [f"#{m.group(1)}" for m in _CAPTION_HASHTAG_RE.finditer(caption)]


async def _invoke_maybe_async(fn: Callable[..., Any], **kwargs: Any) -> Any:
    result = fn(**kwargs)
    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, str):
        try:
            return json.loads(result)
        except json.JSONDecodeError:
            return {"status": "ok", "raw": result}
    return result


def _derive_batch_subdirs(batch_id: str) -> tuple[str, str | None]:
    parts = batch_id.split("/")
    if len(parts) == 1:
        return (parts[0], None)
    if len(parts) == 2:
        return (parts[0], None if parts[1] == "_root" else parts[1])
    raise HTTPException(
        status_code=400,
        detail="batch_id exceeds supported inbox depth (max 2 levels).",
    )


def _load_template_html() -> str:
    return _TEMPLATE_PATH.read_text(encoding="utf-8")


def _extract_preview_screenshot_url(
    payload: dict[str, Any],
    screenshots_dir: Path,
) -> str | None:
    raw = payload.get("preview_screenshot") or payload.get("screenshot_path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        candidate = Path(raw).expanduser()
        if candidate.is_symlink():
            return None
        resolved = candidate.resolve(strict=False)
        root = screenshots_dir.resolve()
        rel = resolved.relative_to(root)
        if len(rel.parts) == 1 and resolved.suffix.lower() in _IMAGE_MEDIA_TYPES:
            return f"/api/screenshots/{resolved.name}"
    except (OSError, ValueError):
        return None
    return None


def _parse_json_object(raw_body: Any) -> dict[str, Any]:
    if not isinstance(raw_body, dict):
        raise HTTPException(status_code=400, detail="Request body must be a JSON object.")
    return raw_body


def _validate_stage_request(
    body: dict[str, Any],
    cfg: AppConfig,
    inbox_root: Path,
) -> dict[str, Any]:
    unknown = sorted(k for k in body if not isinstance(k, str) or k not in _STAGE_ALLOWED_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown field(s) in stage payload: {unknown}",
        )

    raw_media = body.get("media_paths")
    if not isinstance(raw_media, list) or not raw_media or not all(
        isinstance(item, str) for item in raw_media
    ):
        raise HTTPException(
            status_code=422,
            detail="media_paths must be a non-empty list of strings.",
        )
    if len(raw_media) > cfg.social.max_carousel_items:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Too many media files ({len(raw_media)}); maximum allowed is "
                f"{cfg.social.max_carousel_items}."
            ),
        )

    validated_media: list[str] = []
    guard = MediaGuard(cfg)
    for raw_path in raw_media:
        resolved = _validate_relative_inbox_path(raw_path, inbox_root, must_exist=True)
        if not resolved.is_file():
            raise HTTPException(status_code=400, detail=f"Media path is not a file: {raw_path}")
        try:
            guard.validate_inbox_subpath(str(resolved))
        except GuardError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if resolved.suffix.lower() not in {e.lower() for e in cfg.social.allowed_media_extensions}:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported media extension: {resolved.suffix}",
            )
        validated_media.append(resolved.relative_to(inbox_root.resolve()).as_posix())

    caption = body.get("caption", "")
    if caption is None:
        caption = ""
    if not isinstance(caption, str):
        raise HTTPException(status_code=422, detail="caption must be a string.")
    if len(caption) > MAX_CAPTION_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Caption length ({len(caption)}) exceeds limit ({MAX_CAPTION_LENGTH}).",
        )

    raw_hashtags = body.get("hashtags")
    raw_extra = body.get("extra_hashtags")
    for label, val in (("hashtags", raw_hashtags), ("extra_hashtags", raw_extra)):
        if val is not None and (
            not isinstance(val, list) or not all(isinstance(x, str) for x in val)
        ):
            raise HTTPException(status_code=422, detail=f"{label} must be a list of strings.")

    merged_hashtags = normalize_hashtags(
        _extract_caption_hashtags(caption)
        + list(raw_hashtags or [])
        + list(raw_extra or [])
    )
    if len(merged_hashtags) > MAX_HASHTAGS:
        raise HTTPException(
            status_code=422,
            detail=f"Total hashtags ({len(merged_hashtags)}) exceeds limit ({MAX_HASHTAGS}).",
        )

    if "dry_run" in body and not isinstance(body["dry_run"], bool):
        raise HTTPException(status_code=422, detail="dry_run must be a boolean.")
    if "force_redraft" in body and not isinstance(body["force_redraft"], bool):
        raise HTTPException(status_code=422, detail="force_redraft must be a boolean.")

    raw_template_vars = body.get("template_vars")
    template_vars: dict[str, Any] = (
        dict(raw_template_vars) if isinstance(raw_template_vars, dict) else {}
    )
    if raw_template_vars is not None and not isinstance(raw_template_vars, dict):
        raise HTTPException(status_code=422, detail="template_vars must be an object.")
    if "coser_handle" in body and body["coser_handle"] is not None:
        if not isinstance(body["coser_handle"], str):
            raise HTTPException(status_code=422, detail="coser_handle must be a string.")
        template_vars.setdefault("coser_handle", body["coser_handle"])
    if raw_extra is not None:
        template_vars.setdefault("extra_hashtags", list(raw_extra))

    stage_kwargs: dict[str, Any] = {
        "media_paths": validated_media,
        "caption": caption,
        "platform": str(body.get("platform") or "instagram"),
        "dry_run": bool(body.get("dry_run", False)),
        "force_redraft": bool(body.get("force_redraft", False)),
    }
    for key in (
        "batch_id",
        "template_id",
        "collaborator",
        "photo_tag_handles",
        "photo_tag_scope",
        "schedule_at",
        "schedule_mode",
        "aspect_ratio",
        "hashtags",
        "mentions",
        "alt_text",
        "location",
    ):
        if key in body and body[key] is not None:
            stage_kwargs[key] = body[key]
    if template_vars:
        stage_kwargs["template_vars"] = template_vars
    if "hashtags" not in stage_kwargs and raw_extra is not None:
        stage_kwargs["hashtags"] = list(raw_extra)
    return stage_kwargs


def create_app(
    cfg: AppConfig | None = None,
    *,
    token: str | None = None,
    stage_handler: StageHandler | None = None,
    publish_handler: PublishHandler | None = None,
    allow_testclient_host: bool = False,
) -> FastAPI:
    """Create the loopback-only FastAPI review Web UI application."""
    app_cfg = cfg if cfg is not None else load_config()
    _assert_loopback_host(app_cfg.ui.host)

    ui_token = token if (isinstance(token, str) and token.strip()) else secrets.token_urlsafe(32)
    token_file = app_cfg.ui.resolved_token_file()
    allowed_hosts = _LOOPBACK_HOSTS | (frozenset({"testserver"}) if allow_testclient_host else frozenset())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _write_token_0600(token_file, ui_token)
        app.state.token_file = token_file
        try:
            yield
        finally:
            _cleanup_token_file(token_file, ui_token)

    app = FastAPI(
        title="Local Agent Up — Review Web UI",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.cfg = app_cfg
    app.state.ui_token = ui_token
    app.state.token_file = token_file

    @app.middleware("http")
    async def security_headers_and_csrf_guard(request: Request, call_next):
        raw_host = request.headers.get("host", "")
        parsed_host = _parse_host_header(raw_host)
        if parsed_host is None or parsed_host[0] not in allowed_hosts:
            return JSONResponse(
                status_code=403,
                content={"detail": "Forbidden Host header."},
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                    "Cache-Control": "no-store",
                },
            )

        origin = request.headers.get("origin")
        if origin is not None and not _is_origin_allowed(
            origin,
            allowed_hosts=allowed_hosts,
            configured_port=app_cfg.ui.port,
            request_port=parsed_host[1],
        ):
            return JSONResponse(
                status_code=403,
                content={"detail": "Forbidden Origin header."},
                headers={
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                    "Cache-Control": "no-store",
                },
            )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def require_ui_token(request: Request) -> None:
        provided = request.headers.get("x-ui-token", "")
        if not provided or not hmac.compare_digest(provided, ui_token):
            raise HTTPException(status_code=401, detail="Invalid or missing X-UI-Token")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "local-review-ui",
            "host": app_cfg.ui.host,
            "port": app_cfg.ui.port,
        }

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        # Never embed the UI token inside HTML to prevent CSRF / cross-tab leakage.
        return HTMLResponse(content=_load_template_html(), headers={"Cache-Control": "no-store"})

    @app.get("/api/batches", dependencies=[Depends(require_ui_token)])
    def list_batches(
        include_already_posted: bool = Query(default=False),
        force_redraft: bool = Query(default=False),
    ) -> dict[str, Any]:
        inbox_dir = app_cfg.social.resolved_media_inbox()
        calendar_path = app_cfg.verification.resolved_events_calendar_path()
        known_handles_path = app_cfg.verification.resolved_known_handles_path()
        templates_dir = app_cfg.verification.resolved_templates_dir()
        tz = app_cfg.scheduler.default_timezone
        history_store = PublishHistoryStore(app_cfg.social.resolved_publish_history_file())

        if not inbox_dir.exists() or not inbox_dir.is_dir():
            return {
                "status": "ok",
                "inbox_dir": str(inbox_dir),
                "batch_count": 0,
                "batches": [],
                "already_posted_skipped": 0,
                "skipped_already_posted": [],
                "empty_batch_skipped": [],
                "max_depth_exceeded_warnings": [],
                "warnings": [f"Media inbox directory not found: {inbox_dir}"],
            }

        try:
            discovered = discover_inbox_batches(
                inbox_dir=inbox_dir,
                allowed_extensions=set(app_cfg.social.allowed_media_extensions),
                calendar_path=calendar_path,
                known_handles_path=known_handles_path,
                include_camera_exif=True,
                max_depth=app_cfg.social.max_inbox_depth,
                max_carousel_items=app_cfg.social.max_carousel_items,
                history_store=history_store,
                include_already_posted=include_already_posted,
            )
        except GuardError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        warnings: list[str] = list(discovered.get("max_depth_exceeded_warnings") or [])
        drafts_dir = app_cfg.scheduler.resolved_queue_file().parent / "drafts"
        enriched_batches: list[dict[str, Any]] = []
        for batch in discovered.get("batches") or []:
            batch_id = str(batch.get("batch_id") or "")
            subdir_name = batch.get("subdir_name")
            grandchild_name = batch.get("grandchild_name")
            meta: dict[str, Any] = {}
            try:
                meta = load_batch_meta(
                    subdir_name,
                    grandchild_name,
                    inbox_dir,
                    templates_dir=templates_dir,
                    timezone_name=tz,
                )
            except GuardError as exc:
                warnings.append(f"batch_meta error for {batch_id}: {exc}")

            saved_overrides = load_saved_draft_overrides(
                batch_id,
                drafts_dir,
                templates_dir=templates_dir,
                timezone_name=tz,
            )
            effective_meta = {**meta, **saved_overrides}
            if "schedule_at" in saved_overrides:
                effective_meta.pop("schedule_start", None)
                effective_meta.pop("schedule_interval_hours", None)
            elif "schedule_start" in saved_overrides or "schedule_interval_hours" in saved_overrides:
                effective_meta.pop("schedule_at", None)

            rel_media = list(batch.get("media_paths") or [])
            abs_media = [str((inbox_dir / rel).resolve()) for rel in rel_media]
            try:
                draft = build_batch_draft(
                    batch=batch,
                    media_paths=abs_media,
                    batch_id=batch_id,
                    batch_meta=effective_meta,
                    known_handles_path=known_handles_path,
                    calendar_path=calendar_path,
                    templates_dir=templates_dir,
                    max_carousel_items=app_cfg.social.max_carousel_items,
                    include_camera_exif=True,
                    timezone_name=tz,
                    already_posted=bool(batch.get("already_posted")),
                    fingerprint=batch.get("fingerprint"),
                    publish_history_entry=batch.get("publish_history_entry"),
                    force_redraft=force_redraft,
                )
                draft.pop("confirm_token", None)
                draft["media_paths"] = rel_media
            except GuardError as exc:
                warnings.append(f"draft error for {batch_id}: {exc}")
                draft = {
                    "batch_id": batch_id,
                    "status": "invalid",
                    "ready_to_stage": False,
                    "validation_errors": [str(exc)],
                    "media_paths": rel_media,
                }

            item = dict(batch)
            item["relative_media_paths"] = rel_media
            item["draft"] = draft
            enriched_batches.append(item)

        skipped = list(discovered.get("skipped_already_posted") or [])
        return {
            "status": "ok",
            "inbox_dir": str(inbox_dir.resolve()),
            "batch_count": len(enriched_batches),
            "batches": enriched_batches,
            "already_posted_skipped": len(skipped),
            "skipped_already_posted": skipped,
            "empty_batch_skipped": list(discovered.get("empty_batch_skipped") or []),
            "max_depth_exceeded_warnings": list(
                discovered.get("max_depth_exceeded_warnings") or []
            ),
            "warnings": warnings,
        }

    @app.get("/api/media/thumbnail", dependencies=[Depends(require_ui_token)])
    def media_thumbnail(path: str = Query(..., min_length=1)) -> Response:
        inbox_dir = app_cfg.social.resolved_media_inbox()
        resolved = _validate_relative_inbox_path(path, inbox_dir, must_exist=True)
        if not resolved.is_file():
            raise HTTPException(status_code=400, detail="Requested media path is not a file.")
        if resolved.suffix.lower() not in _THUMB_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail="Unsupported image format for thumbnail preview.",
            )
        try:
            jpeg_bytes = _make_clean_thumbnail_jpeg(resolved)
        except (
            UnidentifiedImageError,
            OSError,
            ValueError,
            Image.DecompressionBombError,
        ) as exc:
            raise HTTPException(
                status_code=400,
                detail="Unreadable or corrupt image file.",
            ) from exc
        return Response(content=jpeg_bytes, media_type="image/jpeg")

    @app.put("/api/batches/{batch_id:path}/meta", dependencies=[Depends(require_ui_token)])
    async def update_batch_meta(batch_id: str, request: Request) -> dict[str, Any]:
        clean_batch_id = _validate_batch_id(batch_id)
        try:
            raw_json = await request.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON request body.") from exc
        body = _parse_json_object(raw_json)

        target = body.pop("target", "draft")
        if target not in ("draft", "batch_meta"):
            raise HTTPException(
                status_code=422,
                detail="Field 'target' must be 'draft' or 'batch_meta'.",
            )

        unknown = sorted(
            str(k) for k in body if not isinstance(k, str) or k not in _EDITABLE_META_FIELDS
        )
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown or non-editable field(s): {unknown}",
            )

        templates_dir = app_cfg.verification.resolved_templates_dir()
        calendar_path = app_cfg.verification.resolved_events_calendar_path()
        known_handles_path = app_cfg.verification.resolved_known_handles_path()
        tz = app_cfg.scheduler.default_timezone
        inbox_dir = app_cfg.social.resolved_media_inbox()
        drafts_dir = app_cfg.scheduler.resolved_queue_file().parent / "drafts"

        try:
            validated_patch = _validate_meta_mapping(
                body,
                source="meta update",
                templates_dir=templates_dir,
                timezone_name=tz,
                check_schedule_pair=True,
            )
        except GuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        subdir_name, grandchild_name = _derive_batch_subdirs(clean_batch_id)
        existing_meta: dict[str, Any] = {}
        try:
            existing_meta = load_batch_meta(
                subdir_name,
                grandchild_name,
                inbox_dir,
                templates_dir=templates_dir,
                timezone_name=tz,
            )
        except GuardError as exc:
            if target == "batch_meta":
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        if target == "draft":
            saved_overrides = load_saved_draft_overrides(
                clean_batch_id,
                drafts_dir,
                templates_dir=templates_dir,
                timezone_name=tz,
            )
            base_meta = {**existing_meta, **saved_overrides}
            if "schedule_at" in validated_patch:
                base_meta.pop("schedule_start", None)
                base_meta.pop("schedule_interval_hours", None)
            elif "schedule_start" in validated_patch or "schedule_interval_hours" in validated_patch:
                base_meta.pop("schedule_at", None)
            elif "schedule_at" in saved_overrides:
                base_meta.pop("schedule_start", None)
                base_meta.pop("schedule_interval_hours", None)
            elif "schedule_start" in saved_overrides or "schedule_interval_hours" in saved_overrides:
                base_meta.pop("schedule_at", None)
        else:
            base_meta = existing_meta

        merged_meta = dict(base_meta)
        merged_meta.update(validated_patch)
        try:
            _assert_schedule_pair_and_date(merged_meta, source="merged meta update")
        except GuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        rel_media: list[str] = []
        abs_media: list[str] = []
        target_rel = subdir_name if grandchild_name is None else f"{subdir_name}/{grandchild_name}"
        batch_dir = _validate_relative_inbox_path(target_rel, inbox_dir, must_exist=False)
        if batch_dir.exists() and batch_dir.is_dir():
            try:
                disc = discover_inbox_batches(
                    inbox_dir=inbox_dir,
                    target_path=str(batch_dir),
                    allowed_extensions=set(app_cfg.social.allowed_media_extensions),
                    calendar_path=calendar_path,
                    known_handles_path=known_handles_path,
                    include_camera_exif=True,
                    max_depth=app_cfg.social.max_inbox_depth,
                    max_carousel_items=app_cfg.social.max_carousel_items,
                    include_already_posted=True,
                )
                for b in disc.get("batches") or []:
                    if b.get("batch_id") == clean_batch_id:
                        rel_media = list(b.get("media_paths") or [])
                        abs_media = [str((inbox_dir / rel).resolve()) for rel in rel_media]
                        break
                if not rel_media and len(disc.get("batches") or []) == 1:
                    first = disc["batches"][0]
                    rel_media = list(first.get("media_paths") or [])
                    abs_media = [str((inbox_dir / rel).resolve()) for rel in rel_media]
            except GuardError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif target == "batch_meta":
            raise HTTPException(status_code=404, detail="Batch directory not found in media_inbox.")

        try:
            draft = build_batch_draft(
                batch={"batch_id": clean_batch_id, "media_paths": rel_media},
                media_paths=abs_media if abs_media else [],
                batch_id=clean_batch_id,
                batch_meta=base_meta,
                explicit_overrides=validated_patch,
                known_handles_path=known_handles_path,
                calendar_path=calendar_path,
                templates_dir=templates_dir,
                max_carousel_items=app_cfg.social.max_carousel_items,
                include_camera_exif=True,
                timezone_name=tz,
            )
        except GuardError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if draft.get("validation_errors"):
            raise HTTPException(
                status_code=422,
                detail="; ".join(draft["validation_errors"]),
            )
        if draft.get("exceeds_carousel_limit"):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Batch media count ({draft['media_count']}) exceeds limit "
                    f"({app_cfg.social.max_carousel_items})."
                ),
            )

        draft.pop("confirm_token", None)
        draft["media_paths"] = rel_media

        if target == "batch_meta":
            meta_path = batch_dir / BATCH_META_FILENAME
            if meta_path.is_symlink():
                raise HTTPException(
                    status_code=403,
                    detail="Refusing to overwrite symlink batch_meta.yaml.",
                )
            serialized = yaml.safe_dump(merged_meta, allow_unicode=True, sort_keys=False)
            if len(serialized.encode("utf-8")) > MAX_BATCH_META_BYTES:
                raise HTTPException(
                    status_code=422,
                    detail=f"batch_meta.yaml exceeds maximum size ({MAX_BATCH_META_BYTES} bytes).",
                )
            _write_file_0600_atomic(meta_path, serialized)
            return {
                "status": "ok",
                "target": "batch_meta",
                "batch_id": clean_batch_id,
                "saved_path": str(meta_path),
                "meta": merged_meta,
                "draft": draft,
            }

        try:
            saved_files = save_draft_bundle(draft, drafts_dir)
        except GuardError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "status": "ok",
            "target": "draft",
            "batch_id": clean_batch_id,
            "draft_files": saved_files,
            "meta": merged_meta,
            "draft": draft,
        }

    @app.get("/api/status", dependencies=[Depends(require_ui_token)])
    def get_status() -> dict[str, Any]:
        queue_file = app_cfg.scheduler.resolved_queue_file()
        history_file = app_cfg.social.resolved_publish_history_file()
        drafts_dir = queue_file.parent / "drafts"

        jobs_raw = ScheduleStore(queue_file).list_jobs()
        jobs = [_strip_confirm_tokens(job.model_dump(mode="json")) for job in jobs_raw]
        history = PublishHistoryStore(history_file).list_entries()
        drafts = _load_drafts(drafts_dir)

        buckets: dict[str, list[dict[str, Any]]] = {
            "DRAFT": [],
            "PENDING_APPROVAL": [],
            "SCHEDULED": [],
            "PUBLISHED": [],
            "PAUSED_AUTH_REQUIRED": [],
        }

        for d in drafts:
            buckets["DRAFT"].append({"source": "draft", **d})

        seen_scheduled_job_ids: set[str] = set()
        seen_published_job_ids: set[str] = set()
        for job in jobs:
            st = str(job.get("status") or "").upper()
            jid = str(job.get("job_id") or "")
            if st in buckets:
                buckets[st].append({"source": "scheduler", **job})
                if st == "SCHEDULED" and jid:
                    seen_scheduled_job_ids.add(jid)
                if st == "PUBLISHED" and jid:
                    seen_published_job_ids.add(jid)

        for entry in history:
            st = str(entry.get("status") or "").upper()
            jid = str(entry.get("job_id") or "")
            if st == "SCHEDULED":
                if jid and jid in seen_scheduled_job_ids:
                    continue
                buckets["SCHEDULED"].append({"source": "publish_history", **entry})
            elif st == "PUBLISHED":
                if jid and jid in seen_published_job_ids:
                    continue
                buckets["PUBLISHED"].append({"source": "publish_history", **entry})

        return {
            "status": "ok",
            "counts": {state: len(items) for state, items in buckets.items()},
            "buckets": buckets,
            "jobs": jobs,
            "history": history,
            "drafts": drafts,
        }

    @app.post("/api/stage", dependencies=[Depends(require_ui_token)])
    async def stage_post(request: Request) -> dict[str, Any]:
        try:
            raw_json = await request.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON request body.") from exc
        body = _parse_json_object(raw_json)
        inbox_dir = app_cfg.social.resolved_media_inbox()
        stage_kwargs = _validate_stage_request(body, app_cfg, inbox_dir)

        handler = stage_handler if stage_handler is not None else social_stage_post
        try:
            result = await _invoke_maybe_async(handler, **stage_kwargs)
        except GuardError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not isinstance(result, dict):
            return {"status": "ok", "result": result}

        out = dict(result)
        raw_status = str(out.get("status") or out.get("search_status") or "").strip().lower()
        if raw_status in _AUTH_PAUSE_STATUSES:
            out["original_status"] = out.get("status")
            out["status"] = "PAUSED_AUTH_REQUIRED"
            out.pop("confirm_token", None)

        screenshots_dir = app_cfg.social.resolved_screenshots_dir()
        preview_url = _extract_preview_screenshot_url(out, screenshots_dir)
        if preview_url:
            out["preview_screenshot_url"] = preview_url
        return out

    @app.post("/api/publish", dependencies=[Depends(require_ui_token)])
    async def publish_staged(request: Request) -> dict[str, Any]:
        try:
            raw_json = await request.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON request body.") from exc
        body = _parse_json_object(raw_json)

        # Strict two-stage redline: confirmed must be literal boolean True.
        if body.get("confirmed") is not True:
            raise HTTPException(
                status_code=403,
                detail="Explicit human confirmation (confirmed: true) is required before publishing.",
            )

        raw_token = body.get("confirm_token")
        if not isinstance(raw_token, str) or not raw_token.strip():
            raise HTTPException(
                status_code=400,
                detail="Missing or empty confirm_token.",
            )
        platform = body.get("platform", "instagram")
        if not isinstance(platform, str) or not platform.strip():
            raise HTTPException(status_code=400, detail="Invalid platform value.")

        handler = publish_handler if publish_handler is not None else social_publish_staged
        try:
            result = await _invoke_maybe_async(
                handler,
                confirm_token=raw_token.strip(),
                platform=platform.strip().lower(),
            )
        except GuardError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if isinstance(result, dict):
            return result
        return {"status": "ok", "result": result}

    @app.get("/api/screenshots/{filename}", dependencies=[Depends(require_ui_token)])
    def get_screenshot(filename: str) -> Response:
        screenshots_dir = app_cfg.social.resolved_screenshots_dir()
        resolved = _validate_screenshot_path(filename, screenshots_dir)
        media_type = _IMAGE_MEDIA_TYPES[resolved.suffix.lower()]
        try:
            data = resolved.read_bytes()
        except OSError as exc:
            raise HTTPException(status_code=400, detail="Unable to read screenshot.") from exc
        return Response(content=data, media_type=media_type)

    return app
