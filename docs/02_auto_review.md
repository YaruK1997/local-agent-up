# Stage 2 Gate 2 自動規範對齊審查報告 (`v0.6.0` — `T-606`)

- **審查角色**：`W4_REVIEWER_TESTER`（100% Clean-Room Mode）
- **審查基準**：`docs/01_spec.md`、`docs/01_plan.md`、Payload `REV-STAGE2-8c7c13` & `REV-STAGE2-0ddb87`
- **比對基準線**：`cp/CP-1-20261217_123530` .. `9fe9489b8f51a2d0a0bb4be578732442565cb1d4`
- **最終結論**：**`PASS`**（`Critical: 0`、`Important: 0`、`Minor: 2`）

---

## 0. 四大維度審查總覽 (ASCII)

```text
+-----------------------------------------------------------------------------+
| Gate 2 Alignment Audit (v0.6.0 / T-606)                     Verdict: PASS   |
+-----------------------------------------------------------------------------+
| [1] AC Alignment (AC-01 ~ AC-09)       ==> PASS (9/9 全數對齊實作與文件)    |
| [2] EC Coverage  (EC-01 ~ EC-19)       ==> PASS (19/19 七大類邊界皆已覆蓋)  |
| [3] NFR & Arch   (NFR-01 ~ NFR-05)     ==> PASS (10<=10工具, max 178<=320字) |
| [4] Plan Trace   (T-601 ~ T-605)       ==> PASS (15 檔案嚴格對齊分工邊界)   |
+-----------------------------------------------------------------------------+
```

---

## 1. AC Alignment (`AC-01` ~ `AC-09`)

| AC ID | 驗收重點 | 實作驗證依據 | 結果 |
| :--- | :--- | :--- | :--- |
| **AC-01** | `media_paths` 超過 10 張或含 `..`/外部 symlink 立即拋 `GuardError`；1~10 張子／孫目錄合規路徑通過 | `src/browser/guards.py` L59-122（`validate_inbox_subpath` 檢查 `".." in raw_path.parts` 與 `resolved.relative_to(inbox_root)`；`validate_media_paths` 檢查 `len(paths) > self._max_carousel_items`（預設 `10`）） | **PASS** |
| **AC-02** | EXIF `DateTimeOriginal`、相機參數、幾何方向與 `matched_event` 解析，強制 `gps_stripped=True` | `src/social/exif_reader.py` L50, L193-343（`_TAG_GPS_INFO = 34853` 與 `GPS*` 標籤過濾且不呼叫 GPS IFD；支援 Orientation 5-8 旋轉互換寬高；`_lookup_event_by_date` 反查 `events_calendar.yaml`） | **PASS** |
| **AC-03** | `<subdir>/<grandchild>` 字典序多批次佇列、空孫目錄 `empty_batch_skipped`、萃取 `coser_search_query`、>2 層 `max_depth_exceeded_warnings` | `src/social/inbox_discovery.py` L70-97, L243-471（依名稱排序、`empty_batch_skipped`、`extract_coser_query` 剝離日期場次並輸出 `event_hint`/`day_hint`、`max_depth=2` 阻擋第 3 層遞迴並記錄警告） | **PASS** |
| **AC-04** | `social_read(target="inbox_search:<subdir>" \| "search:<query>")` 優先比對 `known_handles.yaml`、`limit` 夾制 `<= 10`、遇 `login_required`/2FA 暫停、空查詢回 `empty_query` | `src/mcp_social_server.py` L229-316；`src/platforms/instagram.py` L1006-1220（`clamped_limit = max(1, min(int(limit), 10))`、`known_candidates` 優先合併、認證異常即時暫停、空查詢回 `search_status="empty_query"`） | **PASS** |
| **AC-05** | `ig_cosplay_event_v1` 預設帶入 `coser_handle` 至 `photo_tag_handle`；中心點擊 EN/ZH/JA 精確匹配標記；逾時 `> 2.0s` 或失敗按 `Escape` 回報 `manual_required` | `src/social/template_engine.py` L254-271；`src/platforms/instagram.py` L791-1004, L1430-1437（`timeout_ms=2000`、`_safe_escape`、禁止誤觸 Share/Schedule、降級回 `manual_required`） | **PASS** |
| **AC-06** | 輪播混用直／橫圖時於 `social_inspect_media` 與 `verification_report` 回報 `carousel_aspect_warning`，不中斷預覽暫存 | `src/social/inbox_discovery.py` L219-224；`src/social/verifier.py` L59, L400-436, L754-759（計算 `carousel_aspect_warning` 並寫入 `warnings` 與報告欄位，未觸發 `severe_issues` 中斷） | **PASS** |
| **AC-07** | 排程任務完整保留 `photo_tag_handles`、`photo_tag_scope`、`batch_id`，並維持 `0600` 與 `fcntl.flock` | `src/scheduler/models.py` L59-73；`src/scheduler/store.py` L28, L48-84；`src/mcp_social_server.py` L501-528；`src/scheduler/worker.py` L71-94 | **PASS** |
| **AC-08** | `tools/list` 精確回傳 10 工具（含 `social_inspect_media`），單描述 `<= 320` 字，維持 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段門鎖 | 實際執行 `.venv/bin/python` 檢查 `mcp.list_tools()`：`TOOL_COUNT=10`、最長描述 `178` 字（`social_stage_post`），`_apply_photo_tags` 執行於截圖與 `approvals.register` 之前 | **PASS** |
| **AC-09** | `SKILL.md`、`README.md`、`docs/06_deployment_guide.md`、`templates/ig_cosplay_event_post_prompt.md` 完整同步 10 工具、孫目錄佇列與照片標記 SOP | `grep -c 'social_inspect_media'` 分別為 2 / 7 / 2（`SKILL.md` 亦含 `social_inspect_media` 與 `10 tools`、`inbox_search:<subdir>`、`photo_tag_handles`、`batch_id`） | **PASS** |

