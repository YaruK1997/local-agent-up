# 變更紀錄 (`docs/07_changelog.md`)

## `[v0.3.0]` — 2026-12-16

### 新增功能 (Features)
- **IG 文案範本引擎與單一來源防呆 (`src/social/template_engine.py`, `src/social/__init__.py`)**：載入 `templates/*.yaml`（預設 `ig_cosplay_event_v1`），驗證欄位型別／正則／真實曆法日期（如擋下 `Feb. 30`）與 `validate_and_normalize_mention`；由 `event_code` 單一來源衍生 `#{event_code_lower}`，掃描殘留 `{` / `}` 佔位符並經 `build_caption()` 強制 `<= 30` Hashtags、`<= 20` Mentions、`<= 2,200` 字元。
- **場次日曆 × 圖片 EXIF 交叉校驗與 `@帳號` 真實性預檢 (`src/social/verifier.py`, `config/events_calendar.yaml`)**：建立 `events_calendar.yaml`（`FF46`–`FF48`、`CWT68`–`CWT69`、`PF41`–`PF42`），比對場次日期與錯置標籤、透過 Pillow 軟性讀取 EXIF `DateTimeOriginal`（無 EXIF 標 `missing` 不阻擋；跨日差距超限標示警示），並於 `<= 5.0s` 預檢 `@handle` 存在性（偵測 EN/ZH/JA 404、`known_handles.yaml` 別名比對、逾時標 `timeout_unverified`、遇登入/2FA 立即暫停）。
- **IG 日文介面多語系完整適配與協作者邀請 (`src/platforms/base.py`, `src/platforms/instagram.py`)**：補齊日文 UI 選擇器（`作成`、`新規投稿`、`投稿`、`次へ`、`シェア`、`スケジュール`、`詳細設定`、`切り抜きを選択`、`元のサイズ`、`この投稿を予約する`、`日時指定`、`キャプションを入力` 及日文登入／發布成功訊息）；`stage_post` 支援選填 `collaborator`（`<= 1.5s` 精確點擊邀請，失敗按 `Escape` 回報 `collaborator_status="manual_required"`）。
- **9 工具 MCP 擴充、排程保存與全域同步 (`src/mcp_social_server.py`, `src/config.py`, `src/scheduler/`, `scripts/install_global.sh`)**：嚴格維持 `9` 工具與單工具描述 `<= 320` 字元（最高 `193` 字），擴充 `social_stage_post` 回傳 `verification_report`；`VerificationConfig` 掛載至 `AppConfig`；`ScheduleJob` / `ScheduleStore` / `ScheduleWorker` 保存並轉傳 `collaborator` 與 `verification_summary`；`install_global.sh` 同步 `templates/*.yaml` 與 `config/events_calendar.yaml` 至 `~/.local-agent-up/`。

### 驗證與品質指標 (Verification)
- **Stage 3B R1–R3 (Exit 0)**：全套離線測試 `97 passed, 10 subtests passed`（含 `tests/test_guards_and_bridge.py` 7/7 全過）、全專案行覆蓋率 `86.09%`（`>= 80%`）、核心模組 `src/social/` `96.56%` / `src/scheduler/` `94.48%` / `src/browser/guards.py` `90.83%`（均 `>= 90%`）、`EC-01`~`EC-14` 對應率 `100%`、R3 雙跑 0 Flaky 且乾淨 `W4` 審查 `0 Critical / 0 Important`。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 過期豁免，驗證 `schedule_queue.json` 權限 `0600`。
- **Stage 5 全域部署與實測**：`./scripts/install_global.sh` 同步 `templates/ig_cosplay_event_caption.yaml`、`config/events_calendar.yaml` 與全域 `SKILL.md`；`llama-server` (`8080`)、`gemini_bridge` (`8090`)、Chrome CDP (`9222`)、`ScheduleWorker` (`0600`)、日文 IG `social_read(target="session")` (`authenticated`) 與全域 9 工具 MCP stdio 交握連續 3 次全數通過。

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
