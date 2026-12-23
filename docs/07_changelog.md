# 變更紀錄 (`docs/07_changelog.md`)

## `[v0.7.0]` — 2026-12-23

### 新增功能與資安強化 (Features & Security)
- **SHA-256 防重發歷史帳本 (`T-701`, `src/social/publish_history.py`, `src/social/inbox_discovery.py`, `src/social/draft_builder.py`, `src/mcp_social_server.py`, `src/scheduler/worker.py`)**：
  - 新增 `compute_file_sha256()`（64KB 分塊唯讀）與順序無關集合指紋 `compute_batch_fingerprint()`，**絕不搬移、修改或刪除 `./media_inbox/` 任何原始照片**。
  - 實作 `PublishHistoryStore`（`fcntl.flock` + `umask 077` `0600` 原子寫入 `.runtime/publish_history.json`、冪等去重、`PUBLISHED` 覆蓋 `SCHEDULED`、損毀 JSON 自動備份 `.corrupt.<ts>` `0600` 復原）。
  - 整合 `already_posted`、`include_already_posted`、`force_redraft` 至掃描、離線草稿、MCP 工具與 `ScheduleWorker`（貼文進入 `PUBLISHED` 或 `ig_native` 確認排程 `SCHEDULED` 後自動入帳）；嚴守 **`10` 工具（`<= 10`）與單描述 `<= 320` 字（實測最大 `195` 字）**。
- **本機輕量審閱 Web UI 與零信任防線 (`T-702`, `src/ui/__init__.py`, `src/ui/app.py`, `src/ui/templates/index.html`)**：
  - 沿用 FastAPI / uvicorn（零重型前端/CDN 依賴、純原生 HTML/CSS/JS、零 `innerHTML`/`outerHTML`/`document.write` XSS sinks），強制僅綁定 loopback **`127.0.0.1:8095`**。
  - 啟動產生高熵 `secrets.token_urlsafe(32)` 寫入 `.runtime/ui.token`（`0600`），關閉時清理；所有 `/api/*` 強制 `X-UI-Token` 常數時間比對（`hmac.compare_digest` 缺/錯回 `401`）與嚴格 `Host`/`Origin` CSRF 白名單（惡意回 `403`）。
  - 縮圖 `/api/media/thumbnail` 阻擋 `..`/`%2e%2e`/絕對路徑/逃逸 symlink，以 Pillow 重編輸出脫敏 JPEG（零 EXIF GPS、原檔零異動）；支援線上編修白名單欄位回寫 `batch_meta.yaml` 或 `.runtime/drafts/`（`0600`）、五態檢視（`DRAFT`/`PENDING_APPROVAL`/`SCHEDULED`/`PUBLISHED`/`PAUSED_AUTH_REQUIRED`）。
  - **嚴守兩階段發文紅線**：`POST /api/stage` 僅回預覽截圖 URL（經 token 驗證之 Blob 顯示）與單次 `confirm_token`，必須人工明確勾選確認（`confirmed === true`）才呼叫 `POST /api/publish` 轉呼 `social_publish_staged(confirm_token)`；絕無單鍵直發。