---

## 2. EC Coverage (`EC-01` ~ `EC-19`，七大類邊界條件)

| 類別 | EC ID | 規範要求 | 實作對位與驗證 |
| :--- | :--- | :--- | :--- |
| 空值／缺失 | **EC-01** | 顯式停用 `photo_tag_handle`（`""` / `[]`）跳過照片標記 | `template_engine.py` L254-257（`""`/`"none"` 設為 `None`）；`mcp_social_server.py` L385-390；`instagram.py` L895-900（回傳 `photo_tag_status="skipped"`） |
| 空值／缺失 | **EC-02** | `media_paths` 空陣列拋 `GuardError`；空孫目錄標 `empty_batch_skipped` | `guards.py` L93-94；`inbox_discovery.py` L290-291, L344-345 |
| 極大值／溢位 | **EC-03** | 單篇 `media_paths` 超過 10 張拋 `GuardError` | `guards.py` L95-99（`len(paths) > self._max_carousel_items`） |
| 極大值／溢位 | **EC-04** | 單張標記超過 20 人拋 `GuardError`；`search` `limit` 夾制 `1..10` | `instagram.py` L240-243, L1023；`mcp_social_server.py` L230, L400-404 |
| 非法格式 | **EC-05** | `photo_tag_handle` 不符 IG handle 規則拋 `GuardError` | `caption_builder.py` L61-81；`template_engine.py` L183-184；`instagram.py` L235；`mcp_social_server.py` L394 |
| 非法格式 | **EC-06** | `photo_tag_scope` 非 `first`/`all` 或路徑含 `..`/外部 symlink 拋 `GuardError` | `guards.py` L62-85；`inbox_discovery.py` L58-67；`instagram.py` L1259-1262；`mcp_social_server.py` L407-410 |
| 逾時／斷線 | **EC-07** | 照片標記逾時（`> 2.0s`）或無精確匹配按 `Escape` 回報 `manual_required` | `instagram.py` L791-796, L803, L938-972（`timeout_ms=2000` + `_safe_escape` + `_record_manual`） |
| 逾時／斷線 | **EC-08** | 帳號預檢或 `search_accounts` 逾時（`> 4.0s`）標記 `timeout_unverified` / `timeout` | `verifier.py` L537-557；`instagram.py` L1010, L1143-1161, L1204；`mcp_social_server.py` L304 |
| 資料遺失／損毀 | **EC-09** | 圖片損毀或無 EXIF 標記 `corrupted`/`missing` 且不崩潰 | `exif_reader.py` L204-215, L317；`verifier.py` L343-396 |
| 資料遺失／損毀 | **EC-10** | 輪播混用直橫圖列出 `carousel_aspect_warning` | `inbox_discovery.py` L220-224；`verifier.py` L400-436 |
| 併發／冪等 | **EC-11** | 重複傳入相同 `photo_tag_handle`（大小寫不同）去重僅標記一次 | `instagram.py` L232-239；`mcp_social_server.py` L392-398 |
| 併發／冪等 | **EC-12** | `local_queue` 保留新欄位並維持 `0600` + `fcntl.flock` | `store.py` L48-84；`mcp_social_server.py` L518-527 |
| 權限／風控 | **EC-13** | 禁止標記或無按鈕時降級 `manual_required`，絕不誤觸發佈 | `instagram.py` L106-113, L821, L838-843（顯式排除 `SHARE_LABELS + SCHEDULE_LABELS` 與 `_TAG_DISALLOWED_MARKERS`） |
| 權限／風控 | **EC-14** | 嚴格維持 `10 <= 10` 工具（`<= 320` 字）與獨立 `confirm_token` 核可 | `mcp_social_server.py`（10 工具，`max_desc=178`）；`instagram.py` L1456-1520 |
| 資料遺失／損毀 | **EC-15** | 子目錄剝離日期場次後為空（如 `FF47_Day3`）回 `search_status="empty_query"` | `inbox_discovery.py` L84-97；`mcp_social_server.py` L240-252 |
| 權限／風控 | **EC-16** | IG 搜尋候選僅供人工確認，遇 `login_required`/2FA 立即暫停 | `instagram.py` L1025-1041；`mcp_social_server.py` L261-277；`SKILL.md` L21 |
| 極大值／溢位 | **EC-17** | 超過 2 層深度（曾孫目錄）不遞迴掃描並回報 `max_depth_exceeded_warnings` | `inbox_discovery.py` L311-325（`max_depth=2`） |
| 併發／冪等 | **EC-18** | 多批次佇列單批失敗或略過不污染其餘批次狀態 | `inbox_discovery.py` L226-345（各 `PostBatch` 獨立產出）；`mcp_social_server.py`（各批次獨立暫存與 `confirm_token`） |
| 權限／風控 | **EC-19** | `social_inspect_media` 強制剝離 `GPSInfo`（`gps_stripped=True`），阻擋越界存取 | `exif_reader.py` L222-227, L324；`mcp_social_server.py` L172, L185 |

