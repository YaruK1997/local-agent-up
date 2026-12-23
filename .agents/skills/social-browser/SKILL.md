---
name: social-browser
description: Operate a dedicated persistent visible Chrome browser via native local MCP tools (CDP 127.0.0.1:9222) to read, interact with, and safely stage/upload posts to social media (default: Instagram). Use whenever the user asks to browse, read, draft captions from local images, or upload content to Instagram or Threads.
---

# Social Browser Operator (Instagram Default — v0.6.2 Project-Scoped Native Metal + Visible Chrome)

You have access to the `social_browser` MCP server (10 tools; strict budget `<= 10` tools, single tool description `<= 320` chars) running locally via `./.venv/bin/python -m src.mcp_social_server`, connecting over local CDP (`127.0.0.1:9222`) to the dedicated persistent visible Chrome window (`./chrome-profile/`) and the native Apple Metal Gemma 4 E4B vision backend (`llama-server` on `127.0.0.1:8080`). Runtime state, logs, screenshots, and queue data live under `./.runtime/`.

When calling `call_mcp_tool` for any of the 10 social/browser tools, **ALWAYS set `ServerName="social_browser"`** (5 read-only tools in `permissions.allow`: `social_read`, `social_inspect_media`, `browser_open`, `browser_snapshot`, `browser_screenshot`; 5 write/action tools in `permissions.ask`: `browser_act`, `browser_upload`, `social_stage_post`, `social_publish_staged`, `social_schedule_manage`).

## Standard Operating Procedure (SOP)

1. **Always Check Service & Session First**:
   - Call `social_read(target="session", platform="instagram")` before reading feeds or staging posts.
   - **If the tool returns a connection / CDP error indicating Chrome CDP (`127.0.0.1:9222`) is unreachable** (e.g., asking to run `./scripts/agy-daemon up social`): **STOP immediately** and instruct the user to run `./scripts/agy-daemon up social` in their terminal. Never auto-launch Chrome silently yourself.
   - **If `status` is `login_required` or `human_verification_required`** (login, 2FA, or CAPTCHA): **STOP immediately** and ask the user to switch to the visible local Chrome window (`./chrome-profile/`) and complete login, 2FA, or verification personally. Never attempt to bypass logins, 2FA, or CAPTCHAs.

2. **Reading Social Content & Coser Lookup**:
   - Home feed: `social_read(target="feed", limit=5)`
   - Specific profile: `social_read(target="@username", limit=5)`
   - Specific post/comments: `social_read(target="https://www.instagram.com/p/...", limit=5)`
   - Default Coser candidate lookup (`v0.6.0`): `social_read(target="inbox_search:<subdir>", limit=5)` (derives the search query from `<subdir>` name) or `social_read(target="search:<query>", limit=5)` (merges `config/known_handles.local.yaml`, copied from `config/known_handles.yaml.example`, + IG search). Always confirm the candidate handle with the user via `/grill-me` — **never blind-pick**.
   - For arbitrary page exploration on allowed domains, use `browser_open`, `browser_snapshot`, `browser_act`, and `browser_screenshot`.

