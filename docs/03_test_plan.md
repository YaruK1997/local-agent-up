# 階段 3A 測試計畫 (`docs/03_test_plan.md`, `v0.6.0`)

## 1. 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集寫入 `.scratch/coverage.json`）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/` 含 `exif_reader.py` 與 `inbox_discovery.py`、`src/scheduler/`、`src/browser/guards.py`）。
- **邊界條件對應率**：`EC-01` ~ `EC-19` `100%`（19/19 全部明確標註於 `tests/test_v06_exif_inbox_autotag.py`）。
- **R3 雙跑防抖與乾淨審查**：`pytest` 連續雙跑 0 Flaky，並透過 `prepare-review --stage 3B` 由乾淨 `W4_REVIEWER_TESTER` 產出 `.scratch/review/review_result.json`（0 Critical / 0 Important）。
- **階段 4 資安檢查**：0 Secrets / SAST / SCA 弱點，且 `schedule_queue.json` 維持 `0600` 權限與 `fcntl.flock` 互斥。

## 2. `v0.6.0` 離線確定性測試策略
為確保測試套件 100% 離線、不啟動實體 Chrome、不存取外網且 0 Flaky：
1. **輪播張數與目錄安全防護 (`AC-01`, `EC-02`, `EC-03`, `EC-06`)**：以 `tmp_path` 建立 `media_inbox/<subdir>/<grandchild>` 與外部檔案 symlink，驗證 `MediaGuard` 允許 `1..10` 張合規子／孫目錄路徑，並於 `0` 張、`11` 張、`..` 路徑穿越、空路徑與外部 symlink 時拋出 `GuardError`；驗證 `load_config()` 攔截非法 `SocialConfig` 邊界值。
2. **EXIF 讀取引擎、GPS 脫敏與場次反查 (`AC-02`, `EC-09`, `EC-19`, `NFR-02`)**：以 Pillow 合成含 `DateTimeOriginal`、`DateTimeDigitized`、`DateTime`、`Orientation=6`（寬高交換）、相機／鏡頭／快門／ISO 標籤與 `GPSInfo` 經緯度之 JPEG，驗證 `inspect_image_exif()` 與離線 `social_inspect_media`（0 次 Chrome 連線、`<= 1.0s`）必設 `gps_stripped=True` 且輸出不含任何 GPS 鍵值或座標；涵蓋缺 EXIF、損毀檔案（`exif_status="corrupted"`）、`include_camera_exif=False` 與 `events_calendar.yaml` 反查（`matched`/`no_event_on_date`/`unavailable`）。
3. **子／孫目錄多批次佇列與 Coser 查詢詞萃取 (`AC-03`, `EC-02`, `EC-06`, `EC-10`, `EC-15`, `EC-17`)**：驗證 `extract_coser_query()`（含剝離日期場次後為空回 `empty_query`）、`match_known_handles()`（精確／部分／別名／缺檔／損毀）與 `discover_inbox_batches()`（單子目錄、子目錄含散落圖＋2 個孫目錄＋1 個空孫目錄 `empty_batch_skipped`、曾孫目錄 `max_depth_exceeded_warnings`、直橫混圖 `carousel_aspect_warning`、`>10` 張 `exceeds_carousel_limit`、外部 symlink 與 `..` 拋 `GuardError`）。
4. **範本預設照片標記與預檢 (`AC-05`, `AC-06`, `EC-01`, `EC-05`, `EC-08`, `EC-09`, `EC-10`, `EC-11`)**：驗證 `ig_cosplay_event_v1` 預設 `photo_tag_handle` 對齊 `coser_handle`、顯式 `""`/`None` 停用、非法 handle 拋 `GuardError`、`check_carousel_aspect_ratios()` 直橫混圖告警與損毀容錯、`run_pre_stage_verification()` 去重 `photo_tag_handles` 與逾時回報 `timeout_unverified`。
5. **EN / ZH-TW / JA 照片自動標記與 IG 帳號搜尋 (`AC-04`, `AC-05`, `EC-01`, `EC-04`..`EC-08`, `EC-11`, `EC-13`, `EC-15`, `EC-16`, `NFR-04`)**：以確定性 Mock Playwright `Page`/`Locator` 覆蓋 EN/ZH-TW/JA 三語系 `_apply_photo_tags()`（中心點擊、精確匹配 `tagged`、`scope="all"` 輪播換頁、無匹配／逾時按 `Escape` 回 `manual_required`、帳號禁止標記降級 `manual_required`）與 `search_accounts()`（三語系候選、`limit` 夾制 `1..10`、`empty_query`、`login_required` 暫停、`timeout`、`no_results`）。
6. **排程欄位保留、多批次隔離與 10 工具 MCP 契約 (`AC-07`, `AC-08`, `AC-09`, `EC-12`, `EC-14`, `EC-18`, `NFR-01`, `NFR-05`)**：驗證 `ScheduleJob` 向下相容序列化與 `ScheduleStore` (`0600`)／`ScheduleWorker` 透傳 `photo_tag_handles`/`photo_tag_scope`/`batch_id` 與單批失敗不污染次批；驗證 MCP 精確 `10 <= 10` 工具（含 `social_inspect_media`、單描述 `<= 320` 字）、`social_read` 合併 `known_handles` + `ig_search`、`social_stage_post` 兩階段 `confirm_token` 門鎖與四份文件同步。

