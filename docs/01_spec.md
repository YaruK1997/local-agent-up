# EXIF/媒體檢視 MCP、子目錄找 Coser、孫目錄多批次佇列暨照片自動標記規格 (`v0.6.0`)

## 1. 功能需求

### FR-01: 輪播張數與目錄安全防護 (`src/browser/guards.py`, `src/config.py`, `config/settings.yaml`)
- `SocialConfig` 新增 `max_carousel_items: int = 10`、`max_photo_tags: int = 20`、`max_inbox_depth: int = 2`、`auto_search_coser: bool = True`、`default_photo_tag_scope: str = "first"`。
- `MediaGuard.validate_media_paths()` 強制單篇 `1 <= len(paths) <= max_carousel_items`（超過 `10` 張拋 `GuardError`），支援 `media_inbox/<subdir>/` 與 `<subdir>/<grandchild>/` 內部相對路徑，並嚴格阻擋 `..` 與 symlink 指向 `media_inbox/` 之外（拋 `GuardError`）。

### FR-02: 獨立 EXIF 讀取引擎與子／孫目錄多批次佇列掃描 (`src/social/exif_reader.py`, `src/social/inbox_discovery.py`, `src/social/template_engine.py`, `src/social/verifier.py`)
- `src/social/exif_reader.py`：透過 `Pillow` 讀取圖片 `DateTimeOriginal`（fallback `DateTimeDigitized`/`DateTime`）解析 `(year, month_abbr, day)`、影像幾何（`width`, `height`, `aspect_ratio`, `orientation` 含 EXIF Orientation 旋轉）、相機鏡頭參數（`include_camera_exif=True` 時含 `camera_make/model/lens_model/focal_length/f_number/exposure_time/iso`）；強制預設剝離 `GPSInfo`（`gps_stripped: true`）；整合 `config/events_calendar.yaml` 反查 `matched_event`。
- `src/social/inbox_discovery.py`：掃描 `media_inbox/` 下一層 `<子目錄>` 與 `<子目錄>/<孫目錄>`（最大深度 2 層，曾孫目錄忽略並回報 `max_depth_exceeded_warning`；空孫目錄標 `empty_batch_skipped`；阻擋 `..`/symlink 逃逸）。無孫目錄為單批次、有孫目錄則每個孫目錄為獨立 `PostBatch`（依字典序佇列，同子目錄共享 `coser_search_query`）；剝離日期／場次字樣萃取 `coser_search_query`（並回傳 `event_hint`/`day_hint`）且優先比對 `known_handles.yaml`。
- `src/social/template_engine.py`：`RenderedCaption` 新增 `photo_tag_handle: str | None`（預設啟用：若未顯式傳入空字串關閉，對齊已確認 `coser_handle` 並經 handle 正則驗證）。
- `src/social/verifier.py`：新增輪播多圖直／橫混用軟性告警 `carousel_aspect_warning` 與 `photo_tag_handles` 帳號預檢。

### FR-03: EN/ZH/JA 照片自動標記與 IG 搜尋候選帳號 (`src/platforms/base.py`, `src/platforms/instagram.py`)
- `stage_post(...)` 新增選填 `photo_tag_handles: list[str] | None = None` 與 `photo_tag_scope: str = "first"`（`"first"` | `"all"`，非法值拋 `GuardError`；上限 `20` 人，大小寫無關去重）。於 Caption & Details 頁預覽圖點擊中心 `(50%, 50%)`，支援 EN/ZH-TW/JA 搜尋框精確匹配（逾時 `2.0s` 或無精確匹配／無按鈕則按 `Escape` 收合並回報 `photo_tag_status="manual_required"`）。
- 新增 `search_accounts(query: str, limit: int = 5)`（`limit` 夾制 `1..10`）：於 IG Web 搜尋欄（EN/ZH-TW/JA）輸入 `query`，逾時 `4.0s` 擷取 Top-N 候選帳號（`handle`, `display_name`, `subtitle`, `source`, `match_score`）；遇 `login_required`/2FA 立即暫停交由人工處理；空查詢回報 `search_status="empty_query"`。

