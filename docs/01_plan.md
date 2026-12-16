# IG 排程發文、Hashtag 正規化與內文 `@` 標註 — 技術架構與實作計畫 (`v0.2.0`)

## 1. 模組分層與任務拆分 (`T-201` ~ `T-207`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-201`** | Batch 1 | `W3_CODER` | `src/social/__init__.py`, `src/social/caption_builder.py` | `CaptionBuildResult`, `normalize_hashtag`, `normalize_hashtags`, `validate_and_normalize_mention`, `normalize_mentions`, `extract_caption_hashtags`, `extract_caption_mentions`, `build_caption`, `segment_caption_for_mentions` |
| **`T-202`** | Batch 1 | `W3_CODER` | `src/scheduler/__init__.py`, `src/scheduler/models.py`, `src/scheduler/store.py` | `ScheduleMode`, `MentionMode`, `JobStatus`, `ScheduleJob`, `parse_schedule_time`, `ScheduleStore` (`flock` + `0600` 原子寫入 + `.corrupt.{ts}` 備份 + `create_pending_job` / `approve_by_token` / `claim_due_jobs` / `cancel_job` / `retry_job`) |
| **`T-203`** | Batch 1 | `W3_CODER` | `src/config.py`, `config/settings.yaml` | 新增 `SchedulerConfig` (`enabled`, `default_mode`, `default_timezone`, `poll_interval_sec`, `max_retries`, `retry_backoff_sec`, `queue_file`, `pid_file`, `resolved_queue_file`, `resolved_pid_file`) 並掛載至 `AppConfig.scheduler` |
| **`T-204`** | Batch 2 | `W3_CODER` | `src/platforms/base.py`, `src/platforms/instagram.py` | 擴充 `stage_post` 新參數（完全向後相容）；整合 `build_caption` 與 `segment_caption_for_mentions`；實作 `_type_caption_with_mentions`（`<=1.5s` 精確點擊 / `Escape` 降級）與 `_configure_ig_native_schedule`（`+20m~+75d`、個人帳號偵測、停在 Schedule 前截圖）；更新 `publish_staged` 支援 `ig_native` token |
| **`T-205`** | Batch 2 | `W3_CODER` | `src/scheduler/worker.py` | 實作 `ScheduleWorker`（`process_due_jobs_once`, `run_forever`, PID 管理、`MediaGuard` 複驗、`check_session` 風控轉 `PAUSED_AUTH_REQUIRED`、失敗退避重試上限 `2` 次）與 `python -m src.scheduler.worker [--once] [--status]` CLI |
| **`T-206`** | Batch 3 | `W3_CODER` | `src/mcp_social_server.py`, `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` | MCP 維持 9 工具（擴充 `social_stage_post`、更新 `social_publish_staged` 雙路由 `sch_*` 與即時發佈、新增 `social_schedule_manage`）；`install_global.sh` 新增 `start_scheduler.sh`、全域設定與 Skill 同步；更新 SKILL 與 README |
| **`T-207`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

## 2. 關鍵安全與相容性設計

1. **兩階段安全門鎖不變**：
   - `local_queue` 排程產生 `sch_*` token 並於 `screenshots_dir` 儲存預覽圖；未呼叫 `social_publish_staged(confirm_token)` 前僅為 `PENDING_APPROVAL`，`ScheduleWorker` 絕不會執行。
   - `ig_native` 排程於 IG Modal 填妥日期時間並停在「排程 / Schedule」按鈕前截圖回傳 `confirm_token`，待人類確認後才點擊。
2. **風控與認證零繞過**：
   - 任何登入頁或 2FA 驗證觸發 `PAUSED_AUTH_REQUIRED` 並保留工作項目待人工介入後以 `retry` 恢復。
3. **`src/browser/guards.py` 鎖定不動**：
   - 所有佇列與排程 token 管理封裝於 `ScheduleStore`，`ig_native` 狀態封裝於 `InstagramWebAdapter`，不更改既有 `PublishApprovalStore` 介面。
