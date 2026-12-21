# 階段 3A 測試計畫 (`docs/03_test_plan.md`, `v0.6.1`)

## 1. 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集寫入 `.scratch/coverage.json`）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/`、`src/scheduler/`、`src/browser/guards.py`）。
- **邊界條件對應率**：`EC-01` ~ `EC-16` `100%`（16/16 全部明確標註於 `tests/test_native_daemon_cli.py` 與 `tests/test_guards_and_bridge.py`）。
- **R3 雙跑防抖與乾淨審查**：`pytest` 連續雙跑 0 Flaky，並透過 `prepare-review --stage 3B` 由乾淨 `W4_REVIEWER_TESTER` 產出 `.scratch/review/review_result.json`（0 Critical / 0 Important）。
- **階段 4 資安檢查**：0 Secrets / Critical / High / Medium 弱點、0 `.security-allowlist.yml` 豁免，且 `schedule_queue.json` 維持 `0600` 權限與 `fcntl.flock` 互斥。

## 2. `v0.6.1` 離線確定性測試策略
所有腳本測試皆將 `scripts/` 複製至 `tmp_path` 假專案目錄執行，並以 `HOME` / `LOCAL_BIN_DIR` / `LEGACY_GLOBAL_HOME` / `HF_HOME` 全面沙盒隔離，**絕不寫入真實 `$HOME/.local-agent-up`、`$HOME/.local/bin`、`$HOME/.gemini` 或專案工作區執行期目錄**：
1. **專案作用域預設解析與執行期初始化 (`AC-03`, `EC-01`, `EC-02`, `EC-04`, `NFR-01`)**：於未設定 `LOCAL_AGENT_HOME` / `LOCAL_AGENT_REPO_ROOT` 下執行 `agy-daemon up`，驗證預設解析至 `$REPO_ROOT`（`~/.local-agent-up/` 建立次數 `0`）、僅啟動 `llm`（`0` Chrome / `0` scheduler）、建立 `.runtime/` (`0700`) 與 `.runtime/schedule_queue.json` (`0600` 非破壞性收緊)，且 `.runtime/` 經 `git check-ignore` 確認忽略。
2. **啟動逾時與非法參數 (`EC-03`, `EC-05`)**：驗證 `llama`/`bridge`/`chrome` 逾時及 `scheduler` 異常退出皆回傳非零碼與 `.runtime/logs/<svc>.log` 路徑；非法 `agy-daemon` 子指令/目標與未知 `setup_mac.sh` 旗標皆回非零碼（`setup_mac.sh` 為 `2`）與 Usage。
3. **初始化腳本、棄用包裝與安全清理 (`AC-01`, `AC-02`, `EC-02`, `EC-10`, `EC-14`, `NFR-01`)**：驗證 `setup_mac.sh --skip-venv` 與 `install_global.sh --skip-venv`（stderr 含 `[DEPRECATED]`）對假全域目錄零寫入、既有 `chrome-profile/` / `media_inbox/` / `schedule_queue.json` (`0644 -> 0600` 並跳過 symlink) / `config/settings.yaml` 與其他 MCP 伺服器完整保留；`agy-local-settings.json` (`0600`) 精確 `5 allow`（含 `social_inspect_media`）/ `5 ask`、`.agents/mcp_config.json` (`0600`) 含 `cwd` 與 `LOCAL_AGENT_CONFIG`；`--cleanup-global` 僅刪指向 repo 或 `LEGACY_GLOBAL_HOME` 之 symlink（含 dangling、安全略過不存在之 `LOCAL_BIN_DIR`、保留外部 symlink 與一般檔案）且絕不刪 `chrome-profile` / `schedule_queue.json` / `HF_HOME`；缺 `uv` 且未傳 `--skip-venv` 回非零碼。
4. **Loopback 4 態健康探測 (`AC-03`, `EC-07`, `NFR-02`)**：於 `<= 0.5s` 內驗證 `agy-local` 處理 HTTP `200` (`bridge=ok` / `status=ok` + `llama_server=ok` -> `rc=0`)、`503`/loading (`LOADING`, `rc=1`)、連線拒絕/unreachable (`"agy-daemon up"`, `rc=1`)、畸形 JSON / 缺 `llama_server` / `null` / 未知狀態 `"error"` / 非物件 / HTTP `500` (`unhealthy`, `rc=1`) 與 `0` Chrome 啟動。
5. **CDP 離線引導、隔離與併發 (`AC-07`, `AC-08`, `EC-08`, `EC-09`, `EC-11`, `EC-12`, `EC-13`)**：驗證 CDP 斷線時 `ChromeCDPController` 與 `social_read` 引導 `agy-daemon up social`（0 自動開 Chrome），而 `social_inspect_media` 離線執行（`gps_stripped=True`, `<= 1.0s`, 0 Chrome）；驗證 stale PID 自動清除、重複 `up`/`down`/`start_chrome.sh` 冪等、`down chrome`/`down all`/`is_chrome_pid_ours()` 隔離個人 Chrome（含 `chrome-profile-personal` 前綴碰撞）並相容 macOS `/private/*` alias 與 symlink；`ScheduleStore` 多執行緒併發維持 `fcntl.flock` 與 `0600`。
6. **組態解析與防護護欄 (`AC-04`, `AC-05`, `AC-06`, `AC-09`, `EC-06`, `EC-14`, `EC-15`, `EC-16`)**：驗證 `config/settings.yaml` 相對預設值、全部 7 個 `resolved_*` 方法（含異動 `cwd` 下之 `BrowserConfig.resolved_profile_dir`）以 `PROJECT_ROOT` 為基準、舊版 `~/.local-agent-up/config.yaml` 不劫持、`LOCAL_AGENT_CONFIG` 缺檔警示回退、`LOCAL_AGENT_RUNTIME_DIR` 優先於 `LOCAL_AGENT_DATA_DIR`；`MediaGuard` 攔截 `../outside.jpg`、舊全域路徑與逃逸 symlink；`extract_system_text()` 於 `after_prefix` / `inside_prefix` / `mid_open_tag_*` / `mid_body` 下皆保留恰好 `1` 份完整 `<mcp_servers>...</mcp_servers>` 與 `slim_footer`；`normalize_mcp_tool_args()`、非串流與串流（`alt=sse` + `alt=json` fallback）全面正規化 10 個已知工具並保留未知工具與異常型別；5 份文件同步核對通過。

