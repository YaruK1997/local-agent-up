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

3. **Two-Stage Safe Post Upload & Scheduling (Human-in-the-Loop)**:
   - Media files MUST live in `media_inbox/` inside the workspace (or `~/.local-agent-up/media_inbox/` globally).
   - If the user asks you to inspect an image and write a caption, call `browser_screenshot(local_image_path="<filename>", analyze_prompt="Describe this photo in Traditional Chinese for an Instagram caption")` first.
   - Call `social_stage_post(...)` with:
     - `media_paths`, `caption` (optional when `template_id` is used), `aspect_ratio` (`"original"|"1:1"|"4:5"|"16:9"`), optional `alt_text`, `location`.
     - **Templates (`v0.3.0`)**: optional `template_id` (e.g. `"ig_cosplay_event_v1"`) and `template_vars` (e.g. `{"year": 2026, "month_abbr": "Aug.", "day": 23, "event_code": "FF47", "day_num": 3, "coser_handle": "handle"}` plus optional `extra_hashtags`, `collaborator`, `photo_tag_handle`). Enforces SSOT formatting, calendar date validation, event hashtag sync (`#ff47`), and zero unresolved `{...}` placeholders.
     - **Collaborator (`v0.3.0`)**: optional `collaborator` handle (falls back to template default when `template_id` is set). Attempts IG Collab invite during staging and reports `collaborator_status` (`"invited"` or `"manual_required"`).
     - **Pre-Stage Verification (`v0.3.0`)**: `verify_before_stage=True` (default) cross-checks `event_code`/`Day{N}`/date & hashtags against `events_calendar.yaml`, compares photo EXIF `DateTimeOriginal` (soft warning if EXIF missing), and verifies `@handle` existence via IG profile read (pausing immediately if login/2FA is required).
     - **Hashtags**: `hashtags=[...]` and `hashtag_placement="block"` (default, appends after a blank line) or `"inline"` (appends with a space). Tags are normalized (`#tag`), deduplicated, max 30 tags, total caption max 2200 chars.
     - **Mentions**: `mentions=[...]` and `mention_mode="typeahead"` (default, types `@handle` and selects the Instagram autocomplete match to bind the tag, reporting `resolved_mentions` / `unresolved_mentions`) or `"plain"` (plain text `@handle`). Max 20 mentions.
     - **Scheduling**: optional `schedule_at` (ISO-8601 string; naive timestamps default to `Asia/Taipei`) and `schedule_mode`:
       - `"local_queue"` (default): validates media & caption, creates a `PENDING_APPROVAL` job with a preview thumbnail/media copy and single-use `confirm_token` (`sch_...`), and waits for approval. Once approved via `social_publish_staged`, the background scheduler worker publishes at `schedule_at`.
       - `"ig_native"`: for Instagram Professional/Creator accounts only; `schedule_at` must be between `+20 minutes` and `+75 days` from now. Opens Instagram's Advanced Settings Schedule toggle and pauses before final confirmation.
   - Instagram Web UI supports English, Traditional Chinese, and Japanese (`ja`) labels (投稿, 次へ, シェア, 予約投稿, 共同投稿者, and Japanese 404/login detection).
   - Present the drafted caption, `verification_report` (especially any `warnings` or `severe_issues`), `resolved_mentions` / `unresolved_mentions`, `collaborator_status`, any scheduled timestamp/mode, and `screenshot_path` to the user and ask for explicit approval.
   - **ONLY after the user explicitly confirms**, call `social_publish_staged(confirm_token="...")` to either publish immediately, confirm an `ig_native` post, or approve a `local_queue` job into `SCHEDULED`.

4. **Managing Scheduled Jobs**:
   - Use `social_schedule_manage(action=..., job_id=...)` to manage local scheduled posts (`confirm_token` values are always masked):
     - `action="list"`: list all jobs in the local queue.
     - `action="status"`: check a specific `job_id` or omit `job_id` for summary counts across all statuses.
     - `action="cancel", job_id="..."`: cancel a `PENDING_APPROVAL` or `SCHEDULED` job.
     - `action="retry", job_id="..."`: reset a `FAILED`, `FAILED_MEDIA_MISSING`, or `PAUSED_AUTH_REQUIRED` job back to `SCHEDULED`.