3. **Two-Stage Safe Post Upload & Scheduling (Human-in-the-Loop)**:
   - Media files MUST live inside the project-scoped whitelisted media inbox (`./media_inbox/`). Supports `1~10` carousel items per post.
   - **Tool #10 — Offline Inbox, EXIF & Draft Preview (`social_inspect_media`)**: Call `social_inspect_media(path=None, include_camera_exif=True, include_draft_preview=True, auto_search_ig=False)` first (runs completely offline, zero Chrome launch, zero disk writes) to inspect `./media_inbox/`, read GPS-stripped EXIF (`DateTimeOriginal`, camera/lens, resolution/aspect ratio), match `config/events_calendar.yaml`, merge two-tier `batch_meta.yaml` (`<subdir>/` shared + `<subdir>/<grandchild>/` override, strict 16-key allowlist), check `config/known_handles.yaml.example` (copy to gitignored `config/known_handles.local.yaml` for suggestion-only handle hints), compute staggered schedules (`schedule_start` + `schedule_interval_hours`), and preview `<subdir>/<grandchild>` multi-batch drafts. Setting `auto_search_ig=True` only attaches to an already running CDP (`127.0.0.1:9222`) when `coser_handle` is missing and no `known_handles` candidate exists (never auto-launches Chrome, pauses on `login_required`/`human_verification_required`, never blind-picks).
   - **Duplicate-Post Protection (`v0.7.0`)**: Published or confirmed `ig_native` scheduled batches are fingerprinted by SHA-256 (read-only; `./media_inbox/` originals are NEVER moved, modified, or deleted) in `./.runtime/publish_history.json` (`0600` + `fcntl.flock`). Subsequent scans mark matching batches `already_posted=true` and skip draft readiness by default; pass `include_already_posted=True` to inspect them or `force_redraft=True` to explicitly regenerate a draft.
   - **Optional Local Review Web UI (`v0.7.0`)**: The user may launch the on-demand loopback panel via `./scripts/agy-daemon up ui` (`http://127.0.0.1:8095`, protected by `0600` `.runtime/ui.token`, stopped automatically by `./scripts/agy-daemon down`). Default `up` / `up llm` never starts Chrome or UI, and the UI still enforces two-stage `confirm_token` human confirmation.
   - **Offline Draft Persistence (`dry_run=True`, `v0.6.2`)**: Call `social_stage_post(..., dry_run=True)` to validate and atomically save `0600` drafts to `./.runtime/drafts/<slug>.{json,md}` with **zero Chrome launch, zero upload, and zero `confirm_token`**. `schedule_mode`, `aspect_ratio`, `hashtag_placement`, and `mention_mode` default to `None` so omitted arguments do not override Layer 2 `batch_meta.yaml` or Layer 3 draft defaults (`"ig_native"` for drafts, `"local_queue"` for live staging).
   - If the user asks you to inspect an image and write a caption, call `browser_screenshot(local_image_path="<filename>", analyze_prompt="Describe this photo in Traditional Chinese for an Instagram caption")` first.
   - Call `social_stage_post(...)` with:
     - `media_paths` (`1~10` items), `caption` (optional when `template_id` is used), `aspect_ratio` (`"original"|"1:1"|"4:5"|"16:9"`), optional `alt_text`, `location`, `batch_id`.
     - **Templates (`v0.3.0` / `v0.6.0`)**: optional `template_id` (e.g. `"ig_cosplay_event_v1"`) and `template_vars` (e.g. `{"year": 2026, "month_abbr": "Aug.", "day": 23, "event_code": "FF47", "day_num": 3, "coser_handle": "handle"}` plus optional `extra_hashtags`, `collaborator`, `photo_tag_handle` which defaults to `coser_handle`). Enforces SSOT formatting, calendar date validation, event hashtag sync (`#ff47`), and zero unresolved `{...}` placeholders.
     - **Photo Auto-Tagging (`v0.6.0`)**: optional `photo_tag_handles` (defaults to `[coser_handle]` via `ig_cosplay_event_v1`) and `photo_tag_scope` (`"first"` default or `"all"` across carousel items). Reports `photo_tag_status`, falling back to `"manual_required"` if IG UI tagging cannot match or complete.
     - **Collaborator (`v0.3.0`)**: optional `collaborator` handle (falls back to template default when `template_id` is set). Attempts IG Collab invite during staging and reports `collaborator_status` (`"invited"` or `"manual_required"`).
     - **Pre-Stage Verification (`v0.3.0`)**: `verify_before_stage=True` (default) cross-checks `event_code`/`Day{N}`/date & hashtags against the 2026 `events_calendar.yaml`, compares photo EXIF `DateTimeOriginal` (soft warning if EXIF missing), and verifies `@handle` existence via IG profile read (pausing immediately and asking the user to complete login/2FA in the visible local Chrome window if authentication is required).
     - **Hashtags (`v0.2.0`)**: `hashtags=[...]` and `hashtag_placement="block"` (default, appends after a blank line) or `"inline"` (appends with a space). Tags are normalized (`#tag`), deduplicated, max 30 tags, total caption max 2200 chars.
     - **Mentions (`v0.2.0`)**: `mentions=[...]` and `mention_mode="typeahead"` (default, types `@handle` and selects the Instagram autocomplete match to bind the tag, reporting `resolved_mentions` / `unresolved_mentions`) or `"plain"` (plain text `@handle`). Max 20 mentions.
     - **Scheduling (`v0.2.0`)**: optional `schedule_at` (ISO-8601 string; naive timestamps default to `Asia/Taipei`) and `schedule_mode`:
       - `"local_queue"` (default): validates media & caption, creates a `PENDING_APPROVAL` job (in `./.runtime/schedule_queue.json`) with a preview thumbnail/media copy (under `./.runtime/screenshots/`) and single-use `confirm_token` (`sch_...`), and waits for approval. Once approved via `social_publish_staged`, the native background `scheduler` worker (`./scripts/agy-daemon up social`) publishes at `schedule_at`.
       - `"ig_native"`: for Instagram Professional/Creator accounts only; `schedule_at` must be between `+20 minutes` and `+75 days` from now. Opens Instagram's Advanced Settings Schedule toggle and pauses before final confirmation.
   - Instagram Web UI supports English, Traditional Chinese, and Japanese (`ja`) labels (投稿, 次へ, シェア, 予約投稿, 共同投稿者, and Japanese 404/login detection), including exact JA sidebar create selector `svg[aria-label="投稿"]` with direct-modal and submenu dual-branch handling (`v0.6.2`).
   - Present the drafted caption, `verification_report` (especially any `warnings` or `severe_issues`), `resolved_mentions` / `unresolved_mentions`, `collaborator_status`, `photo_tag_status`, any scheduled timestamp/mode, and `screenshot_path` to the user and ask for explicit approval.
   - **ONLY after the user explicitly confirms**, call `social_publish_staged(confirm_token="...")` to either publish immediately, confirm an `ig_native` post, or approve a `local_queue` job into `SCHEDULED`.

4. **Managing Scheduled Jobs**:
   - Use `social_schedule_manage(action=..., job_id=...)` to manage local scheduled posts (`confirm_token` values are always masked):
     - `action="list"`: list all jobs in the local queue.
     - `action="status"`: check a specific `job_id` or omit `job_id` for summary counts across all statuses.
     - `action="cancel", job_id="..."`: cancel a `PENDING_APPROVAL` or `SCHEDULED` job.
     - `action="retry", job_id="..."`: reset a `FAILED`, `FAILED_MEDIA_MISSING`, or `PAUSED_AUTH_REQUIRED` job back to `SCHEDULED`.