## 3. `v0.6.0` 完整需求與邊界條件追溯矩陣 (`AC-01`..`AC-09`, `EC-01`..`EC-19`, `NFR-01`..`NFR-05`)

| 需求 / 邊界 / NFR ID | 測試函式 (`tests/test_v06_exif_inbox_autotag.py`) | 驗證重點 |
| :--- | :--- | :--- |
| `AC-01`, `EC-02`, `EC-03`, `EC-06` | `test_ac01_ec02_ec03_ec06_media_guard_carousel_nested_paths_and_config_bounds` | `MediaGuard` 1..10 張輪播與子／孫目錄路徑通過；0 張、11 張、`..`、外部 symlink 及非法 `SocialConfig` 拋 `GuardError` |
| `AC-02`, `EC-09`, `EC-19` | `test_ac02_ec09_ec19_exif_reader_gps_stripped_orientation_camera_and_calendar` | EXIF 日期優先序、`Orientation=6` 寬高交換、相機參數、`GPSInfo` 強制脫敏（0 座標外洩）、缺檔／損毀容錯與場次反查 |
| `AC-03`, `EC-02`, `EC-06`, `EC-10`, `EC-15`, `EC-17` | `test_ac03_ec02_ec06_ec10_ec15_ec17_inbox_discovery_batches_and_known_handles` | 查詢詞萃取（含 `empty_query`）、`known_handles` 比對、子／孫目錄字典序批次、`empty_batch_skipped`、`max_depth_exceeded_warnings`、直橫混圖告警與逃逸阻擋 |
| `AC-05`, `AC-06`, `EC-01`, `EC-05`, `EC-08`, `EC-09`, `EC-10`, `EC-11` | `test_ac05_ac06_ec01_ec05_ec08_ec09_ec10_ec11_template_photo_tag_and_verifier` | 範本預設 `photo_tag_handle` 對齊 `coser_handle`、顯式停用、非法 handle 擋下、輪播直橫告警、`photo_tag_handles` 去重與逾時 `timeout_unverified` |
| `AC-05`, `EC-01`, `EC-04`, `EC-05`, `EC-06`, `EC-07`, `EC-11`, `EC-13`, `NFR-04` | `test_ac05_ec04_ec05_ec06_ec07_ec11_ec13_nfr04_ig_photo_tagging_trilingual` | EN/ZH-TW/JA 照片自動標記精確匹配、`scope="all"` 輪播換頁、去重與 >20 上限、無匹配／逾時／禁標按 `Escape` 降級 `manual_required` |
| `AC-04`, `EC-04`, `EC-08`, `EC-15`, `EC-16`, `NFR-04` | `test_ac04_ec04_ec08_ec15_ec16_nfr04_ig_search_accounts_trilingual` | EN/ZH-TW/JA IG 搜尋候選帳號、`limit` 夾制 `1..10`、`empty_query`、`login_required` 暫停、`timeout` 與 `no_results` |
| `AC-07`, `EC-12`, `EC-18` | `test_ac07_ec12_ec18_scheduler_photo_tags_roundtrip_and_batch_isolation` | `ScheduleJob` 向下相容 roundtrip、`0600` 佇列寫入、`ScheduleWorker` 透傳照片標記與單批失敗不污染次批 |
| `AC-02`, `AC-04`, `AC-05`, `AC-08`, `AC-09`, `EC-01`, `EC-06`, `EC-14`, `EC-15`, `EC-16`, `EC-19`, `NFR-01`, `NFR-02` | `test_ac02_ac04_ac05_ac08_ac09_ec14_ec19_nfr01_nfr02_mcp_10_tools_and_workflows` | MCP 10 工具 (`<=10`, 單描述 `<=320` 字)、離線 `social_inspect_media` (0 Chrome, `<=1.0s`)、`social_read` 合併搜尋、`social_stage_post` 預設／停用照片標記與 `confirm_token`、文件同步 |
| `NFR-03`, `NFR-05` | Stage 3B (`tools/run_stage3b.py`) + Stage 4 資安掃描 | 全域 `>= 80%`、核心模組 `>= 90%`、19/19 EC 100%、R3 雙跑 0 Flaky、0 資安弱點與 100% 既有回歸通過 |