### FR-04: 第 10 個唯讀 MCP 工具 `social_inspect_media` 與佇列串接 (`src/scheduler/models.py`, `src/scheduler/worker.py`, `src/mcp_social_server.py`)
- 註冊第 10 個離線唯讀 MCP 工具 `social_inspect_media(path: str | None = None, include_camera_exif: bool = True)`（免開 Chrome、毫秒回傳 EXIF + GPS 脫敏 + 場次反查 + 子／孫目錄多批次佇列與直橫比例警示）。
- 擴充 `social_read(target, limit)` 支援 `target="search:<query>"` 與 `target="inbox_search:<subdir>"`（預設優先比對 `known_handles.yaml` + IG 搜尋，嚴禁盲選直接發文）。
- `social_stage_post` 與 `ScheduledPostJob` / `ScheduleWorker` 串接 `photo_tag_handles`、`photo_tag_scope`、`batch_id`（維持 `0600` + `flock`）。總 MCP 工具數嚴格控制為 **`10 <= 10`**（單描述 `<= 320` 字）。

### FR-05: 文件與 Prompt 範本同步 (`.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `docs/06_deployment_guide.md`)
- 更新 `SKILL.md`、`README.md`、`docs/06_deployment_guide.md` 與 `templates/ig_cosplay_event_post_prompt.md` 反映 10 工具 MCP（新增 `social_inspect_media`）、預設子目錄 IG 搜尋找 Coser、孫目錄多批次逐批確認佇列與照片自動標記。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given `media_paths` 含 11 張圖片或含 `..`/外部 symlink -> When 呼叫 `MediaGuard.validate_media_paths()` -> Then 立即拋出 `GuardError`；1~10 張合規子／孫目錄路徑皆通過驗證。

### AC-02
- Given `media_inbox/` 圖片含 EXIF `DateTimeOriginal` 與 `GPSInfo` -> When 呼叫 `inspect_image_exif()` 或 `social_inspect_media` -> Then 回傳 `(year, month_abbr, day)`、相機參數、幾何方向與 `matched_event`，且強制 `gps_stripped=True` 不含任何 GPS 經緯度。

### AC-03
- Given `media_inbox/<子目錄>/` 含 2 個孫目錄與 1 個空孫目錄 -> When 呼叫 `discover_inbox_batches()` -> Then 依字典序產出 2 筆獨立 `PostBatch`、標記 `empty_batch_skipped`，並從子目錄名稱剝離日期場次產出 `coser_search_query`；超過 2 層曾孫目錄輸出 `max_depth_exceeded_warning`。

### AC-04
- Given `social_read(target="inbox_search:<subdir>", limit=5)` 或 `target="search:<query>"` -> When 呼叫 MCP 工具 -> Then 優先比對 `known_handles.yaml` 並回傳候選清單（`limit` 夾制 `<= 10`）；遇 `login_required`/2FA 暫停；空查詢回 `search_status="empty_query"`。

### AC-05
- Given `ig_cosplay_event_v1` 渲染與 `stage_post` -> When 未顯式停用 `photo_tag_handle` -> Then 預設帶入已確認 `coser_handle` 於預覽圖中心執行 EN/ZH/JA 精確匹配標記並回傳 `photo_tag_status="tagged"`；無匹配或逾時（`> 2.0s`）按 `Escape` 回報 `photo_tag_status="manual_required"`。

### AC-06
- Given 輪播混用直式與橫式圖片 -> When 執行 `social_inspect_media` 或 `verify_before_stage=True` -> Then `verification_report` 回報 `carousel_aspect_warning`，不中斷合法預覽暫存。

### AC-07
- Given 排程任務含 `photo_tag_handles`、`photo_tag_scope`、`batch_id` -> When 寫入 `schedule_queue.json` 並由 `ScheduleWorker` 載入 -> Then 完整保留欄位並維持 `0600` 權限與 `fcntl.flock` 互斥。

### AC-08
- Given `src.mcp_social_server` 啟動 -> When 呼叫 `tools/list` -> Then 精確回傳 `10` 個工具（含 `social_inspect_media`），每項描述 `<= 320` 字，且維持 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段門鎖。