## 3. `v0.6.1` 完整需求與邊界條件追溯矩陣 (`AC-01`..`AC-09`, `EC-01`..`EC-16`, `NFR-01`..`NFR-05`)

| 需求 / 邊界 / NFR ID | 測試檔案與函式 | 驗證重點 |
| :--- | :--- | :--- |
| `AC-01`, `AC-02`, `EC-02`, `EC-10`, `EC-14`, `NFR-01` | `tests/test_native_daemon_cli.py::test_ec10_ec14_ec02_setup_mac_wrapper_and_cleanup_global` | `setup_mac.sh --skip-venv` / `install_global.sh` 棄用轉呼對全域零寫入、既有檔保留與 `0644 -> 0600`（跳過 symlink）、`5 allow`/`5 ask`、`.agents/mcp_config.json` (`cwd` + `LOCAL_AGENT_CONFIG`)、`--cleanup-global` 僅刪 repo/legacy symlink（含 dangling）並保留資料與 HF 快取、缺 `uv` 非零退出 |
| `AC-03`, `EC-01`, `EC-02`, `EC-04`, `NFR-01` | `tests/test_native_daemon_cli.py::test_ec01_ec02_ec04_daemon_default_repo_root_runtime_init_and_gitignore` | 未設 `LOCAL_AGENT_HOME` 解析至 `$REPO_ROOT`、`up` 預設 `llm`（0 Chrome）、`.runtime/` `0700` 與 `schedule_queue.json` `0600`、CWD 無污染且 `.gitignore` 忽略 |
| `EC-03` | `tests/test_native_daemon_cli.py::test_ec03_daemon_start_timeout_reports_error_and_log_path` | `llama` / `bridge` / `chrome` 啟動逾時與 `scheduler` 異常退出回非零碼並印 `.runtime/logs/<svc>.log` |
| `EC-05`, `AC-03` | `tests/test_native_daemon_cli.py::test_ec05_daemon_and_setup_invalid_args_and_mcp_stdio` | 非法 `agy-daemon` 子指令/目標與未知 `setup_mac.sh` 旗標回非零碼（`2`）與 Usage；`status`/`restart`/`logs`/`mcp`（10 工具零雜訊）正常 |
| `EC-06`, `AC-04` | `tests/test_native_daemon_cli.py::test_ac04_ec06_config_project_root_resolution_and_overrides` | 7 個 `resolved_*` 跨 `cwd` 對齊 `PROJECT_ROOT`、忽略舊全域 `config.yaml`、缺檔警示回退、`LOCAL_AGENT_RUNTIME_DIR` 覆寫優先序與 URL/Port `GuardError` |
| `EC-06` | `tests/test_guards_and_bridge.py::test_ec06_media_guard_rejects_traversal_legacy_and_escaping_symlink` | `MediaGuard` 阻擋 `../outside.jpg`、舊全域 `~/.local-agent-up/media_inbox/photo.jpg` 與逃逸 symlink |
| `EC-07`, `AC-03`, `NFR-02` | `tests/test_native_daemon_cli.py::test_ec07_agy_local_health_4_states_and_modes` | `agy-local` loopback `<= 0.5s` 4 態 `/health`（ok / 503-loading / unreachable / 畸形缺欄 null error unhealthy）、0 Chrome 與 `--with-llm`/`--with-social`/`--sdk`/`--help-local` |
| `EC-08`, `AC-07`, `NFR-02` | `tests/test_native_daemon_cli.py::test_ec08_cdp_unreachable_guidance_offline_inspect_and_bridge_health` | CDP 斷線時 `ChromeCDPController` 與 `social_read` 引導 `agy-daemon up social`；`social_inspect_media` 離線 `gps_stripped=True`、`<= 1.0s`、0 Chrome；bridge `/health` 狀態映射 |
| `EC-09`, `EC-11` | `tests/test_native_daemon_cli.py::test_ec09_ec11_stale_pid_idempotency_and_start_chrome` | stale PID 於 `status`/`up`/`down` 自動清除；重複 `up`/`down`/`start_chrome.sh` 100% 冪等 |
| `EC-12`, `AC-08` | `tests/test_native_daemon_cli.py::test_ec12_schedule_store_concurrent_flock_and_0600_mode` | 10 執行緒併發讀寫 `.runtime/schedule_queue.json` 維持 `fcntl.flock`、原子性、無殘留暫存檔與 `0600` |
| `EC-13`, `AC-08`, `NFR-02` | `tests/test_native_daemon_cli.py::test_ec13_personal_chrome_isolation_and_mac_alias` | `down chrome`/`down all`/`start_chrome.sh` 隔離個人 Chrome（含 `chrome-profile-personal` 碰撞）並匹配 macOS `/private/*` alias 與 symlink |
| `EC-14`, `AC-08` | `tests/test_guards_and_bridge.py::test_mcp_server_exposes_exactly_10_tools`, `tests/test_guards_and_bridge.py::test_publish_approval_store_single_use` | 精確 `10 <= 10` MCP 工具（單描述 `<= 320` 字）、拒絕無效與重用 `confirm_token` |
| `EC-14`, `AC-09` | `tests/test_native_daemon_cli.py::test_ec14_ac09_mcp_10_tools_confirm_token_and_project_scoped_docs` | 10 工具契約與 5 份文件專案作用域標記檢核（含 `AGENTS.md` 路線圖紀律與零 `6080`/`noVNC`） |
| `EC-15`, `AC-05` | `tests/test_guards_and_bridge.py::test_ec15_extract_system_text_preserves_intact_mcp_servers_block` | `after_prefix`、`inside_prefix`、`mid_open_tag_*`（`<`, `<mcp_ser`, `<mcp_servers`）、`mid_body` 皆保留恰好 `1` 份完整 `<mcp_servers>` 區塊與 `slim_footer` |
| `EC-16`, `AC-06` | `tests/test_guards_and_bridge.py::test_ec16_normalize_mcp_tool_args_all_10_known_tools`, `test_ec16_normalize_mcp_tool_args_unknown_and_malformed_inputs`, `test_ec16_non_streaming_openai_response_normalizes_server_name`, `test_ec16_streaming_and_json_fallback_normalize_server_name` | 10 已知工具 × 7 種異常 `ServerName` 皆修正為 `"social_browser"`；未知工具與非 `dict`/unhashable 參數原樣保留；非串流、串流 `alt=sse` 與 `alt=json` fallback 全涵蓋 |
| `NFR-03`, `NFR-04`, `NFR-05` | Stage 3B (`tools/run_stage3b.py`) + Stage 4 資安掃描 + Stage 5 實測 | 全域 `>= 80%`、核心模組 `>= 90%`、16/16 EC 100%、R3 雙跑 0 Flaky、0 資安弱點、3 次 HTTP `200 OK` 與 10 工具 MCP stdio 交握 |

