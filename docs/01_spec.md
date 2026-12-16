# IG 文案範本、場次/EXIF/`@帳號`防錯校驗暨日文介面規格 (`v0.3.0`)

## 1. 功能需求

### FR-01: 文案範本引擎與 SSOT (`src/social/template_engine.py`, `src/social/__init__.py`)
- 載入 `templates/*.yaml`（預設 `ig_cosplay_event_v1`），接收 `template_id` 與 `template_vars`（`year`, `month_abbr`, `day`, `event_code`, `day_num`, `coser_handle`, 選填 `extra_hashtags`, `collaborator`, `photo_tag_handle`）。
- SSOT：由 `event_code`（`^[A-Za-z]{1,8}[0-9]{1,4}$`）衍生 `#{event_code_lower}`，經 `build_caption()` 強制 `<=30` tags、`<=20` mentions、`<=2200` 字；驗證型別、正則、真實曆法與 `validate_and_normalize_mention`；殘留 `{`/`}` 或未知鍵拋 `GuardError`。

### FR-02: 場次日曆 × EXIF 校驗 (`src/social/verifier.py`, `config/events_calendar.yaml`)
- `events_calendar.yaml`（`FF46`–`FF48`, `CWT68`–`CWT69`, `PF41`–`PF42`）；驗 `(year, month_abbr, day)` 吻合 `event_code+Day{day_num}` 且無錯置標籤；Pillow `getexif()` 讀 `DateTimeOriginal`（無標 `missing`），差 `> exif_max_day_diff`（預設 `1`）記嚴重警示（`strict_verify=true` 拋 `GuardError`）。

### FR-03: `@帳號` 預檢、協作者與日文介面 (`src/social/verifier.py`, `src/platforms/instagram.py`)
- 帳號預檢（`<=5.0s`）：`read_content("@<handle>")` 偵測 EN/ZH/JA 404、取 `display_name`/`bio_summary` 比對選填 `known_handles.yaml`；未登入/2FA 立即暫停。
- 日文介面：`作成`/`新規投稿`/`投稿`/`次へ`/`シェア`/`スケジュール`/`詳細設定`/`切り抜きを選択`/`元のサイズ`/`この投稿を予約する`/`日時指定`/`キャプションを入力`；`collaborator` 選配（`<=1.5s` 精確點選或 `Escape` 回 `manual_required`）。

### FR-04: 9 工具 MCP 與全域同步 (`src/mcp_social_server.py`, `src/config.py`, `src/scheduler/`, `scripts/install_global.sh`)
- 維持 `9` 工具（`<=10`）與描述 `<=320` 字；擴充 `social_stage_post` 支援 `template_id`, `template_vars`, `collaborator`, `verify_before_stage=True`，回傳 `verification_report` + 截圖 + `confirm_token`。
- `src/config.py` 增 `VerificationConfig`；`ScheduleJob`/`ScheduleStore`/`ScheduleWorker` 保留 `collaborator` 與 `verification_summary`；`install_global.sh` 同步 `templates/` 與 `events_calendar.yaml`。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given `ig_cosplay_event_v1` 與 `2026 Aug. 23 FF47 Day3 @nozomi_cosp` -> When `render_template` -> Then 產出正文與 `#cosplay #ff47 #コスプレ`。

### AC-02
- Given `event_code="CWT68"` + `extra_hashtags=["攝影"]` -> When `render_template` -> Then 含 `#cwt68 #攝影`、無重複、無殘留 `{`/`}`。

### AC-03
- Given `FF47 Day3` (`2026-08-23`) + EXIF `2026:08:23` -> When 校驗 -> Then `calendar_status="matched"`, `exif_status="matched"`, `warnings=[]`。

### AC-04
- Given 日期不符/`#ff46` 錯置/EXIF `2026-08-10` -> When 校驗 -> Then 回 `mismatch` + `severe_issues`（`strict_verify=true` 拋 `GuardError`）。

### AC-05
- Given `@nozomi_cosp` 正常頁 vs `Sorry, this page isn't available` -> When `verify_handles` -> Then 分別標 `verified`（含 `display_name`）與 `not_found`。

### AC-06
- Given 日文 IG Web (`作成`/`次へ`/`シェア`/`詳細設定`/`スケジュール`/`キャプションを入力`) -> When `check_session` 與 `stage_post`/`publish_staged` -> Then 辨識 `authenticated` 並完成發文/排程。

### AC-07
- Given `collaborator="yaru_tsukumo"` -> When `InstagramWebAdapter.stage_post` -> Then 精確點擊回 `invited`；無按鈕/逾時回 `manual_required`。

