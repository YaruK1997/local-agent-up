"""Compact 10-tool MCP server for persistent Chrome CDP and Instagram automation.

Designed specifically for lightweight 4B models (e.g., Gemma 4 E4B) so tool schemas
stay concise, deterministic, and protected by human-in-the-loop guardrails.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import inspect
import json
import logging
from pathlib import Path
import shutil
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, MediaGuard, PublishApprovalStore
from src.config import load_config
from src.platforms.base import SocialPlatformAdapter
from src.platforms.instagram import InstagramWebAdapter
from src.scheduler.models import JobStatus, ScheduleJob, parse_schedule_time
from src.scheduler.store import ScheduleStore
from src.social.caption_builder import (
    MAX_CAPTION_LENGTH,
    build_caption,
    validate_and_normalize_mention,
)
from src.social.draft_builder import (
    build_batch_draft,
    compute_staggered_schedule,
    load_batch_meta,
    load_saved_draft_overrides,
    save_draft_bundle,
)
from src.social.exif_reader import inspect_image_exif
from src.social.inbox_discovery import (
    discover_inbox_batches,
    extract_coser_query,
    match_known_handles,
)
from src.social.publish_history import PublishHistoryStore, compute_batch_fingerprint
from src.social.template_engine import TemplateRenderResult, load_template, render_template
from src.social.verifier import VerificationReport, run_pre_stage_verification

logger = logging.getLogger(__name__)

cfg = load_config()
controller = ChromeCDPController(cfg)
approvals = PublishApprovalStore(ttl_seconds=900)
schedule_store = ScheduleStore(cfg.scheduler.resolved_queue_file())
_default_schedule_queue_path = schedule_store.queue_path


def _resolve_publish_history_path() -> Path:
    resolver = getattr(cfg.social, "resolved_publish_history_file", None)
    configured = (
        resolver()
        if callable(resolver)
        else (cfg.social.resolved_screenshots_dir().parent / "publish_history.json")
    )
    if (
        getattr(cfg.social, "publish_history_file", None)
        == "./.runtime/publish_history.json"
        and schedule_store.queue_path.resolve() != _default_schedule_queue_path.resolve()
    ):
        return schedule_store.queue_path.parent / "publish_history.json"
    return configured


publish_history_file = _resolve_publish_history_path()
publish_history_store = PublishHistoryStore(publish_history_file)
_default_publish_history_store = publish_history_store


def _get_publish_history_store() -> PublishHistoryStore:
    """Return active history store, honoring monkeypatched store or cfg changes."""
    if publish_history_store is not _default_publish_history_store:
        return publish_history_store
    target_path = _resolve_publish_history_path()
    if target_path != publish_history_store.history_file:
        return PublishHistoryStore(target_path)
    return publish_history_store
_staged_history_meta: dict[str, dict[str, Any]] = {}
_MAX_STAGED_HISTORY_META = 256
adapters: dict[str, SocialPlatformAdapter] = {
    "instagram": InstagramWebAdapter(controller=controller, approvals=approvals),
}

mcp = MCPServer("social_browser")


def _get_adapter(platform: str) -> SocialPlatformAdapter:
    key = (platform or cfg.social.default_platform).lower().strip()
    adapter = adapters.get(key)
    if adapter is None:
        raise GuardError(f"Unsupported social platform: {platform!r}. Available: {sorted(adapters.keys())}")
    return adapter


def _json_reply(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _remember_staged_history_meta(token: str, meta: dict[str, Any]) -> None:
    if len(_staged_history_meta) >= _MAX_STAGED_HISTORY_META:
        oldest_key = next(iter(_staged_history_meta))
        _staged_history_meta.pop(oldest_key, None)
    _staged_history_meta[token] = dict(meta)


def _generate_local_schedule_preview(media_path: Path, out_dir: Path) -> Path:
    """Create a PNG thumbnail preview for an image, or copy non-image media as fallback."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    stem = f"schedule_preview_{ts}"
    try:
        from PIL import Image

        with Image.open(media_path) as img:
            thumb = img.copy()
            if thumb.mode not in ("RGB", "RGBA", "L"):
                thumb = thumb.convert("RGB")
            thumb.thumbnail((800, 800))
            out_path = out_dir / f"{stem}.png"
            thumb.save(out_path, format="PNG")
            return out_path
    except Exception:
        fallback_path = out_dir / f"{stem}{media_path.suffix}"
        shutil.copy2(media_path, fallback_path)
        return fallback_path


def _serialize_job(job: ScheduleJob) -> dict[str, Any]:
    """Serialize a ScheduleJob while masking any active single-use confirm_token."""
    data = job.model_dump(mode="json")
    if data.get("confirm_token"):
        data["confirm_token"] = "[REDACTED]"
    return data


def _derive_meta_dirs(target_path: Path, inbox_dir: Path) -> tuple[str | None, str | None]:
    """Return (subdir, grandchild) names for target_path relative to inbox_dir."""
    rel = target_path.resolve().relative_to(inbox_dir.resolve())
    parts = rel.parent.parts
    if not parts:
        return None, None
    if len(parts) == 1:
        return parts[0], None
    return parts[0], parts[1]


def _parse_stagger_start(raw: str, timezone_name: str) -> datetime:
    """Parse an ISO-8601 start timestamp, attaching timezone_name when naive."""
    text = raw.strip()
    normalized = f"{text[:-1]}+00:00" if text.endswith(("Z", "z")) else text
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(timezone_name))
    return dt


_DRY_RUN_TEMPLATE_VAR_KEYS: frozenset[str] = frozenset(
    {
        "year",
        "month_abbr",
        "day",
        "event_code",
        "day_num",
        "coser_handle",
        "extra_hashtags",
        "collaborator",
        "photo_tag_handle",
    }
)


def _normalize_explicit_handle(raw: str | None) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise GuardError("coser_handle must be a string.")
    cleaned = raw.strip().lstrip("@").strip()
    return cleaned if cleaned else None


