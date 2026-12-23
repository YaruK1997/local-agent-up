# 階段 3A 測試計畫 (`docs/03_test_plan.md`, `v0.7.0`)

## 0. `v0.7.0` 離線確定性測試計畫與追溯矩陣

### 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/`、`src/scheduler/`、`src/browser/guards.py`）。
- **邊界條件對應率**：`EC-01` ~ `EC-16` `100%`（16/16 全部明確標註於 `tests/test_v070_ui_and_publish_history.py` 之函式名稱與 docstring）。
- **R3 雙跑防抖與乾淨隔離**：所有測試 100% 隔離於 `tmp_path`（`0` 真實 Chrome、`0` 網路、絕不碰觸 `./media_inbox/`、`./chrome-profile/` 或 `./.runtime/`），連續雙跑 `0` Flaky。

### `v0.7.0` 需求與邊界條件追溯矩陣 (`AC-01`..`AC-08`, `EC-01`..`EC-16`)

| 需求 / 邊界 ID | 測試函式 (`tests/test_v070_ui_and_publish_history.py`) | 驗證重點 |
| :--- | :--- | :--- |
| `AC-01`, `EC-01`, `EC-04`, `EC-16` | `test_ac01_ec01_ec04_ec16_compute_fingerprint_order_independent_streaming_and_readonly` | 空清單回 `("", [])`、非法 `chunk_size`、`>64KB` 分塊串流 SHA-256、排序無關集合指紋、原檔 bytes 與 `mtime_ns` 零異動 |
| `AC-02`, `EC-01`, `EC-11`, `EC-16` | `test_ac02_ec01_ec11_ec16_publish_history_store_atomic_0600_dedup_and_promote` | 缺檔安全回傳、非法狀態/空指紋拒斥、`0600` 權限與 lock 檔、`job_id`/批次冪等更新、`PUBLISHED` 優先於 `SCHEDULED`、`list_entries` 篩選與寫入失敗清 `.tmp` |
| `EC-09`, `EC-16` | `test_ec09_ec16_publish_history_corrupt_json_backup_0600_and_recovery` | 損毀 JSON / 非法 schema 自動備份 `.corrupt.<ts>` (`0600`) 並重建空帳本、連續損毀 `_1` 後綴、舊版 list root 相容 |
| `EC-11`, `EC-16` | `test_ec11_ec16_publish_history_multithread_flock_concurrency` | 8 執行緒併發寫入 40 筆與重複寫入，`fcntl.flock` 零遺失、冪等、`0600`、無 `.tmp` 殘留 |
| `AC-03`, `EC-10` | `test_ac03_ec10_inbox_discovery_already_posted_skip_and_include` | `discover_inbox_batches` 預設跳過已發批次、`include_already_posted=True` 標記回傳、單檔檢視、損毀圖片不阻塞其餘批次 |
| `AC-03`, `EC-02` | `test_ac03_ec02_draft_builder_already_posted_force_redraft_and_markdown` | 缺 `coser_handle` 回 `needs_input`；`already_posted` 阻擋就緒並可用 `force_redraft=True` 覆寫；`render_draft_markdown` 輸出指紋與狀態 |
| `AC-04`, `EC-16` | `test_ac04_ec16_mcp_tool_count_and_description_budget` | MCP 註冊工具總數 `== 10` (`<=10`)，每支描述 `<= 320` 字元 |
| `AC-03`, `EC-07` | `test_ac03_ec07_mcp_social_inspect_media_offline_dedup_and_include_flag` | 全程禁用 Chrome；`social_inspect_media` 預設跳過已發批次、`include_already_posted=True` 離線完整回傳（含單檔模式） |
| `AC-02`, `AC-03`, `EC-16` | `test_ac02_ac03_ec16_mcp_stage_and_publish_history_recording_and_block` | 重複 `dry_run`/live stage 無 `force_redraft` 阻擋且無 `confirm_token`；`PUBLISHED` 與 `ig_native` `SCHEDULED` 自動入帳 (`0600`)；`local_queue` 核准不提早寫入 `PUBLISHED` |
| `AC-02`, `EC-16` | `test_ac02_ec16_scheduler_worker_writes_published_to_isolated_history_store` | `ScheduleWorker._process_single_job` 寫入隔離 `history_store` (`0600`)，且自訂 `queue_path` 時預設帳本同步隔離 |
| `EC-06`, `AC-05` | `test_ec06_ac05_ui_config_loopback_validation_and_env_overrides` | `UIConfig` 拒斥 `0.0.0.0`/公網 IP/`bool`/超界埠號；支援 IPv6 `[::1]`、`UI_HOST`/`UI_PORT`/`LOCAL_AGENT_RUNTIME_DIR`/`LOCAL_AGENT_DATA_DIR` 環境變數覆寫與 `SocialConfig.publish_history_file` |
| `AC-05`, `EC-07`, `EC-13`, `EC-16` | `test_ac05_ec07_ec13_ec16_ui_health_token_lifecycle_csrf_and_html_safety` | 非 loopback `create_app` 拒斥；lifespan 建 `0600` token 並於關閉清除；`/health` `200` 與安全標頭；HTML 零 CDN/零 `innerHTML`/零外洩 token；全 7 個 `/api/*` 缺/錯 Token 回 `401`；惡意 `Host`/`Origin` 回 `403`；合法 `Origin`（含尾斜線 `/`）通過 |
| `EC-02`, `AC-03`, `EC-07` | `test_ec02_ac03_ec07_ui_batches_empty_missing_coser_and_dedup_toggles` | 空/缺 inbox 與缺 `coser_handle` 回 `200` JSON 無 `500`；`include_already_posted` 與 `force_redraft` 離線切換正確 |
| `AC-06`, `EC-10`, `EC-14`, `EC-16` | `test_ac06_ec10_ec14_ec16_ui_thumbnail_guards_and_gps_stripping` | 縮圖阻擋 `..`/`%2e%2e`/`%252e%252e`/反斜線/絕對路徑/逃逸與懸空 symlink；缺檔 `404`、損毀/不支援/目錄 `400`；含 GPS JPEG 與 RGBA PNG 回 `image/jpeg` 且零 EXIF/GPS、原檔零異動 |
| `AC-07`, `EC-03`, `EC-04`, `EC-05`, `EC-14`, `EC-16` | `test_ac07_ec03_ec04_ec05_ec14_ec16_ui_meta_update_draft_and_batch_meta` | 壞 JSON/未知欄/非法 `coser_handle`/`photo_tag_scope`/`schedule_at`/超量 hashtags 全回 `400/422`；`>65536B` `batch_meta.yaml` 拒斥；symlink 拒斥；合法寫入 `0600` 草稿與 `batch_meta.yaml` |
| `AC-07`, `EC-07` | `test_ac07_ec07_ui_status_all_five_states_offline` | `GET /api/status` 離線彙整五態（`DRAFT`/`PENDING_APPROVAL`/`SCHEDULED`/`PUBLISHED`/`PAUSED_AUTH_REQUIRED`）、依 `job_id` 去重、不外洩 `confirm_token` |
| `AC-07`, `EC-03`, `EC-08`, `EC-15` | `test_ac07_ec03_ec08_ec15_ui_stage_and_two_stage_publish_redline` | `POST /api/stage` 驗 `>10` 圖/`>2200` 字/`>30` tags 回 `422`、`login_required` 轉 `PAUSED_AUTH_REQUIRED`；`POST /api/publish` 缺 Token 或 `confirmed` 非布林 `True`（`false`/`"true"`/`1`）拒斥且不呼 handler；合法雙確認執行一次 |
| `AC-06`, `EC-14` | `test_ac06_ec14_ui_screenshots_guard_and_serve` | `/api/screenshots/{file}` 合法 PNG 回 `200`；阻擋穿越/symlink/隱藏檔/不支援副檔名/缺檔 |
| `AC-08`, `EC-06`, `EC-12`, `EC-16` | `test_ac08_ec06_ec12_ec16_agy_daemon_ui_lifecycle_and_default_up_isolation` | 隔離 `tmp_path` + 隨機埠驗證 `UI_HOST=0.0.0.0` 拒斥、`up ui` / 冪等二次 `up ui` / `status` 顯示 `ui` 與 `0600` token / `down ui` / 冪等二次 `down ui` 清理 PID 與 token；預設 `up` 不含 `ui` 與 `chrome` |

