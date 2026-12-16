# IG 文案範本、場次/EXIF/`@帳號`防錯校驗暨日文介面規格 (`v0.3.0`)

## 1. 功能需求

### FR-01: 文案範本引擎與單一來源防呆 (`src/social/template_engine.py`, `src/social/__init__.py`)
- 載入 `templates/*.yaml`（預設 `ig_cosplay_event_v1`），接收 `template_id` 與 `template_vars`（`year`, `month_abbr`, `day`, `event_code`, `day_num`, `coser_handle`, 選填 `extra_hashtags`, `collaborator`, `photo_tag_handle`）。
- **單一來源衍生（SSOT）**：由 `event_code`（`^[A-Za-z]{1,8}[0-9]{1,4}$`）自動衍生 `event_code_lower` 產生 `#{event_code_lower}`，合併 `hashtags_template` 與 `extra_hashtags` 後經 `build_caption()` 強制 `<=30` hashtags、`<=20` mentions、`<=2200` 字元。
- 強制驗證型別、正規表達式、有效曆法日期及 `validate_and_normalize_mention`；渲染後掃描殘留 `{`/`}` 或未知欄位立即拋 `GuardError`。

### FR-02: 場次日曆 × 圖片 EXIF 交叉校驗 (`src/social/verifier.py`, `config/events_calendar.yaml`)
- 建立 `config/events_calendar.yaml`（含 `FF46`–`FF48`, `CWT68`–`CWT69`, `PF41`–`PF42` 等 `dates: {Day1..DayN}`）。
- 檢核 `(year, month_abbr, day)` 是否與 `event_code + Day{day_num}` 日期完全吻合，且實際 Hashtag 無跨場次錯置（如正文 `FF48` 卻含 `#ff47`）。
- 透過 Pillow `getexif()` 讀取圖片 EXIF `DateTimeOriginal`（軟性檢查：無 EXIF 標註 `exif_status="missing"` 不阻擋）；若拍攝日期與場次日期差距 `> exif_max_day_diff`（預設 `1` 天），於 `verification_report` 產生嚴重警示（`strict_verify=true` 時拋 `GuardError`）。

### FR-03: `@帳號` 預檢、協作者與 IG 日文介面適配 (`src/social/verifier.py`, `src/platforms/instagram.py`)
- **帳號預檢（逾時 `<=5.0s`）**：呼叫 `read_content("@<handle>")` 驗證帳號存在（偵測 EN/ZH/JA 404/無效頁面標記），擷取 `display_name`/`bio_summary` 並可選比對 `known_handles.yaml`；遇 `login_required`/`human_verification_required` 立即暫停交人工（絕不繞過）。
- **IG 日文 (`ja`) 介面完整適配**：補齊 `CREATE_LABELS` (`"作成"`, `"新規投稿"`, `"新しい投稿"`)、`POST_SUBMENU_LABELS` (`"投稿"`)、`NEXT_LABELS` (`"次へ"`)、`SHARE_LABELS` (`"シェア"`)、`SCHEDULE_LABELS` (`"スケジュール"`, `"予約投稿"`)、`ADVANCED_SETTINGS_LABELS` (`"詳細設定"`)、`CROP_BUTTON_LABELS` (`"切り抜きを選択"`, `"サイズを選択"`)、`CROP_OPTION_MAP["original"]` (`"元のサイズ"`, `"オリジナル"`)、`SCHEDULE_TOGGLE_SELECTORS` (`"この投稿を予約する"`, `"日時指定"`, `"投稿を予約"`)、`caption_selectors` (`"キャプションを入力"`, `"キャプション"`) 及日文登入/成功訊息。
- **協作者 (`collaborator`) 選配支援**：`stage_post` 支援 `collaborator: str | None = None`，先驗格式再點擊協作者按鈕並於 `<=1.5s` 精確匹配點選，未找到或逾時按 `Escape` 收合並回報 `collaborator_status="manual_required"`。

