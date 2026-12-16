# IG 文案範本、場次/EXIF/`@帳號`校驗暨日文介面支援 — 技術架構與實作計畫 (`v0.3.0`)

## 1. 模組分層與平行 Worktree DAG (`T-301` ~ `T-307`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-301`** | Batch 1 | `W3_CODER` | `src/social/template_engine.py`, `src/social/__init__.py` | `TemplateRenderResult`, `load_template`, `list_templates`, `parse_english_month_abbr`, `validate_template_date`, `render_template`；強制 SSOT、`{`/`}` 殘留掃描、日曆合法性、欄位型別/正則與 `build_caption()` 整合 |
| **`T-302`** | Batch 1 | `W3_CODER` | `src/social/verifier.py`, `config/events_calendar.yaml` | `VerificationReport`, `load_events_calendar`, `load_known_handles`, `verify_event_calendar_and_hashtags`, `read_image_exif_date`, `verify_media_exif_against_date`, `verify_handles`, `run_pre_stage_verification`；含 `config/events_calendar.yaml` (`FF46`–`FF48`, `CWT68`–`CWT69`, `PF41`–`PF42`) |
| **`T-303`** | Batch 1 | `W3_CODER` | `src/config.py`, `config/settings.yaml` | 新增 `VerificationConfig` (`templates_dir`, `events_calendar_path`, `known_handles_path`, `verify_before_stage`, `strict_verify`, `exif_max_day_diff`, `handle_check_timeout_sec`) 與解析方法並掛載至 `AppConfig.verification` |
| **`T-304`** | Batch 2 | `W3_CODER` | `src/platforms/base.py`, `src/platforms/instagram.py` | 擴充 `stage_post(..., collaborator=None)`；補齊日文 IG Web 選擇器（`作成`, `投稿`, `次へ`, `シェア`, `スケジュール`, `詳細設定`, `この投稿を予約する`, `キャプションを入力` 等）與日文登入/成功狀態偵測；擴充 `read_content("@handle")` 回傳 `profile_exists`/`not_found`/`display_name`/`bio_summary`；實作 `_configure_collaborator`（`<=1.5s` 精確匹配或 `Escape` 降級回報 `manual_required`） |
| **`T-305`** | Batch 2 | `W3_CODER` | `src/scheduler/models.py`, `src/scheduler/store.py`, `src/scheduler/worker.py` | `ScheduleJob` 與 `ScheduleStore.create_pending_job` 新增選填 `collaborator` 與 `verification_summary`；`ScheduleWorker._build_stage_kwargs` 轉傳 `collaborator` 且保留原始渲染文案不重渲染 |
| **`T-306`** | Batch 3 | `W3_CODER` | `src/mcp_social_server.py`, `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` | 維持 9 MCP 工具（描述 `<=320` 字）並擴充 `social_stage_post` 支援 `template_id`, `template_vars`, `collaborator`, `verify_before_stage` 回傳 `verification_report`；`install_global.sh` 同步 `templates/` 與 `config/events_calendar.yaml`；更新 `SKILL.md` 與 `README.md` |
| **`T-307`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

## 2. 關鍵安全與向後相容設計

1. **兩階段確認門鎖不變**：
   - `social_stage_post` 即使整合範本與校驗，仍僅回傳 `verification_report` + 預覽截圖 + 單次 `confirm_token`，必須由人類明確確認後呼叫 `social_publish_staged(confirm_token)` 才真正發佈或排程。
2. **風控與驗證零繞過**：
   - 預檢 `@handle` 時若遇 `login_required` 或 `human_verification_required`，立即暫停回傳人工介入狀態，不繼續後續操作。
3. **無痛向後相容 (`EC-12`)**：
   - 未傳 `template_id` 時 `social_stage_post(media_paths, caption, ...)` 與所有既有參數、測試契約完全相容。
   - `src/browser/guards.py` 與 `src/gemini_bridge.py` 維持唯讀不改動。