## 4. 全專案測試套件分佈 (`v0.6.1` + 既有回歸)

| 測試檔案 | 目標模組 / 標的 | 狀態 |
| :--- | :--- | :--- |
| `tests/test_native_daemon_cli.py` | `scripts/setup_mac.sh`, `scripts/install_global.sh`, `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh`, `src/config.py`, `src/browser/cdp_controller.py`, `src/scheduler/store.py`, 5 份文件 | `v0.6.1` 已更新（`EC-01`..`EC-14`, `AC-01`..`AC-04`, `AC-07`..`AC-09`, `NFR-01`..`NFR-02`） |
| `tests/test_guards_and_bridge.py` | `src/browser/guards.py`, `src/gemini_bridge.py`, `src/mcp_social_server.py` | `v0.6.1` 已擴充（`EC-06`, `EC-14`, `EC-15`, `EC-16`, `AC-05`, `AC-06`） |
| `tests/test_v06_exif_inbox_autotag.py` | `src/social/exif_reader.py`, `src/social/inbox_discovery.py`, `src/social/template_engine.py`, `src/social/verifier.py`, `src/platforms/instagram.py`, `src/scheduler/`, `src/mcp_social_server.py` | `v0.6.0` 既有回歸 |
| `tests/test_mcp_v03_template_verify.py` | `src/mcp_social_server.py`, `src/config.py`, `src/scheduler/` | `v0.3.0` 既有回歸 |
| `tests/test_mcp_schedule_tools.py` | `src/mcp_social_server.py` | `v0.2.0` 既有回歸 |
| `tests/test_template_engine.py` | `src/social/template_engine.py`, `src/social/__init__.py` | `v0.3.0` 既有回歸 |
| `tests/test_event_and_account_verifier.py` | `src/social/verifier.py`, `config/events_calendar.yaml` | `v0.3.0` 既有回歸 |
| `tests/test_ig_japanese_and_collab.py` | `src/platforms/instagram.py`, `src/platforms/base.py` | `v0.3.0` 既有回歸 |
| `tests/test_caption_builder.py` | `src/social/caption_builder.py` | `v0.2.0` 既有回歸 |
| `tests/test_scheduler_store.py` | `src/scheduler/models.py`, `src/scheduler/store.py` | `v0.2.0` 既有回歸 |
| `tests/test_scheduler_worker.py` | `src/scheduler/worker.py` | `v0.2.0` 既有回歸 |
| `tests/test_ig_mentions_and_schedule.py` | `src/platforms/instagram.py` | `v0.2.0` 既有回歸 |

