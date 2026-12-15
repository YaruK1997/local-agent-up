"""Compact 8-tool MCP server for persistent Chrome CDP and Instagram automation.

Designed specifically for lightweight 4B models (e.g., Gemma 4 E4B) so tool schemas
stay concise, deterministic, and protected by human-in-the-loop guardrails.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from src.browser.cdp_controller import ChromeCDPController
from src.browser.guards import GuardError, PublishApprovalStore
from src.config import load_config
from src.platforms.base import SocialPlatformAdapter
from src.platforms.instagram import InstagramWebAdapter

cfg = load_config()
controller = ChromeCDPController(cfg)
approvals = PublishApprovalStore(ttl_seconds=900)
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
    caption: str,
    aspect_ratio: str = "original",
    alt_text: str | None = None,
    location: str | None = None,
    platform: str = "instagram",
) -> str:
    """Upload media from media_inbox/, set aspect_ratio (original|1:1|4:5|16:9), fill caption, and STOP before Share to return preview screenshot + confirm_token."""
    try:
        adapter = _get_adapter(platform)
        res = await adapter.stage_post(
            media_paths=media_paths,
            caption=caption,
            aspect_ratio=aspect_ratio,
            alt_text=alt_text,
            location=location,
        )
        return _json_reply(res)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


@mcp.tool()
async def social_publish_staged(
    confirm_token: str,
    platform: str = "instagram",
) -> str:
    """Click the final Share/Publish button for a previously staged post using confirm_token after user confirmation."""
    try:
        adapter = _get_adapter(platform)
        res = await adapter.publish_staged(confirm_token=confirm_token)
        return _json_reply(res)
    except Exception as exc:
        return _json_reply({"status": "error", "error": str(exc)})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
