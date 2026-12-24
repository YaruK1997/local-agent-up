# 02 — IG 日常工作流任務 Prompt 範本

> 適用入口：`./scripts/agy-local`（對話貼上後替換 `[...]` 內容即可執行）。
> 撰寫原則：英文規則骨幹確保 Tool-Calling 穩定度；強制模型以 **台灣繁體中文** 回覆結果。
> 如需完整的 Cosplay 場次互動式 `/grill-me` 長版流程，請改用 [`templates/ig_cosplay_event_post_prompt.md`](../ig_cosplay_event_post_prompt.md)。

---

## Task A — 離線收件匣掃描與草稿預覽（`0 Chrome`・含 `v0.7.0` 防重發）

適用：剛把照片放進 `./media_inbox/`，想先看 EXIF、場次對應、防重發狀態與離線草稿預覽（**不開 Chrome、不碰原檔**）。

```text
Execute an offline media inbox inspection and draft preview.
Reply in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).

[Inputs]
- Target subpath inside ./media_inbox/: [optional, e.g. null for full scan or "乙醚/1"]
- Confirmed coser_handle (optional, no leading @): [e.g. null or "alice_cos"]
- Include already-posted batches: [false | true]
- Save validated 0600 offline draft via dry_run: [false | true]
- Force redraft even if already_posted=true: [false | true]

[Strict Rules]
1. NEVER use `run_command` (shell/zsh) for any `social_*` or `browser_*` operation.
2. Invoke `call_mcp_tool` directly with this EXACT JSON payload:
   {
     "ServerName": "social_browser",
     "ToolName": "social_inspect_media",
     "Arguments": {
       "path": [target_or_null],
       "include_camera_exif": true,
       "include_draft_preview": true,
       "auto_search_ig": false,
       "include_already_posted": [false_or_true]
     }
   }
   - Zero Chrome launch. Do NOT invoke `ToolName="social_read"` for this offline step.
   - Do NOT move, modify, rename, or delete any file in `./media_inbox/`.
3. Check `already_posted` status tracked by `.runtime/publish_history.json` (SHA-256 fingerprint).
   - Skip ready-to-stage drafts for `already_posted=true` batches unless `force_redraft=true` is explicitly requested.
4. Before saving a draft, check `missing_fields` and `required_prompts` from `social_inspect_media`:
   - If `missing_fields` is non-empty (or `needs_confirm=true`), STOP and ask the user for ALL missing/conflicting parameters in a single numbered list in Chatbox (include auto-detected values, `suggested_coser_handle`, and `example`). Do NOT save an incomplete draft yet.
   - ONLY once the user replies with confirmed values (and "Save validated 0600 offline draft" is `true`), invoke `call_mcp_tool`:
     {
       "ServerName": "social_browser",
       "ToolName": "social_stage_post",
       "Arguments": {
         "media_paths": ["<exact paths from inspection>"],
         "template_id": "ig_cosplay_event_v1",
         "coser_handle": "<confirmed_handle_or_null>",
         "template_vars": {
           "coser_handle": "<confirmed_handle>"
         },
         "dry_run": true,
         "require_complete": true,
         "force_redraft": [false_or_true]
       }
     }
   - Confirm zero Chrome launch, zero upload, and zero `confirm_token` issued. If the tool returns `"status": "needs_input"`, relay `required_prompts` in Chatbox and wait for user input.
5. Present the result in Taiwanese Traditional Mandarin with:
   - A compact batch table (`batch_id`, image count, aspect warning, EXIF date/camera, matched `event_code`/`DayN`, `already_posted`, `missing_fields`, `suggested_coser_handle`, `ready_to_stage`).
   - Drafted caption preview (clearly flag `@<TODO_COSER_HANDLE>` or any two-tier `batch_meta.yaml` conflicts).
   - Draft file paths (if `dry_run: true` was executed) and one clear next action.
```

---

## Task B — Coser 帳號 Top-5 候選搜尋（嚴禁盲選）

適用：子目錄有照片但尚未確認 `coser_handle`，需透過既有已登入 Chrome 搜尋候選 IG 帳號。