## 4. 全專案測試套件分佈 (`v0.6.0` + `v0.5.0` + `v0.3.0` + `v0.2.0`)

| 測試檔案 | 目標模組 / 標的 | 狀態 |
| :--- | :--- | :--- |
| `tests/test_v06_exif_inbox_autotag.py` | `src/social/exif_reader.py`, `src/social/inbox_discovery.py`, `src/social/template_engine.py`, `src/social/verifier.py`, `src/browser/guards.py`, `src/config.py`, `src/platforms/instagram.py`, `src/scheduler/`, `src/mcp_social_server.py`, 文件 | `v0.6.0` 新增（`AC-01`~`AC-09`, `EC-01`~`EC-19`, `NFR-01`~`NFR-05`） |
| `tests/test_native_daemon_cli.py` | 原生 `agy-daemon`, `agy-local`, `start_chrome.sh`, `install_global.sh`, 10 工具契約 | `v0.5.0` 既有回歸（已更新為 10 工具） |
| `tests/test_mcp_v03_template_verify.py` | `src/mcp_social_server.py`, `src/config.py`, `src/scheduler/` | `v0.3.0` 既有回歸（已更新為 10 工具） |
| `tests/test_mcp_schedule_tools.py` | `src/mcp_social_server.py` | `v0.2.0` 既有回歸（已更新為 10 工具） |
| `tests/test_template_engine.py` | `src/social/template_engine.py`, `src/social/__init__.py` | `v0.3.0` 既有回歸 |
| `tests/test_event_and_account_verifier.py` | `src/social/verifier.py`, `config/events_calendar.yaml` | `v0.3.0` 既有回歸 |
| `tests/test_ig_japanese_and_collab.py` | `src/platforms/instagram.py`, `src/platforms/base.py` | `v0.3.0` 既有回歸 |
| `tests/test_caption_builder.py` | `src/social/caption_builder.py` | `v0.2.0` 既有回歸 |
| `tests/test_scheduler_store.py` | `src/scheduler/models.py`, `src/scheduler/store.py` | `v0.2.0` 既有回歸 |
| `tests/test_scheduler_worker.py` | `src/scheduler/worker.py` | `v0.2.0` 既有回歸 |
| `tests/test_ig_mentions_and_schedule.py` | `src/platforms/instagram.py` | `v0.2.0` 既有回歸 |
| `tests/test_guards_and_bridge.py` | `src/browser/guards.py`, `src/gemini_bridge.py`, `src/mcp_social_server.py` | 既有回歸 |