### AC-08
- Given `local_queue` 含 `collaborator` 與 `verification_summary` -> When `ScheduleWorker` 執行 -> Then 不重渲染原文案並轉傳 `collaborator`。

### AC-09
- Given `social_stage_post` 帶 `template_id`/`template_vars`/`collaborator` -> When 呼叫 MCP -> Then 先渲染預檢並回 `verification_report` + `confirm_token`，待 `social_publish_staged` 才發佈/排程。

### AC-10
- Given `social_browser` MCP -> When `list_tools` 與 `install_global.sh` -> Then 精確 `9` 工具（`<=320` 字）且同步 `templates/` 與 `events_calendar.yaml`。

## 3. 七大類邊界條件

### EC-01
- [空值/缺失] 未知 `template_id`、缺必填欄或未知鍵拋 `GuardError`。

### EC-02
- [空值/缺失] 無 EXIF `DateTimeOriginal` 僅標 `missing`，不阻擋發文/排程。

### EC-03
- [極大值/溢位] 合併 Hashtags `>30` 或渲染總長 `>2200` 字元拋 `GuardError`。

### EC-04
- [極大值/溢位] 合併 `@mentions` 超過 `20` 個拋 `GuardError`。

### EC-05
- [非法格式] 殘留 `{`/`}`、`event_code` 或 `coser_handle`/`collaborator` 不符格式拋 `GuardError`。

### EC-06
- [非法格式] `(year, month_abbr, day)` 無效曆法日期（如 `Feb. 30`）或未知月份縮寫拋 `GuardError`。

### EC-07
- [逾時/斷線] 預檢 CDP 斷線或逾時（`>5s`）標 `timeout_unverified` 附警示，禁假報通過。

### EC-08
- [逾時/斷線] 協作者搜尋逾時（`>1.5s`）或無精確匹配按 `Escape` 收合並回 `manual_required`。

### EC-09
- [資料遺失/損毀] `events_calendar.yaml` 或範本損毀拋 `GuardError`，禁靜默回 `verified=true`。

### EC-10
- [資料遺失/損毀] 日曆查無 `event_code` 標 `calendar_status="unknown_event"` 提示人工確認。

### EC-11
- [併發/冪等] 多筆同範本排程存檔保留已渲染 `caption`、`verification_summary`、`collaborator`，不重渲染。

### EC-12
- [併發/冪等] 未傳 `template_id` 時 `social_stage_post` 與 `v0.2.0` 100% 相容。

### EC-13
- [權限/風控] `verify_before_stage` 遇未登入/2FA 暫停交人工（`PAUSED_AUTH_REQUIRED`），絕不繞過。

### EC-14
- [權限/風控] `verification_report` 含嚴重警示仍須人類確認才可 `publish_staged`（`strict_verify=true` 阻擋）。

## 4. 非功能需求

### NFR-01
- MCP 總工具數維持 `9` 個（`<=10`），單工具描述 `<=320` 字元。

### NFR-02
- 全專案行覆蓋 `>=80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>=90%`、7 類 14 項邊界對應率 `100%`。

### NFR-03
- 帳號預檢與 EXIF 讀取具離線 Mock 確定性測試，Stage 3B R3 雙跑 0 Flaky。

### NFR-04
- 日文（`ja`）、英文（`en`）、繁體中文（`zh-TW`）IG Web 介面均通過 `check_session()` 與 `stage_post`/`publish_staged`。

### NFR-05
- Stage 4 0 Secrets / 0 Critical-High-Medium 弱點、兩階段確認、`0600` 佇列、`test_guards_and_bridge.py` 7 項全過。

## 5. `FR × NFR` 衝突決策
- 9 工具上限 vs 範本/預檢：不增第 10 工具，改擴充 `social_stage_post` 選填參數。
- 嚴格校驗 vs 無 EXIF/查無場次：格式/YAML 損毀必拋 `GuardError`；無 EXIF/查無場次預設降級為報告警示（`strict_verify=true` 才阻擋）。
- 既有架構保護：不更動 `src/browser/guards.py` 與 `src/gemini_bridge.py`。

## 6. 追溯矩陣 (`T-R{1|2}-{AC|EC}`)
- `test_template_engine.py`: `T-R1-AC01..02`, `T-R2-EC01,03,04,05,06,09`
- `test_event_and_account_verifier.py`: `T-R1-AC03..05`, `T-R2-EC02,07,09,10,13,14`
- `test_ig_japanese_and_collab.py`: `T-R1-AC06..07`, `T-R2-EC08`
- `test_mcp_v03_template_verify.py`: `T-R1-AC08..10`, `T-R2-EC11,12,13,14`
- `test_guards_and_bridge.py` + `v0.2.0` 既有測試: 7 項及既有全套回歸通過
