"""Compact 9-tool MCP server for persistent Chrome CDP and Instagram automation.

Designed specifically for lightweight 4B models (e.g., Gemma 4 E4B) so tool schemas
stay concise, deterministic, and protected by human-in-the-loop guardrails.
"""

from __future__ import annotations

from datetime import datetime, timezone
import inspect
import json
from pathlib import Path
import shutil
from typing import Any

from mcp.server.mcpserver import MCPServer

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, PublishApprovalStore
from src.config import load_config
from src.platforms.base import SocialPlatformAdapter
from src.platforms.instagram import InstagramWebAdapter
from src.scheduler.models import JobStatus, ScheduleJob, parse_schedule_time
from src.scheduler.store import ScheduleStore
from src.social.caption_builder import build_caption, validate_and_normalize_mention
from src.social.template_engine import TemplateRenderResult, render_template
from src.social.verifier import VerificationReport, run_pre_stage_verification

cfg = load_config()
controller = ChromeCDPController(cfg)
approvals = PublishApprovalStore(ttl_seconds=900)
schedule_store = ScheduleStore(cfg.scheduler.resolved_queue_file())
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
async def social_read(
    target: str = "feed",
    limit: int = 5,
    platform: str = "instagram",
) -> str:
    """Read social media state. target: 'session' (check login), 'feed', '@username', or a full post URL."""
    try:
        adapter = _get_adapter(platform)
        if target.strip().lower() == "session":
            return _json_reply(await adapter.check_session())
        return _json_reply(await adapter.read_content(target=target, limit=limit))
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_stage_post(
    media_paths: list[str],
    caption: str = "",
    aspect_ratio: str = "original",
    alt_text: str | None = None,
    location: str | None = None,
    platform: str = "instagram",
    hashtags: list[str] | None = None,
    hashtag_placement: str = "block",
    mentions: list[str] | None = None,
    mention_mode: str = "typeahead",
    schedule_at: str | None = None,
    schedule_mode: str = "local_queue",
    template_id: str | None = None,
    template_vars: dict[str, Any] | None = None,
    collaborator: str | None = None,
    verify_before_stage: bool = True,
) -> str:
    """Stage a post (or template_id) with media_inbox/ files, hashtags, @mentions, optional collaborator, pre-stage verify, and schedule_at. Returns verification_report, screenshot, and confirm_token."""
    try:
        adapter = _get_adapter(platform)

        rendered: TemplateRenderResult | None = None
        eff_caption = caption
        eff_hashtags = hashtags
        eff_collaborator = collaborator
        eff_aspect_ratio = aspect_ratio
        eff_mention_mode = mention_mode
        eff_hashtag_placement = hashtag_placement

        if template_id is not None:
            rendered = render_template(
                template_id=template_id,
                template_vars=template_vars,
                templates_dir=cfg.verification.resolved_templates_dir(),
                extra_hashtags=hashtags,
            )
            eff_caption = rendered.caption
            eff_hashtags = None
            eff_collaborator = collaborator if collaborator is not None else rendered.collaborator
            eff_aspect_ratio = (
                aspect_ratio if aspect_ratio != "original" else rendered.aspect_ratio
            )
            eff_mention_mode = (
                mention_mode if mention_mode != "typeahead" else rendered.mention_mode
            )
            eff_hashtag_placement = (
                hashtag_placement
                if hashtag_placement != "block"
                else rendered.hashtag_placement
            )

        norm_collaborator: str | None = None
        if eff_collaborator is not None:
            norm_collaborator = validate_and_normalize_mention(eff_collaborator).lstrip("@")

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

        parsed_dt = None
        if schedule_at is not None and schedule_mode == "local_queue":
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

        if schedule_at is not None and schedule_mode == "local_queue":
            assert parsed_dt is not None
            preview_path = _generate_local_schedule_preview(
                validated_files[0], cfg.social.resolved_screenshots_dir()
            )
            job = schedule_store.create_pending_job(
                media_paths=[str(p) for p in validated_files],
                caption=built.caption,
                schedule_at=parsed_dt.isoformat(),
                platform=adapter.platform_name,
                aspect_ratio=eff_aspect_ratio,
                alt_text=alt_text,
                location=location,
                hashtags=built.hashtags,
                mentions=built.mentions,
                mention_mode=eff_mention_mode,  # type: ignore[arg-type]
                schedule_mode="local_queue",
                preview_screenshot_path=str(preview_path),
                max_retries=cfg.scheduler.max_retries,
                collaborator=norm_collaborator,
                verification_summary=(
                    verification_report.summary() if verification_report else None
                ),
            )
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
            "schedule_mode": schedule_mode,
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
        except (TypeError, ValueError):
            pass

        res = await adapter.stage_post(**stage_kwargs)
        if isinstance(res, dict):
            res["verification_report"] = report_dict
            if norm_collaborator is not None and "collaborator" not in res:
                res["collaborator"] = norm_collaborator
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
        res = await adapter.publish_staged(confirm_token=confirm_token)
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
