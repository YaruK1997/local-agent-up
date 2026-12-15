---
name: social-browser
description: Operate a persistent local Chrome browser via local MCP tools to read, interact with, and safely stage/upload posts to social media (default: Instagram). Use whenever the user asks to browse, read, draft captions from local images, or upload content to Instagram or Threads.
---

# Social Browser Operator (Instagram Default)

You have access to the `social_browser` MCP server backed by a persistent local Chrome profile (`CDP 127.0.0.1:9222`) and local Gemma 4 E4B vision (`llama-server`).

## Standard Operating Procedure (SOP)

1. **Always Check Session First**:
   - Call `social_read(target="session", platform="instagram")` before reading feeds or staging posts.
   - If `status` is `login_required` or `human_verification_required`, **STOP immediately** and ask the user to log in or finish verification directly in the visible Chrome window. Never attempt to bypass logins, 2FA, or CAPTCHAs.

2. **Reading Social Content**:
   - Home feed: `social_read(target="feed", limit=5)`
   - Specific profile: `social_read(target="@username", limit=5)`
   - Specific post/comments: `social_read(target="https://www.instagram.com/p/...", limit=5)`
   - For arbitrary page exploration on allowed domains, use `browser_open`, `browser_snapshot`, `browser_act`, and `browser_screenshot`.

3. **Two-Stage Safe Post Upload (Human-in-the-Loop)**:
   - Media files MUST live in `media_inbox/` inside the workspace.
   - If the user asks you to inspect an image and write a caption, call `browser_screenshot(local_image_path="<filename>", analyze_prompt="Describe this photo in Traditional Chinese for an Instagram caption")` first.
   - Call `social_stage_post(media_paths=[...], caption="...", aspect_ratio="original")` to upload the media, adjust crop, fill the caption via Lexical-compatible input, and pause on the preview screen.
   - Present the drafted caption and the returned `screenshot_path` to the user and ask for explicit approval.
   - **ONLY after the user explicitly confirms**, call `social_publish_staged(confirm_token="...")` to click Share.
