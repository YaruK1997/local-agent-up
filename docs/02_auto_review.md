# Stage 2 Gate 2 — Automated Spec & Implementation Alignment Audit (`T-307`)

- **Review ID**: `REV-S2-GATE2`
- **Base Ref (`CP-1`)**: `d7aaa652fa991bb49813c432aef10cea729fcc32`
- **Head SHA**: `c0e3b49c227bba24bccaca388fa059c2fd5ed773`
- **Verdict**: **PASS** (`0` Critical, `0` Important, `1` Minor)
- **Reviewed Scope**: `REV-S2-B1`, `REV-S2-B2`, `REV-S2-B3`, `REV-S2-B5`, `REV-S2-B6`, `src/platforms/instagram.py` (diff), `src/social/verifier.py`
- **Quick Checks Observed**:
  - MCP tools: `9` tools, max description length `193` chars (`<= 320`)
  - `pytest -q`: `76 passed, 10 subtests passed` (`tests/test_guards_and_bridge.py`: `7 passed`)
  - Protected files (`src/browser/guards.py`, `src/gemini_bridge.py`): `0` diff since `CP-1`

---

## 1. Acceptance Criteria Alignment (`AC-01` .. `AC-10`)

| ID | Requirement Summary | Implementation Evidence | Status |
| :--- | :--- | :--- | :--- |
| **AC-01** | `ig_cosplay_event_v1` + `2026 Aug. 23 FF47 Day3 @nozomi_cosp` 產出正文與 `#cosplay #ff47 #コスプレ` | [ig_cosplay_event_caption.yaml](file:///Users/yaru/Desktop/side-project/local-agent-up/templates/ig_cosplay_event_caption.yaml#L23-L32), [template_engine.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/template_engine.py#L219-L328) | PASS |
| **AC-02** | `event_code="CWT68"` + `extra_hashtags=["攝影"]` 產出 `#cwt68 #攝影`、去重、無 `{`/`}` | [template_engine.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/template_engine.py#L199-L310), `build_caption()` | PASS |
| **AC-03** | `FF47 Day3` (`2026-08-23`) + EXIF `2026:08:23` → `matched` & `warnings=[]` | [events_calendar.yaml](file:///Users/yaru/Desktop/side-project/local-agent-up/config/events_calendar.yaml#L13-L19), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L137-L244), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L340-L394) | PASS |
| **AC-04** | 日期不符/`#ff46` 錯置/EXIF `2026-08-10` → `mismatch` + `severe_issues`（`strict_verify=true` 拋 `GuardError`） | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L204-L229), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L368-L380), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L762-L763) | PASS |
| **AC-05** | `verify_handles` 正常頁標 `verified`（含 `display_name`），`Sorry, this page isn't available` 標 `not_found` | [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L297-L407), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L441-L627) | PASS |
| **AC-06** | 日文 IG Web (`作成`/`次へ`/`シェア`/`詳細設定`/`スケジュール`/`キャプションを入力`) 辨識登入並完成發文/排程 | [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L26-L106), [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L228-L238), [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L803-L1026) | PASS |
| **AC-07** | `collaborator="yaru_tsukumo"` 精確點擊回 `invited`；無按鈕/逾時回 `manual_required` | [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L610-L683), [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L871-L954) | PASS |
| **AC-08** | `local_queue` 保留 `collaborator` 與 `verification_summary`，`ScheduleWorker` 不重渲染並轉傳 `collaborator` | [models.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/scheduler/models.py#L57-L58), [store.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/scheduler/store.py#L132-L157), [worker.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/scheduler/worker.py#L62-L92) | PASS |
| **AC-09** | `social_stage_post` 渲染預檢回 `verification_report` + `confirm_token`，待 `social_publish_staged` 才發佈/排程 | [mcp_social_server.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/mcp_social_server.py#L170-L402) | PASS |
| **AC-10** | `social_browser` 精確 `9` 工具（`<=320` 字）且 `install_global.sh` 同步 `templates/` 與 `events_calendar.yaml` | Verified `9` tools (max `193` chars), [install_global.sh](file:///Users/yaru/Desktop/side-project/local-agent-up/scripts/install_global.sh#L30-L37) | PASS |

---

## 2. Edge Case Coverage (`EC-01` .. `EC-14`)

| ID | Category | Edge Case | Defensive Implementation | Status |
| :--- | :--- | :--- | :--- | :--- |
| **EC-01** | 空值/缺失 | 未知 `template_id`、缺必填欄或未知鍵拋 `GuardError` | [template_engine.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/template_engine.py#L127-L137), [template_engine.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/template_engine.py#L228-L253) | PASS |
| **EC-02** | 空值/缺失 | 無 EXIF `DateTimeOriginal` 僅標 `missing`，不阻擋發文/排程 | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L273-L337), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L379-L394), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L740-L746) | PASS |
| **EC-03** | 極大值/溢位 | 合併 Hashtags `>30` 或渲染總長 `>2200` 字元拋 `GuardError` | `build_caption()` (`MAX_HASHTAGS=30`, `MAX_CAPTION_LENGTH=2200`) invoked in `render_template` & `social_stage_post` | PASS |
| **EC-04** | 極大值/溢位 | 合併 `@mentions` 超過 `20` 個拋 `GuardError` | `build_caption()` (`MAX_MENTIONS=20`) in [caption_builder.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/caption_builder.py#L151-L154) | PASS |
| **EC-05** | 非法格式 | 殘留 `{`/`}`、`event_code` 或 `coser_handle`/`collaborator` 不符格式拋 `GuardError` | `_assert_no_braces`, `_validate_field_value` pattern/mention validation, `validate_and_normalize_mention` | PASS |
| **EC-06** | 非法格式 | 無效曆法日期（如 `Feb. 30`）或未知月份縮寫拋 `GuardError` | [template_engine.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/template_engine.py#L140-L165) | PASS |
| **EC-07** | 逾時/斷線 | 預檢 CDP 斷線或逾時（`>5s`）標 `timeout_unverified` 附警示，禁假報通過 | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L494-L515), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L740-L746) | PASS |
| **EC-08** | 逾時/斷線 | 協作者搜尋逾時（`>1.5s`）或無精確匹配按 `Escape` 收合並回 `manual_required` | [instagram.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/platforms/instagram.py#L654-L662) | PASS |
| **EC-09** | 資料遺失/損毀 | `events_calendar.yaml` 或範本損毀拋 `GuardError`，禁靜默回 `verified=true` | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L93-L113), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L664-L672), [template_engine.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/template_engine.py#L72-L105) | PASS |
| **EC-10** | 資料遺失/損毀 | 日曆查無 `event_code` 標 `calendar_status="unknown_event"` 提示人工確認 | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L161-L180), [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L743) | PASS |
| **EC-11** | 併發/冪等 | 多筆同範本排程存檔保留已渲染 `caption`、`verification_summary`、`collaborator`，不重渲染 | [store.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/scheduler/store.py#L136-L165), [worker.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/scheduler/worker.py#L62-L92) | PASS |
| **EC-12** | 併發/冪等 | 未傳 `template_id` 時 `social_stage_post` 與 `v0.2.0` 100% 相容 | [mcp_social_server.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/mcp_social_server.py#L192-L368); existing `76` tests pass unchanged | PASS |
| **EC-13** | 權限/風控 | `verify_before_stage` 遇未登入/2FA 暫停交人工（`PAUSED_AUTH_REQUIRED`），絕不繞過 | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L531-L540), [mcp_social_server.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/mcp_social_server.py#L277-L286), [worker.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/scheduler/worker.py#L133-L143) | PASS |
| **EC-14** | 權限/風控 | `verification_report` 含嚴重警示仍須人類確認才可 `publish_staged`（`strict_verify=true` 阻擋） | [verifier.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/social/verifier.py#L762-L763), [mcp_social_server.py](file:///Users/yaru/Desktop/side-project/local-agent-up/src/mcp_social_server.py#L314-L396) | PASS |

---

## 3. Non-Functional Requirements & Architecture (`NFR-01` .. `NFR-05`)

| ID | Requirement | Verification Result | Status |
| :--- | :--- | :--- | :--- |
| **NFR-01** | MCP 總工具數維持 `9` 個（`<=10`），單工具描述 `<=320` 字元 | Measured `9` tools; max description `193` chars (`social_stage_post`) | PASS |
| **NFR-02** | 全專案行覆蓋 `>=80%`、核心模組 `>=90%`、7 類 14 項邊界對應率 `100%` | Gate 2 source audit confirms 14/14 EC paths implemented; coverage & Stage 3A tests execute in Stage 3 | PASS (Code Ready) |
| **NFR-03** | 帳號預檢與 EXIF 具離線 Mock 測試，Stage 3B R3 雙跑 0 Flaky | `verifier.py` cleanly injects `reader`, `calendar_data`, `known_handles`, `media_paths` for offline unit tests (executed in Stage 3) | PASS (Code Ready) |
| **NFR-04** | 日文（`ja`）、英文（`en`）、繁體中文（`zh-TW`）IG Web 介面支援 | `instagram.py` covers `en`, `zh-TW`, `ja` selectors, login cues, 404 markers, schedule/publish confirmations | PASS |
| **NFR-05** | 兩階段確認、`0600` 佇列、`test_guards_and_bridge.py` 7 項全過、無 `guards.py`/`gemini_bridge.py` 修改 | `git diff` confirms 0 edits to `src/browser/guards.py` & `src/gemini_bridge.py`; `test_guards_and_bridge.py` `7/7` passed; `store.py` enforces `0600` | PASS |

---

## 4. Plan Traceability (`T-301` .. `T-306` in `docs/01_plan.md`)

| Task | Planned Files | Implemented & Verified |
| :--- | :--- | :--- |
| **T-301** | `src/social/template_engine.py`, `src/social/__init__.py` | `TemplateRenderResult`, `load_template`, `list_templates`, `parse_english_month_abbr`, `validate_template_date`, `render_template`, exports in `__init__.py` |
| **T-302** | `src/social/verifier.py`, `config/events_calendar.yaml` | `VerificationReport`, `load_events_calendar`, `load_known_handles`, `verify_event_calendar_and_hashtags`, `read_image_exif_date`, `verify_media_exif_against_date`, `verify_handles`, `run_pre_stage_verification`, calendar (`FF46`–`FF48`, `CWT68`–`CWT69`, `PF41`–`PF42`) |
| **T-303** | `src/config.py`, `config/settings.yaml` | `VerificationConfig` attached to `AppConfig.verification` with path fallbacks & defaults |
| **T-304** | `src/platforms/base.py`, `src/platforms/instagram.py` | `stage_post(..., collaborator=None)`, Japanese IG Web selectors & login/publish/404 detection, `read_content("@handle")` profile metadata, `_configure_collaborator` (`<=1.5s`, `Escape` fallback) |
| **T-305** | `src/scheduler/models.py`, `src/scheduler/store.py`, `src/scheduler/worker.py` | `collaborator` & `verification_summary` persisted in `ScheduleJob`/`ScheduleStore`; `ScheduleWorker._build_stage_kwargs` forwards `collaborator` without re-rendering |
| **T-306** | `src/mcp_social_server.py`, `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` | 9 MCP tools (`<=320` chars), `social_stage_post` template/verify/collaborator wiring, `install_global.sh` template & calendar sync, docs updated |

---

## 5. Findings

- **Minor (`M-01`)**: In `src/mcp_social_server.py`, `collaborator=""` (empty string) raises `GuardError` via `validate_and_normalize_mention`, whereas `template_vars={"collaborator": None, ...}` disables the template default (`yaru_tsukumo`). Callers overriding the default to omit a collaborator should pass `None` inside `template_vars`. (Informational / Minor; no code defect.)