def _parse_template_vars_input(raw: dict[str, Any] | str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GuardError(f"template_vars JSON string is invalid: {exc}") from exc
        if not isinstance(parsed, dict):
            raise GuardError("template_vars must be a dictionary.")
        return dict(parsed)
    if not isinstance(raw, dict):
        raise GuardError("template_vars must be a dictionary.")
    return dict(raw)


def _merge_saved_draft_meta(
    batch_meta: dict[str, Any],
    saved_overrides: dict[str, Any],
    explicit_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    merged = {**batch_meta, **saved_overrides}
    exp = explicit_overrides or {}
    if "schedule_at" in exp:
        merged.pop("schedule_start", None)
        merged.pop("schedule_interval_hours", None)
    elif "schedule_start" in exp or "schedule_interval_hours" in exp:
        merged.pop("schedule_at", None)
    elif "schedule_at" in saved_overrides:
        merged.pop("schedule_start", None)
        merged.pop("schedule_interval_hours", None)
    elif "schedule_start" in saved_overrides or "schedule_interval_hours" in saved_overrides:
        merged.pop("schedule_at", None)
    return merged


async def _run_optional_ig_search_for_drafts(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
) -> None:
    """Optionally query Top-5 IG accounts via existing CDP only for unresolved drafts."""
    cdp_checked = False
    cdp_ok = False
    stop_search = False
    adapter: SocialPlatformAdapter | None = None

    for batch, draft in pairs:
        if draft.get("coser_handle") or draft.get("known_handle_candidates"):
            continue
        query = str(batch.get("coser_search_query") or "").strip()
        if not query or stop_search:
            continue

        if not cdp_checked:
            cdp_checked = True
            cdp_ok = await controller.is_cdp_reachable()

        if not cdp_ok:
            draft["ig_search_status"] = "cdp_unreachable"
            draft["ig_candidates"] = []
            continue

        try:
            if adapter is None:
                adapter = _get_adapter(cfg.social.default_platform)
            ig_res = await adapter.search_accounts(query=query, limit=5)
        except Exception as exc:
            draft["ig_search_status"] = "error"
            draft["ig_search_error"] = str(exc)
            draft["ig_candidates"] = []
            stop_search = True
            continue

        ig_status = str(
            ig_res.get("search_status") or ig_res.get("status") or ""
        ).strip().lower()
        if ig_status in ("login_required", "human_verification_required"):
            draft["ig_search_status"] = ig_status
            draft["ig_candidates"] = []
            if "screenshot_path" in ig_res:
                draft["ig_search_screenshot_path"] = ig_res["screenshot_path"]
            stop_search = True
            continue

        candidates = [
            dict(c) for c in (ig_res.get("candidates") or [])[:5] if isinstance(c, dict)
        ]
        draft["ig_candidates"] = candidates
        draft["ig_search_status"] = ig_status or ("ok" if candidates else "no_results")
        if candidates:
            draft["needs_confirm"] = True
            draft["ready_to_stage"] = False
            if draft.get("status") == "ready":
                draft["status"] = "needs_confirm"


@mcp.tool()
async def browser_open(url: str) -> str:
    """Open an allowed HTTP(S) URL in the persistent Chrome browser."""
    try:
        res = await controller.navigate(url)
        return _json_reply({"status": "ok", **res})
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def browser_snapshot(max_nodes: int = 120) -> str:
    """Capture a compact interactive element list ([uid] role "label") for the active tab."""
    try:
        data = await controller.snapshot(max_nodes=max_nodes)
        lines = [
            f"URL: {data['url']}",
            f"Title: {data['title']}",
            f"Interactive elements ({data['element_count']}):",
            *data["elements"],
        ]
        return "\n".join(lines)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def browser_act(action: str, uid: str | None = None, text: str | None = None) -> str:
    """Interact with the page. action: click | type | scroll_down | scroll_up | press."""
    try:
        res = await controller.act(action=action, uid=uid, text=text)
        return _json_reply(res)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def browser_upload(file_paths: list[str], uid: str | None = None) -> str:
    """Upload validated media file(s) from media_inbox/ into a file input on the page."""
    try:
        res = await controller.upload_files(file_paths=file_paths, uid=uid)
        return _json_reply(res)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def browser_screenshot(
    analyze_prompt: str | None = None,
    local_image_path: str | None = None,
) -> str:
    """Take a browser screenshot (or inspect a local image in media_inbox/) optionally using local Gemma 4 E4B vision."""
    try:
        if local_image_path:
            validated = controller.media_guard.validate_media_paths([local_image_path])[0]
            result: dict[str, Any] = {"status": "ok", "image_path": str(validated)}
            if analyze_prompt:
                result["vision_analysis"] = await controller.analyze_image_with_llama(validated, analyze_prompt)
            return _json_reply(result)

        shot = await controller.screenshot(prefix="browser")
        result = {"status": "ok", **shot}
        if analyze_prompt:
            result["vision_analysis"] = await controller.analyze_image_with_llama(
                shot["screenshot_path"], analyze_prompt
            )
        return _json_reply(result)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_inspect_media(
    path: str | None = None,
    include_camera_exif: bool = True,
    include_draft_preview: bool = False,
    template_id: str | None = None,
    auto_search_ig: bool = False,
    schedule_start: str | None = None,
    schedule_interval_hours: float | None = None,
    include_already_posted: bool = False,
) -> str:
    """Inspect media_inbox/ offline (no Chrome): GPS-stripped EXIF, event calendar match, subdir/grandchild batches, publish_history dedup, and optional draft preview (auto_search_ig uses existing CDP)."""
    try:
        guard = MediaGuard(cfg)
        inbox_dir = guard.inbox_dir
        calendar_path = cfg.verification.resolved_events_calendar_path()
        known_handles_path = cfg.verification.resolved_known_handles_path()
        templates_dir = cfg.verification.resolved_templates_dir()
        tz = cfg.scheduler.default_timezone

        explicit_overrides: dict[str, Any] = {}
        if include_draft_preview:
            if (schedule_start is not None) != (schedule_interval_hours is not None):
                raise GuardError(
                    "schedule_start and schedule_interval_hours must be provided together."
                )
            if schedule_start is not None and schedule_interval_hours is not None:
                compute_staggered_schedule(
                    schedule_start, schedule_interval_hours, [], timezone_name=tz
                )
                explicit_overrides["schedule_start"] = schedule_start
                explicit_overrides["schedule_interval_hours"] = schedule_interval_hours
            if template_id is not None:
                load_template(template_id, templates_dir=templates_dir)
                explicit_overrides["template_id"] = template_id

        if path is not None:
            target = guard.validate_inbox_subpath(path)
            if target.is_file():
                exif_info = inspect_image_exif(
                    target,
                    calendar_path=calendar_path,
                    include_camera_exif=include_camera_exif,
                )
                try:
                    fp, _ = compute_batch_fingerprint([target])
                except OSError:
                    fp = ""
                history_entry = _get_publish_history_store().lookup_fingerprint(fp) if fp else None
                is_already_posted = bool(history_entry)
                reply: dict[str, Any] = {
                    "status": "ok",
                    "mode": "single_file",
                    "file": str(target),
                    "exif": exif_info,
                    "gps_stripped": True,
                    "fingerprint": fp or None,
                    "already_posted": is_already_posted,
                    "publish_history_entry": history_entry,
                }
                if is_already_posted and not include_already_posted:
                    reply["already_posted_skipped"] = 1
                if include_draft_preview:
                    drafts_dir = cfg.scheduler.resolved_queue_file().parent / "drafts"
                    subdir, grandchild = _derive_meta_dirs(target, inbox_dir)
                    batch_meta = load_batch_meta(
                        subdir,
                        grandchild,
                        inbox_dir,
                        templates_dir=templates_dir,
                        timezone_name=tz,
                    )
                    derived_id = (
                        f"{subdir}/{grandchild}"
                        if (subdir and grandchild)
                        else (subdir or target.stem)
                    )
                    saved_overrides = load_saved_draft_overrides(
                        derived_id,
                        drafts_dir,
                        templates_dir=templates_dir,
                        timezone_name=tz,
                    )
                    effective_meta = _merge_saved_draft_meta(
                        batch_meta, saved_overrides, explicit_overrides
                    )
                    query_meta = (
                        extract_coser_query(subdir)
                        if subdir
                        else {"coser_search_query": ""}
                    )
                    known_candidates = match_known_handles(
                        query_meta["coser_search_query"], known_handles_path
                    )
                    rel_file = target.resolve().relative_to(inbox_dir.resolve()).as_posix()
                    pseudo_batch: dict[str, Any] = {
                        "batch_id": derived_id,
                        "media_paths": [rel_file],
                        "coser_search_query": query_meta["coser_search_query"],
                        "known_handle_candidates": known_candidates,
                        "matched_event": exif_info.get("matched_event"),
                        "exif_summary": [exif_info],
                    }
                    draft = build_batch_draft(
                        batch=pseudo_batch,
                        batch_meta=effective_meta,
                        explicit_overrides=explicit_overrides or None,
                        known_handles_path=known_handles_path,
                        calendar_path=calendar_path,
                        templates_dir=templates_dir,
                        max_carousel_items=cfg.social.max_carousel_items,
                        include_camera_exif=include_camera_exif,
                        timezone_name=tz,
                        already_posted=is_already_posted,
                        fingerprint=fp or None,
                        publish_history_entry=history_entry,
                        force_redraft=include_already_posted,
                    )
                    draft.pop("confirm_token", None)
                    if auto_search_ig:
                        await _run_optional_ig_search_for_drafts([(pseudo_batch, draft)])
                    reply["draft_preview"] = draft
                return _json_reply(reply)
            target_arg: str | None = str(target)
        else:
            target_arg = None

        batch_data = discover_inbox_batches(
            inbox_dir=inbox_dir,
            target_path=target_arg,
            allowed_extensions=set(cfg.social.allowed_media_extensions),
            calendar_path=calendar_path,
            known_handles_path=known_handles_path,
            include_camera_exif=include_camera_exif,
            max_depth=cfg.social.max_inbox_depth,
            max_carousel_items=cfg.social.max_carousel_items,
            history_store=_get_publish_history_store(),
            include_already_posted=include_already_posted,
        )
        skipped_already_posted = batch_data.get("skipped_already_posted") or []
        if skipped_already_posted:
            batch_data["already_posted_skipped"] = len(skipped_already_posted)
        if include_draft_preview:
            drafts_dir = cfg.scheduler.resolved_queue_file().parent / "drafts"
            batches: list[dict[str, Any]] = list(batch_data.get("batches") or [])
            metas: list[dict[str, Any]] = []
            stagger_groups: dict[tuple[str, str], dict[str, float]] = {}

            for batch in batches:
                subdir_name = batch.get("subdir_name")
                grandchild_name = batch.get("grandchild_name")
                media_list = batch.get("media_paths") or []
                if media_list:
                    first_media = Path(str(media_list[0]))
                    media_abs = (
                        first_media if first_media.is_absolute() else (inbox_dir / first_media)
                    )
                    derived_sub, derived_gc = _derive_meta_dirs(media_abs, inbox_dir)
                    if not subdir_name or (grandchild_name is None and derived_gc is not None):
                        subdir_name, grandchild_name = derived_sub, derived_gc
                meta = load_batch_meta(
                    subdir_name,
                    grandchild_name,
                    inbox_dir,
                    templates_dir=templates_dir,
                    timezone_name=tz,
                )
                saved_overrides = load_saved_draft_overrides(
                    str(batch.get("batch_id") or ""),
                    drafts_dir,
                    templates_dir=templates_dir,
                    timezone_name=tz,
                )
                effective_meta = _merge_saved_draft_meta(
                    meta, saved_overrides, explicit_overrides
                )
                metas.append(effective_meta)
                eff_start = (
                    schedule_start
                    if schedule_start is not None
                    else effective_meta.get("schedule_start")
                )
                eff_interval = (
                    schedule_interval_hours
                    if schedule_interval_hours is not None
                    else effective_meta.get("schedule_interval_hours")
                )
                if eff_start is not None and eff_interval is not None:
                    group_key = (str(subdir_name or ""), str(eff_start))
                    stagger_groups.setdefault(group_key, {})[str(batch["batch_id"])] = float(
                        eff_interval
                    )

            stagger_map: dict[str, str] = {}
            for (_subdir, grp_start), grp_intervals in stagger_groups.items():
                ordered_ids = sorted(grp_intervals)
                curr_dt = _parse_stagger_start(grp_start, tz)
                for idx, bid in enumerate(ordered_ids):
                    if idx > 0:
                        curr_dt = curr_dt + timedelta(hours=grp_intervals[ordered_ids[idx - 1]])
                    stagger_map[bid] = curr_dt.isoformat()

            draft_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for batch, meta in zip(batches, metas):
                draft = build_batch_draft(
                    batch=batch,
                    batch_meta=meta,
                    explicit_overrides=explicit_overrides or None,
                    known_handles_path=known_handles_path,
                    calendar_path=calendar_path,
                    templates_dir=templates_dir,
                    stagger_schedule_at=stagger_map.get(str(batch["batch_id"])),
                    max_carousel_items=cfg.social.max_carousel_items,
                    include_camera_exif=include_camera_exif,
                    timezone_name=tz,
                    already_posted=bool(batch.get("already_posted")),
                    fingerprint=batch.get("fingerprint"),
                    publish_history_entry=batch.get("publish_history_entry"),
                    force_redraft=include_already_posted,
                )
                draft.pop("confirm_token", None)
                batch["draft_preview"] = draft
                draft_pairs.append((batch, draft))

            if auto_search_ig:
                await _run_optional_ig_search_for_drafts(draft_pairs)

        return _json_reply({"status": "ok", "mode": "inbox_batches", **batch_data})
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_read(
    target: str = "feed",
    limit: int = 5,
    platform: str = "instagram",
) -> str:
    """Read social media state. target: 'session', 'feed', '@username', 'search:<query>', 'inbox_search:<subdir>', or a post URL."""
    try:
        adapter = _get_adapter(platform)
        raw_target = target.strip()
        lower_target = raw_target.lower()
        if lower_target == "session":
            return _json_reply(await adapter.check_session())

        if lower_target.startswith("search:") or lower_target.startswith("inbox_search:"):
            clamped_limit = max(1, min(int(limit), 10))
            query_meta: dict[str, Any] | None = None
            if lower_target.startswith("inbox_search:"):
                subdir_arg = raw_target[len("inbox_search:") :].strip()
                subdir_path = MediaGuard(cfg).validate_inbox_subpath(subdir_arg)
                query_meta = extract_coser_query(subdir_path.name)
                query = str(query_meta["coser_search_query"]).strip()
            else:
                query = raw_target[len("search:") :].strip()

            if not query:
                empty_payload: dict[str, Any] = {
                    "platform": adapter.platform_name,
                    "target": raw_target,
                    "query": "",
                    "search_status": "empty_query",
                    "candidates": [],
                    "count": 0,
                }
                if query_meta is not None:
                    empty_payload["event_hint"] = query_meta.get("event_hint")
                    empty_payload["day_hint"] = query_meta.get("day_hint")
                return _json_reply(empty_payload)

            known_candidates = match_known_handles(
                query, cfg.verification.resolved_known_handles_path()
            )
            ig_res = await adapter.search_accounts(query=query, limit=clamped_limit)
            ig_status = str(
                ig_res.get("search_status") or ig_res.get("status") or ""
            ).strip().lower()
            if ig_status in ("login_required", "human_verification_required"):
                pause_payload: dict[str, Any] = {
                    "platform": adapter.platform_name,
                    "target": raw_target,
                    "query": query,
                    "status": ig_status,
                    "search_status": ig_status,
                    "candidates": [],
                    "count": 0,
                    "message": ig_res.get(
                        "message",
                        "Instagram authentication or manual verification is required before searching.",
                    ),
                }
                if "screenshot_path" in ig_res:
                    pause_payload["screenshot_path"] = ig_res["screenshot_path"]
                return _json_reply(pause_payload)

            merged: list[dict[str, Any]] = []
            seen_handles: set[str] = set()
            for cand in known_candidates:
                handle = str(cand.get("handle") or "").strip().lstrip("@")
                key = handle.lower()
                if handle and key not in seen_handles:
                    seen_handles.add(key)
                    item = dict(cand)
                    item["handle"] = handle
                    item["source"] = "known_handles"
                    merged.append(item)

            for cand in ig_res.get("candidates") or []:
                if not isinstance(cand, dict):
                    continue
                handle = str(cand.get("handle") or "").strip().lstrip("@")
                key = handle.lower()
                if handle and key not in seen_handles:
                    seen_handles.add(key)
                    item = dict(cand)
                    item["handle"] = handle
                    item.setdefault("source", "ig_search")
                    merged.append(item)

            merged = merged[:clamped_limit]
            final_status = "ok" if merged else (ig_status or "no_results")
            result_payload: dict[str, Any] = {
                "platform": adapter.platform_name,
                "target": raw_target,
                "query": query,
                "search_status": final_status,
                "candidates": merged,
                "count": len(merged),
            }
            if query_meta is not None:
                result_payload["event_hint"] = query_meta.get("event_hint")
                result_payload["day_hint"] = query_meta.get("day_hint")
            return _json_reply(result_payload)

        return _json_reply(await adapter.read_content(target=target, limit=limit))
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_stage_post(
    media_paths: list[str],
    caption: str = "",
    aspect_ratio: str | None = None,
    alt_text: str | None = None,
    location: str | None = None,
    platform: str = "instagram",
    hashtags: list[str] | None = None,
    hashtag_placement: str | None = None,
    mentions: list[str] | None = None,
    mention_mode: str | None = None,
    schedule_at: str | None = None,
    schedule_mode: str | None = None,
    template_id: str | None = None,
    template_vars: dict[str, Any] | None = None,
    coser_handle: str | None = None,
    collaborator: str | None = None,
    verify_before_stage: bool = True,
    photo_tag_handles: list[str] | None = None,
    photo_tag_scope: str | None = None,
    batch_id: str | None = None,
    dry_run: bool = False,
    force_redraft: bool = False,
    require_complete: bool = False,
) -> str:
    """Stage a post (or template_id) from media_inbox/ with coser_handle, tags, @mentions, collab, photo_tag_handles, verify, schedule_at, force_redraft, or dry_run=True (offline 0600 draft; require_complete=True blocks missing fields)."""
    if dry_run:
        try:
            if not media_paths:
                raise GuardError("media_paths must not be empty.")
            media_guard = MediaGuard(cfg)
            inbox_dir = media_guard.inbox_dir
            allowed_exts = {e.lower() for e in cfg.social.allowed_media_extensions}
            validated_paths: list[Path] = []
            for raw_path in media_paths:
                target = media_guard.validate_inbox_subpath(raw_path)
                if not target.exists() or not target.is_file():
                    raise GuardError(f"Media file not found inside media_inbox: {raw_path}")
                if target.suffix.lower() not in allowed_exts:
                    raise GuardError(
                        f"Unsupported media extension {target.suffix!r} for {raw_path}."
                    )
                validated_paths.append(target)

            try:
                fp, _ = compute_batch_fingerprint(validated_paths)
            except OSError:
                fp = ""
            history_entry = _get_publish_history_store().lookup_fingerprint(fp) if fp else None
            if history_entry and not force_redraft:
                return _json_reply(
                    {
                        "status": "already_posted",
                        "dry_run": True,
                        "already_posted": True,
                        "fingerprint": fp,
                        "publish_history_entry": history_entry,
                        "ready_to_stage": False,
                        "error": (
                            "Batch already posted/scheduled in publish_history; "
                            "pass force_redraft=True to re-stage."
                        ),
                    }
                )

            subdir, grandchild = _derive_meta_dirs(validated_paths[0], inbox_dir)
            tz = cfg.scheduler.default_timezone
            templates_dir = cfg.verification.resolved_templates_dir()
            calendar_path = cfg.verification.resolved_events_calendar_path()
            known_handles_path = cfg.verification.resolved_known_handles_path()

            batch_meta = load_batch_meta(
                subdir,
                grandchild,
                inbox_dir,
                templates_dir=templates_dir,
                timezone_name=tz,
            )

            dry_run_warnings: list[str] = []
            if hashtag_placement is not None and hashtag_placement not in {"block", "inline"}:
                raise GuardError(
                    f"Invalid hashtag_placement {hashtag_placement!r}; expected 'block' or 'inline'."
                )
            if mention_mode is not None and mention_mode not in {"typeahead", "plain"}:
                raise GuardError(
                    f"Invalid mention_mode {mention_mode!r}; expected 'typeahead' or 'plain'."
                )
            if caption and len(caption) > MAX_CAPTION_LENGTH:
                raise GuardError(
                    f"Caption length ({len(caption)}) exceeds maximum allowed ({MAX_CAPTION_LENGTH})."
                )

            explicit_overrides: dict[str, Any] = {}
            parsed_template_vars = _parse_template_vars_input(template_vars)
            if parsed_template_vars is not None:
                unknown_vars = sorted(
                    str(k)
                    for k in parsed_template_vars
                    if not isinstance(k, str) or k not in _DRY_RUN_TEMPLATE_VAR_KEYS
                )
                if unknown_vars:
                    raise GuardError(
                        f"Unknown template_vars keys in dry_run: {unknown_vars}"
                    )
                for key in _DRY_RUN_TEMPLATE_VAR_KEYS:
                    if key in parsed_template_vars:
                        explicit_overrides[key] = parsed_template_vars[key]

            if "coser_handle" in explicit_overrides and explicit_overrides["coser_handle"] is not None:
                norm_tv_coser = _normalize_explicit_handle(explicit_overrides["coser_handle"])
                if norm_tv_coser is None:
                    explicit_overrides.pop("coser_handle", None)
                else:
                    explicit_overrides["coser_handle"] = norm_tv_coser

            norm_top_coser = _normalize_explicit_handle(coser_handle)
            if norm_top_coser is not None:
                existing_tv_coser = explicit_overrides.get("coser_handle")
                if (
                    existing_tv_coser is not None
                    and str(existing_tv_coser).lower() != norm_top_coser.lower()
                ):
                    raise GuardError(
                        f"Conflicting coser_handle values: top-level {norm_top_coser!r} "
                        f"vs template_vars {existing_tv_coser!r}."
                    )
                explicit_overrides["coser_handle"] = norm_top_coser

            if template_id is not None:
                explicit_overrides["template_id"] = template_id
            if aspect_ratio is not None:
                explicit_overrides["aspect_ratio"] = aspect_ratio
            if schedule_mode is not None:
                explicit_overrides["schedule_mode"] = schedule_mode
            if schedule_at is not None:
                explicit_overrides["schedule_at"] = schedule_at
            if photo_tag_scope is not None:
                explicit_overrides["photo_tag_scope"] = photo_tag_scope
            if collaborator is not None:
                explicit_overrides["collaborator"] = collaborator
            if photo_tag_handles is not None:
                norm_tags: list[str] = []
                seen_tags: set[str] = set()
                for raw_tag in photo_tag_handles:
                    norm_tag = validate_and_normalize_mention(raw_tag).lstrip("@")
                    tkey = norm_tag.lower()
                    if tkey not in seen_tags:
                        seen_tags.add(tkey)
                        norm_tags.append(norm_tag)
                if len(norm_tags) > cfg.social.max_photo_tags:
                    raise GuardError(
                        f"Too many photo_tag_handles ({len(norm_tags)}); "
                        f"maximum allowed is {cfg.social.max_photo_tags}."
                    )
                if len(norm_tags) > 1:
                    dry_run_warnings.append(
                        f"dry_run uses only the first photo_tag_handle ({norm_tags[0]!r}) in draft "
                        f"caption/meta; ignored extra handle(s): {norm_tags[1:]!r}."
                    )
                explicit_overrides["photo_tag_handle"] = norm_tags[0] if norm_tags else ""
            if hashtags is not None and "extra_hashtags" not in explicit_overrides:
                explicit_overrides["extra_hashtags"] = list(hashtags)

            live_only_ignored: list[str] = []
            if caption:
                live_only_ignored.append("caption")
            if mentions is not None:
                live_only_ignored.append("mentions")
            if alt_text is not None:
                live_only_ignored.append("alt_text")
            if location is not None:
                live_only_ignored.append("location")
            if live_only_ignored:
                dry_run_warnings.append(
                    "dry_run builds from template draft; live-only parameter(s) not applied: "
                    + ", ".join(live_only_ignored)
                    + "."
                )

            derived_batch_id = (
                f"{subdir}/{grandchild}"
                if (subdir and grandchild)
                else (subdir or validated_paths[0].stem)
            )
            eff_batch_id = (
                batch_id if (batch_id is not None and batch_id != "") else derived_batch_id
            )
            drafts_dir = cfg.scheduler.resolved_queue_file().parent / "drafts"
            saved_overrides = load_saved_draft_overrides(
                eff_batch_id,
                drafts_dir,
                templates_dir=templates_dir,
                timezone_name=tz,
            )
            effective_meta = _merge_saved_draft_meta(
                batch_meta, saved_overrides, explicit_overrides
            )
            query_meta = (
                extract_coser_query(subdir) if subdir else {"coser_search_query": ""}
            )
            known_candidates = match_known_handles(
                query_meta["coser_search_query"], known_handles_path
            )
            resolved_media_paths = [str(p) for p in validated_paths]
            batch_ctx: dict[str, Any] = {
                "batch_id": eff_batch_id,
                "media_paths": resolved_media_paths,
                "coser_search_query": query_meta["coser_search_query"],
                "known_handle_candidates": known_candidates,
            }

            draft = build_batch_draft(
                batch=batch_ctx,
                media_paths=resolved_media_paths,
                batch_id=eff_batch_id,
                batch_meta=effective_meta,
                explicit_overrides=explicit_overrides or None,
                known_handles_path=known_handles_path,
                calendar_path=calendar_path,
                templates_dir=templates_dir,
                max_carousel_items=cfg.social.max_carousel_items,
                include_camera_exif=True,
                timezone_name=tz,
                already_posted=bool(history_entry),
                fingerprint=fp or None,
                publish_history_entry=history_entry,
                force_redraft=force_redraft,
            )
            draft.pop("confirm_token", None)
            if dry_run_warnings:
                draft["warnings"].extend(dry_run_warnings)

            if draft["status"] == "invalid" or draft["exceeds_carousel_limit"]:
                err_msg = (
                    "; ".join(draft["validation_errors"])
                    if draft["validation_errors"]
                    else (
                        f"Batch has {draft['media_count']} media items, exceeding "
                        f"carousel limit of {cfg.social.max_carousel_items}."
                    )
                )
                return _json_reply(
                    {
                        "status": "error",
                        "dry_run": True,
                        "error": err_msg,
                        "validation_errors": draft["validation_errors"],
                        "exceeds_carousel_limit": draft["exceeds_carousel_limit"],
                        "ready_to_stage": False,
                    }
                )

            if require_complete and draft["missing_fields"]:
                return _json_reply(
                    {
                        "status": "needs_input",
                        "dry_run": True,
                        "draft_saved": False,
                        "batch_id": draft["batch_id"],
                        "draft_status": draft["status"],
                        "ready_to_stage": False,
                        "needs_confirm": draft["needs_confirm"],
                        "missing_fields": draft["missing_fields"],
                        "required_prompts": draft["required_prompts"],
                        "warnings": draft["warnings"],
                        "suggested_coser_handle": draft["suggested_coser_handle"],
                        "draft": draft,
                    }
                )

            saved = save_draft_bundle(draft, drafts_dir)
            return _json_reply(
                {
                    "status": "draft_saved",
                    "dry_run": True,
                    "draft_saved": True,
                    "batch_id": draft["batch_id"],
                    "draft_status": draft["status"],
                    "ready_to_stage": draft["ready_to_stage"],
                    "needs_confirm": draft["needs_confirm"],
                    "missing_fields": draft["missing_fields"],
                    "required_prompts": draft["required_prompts"],
                    "warnings": draft["warnings"],
                    "suggested_coser_handle": draft["suggested_coser_handle"],
                    "draft_files": saved,
                    "draft": draft,
                }
            )
        except Exception as exc:
            return _json_reply({"status": "error", "dry_run": True, "error": str(exc)})

    try:
        adapter = _get_adapter(platform)

        rendered: TemplateRenderResult | None = None
        eff_caption = caption
        eff_hashtags = hashtags
        eff_collaborator = collaborator
        eff_schedule_mode = schedule_mode if schedule_mode is not None else "local_queue"
        eff_aspect_ratio = aspect_ratio if aspect_ratio is not None else "original"
        eff_mention_mode = mention_mode if mention_mode is not None else "typeahead"
        eff_hashtag_placement = hashtag_placement if hashtag_placement is not None else "block"

        if template_id is not None:
            eff_template_vars = _parse_template_vars_input(template_vars) or {}
            if (
                "coser_handle" in eff_template_vars
                and eff_template_vars["coser_handle"] is not None
            ):
                norm_tv_coser = _normalize_explicit_handle(eff_template_vars["coser_handle"])
                if norm_tv_coser is not None:
                    eff_template_vars["coser_handle"] = norm_tv_coser
                else:
                    eff_template_vars.pop("coser_handle", None)
            norm_top_coser = _normalize_explicit_handle(coser_handle)
            if norm_top_coser is not None:
                existing_tv_coser = eff_template_vars.get("coser_handle")
                if (
                    existing_tv_coser is not None
                    and str(existing_tv_coser).lower() != norm_top_coser.lower()
                ):
                    raise GuardError(
                        f"Conflicting coser_handle values: top-level {norm_top_coser!r} "
                        f"vs template_vars {existing_tv_coser!r}."
                    )
                eff_template_vars["coser_handle"] = norm_top_coser
            rendered = render_template(
                template_id=template_id,
                template_vars=eff_template_vars,
                templates_dir=cfg.verification.resolved_templates_dir(),
                extra_hashtags=hashtags,
            )
            eff_caption = rendered.caption
            eff_hashtags = None
            eff_collaborator = collaborator if collaborator is not None else rendered.collaborator
            eff_aspect_ratio = (
                aspect_ratio if aspect_ratio is not None else rendered.aspect_ratio
            )
            eff_mention_mode = (
                mention_mode if mention_mode is not None else rendered.mention_mode
            )
            eff_hashtag_placement = (
                hashtag_placement
                if hashtag_placement is not None
                else rendered.hashtag_placement
            )

        norm_collaborator: str | None = None
        if eff_collaborator is not None and eff_collaborator != "":
            norm_collaborator = validate_and_normalize_mention(eff_collaborator).lstrip("@")

        eff_photo_tag_handles: list[str] = []
        raw_photo_tags: list[str]
        if photo_tag_handles is not None:
            raw_photo_tags = list(photo_tag_handles)
        elif rendered is not None and rendered.photo_tag_handle:
            raw_photo_tags = [rendered.photo_tag_handle]
        else:
            raw_photo_tags = []

        seen_photo_tags: set[str] = set()
        for raw_tag in raw_photo_tags:
            norm_tag = validate_and_normalize_mention(raw_tag).lstrip("@")
            key = norm_tag.lower()
            if key not in seen_photo_tags:
                seen_photo_tags.add(key)
                eff_photo_tag_handles.append(norm_tag)

        if len(eff_photo_tag_handles) > cfg.social.max_photo_tags:
            raise GuardError(
                f"Too many photo_tag_handles ({len(eff_photo_tag_handles)}); "
                f"maximum allowed is {cfg.social.max_photo_tags}."
            )

        eff_photo_tag_scope = photo_tag_scope or cfg.social.default_photo_tag_scope
        if eff_photo_tag_scope not in {"first", "all"}:
            raise GuardError(
                f"Invalid photo_tag_scope {eff_photo_tag_scope!r}; expected 'first' or 'all'."
            )

        if eff_mention_mode not in {"typeahead", "plain"}:
            raise GuardError(
                f"Invalid mention_mode {eff_mention_mode!r}; expected 'typeahead' or 'plain'."
            )

        built = build_caption(
            caption=eff_caption,
            hashtags=eff_hashtags,
            hashtag_placement=eff_hashtag_placement,
            mentions=mentions,
        )
        validated_files = controller.media_guard.validate_media_paths(media_paths)
        try:
            fp, file_hashes = compute_batch_fingerprint(validated_files)
        except OSError:
            fp, file_hashes = "", []
        history_entry = _get_publish_history_store().lookup_fingerprint(fp) if fp else None
        if history_entry and not force_redraft:
            return _json_reply(
                {
                    "status": "already_posted",
                    "already_posted": True,
                    "fingerprint": fp,
                    "publish_history_entry": history_entry,
                    "ready_to_stage": False,
                    "error": (
                        "Batch already posted/scheduled in publish_history; "
                        "pass force_redraft=True to re-stage."
                    ),
                }
            )

        parsed_dt = None
        if schedule_at is not None and eff_schedule_mode == "local_queue":
            parsed_dt = parse_schedule_time(
                schedule_at,
                default_timezone=cfg.scheduler.default_timezone,
                mode="local_queue",
            )

        verification_report: VerificationReport | None = None
        if verify_before_stage:
            handles_to_verify: list[str] = []
            seen_handles: set[str] = set()
            raw_candidates = list(built.mentions) + (
                [f"@{norm_collaborator}"] if norm_collaborator else []
            )
            for raw_handle in raw_candidates:
                key = raw_handle.lstrip("@").strip().lower()
                if key and key not in seen_handles:
                    seen_handles.add(key)
                    handles_to_verify.append(raw_handle)

            has_event_meta = rendered is not None and bool(rendered.event_code)
            verification_report = await run_pre_stage_verification(
                event_code=rendered.event_code if has_event_meta else None,
                day_num=rendered.day_num if has_event_meta else None,
                event_date=rendered.event_date if has_event_meta else None,
                hashtags=built.hashtags,
                media_paths=validated_files,
                handles=handles_to_verify,
                reader=adapter,
                events_calendar_path=(
                    cfg.verification.resolved_events_calendar_path() if has_event_meta else None
                ),
                known_handles_path=cfg.verification.resolved_known_handles_path(),
                exif_max_day_diff=cfg.verification.exif_max_day_diff,
                handle_check_timeout_sec=cfg.verification.handle_check_timeout_sec,
                strict_verify=cfg.verification.strict_verify,
                photo_tag_handles=eff_photo_tag_handles or None,
            )
            if verification_report.auth_required:
                return _json_reply(
                    verification_report.auth_payload
                    or {
                        "platform": adapter.platform_name,
                        "status": "login_required",
                        "verification_report": verification_report.to_dict(),
                        "message": "Authentication required before staging.",
                    }
                )

        report_dict = verification_report.to_dict() if verification_report else None

        if schedule_at is not None and eff_schedule_mode == "local_queue":
            assert parsed_dt is not None
            preview_path = _generate_local_schedule_preview(
                validated_files[0], cfg.social.resolved_screenshots_dir()
            )
            create_kwargs: dict[str, Any] = {
                "media_paths": [str(p) for p in validated_files],
                "caption": built.caption,
                "schedule_at": parsed_dt.isoformat(),
                "platform": adapter.platform_name,
                "aspect_ratio": eff_aspect_ratio,
                "alt_text": alt_text,
                "location": location,
                "hashtags": built.hashtags,
                "mentions": built.mentions,
                "mention_mode": eff_mention_mode,
                "schedule_mode": "local_queue",
                "preview_screenshot_path": str(preview_path),
                "max_retries": cfg.scheduler.max_retries,
                "collaborator": norm_collaborator,
                "verification_summary": (
                    verification_report.summary() if verification_report else None
                ),
            }
            extra_job_fields_supported = False
            try:
                store_sig = inspect.signature(schedule_store.create_pending_job)
                if "photo_tag_handles" in store_sig.parameters:
                    create_kwargs["photo_tag_handles"] = eff_photo_tag_handles
                    create_kwargs["photo_tag_scope"] = eff_photo_tag_scope
                    create_kwargs["batch_id"] = batch_id
                    extra_job_fields_supported = True
            except (TypeError, ValueError):
                pass

            job = schedule_store.create_pending_job(**create_kwargs)
            if (
                not extra_job_fields_supported
                and (eff_photo_tag_handles or eff_photo_tag_scope != "first" or batch_id is not None)
                and hasattr(schedule_store, "_locked")
            ):
                with schedule_store._locked():
                    jobs = schedule_store._load_jobs_unlocked()
                    for stored_job in jobs:
                        if stored_job.job_id == job.job_id:
                            stored_job.photo_tag_handles = list(eff_photo_tag_handles)
                            stored_job.photo_tag_scope = eff_photo_tag_scope
                            stored_job.batch_id = batch_id
                            job = stored_job.model_copy(deep=True)
                            break
                    schedule_store._save_jobs_unlocked(jobs)

            reply: dict[str, Any] = {
                "platform": job.platform,
                "status": "staged_pending_confirmation",
                "schedule_mode": "local_queue",
                "job_id": job.job_id,
                "confirm_token": job.confirm_token,
                "schedule_at": job.schedule_at,
                "media_files": job.media_paths,
                "caption_preview": job.caption,
                "hashtags": job.hashtags,
                "mentions": job.mentions,
                "photo_tag_handles": job.photo_tag_handles,
                "photo_tag_scope": job.photo_tag_scope,
                "screenshot_path": str(preview_path),
                "verification_report": report_dict,
                "message": (
                    f"Local scheduled post staged for {job.schedule_at} (job {job.job_id}). "
                    "Show the caption and preview screenshot to the user, and call "
                    "social_publish_staged(confirm_token) only after explicit approval."
                ),
            }
            if norm_collaborator is not None:
                reply["collaborator"] = norm_collaborator
            if job.batch_id is not None:
                reply["batch_id"] = job.batch_id
            return _json_reply(reply)

        stage_kwargs: dict[str, Any] = {
            "media_paths": media_paths,
            "caption": eff_caption,
            "aspect_ratio": eff_aspect_ratio,
            "alt_text": alt_text,
            "location": location,
            "hashtags": eff_hashtags,
            "hashtag_placement": eff_hashtag_placement,
            "mentions": mentions,
            "mention_mode": eff_mention_mode,
            "schedule_at": schedule_at,
            "schedule_mode": eff_schedule_mode,
        }
        try:
            sig = inspect.signature(adapter.stage_post)
            accepts_var_kw = any(
                param.kind == inspect.Parameter.VAR_KEYWORD
                for param in sig.parameters.values()
            )
            if norm_collaborator is not None and (
                accepts_var_kw or "collaborator" in sig.parameters
            ):
                stage_kwargs["collaborator"] = norm_collaborator
            if accepts_var_kw or "photo_tag_handles" in sig.parameters:
                stage_kwargs["photo_tag_handles"] = eff_photo_tag_handles
            if accepts_var_kw or "photo_tag_scope" in sig.parameters:
                stage_kwargs["photo_tag_scope"] = eff_photo_tag_scope
        except (TypeError, ValueError):
            pass

        res = await adapter.stage_post(**stage_kwargs)
        if isinstance(res, dict):
            res["verification_report"] = report_dict
            if norm_collaborator is not None and "collaborator" not in res:
                res["collaborator"] = norm_collaborator
            if batch_id is not None and "batch_id" not in res:
                res["batch_id"] = batch_id
            token = res.get("confirm_token")
            if isinstance(token, str) and token and fp:
                _remember_staged_history_meta(
                    token,
                    {
                        "fingerprint": fp,
                        "file_hashes": file_hashes,
                        "batch_id": batch_id if batch_id is not None else res.get("batch_id"),
                        "account": norm_collaborator,
                        "platform": adapter.platform_name,
                        "schedule_mode": eff_schedule_mode,
                        "schedule_at": schedule_at,
                    },
                )
        return _json_reply(res)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_publish_staged(
    confirm_token: str,
    platform: str = "instagram",
) -> str:
    """Confirm and publish or schedule a previously staged post using confirm_token after user approval."""
    try:
        if confirm_token.startswith("sch_") or schedule_store.has_token(confirm_token):
            job = schedule_store.approve_by_token(confirm_token)
            return _json_reply(
                {
                    "platform": job.platform,
                    "status": "scheduled",
                    "schedule_mode": "local_queue",
                    "job_id": job.job_id,
                    "schedule_at": job.schedule_at,
                    "media_files": job.media_paths,
                    "caption_preview": job.caption,
                    "message": (
                        f"Scheduled post {job.job_id} approved for {job.schedule_at}. "
                        "The background scheduler worker will publish it at the scheduled time."
                    ),
                }
            )

        adapter = _get_adapter(platform)
        meta = _staged_history_meta.pop(confirm_token, None)
        res = await adapter.publish_staged(confirm_token=confirm_token)
        if isinstance(res, dict):
            res_status = str(res.get("status") or "").strip().lower()
            eff_mode = str(
                res.get("schedule_mode")
                or (meta.get("schedule_mode") if meta else "")
                or ""
            ).strip().lower()
            ledger_status: str | None = None
            if res_status == "published":
                ledger_status = "PUBLISHED"
            elif res_status == "scheduled" and eff_mode == "ig_native":
                ledger_status = "SCHEDULED"

            if ledger_status is not None:
                fp = str(meta.get("fingerprint") or "") if meta else ""
                file_hashes = list(meta.get("file_hashes") or []) if meta else []
                if not fp:
                    fallback_media = res.get("media_files") or []
                    if isinstance(fallback_media, list) and fallback_media:
                        try:
                            fp, file_hashes = compute_batch_fingerprint(fallback_media)
                        except OSError:
                            fp, file_hashes = "", []
                if fp:
                    try:
                        _get_publish_history_store().record_publish(
                            fingerprint=fp,
                            file_hashes=file_hashes,
                            batch_id=(
                                meta.get("batch_id") if meta else res.get("batch_id")
                            ),
                            account=(
                                meta.get("account") if meta else res.get("collaborator")
                            ),
                            platform=str(
                                (meta.get("platform") if meta else None)
                                or res.get("platform")
                                or adapter.platform_name
                            ),
                            status=ledger_status,
                            schedule_mode=(
                                (meta.get("schedule_mode") if meta else None)
                                or res.get("schedule_mode")
                            ),
                            schedule_at=(
                                (meta.get("schedule_at") if meta else None)
                                or res.get("schedule_at")
                            ),
                        )
                        res["publish_history_recorded"] = True
                    except Exception as exc:
                        logger.warning(
                            "Failed to record publish_history after %s: %s",
                            res_status,
                            exc,
                        )
                        res["publish_history_recorded"] = False
                        res["publish_history_warning"] = str(exc)
        return _json_reply(res)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_schedule_manage(
    action: str = "list",
    job_id: str | None = None,
) -> str:
    """Manage local scheduled posts. action: 'list' | 'status' | 'cancel' | 'retry'; pass job_id for status, cancel, or retry."""
    try:
        act = (action or "").strip().lower()
        if act == "list":
            jobs = schedule_store.list_jobs()
            return _json_reply(
                {
                    "status": "ok",
                    "count": len(jobs),
                    "jobs": [_serialize_job(j) for j in jobs],
                }
            )

        if act == "status":
            if job_id:
                job = schedule_store.get_job(job_id)
                if job is None:
                    raise GuardError(f"Unknown job_id: {job_id}")
                return _json_reply({"status": "ok", "job": _serialize_job(job)})

            jobs = schedule_store.list_jobs()
            counts: dict[str, int] = {status.value: 0 for status in JobStatus}
            for job in jobs:
                counts[job.status.value] = counts.get(job.status.value, 0) + 1
            return _json_reply(
                {
                    "status": "ok",
                    "count": len(jobs),
                    "counts": counts,
                    "jobs": [_serialize_job(j) for j in jobs],
                }
            )

        if act == "cancel":
            if not job_id:
                raise GuardError("job_id is required for action='cancel'.")
            job = schedule_store.cancel_job(job_id)
            return _json_reply(
                {
                    "status": "cancelled",
                    "job_id": job.job_id,
                    "job": _serialize_job(job),
                    "message": f"Scheduled job {job.job_id} has been cancelled.",
                }
            )

        if act == "retry":
            if not job_id:
                raise GuardError("job_id is required for action='retry'.")
            job = schedule_store.retry_job(job_id)
            return _json_reply(
                {
                    "status": "scheduled",
                    "job_id": job.job_id,
                    "job": _serialize_job(job),
                    "message": f"Scheduled job {job.job_id} reset to SCHEDULED for retry.",
                }
            )

        raise GuardError(
            f"Unsupported schedule action {action!r}; expected 'list', 'status', 'cancel', or 'retry'."
        )
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