---

## 歷史附錄：`v0.6.2` 離線確定性測試計畫與追溯矩陣

### 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/`、`src/scheduler/`、`src/browser/guards.py`；特別確保 `src/social/draft_builder.py` `>= 92%`）。
- **邊界條件對應率**：`EC-01` ~ `EC-16` `100%`（16/16 全部明確標註於 `tests/test_v062_draft_and_ja_nav.py` 之函式名稱與 docstring）。
- **R3 雙跑防抖與乾淨隔離**：所有測試 100% 隔離於 `tmp_path`（`0` 真實 Chrome、`0` 網路、絕不碰觸 `./media_inbox/乙醚/`、`./chrome-profile/` 或 `./.runtime/`），連續雙跑 `0` Flaky。

### `v0.6.2` 需求、邊界條件與 Gate 2 回歸追溯矩陣 (`AC-01`..`AC-08`, `EC-01`..`EC-16`, `IMP-01`..`MIN-02`)

| 需求 / 邊界 / 回歸 ID | 測試函式 (`tests/test_v062_draft_and_ja_nav.py`) | 驗證重點 |
| :--- | :--- | :--- |
| `AC-01`, `EC-13` | `test_ec13_ja_create_selectors_exact_order_and_preserved_labels` | `JA_CREATE_SELECTORS` 精確 4 條且可點擊容器優先於裸 `svg`、禁用 `button:has-text("投稿")` / `aria-label*="投稿"`、保留 `CREATE_LABELS` (`"作成"`) 與 `POST_SUBMENU_LABELS` (`"投稿"`)、`_submenu_post_selectors` 限定選單內 |
| `AC-01`, `AC-02`, `EC-08`, `EC-13` | `test_ec08_ec13_check_session_ja_authenticated_repost_login_and_challenge` | 精確 `svg[aria-label="投稿"]` -> `authenticated`；僅含「再投稿」/「投稿をシェア」+ JA 登入 CTA (`ログイン`+`登録する`) -> `login_required`（無 CTA -> `unknown_state`）；`/challenge/` 與 `/two_factor/` -> `human_verification_required` |
| `AC-01`, `EC-13` | `test_ec13_stage_post_ja_create_modal_dual_branch_direct_and_submenu` | `stage_post()` Create Modal 雙分支：直開 `div[role="dialog"]` 與開 `[role="menu"]` 子選單精確 `"投稿"`（不重擊側欄 `nav` 或動態牆「再投稿」） |
| `AC-02`, `EC-08` | `test_ec08_search_accounts_ja_search_nav_and_login_required_pause` | `search_accounts()` 使用 `JA_SEARCH_NAV_SELECTORS` (`svg[aria-label="検索"]`)；`login_required` 立即暫停不開啟搜尋列 |
| `AC-04`, `EC-01` | `test_ec01_missing_coser_handle_returns_needs_input_with_placeholder` | 缺 `coser_handle` 回 `status="needs_input"`、`missing_fields=["coser_handle"]`、`@<TODO_COSER_HANDLE>`，不拋 `GuardError` |
| `AC-04`, `EC-02` | `test_ec02_known_handles_missing_and_hit_only_suggests` | `known_handles_path=None` / 缺檔回空候選不阻斷；命中僅填 `suggested_coser_handle`、`coser_handle=None`、`needs_confirm=True`、`ready_to_stage=False` |
| `AC-07`, `EC-03` | `test_ec03_carousel_over_limit_marks_not_ready_and_dry_run_rejects` | `>10` 張標記 `exceeds_carousel_limit=True`、`ready_to_stage=False`；`dry_run=True` 回 `status="error"`、零寫檔、零 `confirm_token` |
| `AC-07`, `EC-04` | `test_ec04_hashtag_and_caption_limits_invalid_and_dry_run_rejects` | `>30` hashtags / `>2200` 字 / 未解大括號回 `status="invalid"` + `validation_errors`（不外洩 `GuardError`）；`dry_run=True` 回 `status="error"` 零寫檔 |
| `AC-05`, `EC-05` | `test_ec05_slug_sanitization_batch_id_and_symlink_escape_rejection` | `"coser/1" -> "coser__1"`；阻擋非法 `explicit_slug` / `batch_id`（`/`, `..`, `\`, 控制字元, 空段）；拒絕逃逸、懸空與目錄內 symlink target |
| `AC-06`, `AC-07`, `EC-06` | `test_ec06_unknown_template_id_rejected_without_creating_draft_files` | 未知 `template_id` 在 `draft_builder` 拋 `GuardError`，於 MCP 工具回 `status="error"` 且零寫檔 |
| `AC-04`, `EC-09` | `test_ec09_missing_exif_and_unmatched_date_produce_todo_placeholders` | 缺 EXIF 或無對應場次列出缺漏欄位並填入 `<TODO_*>` / `#<TODO_EVENT_CODE>`，零殘留 `{...}` |
| `AC-06`, `EC-10` | `test_ec10_corrupt_image_records_warning_without_blocking_other_batches` | 損毀圖片或 EXIF 例外僅記 `warnings`（含混拍直橫告警、非圖檔略過），不阻塞其餘批次 |
| `AC-05`, `EC-11` | `test_ec11_save_draft_bundle_atomic_overwrite_and_tmp_cleanup` | 重複 `save_draft_bundle()` 原子覆寫零 `.tmp` 殘留；寫入失敗（`os.replace` 例外）自動清除 `.tmp` |
| `AC-05`, `EC-13` | `test_ec13_strip_confirm_tokens_recursive_and_render_markdown` | `_strip_confirm_tokens()` 遞迴剝除 `dict`/`list`/`tuple` 內 `confirm_token`；`render_draft_markdown()` 完整呈現所有區段 |
| `AC-05`, `AC-06`, `EC-14` | `test_ec14_draft_bundle_0600_and_mcp_10_tool_budget` | 草稿目錄 `0o700`、`.json`/`.md` 嚴格 `0o600`；MCP 工具數 `== 10` 且單描述 `<= 320` 字 |
| `AC-03`, `EC-15`, `MIN-02` | `test_ec15_batch_meta_validation_inheritance_and_carousel_exclusion` | 雙層繼承（`extra_hashtags` 整欄取代）、未知欄/`>65536B`/壞 YAML/非 UTF-8/非 dict/`bool`/`NaN`/`inf`/`<=0`/單獨 `schedule_start` 或 `interval`/開頭 `@`/非法日期 (`Feb 30`)/逃逸與懸空 symlink 全數拋 `GuardError`；`batch_meta.yaml` 不計入輪播上限（含 `.yaml` 擴充副檔名情境）；巢狀 `_resolve_inbox_dir` |
| `AC-04`, `EC-16` | `test_ec16_conflict_detection_month_aliases_and_no_chrome_offline` | EXIF 與顯式/meta 衝突採顯式值、`warnings`、`ready_to_stage=False`；等價月份別名 (`Jun`/`June`, `Jul`/`July`, `Sep`/`Sept.`, `Dec`/`Dec.`) 與場次大小寫不誤報；`auto_search_ig=False` `0` Chrome |
| `AC-06`, `EC-07`, `EC-12` | `test_ec07_ec12_social_inspect_media_offline_readonly_and_auto_search_ig` | 重複唯讀預覽零寫檔、零 Chrome；單檔預覽模式；`auto_search_ig=True` 離線回 `cdp_unreachable`、連線時限 Top-5 不盲選、`login_required` 或例外立即停止後續批次 |
| `IMP-01` | `test_imp01_staggered_schedule_group_inheritance_and_split` | 父層 `interval=24`、子 1 覆寫 `12`、子 2 繼承 `24` -> 嚴格錯開 `T+0, T+12, T+36`；不同 `schedule_start` 分組計算；單獨傳入參數回錯誤 |
| `IMP-02` | `test_imp02_inspect_nested_batch_ignores_poisoned_toplevel_dir` | `social_inspect_media(path="coser/1", include_draft_preview=True)` 保留 `batch_id="coser/1"` 並忽略頂層有毒 `1/batch_meta.yaml` |
| `AC-07`, `EC-07`, `EC-13`, `EC-14`, `NB-01` | `test_ec07_ec13_ec14_nb01_social_stage_post_dry_run_behavior` | `dry_run=True` 離線存 `0o600` 草稿零 `confirm_token`；省略 `schedule_mode` 尊重 `batch_meta.yaml` `"ig_native"`；`collaborator=""` 停用協作者；拒未知 `template_vars`/非法參數/超長 `caption`；多 `photo_tag_handles` 與 live-only 參數發 warning |
| `AC-08` | `test_v062_example_config_agent_instructions_and_nested_discovery` | `config/known_handles.yaml.example` 有效 YAML 且無個資；`LOCAL_SYSTEM_INSTRUCTIONS` 含 `social_browser`/`social_inspect_media`/`inbox_search:`/`dry_run`；預設 `known_handles_path` 為 `None`；2 層目錄 `has_batch_meta` 正確 |

---

## 歷史附錄：`v0.6.1` 測試計畫 (`docs/03_test_plan.md`, `v0.6.1`)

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
| `tests/test_v062_draft_and_ja_nav.py` | `src/social/draft_builder.py`, `src/platforms/instagram.py`, `src/mcp_social_server.py`, `src/social/inbox_discovery.py`, `src/agent_core.py`, `src/config.py`, `config/known_handles.yaml.example` | `v0.6.2` 新增（`EC-01`..`EC-16`, `AC-01`..`AC-08`, `IMP-01`, `IMP-02`, `NB-01`, `MIN-02`） |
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