- **控制面整合與文件同步 (`T-703`, `scripts/agy-daemon`, `src/config.py`, `config/settings.yaml`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`)**：
  - 新增 Pydantic `UIConfig`（強制 loopback、`port=8095`、`token_file`、`pid_file`）與 `SocialConfig.publish_history_file`。
  - 擴充 `./scripts/agy-daemon up ui`（寫 `.runtime/ui.pid` 與 `.runtime/logs/ui.log`、等 `/health` 200）、`status` 顯示 `ui` 與 `ui.token` 權限、`down`（含 `down ui`/`down all`）優雅釋放 PID 並清除 `.runtime/ui.token`；預設 `up`/`up llm` 維持 `llama bridge`（零 Chrome / 零 UI）。

### 驗證與品質指標 (Verification)
- **Stage 1 R1–R3 冷讀審查 (`CP-1`)**：乾淨 `W4` 審查 `PASS`（`0 Blocking`, `FR-01..05`, `AC-01..08`, `EC-01..16`, `NFR-01..04` = `33/33`）。
- **Stage 2 Gate 2 自動對齊審查 (`T-704`, `CP-2`)**：乾淨 `W4` 審查 `PASS`（`0 Critical / 0 Important / 5 Minor`；同步修正 `src/ui/app.py:214` 尾斜線 `Origin` 判斷與 `ScheduleWorker` / `mcp_social_server` 測試目錄隔離）。
- **Stage 3A / 3B (`T-705`, `CP-3`, Exit 0)**：新增全隔離 `tests/test_v070_ui_and_publish_history.py`（`19 passed`、`EC 16/16`、`AC 8/8`），`run_stage3b.py --round all` Exit `0`（全域覆蓋率 **`90.66%`** `6940/7655`、`R1/R2/R3: PASS`、`0 Open Defects`）。
- **Stage 4 資安掃描 (`CP-4`, Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 豁免。
- **Stage 5 實測 (`CP-5`)**：
  - 專案 `.venv` MCP stdio 連續 **3 次**交握通過（`10` 工具、`max_desc=195 <= 320`）。
  - `./scripts/agy-daemon up ui`：連續 **3 次** `http://127.0.0.1:8095/health` `HTTP 200 OK`、`.runtime/ui.token` 權限 **`0600`**、無 Token 回 **`401`**、惡意 `Origin: https://evil.example` 回 **`403`**、帶 Token 讀取 `./media_inbox/乙醚/{1,2,3}` 批次與 3 張縮圖（`image/jpeg`）全數 **`200 OK`**、9 個原始檔案 **SHA-256 零異動**。
  - `./scripts/agy-daemon down`：`.runtime/ui.token` 已清除、埠 `8095` 已釋放、`status` 全部 5 項服務 **`STOPPED`**。

## `[v0.6.2]` — 2026-12-23

### 新增功能與修復 (Features & Fixes)
- **IG 日文新版側欄相容修復 (`T-621`, `src/platforms/instagram.py`)**：
  - 保留既有 EN / ZH-TW / JA `CREATE_LABELS`、`POST_SUBMENU_LABELS` 與 `SEARCH_NAV_LABELS` 不變。
  - 新增精確 `JA_CREATE_SELECTORS` 與 `JA_SEARCH_NAV_SELECTORS`（可點擊容器 `a[aria-label=...]`、`[role="link"][aria-label=...]`、`[role="link"]:has(svg[aria-label=...])` 優先於裸 `svg[aria-label=...]`；**嚴禁寬鬆 `button:has-text("投稿")` 誤撞「再投稿」/「投稿をシェア」**）。
  - `stage_post()` 新增 `_submenu_post_selectors()` 支援直開 `div[role="dialog"]` 與 scoped 子選單雙分支（避免重複點擊側欄）。
  - **Stage 5 實機發現並修復**：新增 `_dismiss_benign_notification_dialog()` 僅關閉無害通知詢問（`Turn on Notifications` / `開啟通知` / `お知らせをオンにする` ➔ `Not Now` / `稍後再說` / `後で`，絕不碰觸 login/2FA/CAPTCHA）；`GLOBAL_SEARCH_INPUT_SELECTORS` 補齊 `input[aria-label*="検索語句"]`，並以 `click(timeout=1500)` → `TypeError` fallback → `focus()` → `click(force=True)` 安全穿越 IG 搜尋欄 placeholder `div[role="button"]` 覆蓋層。
- **獨立離線貼文草稿引擎與雙層 `batch_meta.yaml` (`T-622`, `src/social/draft_builder.py`, `src/social/inbox_discovery.py`)**：
  - 實作 `load_batch_meta()` 雙層繼承（`<grandchild>` 逐欄覆蓋 `<subdir>`、`extra_hashtags` 整欄取代、`<= 65536B`、`yaml.safe_load`、精確 16 白名單欄、拒絕 `bool`/`NaN`/`inf`/單獨 `schedule_start` 或 `schedule_interval_hours`/逃逸與內部懸空 symlink、`batch_meta.yaml` 不計入 `1..10` 輪播上限）。
  - 實作 `build_batch_draft()` 三層優先序（顯式＞`batch_meta.yaml`＞EXIF / `events_calendar.yaml` / `known_handles` / 預設）：`known_handles` 命中僅列 `suggested_coser_handle`（`needs_confirm=true, ready_to_stage=false`）；缺欄回 `status="needs_input"` 含 `<TODO_*>` 不拋 `GuardError`；日期/場次衝突寫 `warnings` + `ready_to_stage=false`（正規化 `Jun`/`June`、`Jul`/`July`、`Sep`/`Sept.`、`Dec`/`Dec.`）；`>30` hashtags 或 `>2200` 字轉 `status="invalid"`；損毀圖片降級 warning；併用 `schedule_start` + `schedule_interval_hours > 0` 依字典序累進錯開（`IMP-01` 修復子層覆寫間隔不撞時）。
  - 實作 `save_draft_bundle()` 以 `0600`（`0700` 目錄）原子寫入 `.runtime/drafts/<slug>.{json,md}`，遞迴剝除任何層級之 `confirm_token`，防 `..`/顯式 `/` 與 symlink 逃逸。
  - 修復 `discover_inbox_batches()` 單獨指定孫目錄時保留真實 `subdir_name`/`grandchild_name` 與雙層 `batch_meta.yaml`（`IMP-02`）。
- **零新增工具 MCP 整合、範例檔與系統提示同步 (`T-622`, `T-623`)**：
  - 嚴守 **`10` MCP 工具**與單描述 **`<= 320` 字**（實測最大 **`191` 字**）：`social_inspect_media` 新增選填 `include_draft_preview=False`、`template_id=None`、`auto_search_ig=False`（預設 `0` Chrome / `0` 寫檔）、`schedule_start=None`、`schedule_interval_hours=None`；`social_stage_post` 改 `schedule_mode`/`aspect_ratio`/`hashtag_placement`/`mention_mode` 為選填 `None`（不蓋掉 Layer 2 `batch_meta.yaml` 與草稿預設 `ig_native`）並新增 `dry_run=False`（`true` 免開 Chrome、免上傳、零 `confirm_token`、`0600` 落盤回 `status="draft_saved"`）。
  - 新增 `config/known_handles.yaml.example`（維持 `VerificationConfig.known_handles_path` 預設 `None`）；同步 `src/agent_core.py` `LOCAL_SYSTEM_INSTRUCTIONS`、`README.md`、`.agents/skills/social-browser/SKILL.md` 與 `templates/ig_cosplay_event_post_prompt.md`。

### 驗證與品質指標 (Verification)
- **Stage 1 R1–R3 冷讀審查 (`CP-1`)**：乾淨 `W4` 審查 `REV-S1-v062` `PASS`（`0 Blocking`, `FR-01..05`, `AC-01..08`, `EC-01..16`, `NFR-01..04` = `33/33`）。
- **Stage 2 Gate 2 自動對齊審查 (`T-624`, `CP-2`)**：Round 1 攔截並修復 `IMP-01`（子層覆寫間隔排程撞時）、`IMP-02`（單獨檢視孫目錄遺失雙層 `batch_meta.yaml`）與 `MIN-01..07`；Round 2 `REV-S2-R2-v062` `PASS`（`0 Critical / 0 Important / 9/9 Closed`）。
- **Stage 3A / 3B R1–R3 (`T-625`, `CP-3`, Exit 0)**：新增全隔離 `tests/test_v062_draft_and_ja_nav.py`（`22 passed`、`draft_builder.py` 覆蓋率 `99.35%`、`EC 16/16`）；含 Stage 5 實機修復後重跑 `run_stage3b.py --round all` Exit `0`（`R1/R2/R3: PASS`, `0 Open Defects`）。
- **Stage 4 資安掃描 (`CP-4`, Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 豁免。
- **Stage 5 實測 (`CP-5`)**：
  - 專案 `.venv` MCP stdio 連續 **3 次**交握通過（`count=10`, `max_desc=191 <= 320`）。
  - 離線 `social_inspect_media(include_draft_preview=True, auto_search_ig=False)` 實測 `./media_inbox/乙醚/{1,2,3}`：3 批皆辨識 `CWT74 Day1`、`gps_stripped_all=true`、`draft_status="needs_input"`、`missing_fields=["coser_handle"]`、`@<TODO_COSER_HANDLE>`、`schedule_mode="ig_native"`、`schedule_at=null`、無 `confirm_token`（`0` Chrome / `0` 寫檔）。
  - 實機 `./scripts/agy-daemon up social`：`social_read(target="session")` 回傳 **`"authenticated"`**（不再是 `unknown_state`），`social_read(target="inbox_search:乙醚")` 正常回傳 **`"no_results"`**（零逾時、零 `unknown_state`）；完成後已執行 `./scripts/agy-daemon down` 還原全部服務為 `STOPPED`。

## `[v0.6.1]` — 2026-12-21

### 修復與架構收斂 (Fixes & Architecture)
- **取消全域安裝，收斂為專案自包含單一執行邊界 (`T-611`, `T-612`)**：
  - `scripts/setup_mac.sh` 改為專案內初始化器（支援 `--skip-venv`、`--cleanup-global`、`0` 檔案寫入 `~/.local-agent-up/`、`~/.local/bin/` 或 `~/.gemini/`），建立並收緊 `0600` 之 `.runtime/agy-local-settings.json`、`.agents/mcp_config.json`（含 `cwd` 與 `env.LOCAL_AGENT_CONFIG`）及非破壞性 `.runtime/schedule_queue.json`（`umask 077` 原子建立）；`--cleanup-global` 僅安全移除指向本專案或舊全域目錄的 `~/.local/bin/{agy-daemon,agy-local,llama-local}` symlink，**絕不刪除 `chrome-profile`、`schedule_queue.json` 或 `~/.cache/huggingface`**。
  - `scripts/install_global.sh` 轉為 deprecated wrapper，直接委派 `scripts/setup_mac.sh`。
  - `scripts/agy-daemon`、`scripts/agy-local`、`scripts/start_chrome.sh` 全面改以 `$REPO_ROOT` 及 7 項統一環境變數為預設邊界（`.venv/bin/python`、`.runtime/`、`chrome-profile/`、`media_inbox/`、`config/settings.yaml`、`.runtime/agy-local-settings.json`）；強化 `ps -ww` + macOS `/private/*` `--user-data-dir` 個人 Chrome 隔離；`agy-local` 補齊 `<= 0.5s` 4 態 `/health` 判定（要求 `llama_server` 為 `ok`/`healthy`，擋下缺欄 `{"status":"ok"}`）。
  - `config/settings.yaml` 與 `src/config.py` 預設值全面專案相對化，修正 `BrowserConfig.resolved_profile_dir` 以 `PROJECT_ROOT` 解析，`load_config()` 移除 `GLOBAL_CONFIG_PATH` 自動優先序（避免舊 `~/.local-agent-up/config.yaml` 劫持專案設定），新增 `LOCAL_AGENT_RUNTIME_DIR`、`LOCAL_AGENT_MEDIA_INBOX`、`CHROME_PROFILE_DIR` 環境變數覆寫。
- **補齊 `social_inspect_media` 權限白名單與根治 `gemini_bridge.py` `ServerName` 誤填 (`T-612`)**：
  - `.runtime/agy-local-settings.json` 的 `permissions.allow` 補齊全部 5 個唯讀 MCP 工具（含 **`mcp(social_browser/social_inspect_media)`**），保留 5 個寫入／動作工具於 `permissions.ask`。
  - 修復 `log/Log_premission_denied_20261218.log` 根因：`src/gemini_bridge.py` 的 `extract_system_text()` 截斷時改以 `mcp_match.start() < len(prefix)` 完整保留單一 `<mcp_servers>...</mcp_servers>` 區塊（含開頭標籤中斷邊界零殘片），於 `slim_footer` 明示 `social_inspect_media` 與 `ServerName="social_browser"`；新增 `normalize_mcp_tool_args()` 於非串流 `openai_response_to_gemini()` 與 SSE 串流 `sse_generator()`（含 `alt=json` fallback）雙路徑將 10 個已知工具之誤填／空值 `ServerName` 自動正規化為 `"social_browser"`，不影響未知 MCP 工具且防護非 `dict` `args`／unhashable `ToolName`。
- **文件與 Prompt 範本同步 (`T-613`)**：更新 `AGENTS.md`、`README.md`、`docs/06_deployment_guide.md`、`.agents/skills/social-browser/SKILL.md` 與 `templates/ig_cosplay_event_post_prompt.md` 為專案自包含路徑，並補齊安全手動遷移既有 `~/.local-agent-up/chrome-profile` 說明。

### 驗證與品質指標 (Verification)
- **Stage 1 R1–R3 冷讀審查 (`CP-1`)**：乾淨上下文 `W4` 雙批複檢 `REV-S1R2-B1` & `REV-S1R2-B2` 皆 `PASS`（`0 Critical / 0 Important`），涵蓋完整 **`FR-01`~`FR-05`**、`AC-01`~`AC-09`、**`EC-01`~`EC-16`**、`NFR-01`~`NFR-05`。
- **Stage 2 Gate 2 自動對齊審查 (`T-614`, `CP-2`)**：Round 1 攔截並修復 2 項真實 Important 缺陷（`src/gemini_bridge.py` `<mcp_servers>` 開頭標籤截斷殘片、`scripts/agy-local` `/health` 缺 `llama_server` 誤判 `OK`）與 `umask 077` 原子建檔；Round 2 `REV-S2R2-FIX` 簽核 `PASS`（`0 Critical / 0 Important / 3 Minor`）。
- **Stage 3A / 3B R1–R3 (`T-615`, `CP-3`, Exit 0)**：更新 `tests/test_native_daemon_cli.py`、`tests/test_guards_and_bridge.py` 與 `docs/03_test_plan.md`（全數隔離於 `tmp_path`，**202 passed, 10 subtests passed**）；`run_stage3b.py --round all` 一次通過（`R1: PASS` 全域 `>= 80%`/核心 `>= 90%`、`R2: PASS` EC `16/16` `100%`、`R3: PASS` 雙跑 `0` Flaky、`0 Open Defects`、`0 Repair Loops`）。
- **Stage 4 資安掃描 (`CP-4`, Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 豁免。
- **Stage 5 專案自包含實測 (`CP-5`)**：
  - `./scripts/setup_mac.sh --skip-venv` 確認 **`0` 檔案寫入 `~/.local-agent-up/` 與 `~/.local/bin/`**，`.runtime/agy-local-settings.json` / `.agents/mcp_config.json` / `.runtime/schedule_queue.json` 權限皆 `0600`，且精確含 5 `allow`（含 `mcp(social_browser/social_inspect_media)`）/ 5 `ask`。
  - `./scripts/agy-daemon up` 預設僅啟動本機 Metal `llama-server` (`8080`) + `gemini_bridge` (`8090`)（**`0` Chrome 彈窗**，埠 `9222` 未監聽）；連續 **3 次** `8080/health` & `8090/health` HTTP `200 OK`（`~5ms`）。
  - 連續 **3 次**專案 `.venv` **10 工具** MCP stdio 交握通過（`count=10`, `max_desc=178 <= 320`）；`social_inspect_media` 直接讀取 `./media_inbox/` 零權限阻擋通過（掃出 `乙醚/1`, `乙醚/2`, `乙醚/3` 共 3 批，單檔 `A7401408.jpg` `gps_stripped=True`, `ILCE-7M4`, `2026:12:12 16:25:04`）。
  - 實測完成已執行 `./scripts/agy-daemon down` 釋放全部受管 PID 與埠 `8080/8090/9222`（還原啟動前停止狀態）。

## `[v0.6.0]` — 2026-12-17

### 新增功能 (Features)
- **獨立 EXIF 讀取引擎與第 10 個唯讀 MCP 工具 `social_inspect_media` (`src/social/exif_reader.py`, `src/mcp_social_server.py`)**：
  - 純本機離線、**免開 Chrome** 毫秒讀取 `media_inbox/` 單張圖片或整個收件匣之 `DateTimeOriginal`（自動解析 `year`/`month_abbr`/`day`）、相機／鏡頭／曝光參數與影像幾何方向（支援 EXIF `Orientation` 5/6/7/8 旋轉）。
  - **隱私防洩漏紅線 (`EC-19`)**：強制預設剝離 `GPSInfo`（`gps_stripped: true`），絕不將私密拍攝地點座標洩漏至上下文或貼文。
  - 自動反查 `config/events_calendar.yaml` 回傳 `matched_event`；精準維持 **`10 <= 10`** 工具預算（最長描述 `178 <= 320` 字）。
- **`media_inbox` 子目錄 IG 搜尋找 Coser 暨孫目錄多批次貼文佇列 (`src/social/inbox_discovery.py`, `src/platforms/instagram.py`, `src/mcp_social_server.py`)**：
  - 預設自動掃描 `media_inbox/<子目錄>/` 與 `<子目錄>/<孫目錄>/`（最大深度 2 層、曾孫目錄輸出 `max_depth_exceeded_warning`、空孫目錄標記 `empty_batch_skipped`、嚴防 `..` 與外部 symlink 逃逸）；無孫目錄為單批、有孫目錄則每孫目錄獨立編為 `PostBatch` 佇列逐批確認。
  - 擴充 `social_read(target="inbox_search:<subdir>" | "search:<query>", limit=5)` 優先比對 `known_handles.yaml` 並走 EN/ZH-TW/JA IG 搜尋欄（`<= 4.0s`、`limit` 夾制 `1..10`）回傳 Top-N 候選帳號供 `/grill-me` 人工擇定（遇 `login_required`/2FA 立即暫停）。
- **EN/ZH/JA 照片人像自動標記與多圖輪播強化 (`src/browser/guards.py`, `src/social/template_engine.py`, `src/social/verifier.py`, `src/platforms/instagram.py`, `src/scheduler/`)**：
  - `MediaGuard` 強化單篇 `1 <= N <= 10` 張輪播上限保護；`verifier.py` 新增直橫混圖軟性告警 `carousel_aspect_warning`。
  - `ig_cosplay_event_v1` 範本預設啟用 `photo_tag_handle`（自動對齊已確認 `coser_handle`，顯式 `""`/`[]` 可關閉）；`stage_post` 支援 `photo_tag_handles`（上限 20、去重）與 `photo_tag_scope`（`first`/`all`），點擊預覽圖中心精確匹配（`<= 2.0s`），失敗或禁止標記時按 `Escape` 安全降級回報 `photo_tag_status="manual_required"`；`ScheduleJob` 與 `ScheduleWorker` 完整保留 `photo_tag_handles`/`photo_tag_scope`/`batch_id`。
- **文件與 Prompt 範本同步 (`.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `docs/06_deployment_guide.md`)**：同步 10 工具 MCP、`social_inspect_media`、子目錄搜尋、孫目錄多批次佇列與照片自動標記 SOP。

### 驗證與品質指標 (Verification)
- **Stage 2 Gate 2 自動對齊審查 (`T-606`)**：乾淨上下文 `W4` 核驗 `AC-01`~`AC-09`、`EC-01`~`EC-19`、`NFR-01`~`NFR-05` 與 `T-601`~`T-605` 全數 `PASS`（`0 Critical / 0 Important`）。
- **Stage 3A / 3B R1–R3 (`T-607`, Exit 0)**：新增 `tests/test_v06_exif_inbox_autotag.py` 並更新 10 工具斷言；`run_stage3b.py --round all` 一次通過（`R1: PASS`、`src/social/` 94.2% / `src/scheduler/` 90.5% / `src/browser/guards.py` 92.3%、`R2: PASS` EC 19/19 100%、`R3: PASS` 雙跑 0 Flaky，`0 Open Defects`、`0 Repair Loops`）。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 豁免。
- **Stage 5 實機安裝與探針**：`./scripts/install_global.sh` 更新 `~/.local-agent-up/venv` 與 `mcp_config.json`（`0600`）；連續 **3 次** `8080/health` & `8090/health` HTTP `200 OK`；連續 **3 次**本機 venv **10 工具** MCP stdio 交握與離線 `social_inspect_media` 實測呼叫全數通過（`tools=10`, `max_desc_len=178 <= 320`）。

## `[v0.5.0]` — 2026-12-17

### 變更摘要 (Native Metal Regression & PID Control Plane)
- **移除根目錄 Docker 容器檔案 (`T-501`)**：移除 `Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example`，完整保留不可變 Git 歷史與 `cp/CP-5-20261217_031133` 標籤，統一回歸 Apple Silicon（M3 24GB）本機原生 Metal 執行與 `~/.local-agent-up/` 家目錄。
- **本機原生 PID 控制面與脫鉤 CLI (`T-503`)**：
  - `scripts/agy-daemon` 改為純本機 PID 守護進程管理器（`~/.local-agent-up/runtime/{llama,bridge,chrome,scheduler}.pid`），支援 `up`（無參數預設 `llm` = Metal `llama-server` + `bridge`，**0 Chrome 彈窗**）、`down`（無參數預設 `all`，`SIGTERM` ➔ 逾時 `SIGKILL`，關閉 `chrome` 時嚴格比對 `--user-data-dir` 含專用 `chrome-profile` 絕不誤殺個人 Chrome）、`restart`、`status`、`logs` 與零雜訊向下相容 `mcp` 入口；自動清理 stale PID、初始化 `0600` `schedule_queue.json` 並確保重複 `up`/`down` 冪等。
  - `scripts/agy-local` 維持 `<= 0.5s` 唯讀 Fail-Fast 健康檢查（準確區分 `ok` / `loading` (`503`) / `unreachable`，0 非預期彈窗），支援 `--with-llm` / `--with-social` / `--sdk` 與參數透傳 `agy`。
  - `scripts/start_chrome.sh` 回歸原生 macOS 專用 Chrome CDP (`127.0.0.1:9222`) 啟動器，加入 `chrome.pid` 與 CDP 防重複彈窗鎖控。
- **本機 CDP 引導、組態校驗與 2026 場次表 (`T-502`)**：`src/browser/cdp_controller.py` 斷線提示改為引導執行 `agy-daemon up social` 與可見本機 Chrome 視窗（移除 `127.0.0.1:6080` / noVNC 引用）；保留環境變數覆寫、`GuardError` 校驗與完整 2026 台灣場次表 `config/events_calendar.yaml`（FF/PF/CCF/CWT 共 21 場次）。
- **本機 venv 全域安裝與文件同步 (`T-504`, `T-505`)**：`scripts/install_global.sh` 回歸安裝 `~/.local-agent-up/venv`（non-editable Python 3.12）、`bin/start_*.sh`、`~/.local/bin/{agy-daemon,agy-local,llama-local}` symlink、2026 `events_calendar.yaml` 與 `mcp_config.json`（`0600`）直連 `~/.local-agent-up/venv/bin/python -m src.mcp_social_server`（無損保留既有 `chrome-profile`、`schedule_queue.json` 與 `config.yaml`）；同步 `.agents/skills/social-browser/SKILL.md`、`README.md` 與 `docs/06_deployment_guide.md`。

### 驗證與品質指標 (Verification)
- **Stage 2 Gate 2 自動對齊審查 (`T-507`)**：乾淨上下文 `W4` 核驗 `AC-01`~`AC-10`、`EC-01`~`EC-14`、`NFR-01`~`NFR-05` 與 `T-501`~`T-505` 全數 `PASS`（`0 Critical / 0 Important / 0 Minor`）。
- **Stage 3A / 3B R1–R3 (`T-506`, Exit 0)**：以 `tests/test_native_daemon_cli.py`（12 項離線確定性測試，含個人 Chrome 防誤殺、stale PID、冪等、`agy-local` Fail-Fast 與沙盒安裝）取代 `tests/test_daemon_and_container.py`；`run_stage3b.py --round all` 一次通過（`R1: PASS / R2: PASS (EC 14/14 100%) / R3: PASS 0 Flaky`，`0 Open Defects`、`0 Repair Loops`）。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 豁免。
- **Stage 5 磁碟清理與本機 Metal 實測**：
  - 清理重複 `./data/`（8.2 GB）與本專案 Docker 映像（`local-agent-up:latest` 579 MB、`local-agent-up-chrome:latest` 1.6 GB），共釋放約 **10.4 GB** 磁碟空間。
  - 執行 `./scripts/install_global.sh` 完成 `~/.local-agent-up/` 全域安裝（`mcp_config.json` 與 `schedule_queue.json` 權限皆為 `0600`）。
  - `agy-daemon up` 預設僅啟動本機 Metal `llama-server`（`:8080`, PID 44001）+ `gemini_bridge`（`:8090`, PID 44152）且 **0 Chrome 彈窗**；連續 **3 次** `8080/health` 與 `8090/health` 回傳 `HTTP 200 OK`；連續 **3 次**本機 venv 9 工具 MCP stdio 交握通過（最長描述 `193 <= 320` 字）；最後 `agy-daemon down` 100% 釋放受管 PID 與埠。

## `[v0.4.0]` — 2026-12-17

### 新增功能 (Features)
- **Alpine Multi-stage Non-root 容器映像 (`Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`)**：主映像採 `python:3.12-alpine` 建置最小 `/opt/venv` 並以非 root `USER appuser`（UID 1000）搭配系統 `nodejs` (`PLAYWRIGHT_NODEJS_PATH=/usr/bin/node`) 運行；瀏覽器映像採 `alpine:latest`（Chromium + Xvfb + x11vnc + noVNC + websockify + `font-noto-cjk`），以 `USER appuser` 運行、強制檢核非空 `VNC_PASSWORD`，並透過內建 `cdp-relay.py` 將容器 `eth0:9222` 轉發至 `127.0.0.1:9222` 供 `local-agent-net` 內網安全互通。
- **Docker Compose 編排與 GPU / Metal 覆寫 (`compose.yml`, `compose.gpu.yml`, `.env.example`, `.gitignore`)**：定義私有橋接網路 `local-agent-net` 與 `llm` / `social` / `mcp` Profiles；宿主機埠嚴格綁定 `127.0.0.1:`（`bridge:8090`、`noVNC:6080`），`llama:8080` 與 `chrome:9222` 僅 `expose` 於內網；配置 `shm_size: "2gb"`、五服務 `mem_limit` 與 `json-file`（`10m`/`3`）日誌輪替；持久化目錄集中於 `./data/{models,media_inbox,runtime,chrome-profile}`（與 `.env` 同列 `.gitignore`），`./templates` 與 `./config` 以 `:ro` 掛載；提供 `compose.gpu.yml`（NVIDIA CUDA）與 `.env.example`（含 Metal `host.docker.internal:8080` 範本）。
- **統一控制面 `agy-daemon` 與脫鉤 `agy-local` (`scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh`)**：`agy-daemon` 封裝 `docker compose` 支援 `up`（預設 `llm`）、`down`（預設 `all`）、`restart`、`status`、`logs` 與靜默 stdout 的 `mcp` stdio 入口，自動初始化 `./data/*` 與 `0600` `schedule_queue.json`，並於啟動 `social`/`all`/`chrome` 前強制阻擋空 `VNC_PASSWORD`；`agy-local` 脫鉤為 `<= 0.5s` 唯讀 Fail-Fast CLI（支援 `--with-llm` / `--with-social` / `--sdk` 與參數透傳，0 非預期彈窗）；`start_chrome.sh` 改委派 `agy-daemon up social`。
- **容器感知組態與橋接／CDP 適配 (`src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`, `config/settings.yaml`)**：支援 `LOCAL_AGENT_DATA_DIR` 與 `LLAMA_*`/`BRIDGE_*`/`CHROME_CDP_*` 環境變數覆寫及非法主機/URL `GuardError` 檢核；`ChromeCDPController._resolve_cdp_url()` 解析內網服務名為 IPv4 避免 Chromium 403，斷線錯誤明確引導 `agy-daemon up social` 與 `http://127.0.0.1:6080`；`gemini_bridge` 支援 `BRIDGE_HOST=0.0.0.0` 並於 `/health` 區分 `llama_server` `"ok"` / `"loading"` (`503`) / `"unreachable"`。
- **輕量全域安裝、noVNC 2FA SOP 與部署文件 (`scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md`, `docs/06_deployment_guide.md`)**：同步 `~/.local/bin/{agy-daemon,agy-local}` symlink 與 `~/.gemini/config/mcp_config.json`（指向 `agy-daemon mcp`），更新 noVNC `http://127.0.0.1:6080` 2FA 人工接手與 `./data/` 跨機搬遷文件。

### 驗證與品質指標 (Verification)
- **Stage 3B R1–R3 (Exit 0)**：全套離線測試 `81 passed`（含 `tests/test_daemon_and_container.py` 14 項、`tests/test_guards_and_bridge.py` 7/7 及既有 `v0.2.0`/`v0.3.0` 全數通過）、全專案行覆蓋率 `86.4%`（`>= 80%`）、核心模組 `src/social/` `96.56%` / `src/scheduler/` `94.48%` / `src/browser/guards.py` `90.83%`（均 `>= 90%`）、`EC-01`~`EC-14` 對應率 `100%`、R3 雙跑 0 Flaky 且乾淨 `W4` 審查 `0 Critical / 0 Important`。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 過期豁免，Non-root `Dockerfile` 與 `0600` 佇列驗證通過。
- **Stage 5 容器建置、Trivy 掃描與實測**：
  - `trivy image --severity HIGH,CRITICAL --exit-code 1` 掃描 `local-agent-up:latest` 與 `local-agent-up-chrome:latest` 皆為 **0 High / 0 Critical 弱點**。
  - `agy-daemon up` 預設僅啟 `llm`（0 Chrome / 0 彈窗）且連續 **3 次** `http://127.0.0.1:8090/health` 回傳 `HTTP 200`；`agy-local` 實測 `0.045s` Fail-Fast（`LOADING`）。
  - `agy-daemon up social` 實證無 `VNC_PASSWORD` 拒絕啟動；設定 `.env` 後 `127.0.0.1:6080/vnc.html` 回傳 `HTTP 200`（`x11vnc -rfbauth -listen 127.0.0.1`）、宿主機 `127.0.0.1:9222` 拒絕外連、容器內 `bridge` 成功透過 Playwright CDP 連線 `http://172.21.0.4:9222`；連續 **3 次** `agy-daemon mcp` stdio 9 工具交握（最長描述 `193 <= 320` 字）通過並執行 `agy-daemon down` 完整釋放。

## `[v0.3.0]` — 2026-12-16

### 新增功能 (Features)
- **IG 文案範本引擎與單一來源防呆 (`src/social/template_engine.py`, `src/social/__init__.py`)**：載入 `templates/*.yaml`（預設 `ig_cosplay_event_v1`），驗證欄位型別／正則／真實曆法日期（如擋下 `Feb. 30`）與 `validate_and_normalize_mention`；由 `event_code` 單一來源衍生 `#{event_code_lower}`，掃描殘留 `{` / `}` 佔位符並經 `build_caption()` 強制 `<= 30` Hashtags、`<= 20` Mentions、`<= 2,200` 字元。
- **場次日曆 × 圖片 EXIF 交叉校驗與 `@帳號` 真實性預檢 (`src/social/verifier.py`, `config/events_calendar.yaml`)**：建立 `events_calendar.yaml`（`FF46`–`FF48`、`CWT68`–`CWT69`、`PF41`–`PF42`），比對場次日期與錯置標籤、透過 Pillow 軟性讀取 EXIF `DateTimeOriginal`（無 EXIF 標 `missing` 不阻擋；跨日差距超限標示警示），並於 `<= 5.0s` 預檢 `@handle` 存在性（偵測 EN/ZH/JA 404、`known_handles.yaml` 別名比對、逾時標 `timeout_unverified`、遇登入/2FA 立即暫停）。
- **IG 日文介面多語系完整適配與協作者邀請 (`src/platforms/base.py`, `src/platforms/instagram.py`)**：補齊日文 UI 選擇器（`作成`、`新規投稿`、`投稿`、`次へ`、`シェア`、`スケジュール`、`詳細設定`、`切り抜きを選択`、`元のサイズ`、`この投稿を予約する`、`日時指定`、`キャプションを入力` 及日文登入／發布成功訊息）；`stage_post` 支援選填 `collaborator`（`<= 1.5s` 精確點擊邀請，失敗按 `Escape` 回報 `collaborator_status="manual_required"`）。
- **9 工具 MCP 擴充、排程保存與全域同步 (`src/mcp_social_server.py`, `src/config.py`, `src/scheduler/`, `scripts/install_global.sh`)**：嚴格維持 `9` 工具與單工具描述 `<= 320` 字元（最高 `193` 字），擴充 `social_stage_post` 回傳 `verification_report`；`VerificationConfig` 掛載至 `AppConfig`；`ScheduleJob` / `ScheduleStore` / `ScheduleWorker` 保存並轉傳 `collaborator` 與 `verification_summary`；`install_global.sh` 同步 `templates/*.yaml` 與 `config/events_calendar.yaml` 至 `~/.local-agent-up/`。

### 驗證與品質指標 (Verification)
- **Stage 3B R1–R3 (Exit 0)**：全套離線測試 `97 passed, 10 subtests passed`（含 `tests/test_guards_and_bridge.py` 7/7 全過）、全專案行覆蓋率 `86.09%`（`>= 80%`）、核心模組 `src/social/` `96.56%` / `src/scheduler/` `94.48%` / `src/browser/guards.py` `90.83%`（均 `>= 90%`）、`EC-01`~`EC-14` 對應率 `100%`、R3 雙跑 0 Flaky 且乾淨 `W4` 審查 `0 Critical / 0 Important`。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 過期豁免，驗證 `schedule_queue.json` 權限 `0600`。
- **Stage 5 全域部署與實測**：`./scripts/install_global.sh` 同步 `templates/ig_cosplay_event_caption.yaml`、`config/events_calendar.yaml` 與全域 `SKILL.md`；`llama-server` (`8080`)、`gemini_bridge` (`8090`)、Chrome CDP (`9222`)、`ScheduleWorker` (`0600`)、日文 IG `social_read(target="session")` (`authenticated`) 與全域 9 工具 MCP stdio 交握連續 3 次全數通過。

## `[v0.2.0]` — 2026-12-16

### 新增功能 (Features)
- **Hashtag 正規化與防呆 (`src/social/caption_builder.py`)**：支援 `hashtags` 與 `hashtag_placement`（`"block"` `\n\n` / `"inline"` 空白連接）、Unicode `\w` 保留、大小寫無關去重，並強制檢核總數 `<= 30`、Caption 總長 `<= 2,200` 字元（超限拋 `GuardError`）。
- **內文 `@` 標註提及 (`src/social/caption_builder.py`, `src/platforms/instagram.py`)**：支援 `mentions` 與 `mention_mode`（`"typeahead"` / `"plain"`）、嚴格 Handle 格式校驗（`^[A-Za-z0-9._]{1,30}$`，禁 `@@`/`..`/結尾 `.`，上限 `<= 20`）；於 Meta Lexical 編輯器分段輸入並等候 `<= 1.5s`，僅精確大小寫無關匹配時點擊綁定，逾時或不符按 `Escape` 保留純文字並回傳 `resolved_mentions` / `unresolved_mentions`。
- **IG 雙引擎排程發文 (`src/scheduler/`, `src/platforms/instagram.py`)**：
  - `local_queue`（預設）：`ScheduleStore`（`0600`、`fcntl.flock`、`tmp+fsync+os.replace` 原子寫入、`.corrupt.{ts}` 自動備份）與 `ScheduleWorker`（`MediaGuard` 複驗、`check_session()` 遇未登入/2FA 轉 `PAUSED_AUTH_REQUIRED`、失敗退避重試上限 `2` 次）。
  - `ig_native`（選配專業帳號）：驗證 `+20 分鐘 ~ +75 天` 區間，自動展開「進階設定 / 排程這則貼文」填入時間並停於「排程 / Schedule」前截圖回傳 `confirm_token`；個人帳號回傳 `native_schedule_unavailable` 引導改用 `local_queue`。
- **精簡 9 工具 MCP 與全域整合 (`src/mcp_social_server.py`, `scripts/install_global.sh`)**：擴充 `social_stage_post` 並新增第 9 個工具 `social_schedule_manage(action="list"|"status"|"cancel"|"retry")`，總數嚴格 `9` 個且每項描述 `<= 320` 字元；`install_global.sh` 新增 `start_scheduler.sh`、全域 `SKILL.md` 同步與 `agy-local-settings.json` 權限配置。

### 驗證與品質指標 (Verification)
- **Stage 3B R1–R3 (Exit 0)**：全專案行覆蓋率 `83.37%`（`>= 80%`）、核心模組 `src/social/` `100.00%` / `src/scheduler/` `94.42%` / `src/browser/guards.py` `90.83%`（均 `>= 90%`）、`EC-01`~`EC-14` 對應率 `100%`、R3 雙跑 0 Flaky 且乾淨 `W4` 審查 `0 Critical / 0 Important`。
- **Stage 4 資安掃描 (Exit 0)**：`0` Secrets、`0` Critical/High/Medium 弱點、`0` 過期豁免，驗證 `schedule_queue.json` 權限 `0600`。
- **Stage 5 全域部署與連續 3 次健康探針**：`llama-server` (`8080`)、`gemini_bridge` (`8090`)、Chrome CDP (`9222`)、`ScheduleWorker` (`0600` 佇列) 與全域 9 工具 MCP stdio 交握連續 3 次全數通過。
