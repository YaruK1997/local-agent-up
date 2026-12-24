# 03 — 排程佇列管理與 IG 唯讀瀏覽 Prompt 範本

> 適用入口：`./scripts/agy-local`。
> 撰寫原則：英文規則骨幹確保 Tool-Calling 穩定度；強制模型以 **台灣繁體中文** 回覆結果。

---

## Task A — 本機排程佇列管理（`social_schedule_manage`）

適用：查詢 `local_queue` 排程狀態、總覽各狀態筆數，或取消／重試指定 `job_id`（`confirm_token` 一律遮罩，變更動作須先確認）。

```text
Manage the local Instagram schedule queue safely.
Reply in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).

[Inputs]
- action: ["list" | "status" | "cancel" | "retry"]
- job_id: [optional, e.g. null or "job_xxxxxxxx"]
- user_confirmed_mutation: [false | true]  # Must be true before cancel/retry

[Strict Rules]
1. NEVER use `run_command` (shell/zsh) for any `social_*` or `browser_*` operation.
2. For read actions (`"list"` or `"status"`), invoke `call_mcp_tool` directly:
   {
     "ServerName": "social_browser",
     "ToolName": "social_schedule_manage",
     "Arguments": {
       "action": "[list_or_status]",
       "job_id": [job_id_or_null]
     }
   }
   - Do NOT start Chrome or invoke any browser/publish tools.
3. For mutation actions (`"cancel"` or `"retry"`):
   - Require a non-empty `job_id`.
   - If `user_confirmed_mutation` is `false`, FIRST invoke `call_mcp_tool`:
     {
       "ServerName": "social_browser",
       "ToolName": "social_schedule_manage",
       "Arguments": {
         "action": "status",
         "job_id": "[job_id]"
       }
     }
     Display the job summary and STOP to ask the user for explicit confirmation.
   - Only when `user_confirmed_mutation` is `true`, invoke `call_mcp_tool` with `"action": "[cancel_or_retry]"` and `"job_id": "[job_id]"`.
4. Never display or reconstruct unmasked `confirm_token` values.
5. Output in Taiwanese Traditional Mandarin:
   - Status summary counts (e.g. `PENDING_APPROVAL`, `SCHEDULED`, `PUBLISHED`, `FAILED`, `FAILED_MEDIA_MISSING`, `PAUSED_AUTH_REQUIRED`).
   - Highlight stuck jobs with exact remediation:
     - `PAUSED_AUTH_REQUIRED`: ask user to run `./scripts/agy-daemon up social`, complete IG login/2FA in visible Chrome, then retry.
     - `FAILED_MEDIA_MISSING`: ask user to verify the file path in `./media_inbox/` (never recreate or move originals automatically).
   - End with one concrete next action.
```

---

## Task B — IG 唯讀瀏覽與內容摘要（`social_read`・零寫入）

適用：快速讀取首頁動態、特定帳號貼文或單篇貼文留言，輸出繁中重點摘要（**嚴禁按讚、留言、追蹤或任何寫入操作**）。

```text
Perform a read-only Instagram lookup and summarize findings.
Reply in concise Taiwanese Traditional Mandarin (繁體中文（台灣）).

[Inputs]
- target: ["feed" | "@username" | "https://www.instagram.com/p/..."]
- limit: [default 5, max 10]
- focus_question: [optional, e.g. "summarize event schedule announcements and caption style"]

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
   - If status is `login_required` or `human_verification_required`, STOP immediately and ask the user to act in the visible Chrome window.
3. Next invoke `call_mcp_tool` to read content:
   {
     "ServerName": "social_browser",
     "ToolName": "social_read",
     "Arguments": {
       "target": "[target]",
       "limit": [limit],
       "platform": "instagram"
     }
   }
4. STRICT READ-ONLY: Do NOT invoke `browser_act`, `browser_upload`, `social_stage_post`, `social_publish_staged`, or `social_schedule_manage`.
5. Summarize strictly from the returned data (do NOT invent unseen captions, dates, or handles) in Taiwanese Traditional Mandarin:
   - Bullet summary of retrieved posts/items (author, timestamp if available, caption highlights, URL/ID).
   - Direct answer to `focus_question` (if provided).
   - Flag any missing or truncated fields explicitly.
```