### FR-04: 9 工具 MCP 擴充、佇列保存與全域同步 (`src/mcp_social_server.py`, `src/config.py`, `src/scheduler/`, `scripts/install_global.sh`)
- **嚴格維持 `9` 個 MCP 工具（`<=10`）與單工具描述 `<=320` 字元**，不新增第 10 個工具；擴充 `social_stage_post` 支援 `template_id`, `template_vars`, `collaborator`, `verify_before_stage=True`，並回傳結構化 `verification_report` + 截圖 + `confirm_token`。
- `src/config.py` 新增 `VerificationConfig`（`templates_dir`, `events_calendar_path`, `known_handles_path`, `verify_before_stage`, `strict_verify`, `exif_max_day_diff: 1`, `handle_check_timeout_sec: 5.0`）。
- `ScheduleJob` / `ScheduleStore` / `ScheduleWorker` 保存 `collaborator` 與 `verification_summary`；`install_global.sh` 同步 `templates/` 與 `config/events_calendar.yaml` 至 `~/.local-agent-up/`，更新 `SKILL.md` 與 `README.md`。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given `template_id="ig_cosplay_event_v1"` 與完整變數 (`year=2026, month_abbr="Aug.", day=23, event_code="FF47", day_num=3, coser_handle="nozomi_cosp"`) -> When `render_template` -> Then 產出標準格式文案與 `#cosplay #ff47 #コスプレ`（`#ff47` 由 `event_code` 自動衍生）。

### AC-02
- Given `event_code="CWT68"` 合併 `extra_hashtags=["攝影"]` -> When `render_template` -> Then Hashtag 含 `#cwt68` 且與正文 `CWT68` 一致、無重複、無殘留 `{`/`}`。

### AC-03
- Given `FF47 Day3` (`2026-08-23`) 與相片 EXIF `2026:08:23 14:30:00` -> When `run_pre_stage_verification` -> Then `calendar_status="matched"`、`exif_status="matched"`、`warnings=[]`。

### AC-04
- Given 文案日期為 `2026-08-24`（與 `FF47 Day3` 不符）或含 `#ff46` 跨場次標籤，或 EXIF 為 `2026-08-10` -> When 校驗 -> Then 回報 `calendar_status="mismatch"` / `exif_status="mismatch"` 與 `severe_issues`（`strict_verify=true` 拋 `GuardError`）。

### AC-05
- Given `@nozomi_cosp` 回傳正常頁且（若有）符合 `known_handles.yaml` -> When `verify_handles` -> Then 回報 `status="verified"` 與 `display_name`；若回傳 `Sorry, this page isn't available` 則標記 `status="not_found"` 為嚴重警示。

### AC-06
- Given 日文介面 IG Web（`"作成"` / `"次へ"` / `"シェア"` / `"詳細設定"` / `"スケジュール"` / `"この投稿を予約する"` / `"キャプションを入力"`） -> When `check_session` 與 `stage_post` / `publish_staged` -> Then 正確回傳 `authenticated` 並完成日文版發文與原生排程兩階段流程。

### AC-07
- Given `collaborator="yaru_tsukumo"` -> When `InstagramWebAdapter.stage_post` -> Then 精確匹配點擊回傳 `collaborator_status="invited"`；找不到按鈕時回傳 `collaborator_status="manual_required"`（不靜默失敗）。

### AC-08
- Given `ScheduleStore` 建立含 `collaborator` 與 `verification_summary` 之 `local_queue` 任務 -> When `ScheduleWorker` 到期執行 -> Then 不重渲染原確認文案且轉傳 `collaborator` 至 `stage_post`。

### AC-09
- Given `social_stage_post` 傳入 `template_id`、`template_vars`、`collaborator` -> When 呼叫 MCP -> Then 先渲染與預檢，回傳含 `verification_report`、`screenshot_path`、`confirm_token`；僅於呼叫 `social_publish_staged(confirm_token)` 後才發佈/轉 `SCHEDULED`。

### AC-10
- Given `social_browser` MCP Server -> When `list_tools` 與 `install_global.sh` -> Then 工具數嚴格為 `9`（描述 `<=320` 字）且同步 `templates/` 與 `config/events_calendar.yaml` 至全域目錄。

## 3. 七大類邊界條件

### EC-01
- [空值/缺失] 未知 `template_id` 或缺少必填欄位（如 `coser_handle`, `event_code`）或未知鍵拋 `GuardError`。

### EC-02
- [空值/缺失] 圖片無 EXIF `DateTimeOriginal` 時僅記錄 `exif_status="missing"`，不阻擋合法排程或發文。

### EC-03
- [極大值/溢位] 範本預設標籤加 `extra_hashtags` 超過 `30` 個或渲染後總字元 `>2200` 拋 `GuardError`。

### EC-04
- [極大值/溢位] `template_vars` 與外部參數合併後總 `@mentions` 超過 `20` 個拋 `GuardError`。

### EC-05
- [非法格式] 渲染後殘留 `{` / `}` 佔位符、`event_code` 或 `coser_handle` / `collaborator` 不符格式拋 `GuardError`。