---

## 5. 歷史附錄：`v0.6.0` 測試追溯矩陣摘要 (`AC-01`..`AC-09`, `EC-01`..`EC-19`)

| 需求 / 邊界 ID | 測試函式 (`tests/test_v06_exif_inbox_autotag.py`) | 驗證重點 |
| :--- | :--- | :--- |
| `AC-01`, `EC-02`, `EC-03`, `EC-06` | `test_ac01_ec02_ec03_ec06_media_guard_carousel_nested_paths_and_config_bounds` | `MediaGuard` 1..10 張輪播與子／孫目錄路徑通過；0 張、11 張、`..`、外部 symlink 及非法 `SocialConfig` 拋 `GuardError` |
| `AC-02`, `EC-09`, `EC-19` | `test_ac02_ec09_ec19_exif_reader_gps_stripped_orientation_camera_and_calendar` | EXIF 日期優先序、`Orientation=6` 寬高交換、相機參數、`GPSInfo` 強制脫敏、缺檔／損毀容錯與場次反查 |
| `AC-03`, `EC-02`, `EC-06`, `EC-10`, `EC-15`, `EC-17` | `test_ac03_ec02_ec06_ec10_ec15_ec17_inbox_discovery_batches_and_known_handles` | 查詢詞萃取、`known_handles` 比對、子／孫目錄批次與逃逸阻擋 |
| `AC-05`, `AC-06`, `EC-01`, `EC-05`, `EC-08`, `EC-09`, `EC-10`, `EC-11` | `test_ac05_ac06_ec01_ec05_ec08_ec09_ec10_ec11_template_photo_tag_and_verifier` | 範本預設 `photo_tag_handle` 對齊 `coser_handle`、顯式停用、直橫告警與逾時 `timeout_unverified` |
| `AC-05`, `EC-01`, `EC-04`, `EC-05`, `EC-06`, `EC-07`, `EC-11`, `EC-13`, `NFR-04` | `test_ac05_ec04_ec05_ec06_ec07_ec11_ec13_nfr04_ig_photo_tagging_trilingual` | EN/ZH-TW/JA 照片自動標記精確匹配、輪播換頁、降級 `manual_required` |
| `AC-04`, `EC-04`, `EC-08`, `EC-15`, `EC-16`, `NFR-04` | `test_ac04_ec04_ec08_ec15_ec16_nfr04_ig_search_accounts_trilingual` | EN/ZH-TW/JA IG 搜尋候選帳號與錯誤態處理 |
| `AC-07`, `EC-12`, `EC-18` | `test_ac07_ec12_ec18_scheduler_photo_tags_roundtrip_and_batch_isolation` | `ScheduleJob` 向下相容 roundtrip、`0600` 佇列與批次隔離 |
| `AC-02`, `AC-04`, `AC-05`, `AC-08`, `AC-09`, `EC-01`, `EC-06`, `EC-14`, `EC-15`, `EC-16`, `EC-19`, `NFR-01`, `NFR-02` | `test_ac02_ac04_ac05_ac08_ac09_ec14_ec19_nfr01_nfr02_mcp_10_tools_and_workflows` | MCP 10 工具、離線 `social_inspect_media`、`social_read`、`social_stage_post` 與文件同步 |