### AC-09
- Given 檢視 `SKILL.md`、`README.md`、`docs/06_deployment_guide.md`、`templates/ig_cosplay_event_post_prompt.md` -> When 核對工具數與工作流 -> Then 完整同步 10 工具（含 `social_inspect_media`）、孫目錄多批次佇列與照片自動標記 SOP。

## 3. 七大類邊界條件

### EC-01
- [空值／缺失] 顯式停用 `photo_tag_handle`（`""` / `[]`）時跳過照片標記步驟，完全向後相容。

### EC-02
- [空值／缺失] `media_paths` 為空陣列拋 `GuardError`；空孫目錄跳過並標記 `empty_batch_skipped`。

### EC-03
- [極大值／溢位] 單篇 `media_paths` 超過 `10` 張時拋出 `GuardError`。

### EC-04
- [極大值／溢位] 單張照片標記超過 `20` 人拋 `GuardError`；`search` 的 `limit` 夾制於 `1..10`。

### EC-05
- [非法格式] `photo_tag_handle` 不符 IG handle 規則（非法字元、`..`、結尾 `.`）時拋 `GuardError`。

### EC-06
- [非法格式] `photo_tag_scope` 非 `first`/`all` 或 `inbox_search`/`path` 含 `..`/外部 symlink 拋 `GuardError`。

### EC-07
- [逾時／斷線] 照片標記搜尋逾時（`> 2.0s`）或無精確匹配時按 `Escape` 收合並回報 `photo_tag_status="manual_required"`。

### EC-08
- [逾時／斷線] 帳號預檢或 `search_accounts` 逾時（`> 4.0s`）時標記 `timeout_unverified` / `search_status="timeout"`，不假報成功。

### EC-09
- [資料遺失／損毀] 圖片損毀或無 EXIF 時標記 `exif_status="corrupted"|"missing"` 並記錄軟性告警，不崩潰。

### EC-10
- [資料遺失／損毀] 輪播混用直式與橫式圖片時於報告列出 `carousel_aspect_warning`。

### EC-11
- [併發／冪等] 重複傳入相同 `photo_tag_handle`（大小寫不同）自動去重僅標記一次。

### EC-12
- [併發／冪等] `local_queue` 存檔保留 `photo_tag_handles`、`photo_tag_scope`、`batch_id` 並維持 `0600` + `fcntl.flock`。

### EC-13
- [權限／風控] 目標帳號禁止標記或 UI 無標記按鈕時降級回報 `photo_tag_status="manual_required"`，絕不誤觸發佈。

### EC-14
- [權限／風控] 嚴格維持 `10 <= 10` 工具（單描述 `<= 320` 字）與每批次獨立 `confirm_token` 兩階段人工核可。

### EC-15
- [資料遺失／損毀] 子目錄名稱剝離日期與場次後為空（如 `FF47_Day3`）時回報 `search_status="empty_query"`。

### EC-16
- [權限／風控] IG 搜尋候選清單僅供人工確認選擇，遇 `login_required`/2FA 立即暫停交由人類於可見 Chrome 處理。

### EC-17
- [極大值／溢位] 超過 2 層深度（曾孫目錄）不遞迴掃描並回報 `max_depth_exceeded_warning`。

### EC-18
- [併發／冪等] 多批次佇列單批失敗或略過時不污染其餘批次狀態。

### EC-19
- [權限／風控] `social_inspect_media` 強制預設剝離 `GPSInfo`（`gps_stripped=True`），阻擋 `media_inbox/` 外路徑存取。

## 4. 非功能需求

### NFR-01
- MCP 總工具數維持 `10 <= 10`（含 `social_inspect_media`），單工具描述 `<= 320` 字元。

### NFR-02
- `social_inspect_media` 純離線執行（0 Chrome 啟動）耗時 `<= 1.0s`；單次照片標記逾時上限 `2.0s`、IG 搜尋逾時上限 `4.0s`。

### NFR-03
- 全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、全數 19 項邊界條件對應率 `100%`。

### NFR-04
- EN / ZH-TW / JA 三語系 IG 搜尋與照片標記皆有離線確定性 Mock 測試，Stage 3B R3 雙跑 0 Flaky。

### NFR-05
- Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、`0` 豁免、既有測試與新套件 100% 通過。