### EC-06
- [非法格式] `(year, month_abbr, day)` 為無效曆法日期（如 `Feb. 30`）或無法解析月份縮寫拋 `GuardError`。

### EC-07
- [逾時/斷線] 帳號預檢 CDP 斷線或查詢逾時（`>5s`）標記 `status="timeout_unverified"` 並附警示，禁止假報已驗證。

### EC-08
- [逾時/斷線] 協作者搜尋逾時（`>1.5s`）或無精確匹配按 `Escape` 收合浮層並回報 `collaborator_status="manual_required"`。

### EC-09
- [資料遺失/損毀] `config/events_calendar.yaml` 或範本 YAML 損毀（無效 YAML 或非 mapping）拋 `GuardError`，絕不靜默回傳 `verified=true`。

### EC-10
- [資料遺失/損毀] 場次日曆查無該 `event_code` 時標記 `calendar_status="unknown_event"` 提示人工確認。

### EC-11
- [併發/冪等] 多筆同範本排程經 `local_queue` 存檔保留已渲染 `caption`、`verification_summary` 與 `collaborator`，Worker 執行不重渲染。

### EC-12
- [併發/冪等] 未傳 `template_id` 時 `social_stage_post` 維持 `v0.2.0` 完全相容行為。

### EC-13
- [權限/風控] `verify_before_stage` 遇 `login_required` 或 `human_verification_required` 立即暫停交人工（`PAUSED_AUTH_REQUIRED`），絕不繞過。

### EC-14
- [權限/風控] `verification_report` 含嚴重警示（場次/EXIF 不符或帳號 `404`）仍須經人工確認才可 `publish_staged`（`strict_verify=true` 直接阻擋 staging）。

## 4. 非功能需求

### NFR-01
- MCP 總工具數維持 `9` 個（`<=10`），單工具描述 `<=320` 字元。

### NFR-02
- 全專案行覆蓋 `>=80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>=90%`、7 大類 14 項邊界條件對應率 `100%`。

### NFR-03
- 帳號預檢與 EXIF 讀取皆具離線 Mock 確定性測試，Stage 3B R3 雙跑 0 Flaky。

### NFR-04
- 日文（`ja`）、英文（`en`）、繁體中文（`zh-TW`）IG Web 介面皆通過 `check_session()` 與 `stage_post`/`publish_staged`。

### NFR-05
- Stage 4 資安掃描 0 Secrets / 0 Critical-High-Medium 弱點、嚴守兩階段確認與 `0600` 佇列、`test_guards_and_bridge.py` 7 項全過。

## 5. `FR × NFR` 衝突決策
- **9 工具預算 vs 範本/驗證功能**：不新增第 10 個工具，改以選填參數擴充 `social_stage_post`（維持 `Gemma 4 E4B` 工具清單精簡）。
- **嚴格校驗 vs 無 EXIF/查無場次照片**：僅格式錯誤與 YAML 損毀立即拋 `GuardError`；無 EXIF 或查無場次日曆預設降級為報告警示交由兩階段人工覆核，僅 `strict_verify=true` 時強制阻擋。
- **既有架構保護**：不修改 `src/browser/guards.py` 與 `src/gemini_bridge.py`，所有新功能模組化於 `src/social/` 與擴充欄位。

## 6. 追溯矩陣 (`T-R{1|2}-{AC|EC}`)
- `tests/test_template_engine.py` -> `T-R1-AC-01`, `T-R1-AC-02`, `T-R2-EC-01`, `T-R2-EC-03`, `T-R2-EC-04`, `T-R2-EC-05`, `T-R2-EC-06`, `T-R2-EC-09`
- `tests/test_event_and_account_verifier.py` -> `T-R1-AC-03`, `T-R1-AC-04`, `T-R1-AC-05`, `T-R2-EC-02`, `T-R2-EC-07`, `T-R2-EC-09`, `T-R2-EC-10`, `T-R2-EC-13`, `T-R2-EC-14`
- `tests/test_ig_japanese_and_collab.py` -> `T-R1-AC-06`, `T-R1-AC-07`, `T-R2-EC-08`
- `tests/test_mcp_v03_template_verify.py` -> `T-R1-AC-08`, `T-R1-AC-09`, `T-R1-AC-10`, `T-R2-EC-11`, `T-R2-EC-12`, `T-R2-EC-13`, `T-R2-EC-14`
- `tests/test_guards_and_bridge.py` + `v0.2.0` 既有測試 -> 向後相容與 7 項全過驗證
