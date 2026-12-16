# 變更紀錄 (`docs/07_changelog.md`)

## `[v0.2.0]` — 2026-12-16

### 新增功能 (Features)
- **Hashtag 正規化與防呆 (`src/social/caption_builder.py`)**：支援 `hashtags` 與 `hashtag_placement`（`"block"` `\n\n` / `"inline"` 空白連接）、Unicode `\w` 保留、大小寫無關去重，並強制檢核總數 `<= 30`、Caption 總長 `<= 2,200` 字元（超限拋 `GuardError`）。
- **內文 `@` 標註提及 (`src/social/caption_builder.py`, `src/platforms/instagram.py`)**：支援 `mentions` 與 `mention_mode`（`"typeahead"` / `"plain"`）、嚴格 Handle 格式校驗（`^[A-Za-z0-9._]{1,30}$`，禁 `@@`/`..`/結尾 `.`，上限 `<= 20`）；於 Meta Lexical 編輯器分段輸入並等候 `<= 1.5s`，僅精確大小寫無關匹配時點擊綁定，逾時或不符按 `Escape` 保留純文字並回傳 `resolved_mentions` / `unresolved_mentions`。
- **IG 雙引擎排程發文 (`src/scheduler/`, `src/platforms/instagram.py`)**：
  - `local_queue`（預設）：`ScheduleStore`（`0600`、`fcntl.flock`、`tmp+fsync+os.replace` 原子寫入、`.corrupt.{ts}` 自動備份）與 `ScheduleWorker`（`MediaGuard` 複驗、`check_session()` 遇未登入/2FA 轉 `PAUSED_AUTH_REQUIRED`、失敗退避重試上限 `2` 次）。
  - `ig_native`（選配專業帳號）：驗證 `+20 分鐘 ~ +75 天` 區間，自動展開「進階設定 / 排程這則貼文」填入時間並停於「排程 / Schedule」前截圖回傳 `confirm_token`；個人帳號回傳 `native_schedule_unavailable` 引導改用 `local_queue`。
- **精簡 9 工具 MCP 與全域整合 (`src/mcp_social_server.py`, `scripts/install_global.sh`)**：擴充 `social_stage_post` 並新增第 9 個工具 `social_schedule_manage(action="list"|"status"|"cancel"|"retry")`，總數嚴格 `9` 個且每項描述 `<= 320` 字元；`install_global.sh` 新增 `start_scheduler.sh`、全域 `SKILL.md` 同步與 `agy-local-settings.json` 權限配置。

### 驗證與品質指標 (Verification)
- **Stage 3B R1–R3 (Exit 0)**：全專案行覆蓋率 `83.37%`（`>= 80%`）、核心模組 `src/social/` `100.00%` / `src/scheduler/` `94.42%` / `src/browser/guards.py` `90.83%`（均 `>= 90%`）、`EC-01`~`EC-14` 對應率 `100%`、R3 雙跑 0 Flaky 且乾淨 `W4` 審查 `0 Critical / 0 Important`。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 過期豁免，驗證 `schedule_queue.json` 權限 `0600`。
- **Stage 5 全域部署與連續 3 次健康探針**：`llama-server` (`8080`)、`gemini_bridge` (`8090`)、Chrome CDP (`9222`)、`ScheduleWorker` (`0600` 佇列) 與全域 9 工具 MCP stdio 交握連續 3 次全數通過。