---

## 3. NFR & Architecture (`NFR-01` ~ `NFR-05`)

- **NFR-01（10 工具預算 & 描述長度 `<= 320` 字）**：**PASS**。經 `.venv/bin/python` 實測 `src.mcp_social_server.mcp.list_tools()`，共 **10** 個工具（`browser_open` 61、`browser_snapshot` 83、`browser_act` 79、`browser_upload` 79、`browser_screenshot` 111、`social_inspect_media` 159、`social_read` 122、`social_stage_post` 178、`social_publish_staged` 97、`social_schedule_manage` 119），全數遠低於 `320` 字上限。
- **NFR-02（純離線延遲與逾時上限）**：**PASS**。`social_inspect_media` 完全不呼叫 `controller.connect()`（0 Chrome 啟動）；照片標記搜尋預設 `timeout_ms=2000`（`<= 2.0s`）；`search_accounts` 預設 `timeout_ms=4000`（`<= 4.0s`）。
- **NFR-03 ~ NFR-05（覆蓋率 / 多語系 Mock / 資安掃描）**：架構與接口鉤子（EN/ZH-TW/JA Selector、無 Secrets 硬編碼、GPS 脫敏、路徑白名單、兩階段 `confirm_token`）已於 Stage 2 就緒，詳細測試覆蓋率與資安掃描將於 Stage 3 / Stage 4 接續驗證。

---

## 4. Plan Traceability (`T-601` ~ `T-605`)

`git diff --stat cp/CP-1-20261217_123530` 核對 15 個變更產品與文件檔，100% 落在 `docs/01_plan.md` 規劃之互斥路徑內：
- **`T-601`**：`config/settings.yaml`、`src/config.py`、`src/browser/guards.py` — 完整落地。
- **`T-602`**：`src/social/exif_reader.py`、`src/social/inbox_discovery.py`、`src/social/template_engine.py`、`src/social/verifier.py` — 完整落地。
- **`T-603`**：`src/platforms/base.py`、`src/platforms/instagram.py` — 完整落地。
- **`T-604`**：`src/scheduler/models.py`、`src/scheduler/worker.py`、`src/mcp_social_server.py` — 完整落地。
- **`T-605`**：`.agents/skills/social-browser/SKILL.md`、`templates/ig_cosplay_event_post_prompt.md`、`README.md`、`docs/06_deployment_guide.md` — 完整落地。

---

## 5. Minor 觀察記錄（不阻擋 Gate 2）

1. **`[Minor]` `social_read` 合併候選清單的分數欄位命名略異**：`src/social/inbox_discovery.py` L178（`match_known_handles`）輸出鍵名為 `"score"`，而 `src/platforms/instagram.py` L1197（`search_accounts`）輸出鍵名為 `"match_score"`；兩者合併於 `social_read` 時雖皆保留，後續若要統一前端排序建議對齊欄位名稱。
2. **`[Minor]` `extract_coser_query` 將底線 `_` 視為分隔符**：`src/social/inbox_discovery.py` L32, L88 會將 `FF47_Day3_nozomi_cosp` 轉為 `"nozomi cosp"`，若 `known_handles.yaml` 僅填寫 handle 鍵名而未列空白別名，比對時需依賴 IG 搜尋補充（仍受 `known_handles` + IG 合併機制覆蓋）。