```text
Look up Top-5 candidate Instagram handles for a Coser without blind-picking.
Reply in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).

[Inputs]
- Lookup mode: ["inbox_search:<subdir>" | "search:<query>"]
- Target value: [e.g. "乙醚"]
- Max results: 5

[Strict Rules]
1. NEVER use `run_command` (shell/zsh) for any `social_*` or `browser_*` operation.
2. First invoke `call_mcp_tool` to check session:
   {
     "ServerName": "social_browser",
     "ToolName": "social_read",
     "Arguments": {
       "target": "session",
       "platform": "instagram"
     }
   }
   - If CDP `127.0.0.1:9222` is unreachable, STOP and tell the user to run `./scripts/agy-daemon up social`.
   - If status is `login_required` or `human_verification_required`, STOP and ask the user to complete login/2FA/CAPTCHA in the visible Chrome window.
3. Next invoke `call_mcp_tool` to search (merges `config/known_handles.local.yaml` hints with live IG search):
   {
     "ServerName": "social_browser",
     "ToolName": "social_read",
     "Arguments": {
       "target": "[lookup_mode_with_value]",
       "limit": 5,
       "platform": "instagram"
     }
   }
4. NEVER select a handle automatically and NEVER invoke `ToolName="social_stage_post"` yet.
5. Output a ranked Markdown table in Taiwanese Traditional Mandarin (`#`, `@handle`, display name, source: `known_handles` / `ig_search`, short match note).
   - If no results are found, report `no_results` plainly and ask the user to provide an alternate keyword or exact handle.
   - End by asking the user to pick the confirmed `coser_handle` (without leading `@`).
```

---

## Task C — 兩階段安全暫存與人工核可發文（`ig_cosplay_event_v1`）

適用：所有欄位（含 `coser_handle`、`schedule_at`）已由人工確認，準備上傳至 IG 暫存預覽並停在 `confirm_token`。

```text
Stage an Instagram post safely using template `ig_cosplay_event_v1` and stop for human approval.
Reply in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).

[Confirmed Inputs]
- media_paths (1-10 files in ./media_inbox/): [list exact paths in order]
- year: [e.g. 2026]
- month_abbr (with period): [e.g. "Dec."]
- day: [e.g. 12]
- event_code: [e.g. "CWT74"]
- day_num: [e.g. 1]
- coser_handle (no leading @): [confirmed_handle]
- extra_hashtags: [e.g. []]
- collaborator: ["yaru_tsukumo" | null]
- photo_tag_scope: ["first" | "all"]
- aspect_ratio: "original"
- schedule_mode: ["ig_native" | "local_queue"]
- schedule_at (ISO-8601, +20m to +75d for ig_native): [e.g. "2026-12-26T20:00:00+08:00" or null]

[Strict Rules]
1. NEVER use `run_command` (shell/zsh) for any `social_*` or `browser_*` operation.
2. First invoke `call_mcp_tool` to check session:
   {
     "ServerName": "social_browser",
     "ToolName": "social_read",
     "Arguments": {
       "target": "session",
       "platform": "instagram"
     }
   }
   - STOP on unreachable CDP (instruct `./scripts/agy-daemon up social`), `login_required`, or `human_verification_required`.
3. Next invoke `call_mcp_tool` to stage the post with exact confirmed values:
   {
     "ServerName": "social_browser",
     "ToolName": "social_stage_post",
     "Arguments": {
       "media_paths": [exact confirmed paths],
       "template_id": "ig_cosplay_event_v1",
       "template_vars": {
         "year": [year],
         "month_abbr": "[month_abbr]",
         "day": [day],
         "event_code": "[event_code]",
         "day_num": [day_num],
         "coser_handle": "[coser_handle]",
         "extra_hashtags": [extra_hashtags],
         "collaborator": [collaborator_or_null]
       },
       "photo_tag_scope": "[first_or_all]",
       "aspect_ratio": "original",
       "verify_before_stage": true,
       "schedule_mode": "[ig_native_or_local_queue]",
       "schedule_at": [schedule_at_or_null]
     }
   }
   - Do NOT rewrite caption wording, punctuation, line breaks, or add extra text/emoji outside `ig_cosplay_event_v1`.
   - If `ig_native` returns unavailable (`ig_native_unavailable`), STOP and ask whether to switch to `local_queue`. Do NOT switch silently.
   - If a batch is flagged `already_posted`, STOP and ask before proceeding.
4. HARD STOP after `social_stage_post` returns. NEVER invoke `ToolName="social_publish_staged"` in this turn.
5. Present the staged review summary in Taiwanese Traditional Mandarin:
   - Exact final caption (in a fenced code block)
   - `verification_report` (warnings, severe_issues, EXIF diff)
   - `resolved_mentions` / `unresolved_mentions`
   - `collaborator_status` and `photo_tag_status`
   - Scheduled timestamp & `schedule_mode`
   - `screenshot_path` and masked/returned `confirm_token`
   - Ask the user to reply explicitly (e.g.「確認排程」) before invoking `ToolName="social_publish_staged"`.
```
