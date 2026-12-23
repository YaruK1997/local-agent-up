# v0.6.2 規格書：IG 日文新版側欄相容修復、離線貼文草稿引擎與多批次預覽

> 版本：`v0.6.2`｜分支：`auto/dev`｜基線：`CP-0`｜單一來源：`docs/08_roadmap_and_plans.md`

## 1. 功能需求 (FR-01 ~ FR-05)

- **FR-01** (`src/platforms/instagram.py`): 保留既有 EN/ZH-TW/JA `CREATE_LABELS` 與 `POST_SUBMENU_LABELS` 不變；新增精確 `JA_CREATE_SELECTORS` (`svg[aria-label="投稿"]`, `a[aria-label="投稿"]`, `[role="link"][aria-label="投稿"]`, `[role="link"]:has(svg[aria-label="投稿"])`)，禁寬鬆 `button:has-text("投稿")` 誤撞「再投稿」/「投稿をシェア」；點擊支援直開 `div[role="dialog"]` 或子選單（限定 `[role="menu"]`/`[role="menuitem"]`/非側欄）雙分支；JA `svg[aria-label="検索"]` 觸發 `search_accounts()`；login/2FA/CAPTCHA 立即暫停。
- **FR-02** (`src/social/draft_builder.py`, `src/social/inbox_discovery.py`): 實作 `load_batch_meta(subdir, grandchild, inbox_root)` 雙層繼承（`<grandchild>` 逐欄覆蓋 `<subdir>`、`<=65536B`、`yaml.safe_load`、16 白名單欄：`template_id, coser_handle, year, month_abbr, day, event_code, day_num, extra_hashtags, collaborator, photo_tag_handle, photo_tag_scope, aspect_ratio, schedule_mode, schedule_at, schedule_start, schedule_interval_hours`），非法/未知/逃逸 symlink 拋 `GuardError`，不計輪播上限；實作 `build_batch_draft()` 三層優先序（顯式＞meta＞EXIF/calendar/known_handles/預設），`known_handles` 命中僅列 `suggested_coser_handle`（`needs_confirm=true, ready_to_stage=false`），缺欄回 `status="needs_input"` 含 `<TODO_*>` 不拋錯，衝突寫 `warnings`+`ready_to_stage=false`，併用 `schedule_start`+`schedule_interval_hours>0` 依字典序錯開；實作 `save_draft_bundle()` 以 `0600` 原子寫入 `.runtime/drafts/<slug>.{json,md}`（零 `confirm_token`）。
- **FR-03** (`src/mcp_social_server.py`): 嚴守 `10` 工具（`<=10`）與單描述 `<=320` 字；`social_inspect_media`（`permissions.allow`、預設離線 `0` Chrome、不寫檔）新增 `include_draft_preview=False`, `template_id=None`, `auto_search_ig=False`（僅 `true` 且缺 `coser_handle`+未命中 `known_handles` 時連既有 `127.0.0.1:9222` 抓 Top-5，禁彈窗）, `schedule_start=None`, `schedule_interval_hours=None`；`social_stage_post`（`permissions.ask`）新增 `dry_run=False`（`true` 免開 Chrome、免上傳、零 `confirm_token`，驗證並 `0600` 寫 `.runtime/drafts/<slug>.{json,md}` 回 `status="draft_saved"`）。
- **FR-04** (`config/known_handles.yaml.example`, `src/agent_core.py`): 新增 `config/known_handles.yaml.example` 示範 `handles:` 映射（無真實個資，註記本地複本不入 Git）；`VerificationConfig.known_handles_path` 預設維持 `None`；同步 `LOCAL_SYSTEM_INSTRUCTIONS` 補 `ServerName="social_browser"`、`social_inspect_media`、`inbox_search:` 及先草稿後暫存流程。
- **FR-05** (`README.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `tests/test_v062_draft_and_ja_nav.py`, `docs/03_test_plan.md`): 同步離線草稿預覽與 `dry_run=True` 操作指引，並補齊 `EC-01`~`EC-16` 離線隔離測試（`tmp_path`）。

## 2. 驗收條件 (AC-01 ~ AC-08)

- **AC-01** (FR-01): Given 已登入 JA IG 含 `svg[aria-label="投稿"]` 且動態牆含「再投稿」「投稿をシェア」；When `check_session()` 與開 Create Modal；Then 回 `authenticated` 僅點精確側欄（直開或子選單皆成功），不誤中動態牆按鈕。
- **AC-02** (FR-01): Given JA IG 含 `svg[aria-label="検索"]` 或處於登入/2FA 頁；When `search_accounts()` / `check_session()`；Then 搜尋可觸發回候選或 `no_results`，登入/2FA 立即回 `login_required` 或 `human_verification_required`。
- **AC-03** (FR-02): Given 雙層 `batch_meta.yaml`（`<=65536B`、白名單內）；When `load_batch_meta()`；Then `<grandchild>` 逐欄覆蓋 `<subdir>`（`extra_hashtags` 整欄取代），`batch_meta.yaml` 不計入 `1..10` 輪播上限。
- **AC-04** (FR-02): Given 顯式參數、`batch_meta.yaml` 與 EXIF/`events_calendar.yaml`/`known_handles.yaml`；When `build_batch_draft()`；Then 嚴守三層優先序，`known_handles` 僅填 `suggested_coser_handle`（`needs_confirm=true, ready_to_stage=false`），日期/場次衝突寫 `warnings`+`ready_to_stage=false`，併用 `schedule_start`+`schedule_interval_hours>0` 按字典序錯開（否則 `schedule_at=null, schedule_mode="ig_native"`）。
- **AC-05** (FR-02): Given 有效草稿 dict（無 `confirm_token`）；When `save_draft_bundle()`；Then 於 `.runtime/drafts/` 原子寫入 `<slug>.{json,md}` mode `0600` 且含完整摘要與無 `confirm_token`。
- **AC-06** (FR-03): Given `10` 個註冊 MCP 工具與 Chrome 未啟動；When `social_inspect_media(include_draft_preview=True, auto_search_ig=False)`；Then 工具數 `==10`、描述皆 `<=320` 字、`0` Chrome 連線、不寫檔，且辨識 `./media_inbox/乙醚/{1,2,3}` 為 `CWT74 Day1` 與 `missing_fields=["coser_handle"]`。
- **AC-07** (FR-03): Given Chrome 未啟動；When `social_stage_post(..., dry_run=True)`；Then `0` Chrome 連線、`0` 上傳、零 `confirm_token`，成功時寫 `0600` 草稿回 `status="draft_saved"`，失敗時回 `status="error"` 且不產檔。
- **AC-08** (FR-04, FR-05): Given 專案工作區；When 檢視 `config/known_handles.yaml.example`、`src/agent_core.py` 與文件範本；Then 均含最新 `social_browser`/`social_inspect_media`/`inbox_search:`/`dry_run=True` 規範且無真實個資。

## 3. 邊界條件 (EC-01 ~ EC-16)

- **EC-01** [空值/缺漏]: `coser_handle` 缺漏時 `build_batch_draft()` 回 `status="needs_input"`、`missing_fields` 含 `"coser_handle"`、`draft_caption` 含 `@<TODO_COSER_HANDLE>`，不拋 `GuardError`。
- **EC-02** [空值/缺漏]: `config/known_handles.yaml` 不存在或 `known_handles_path: null` 時回空候選，不阻斷離線草稿生成。
- **EC-03** [極大值/溢位]: 單批媒體 `>10` 張時 `exceeds_carousel_limit=true`、`ready_to_stage=false`；`dry_run=True` 回 `status="error"` 不標示就緒且不發 `confirm_token`。
- **EC-04** [極大值/溢位]: 合併後 hashtags `>30` 個或 `draft_caption` `>2200` 字時，`build_batch_draft()` 回 `status="invalid"` 與 `validation_errors`；`dry_run=True` 回 `status="error"` 不寫檔。
- **EC-05** [非法格式]: 顯式 `slug` 含 `/`/`..`/`\` 或 `batch_id` 含 `..`/`\`/絕對路徑或 target 為逃出 `.runtime/drafts/` 之 symlink 時拋 `GuardError`（合法 `<subdir>/<grandchild>` 安全映射為 `<subdir>__<grandchild>`）。
- **EC-06** [非法格式]: 傳入未知 `template_id` 時回報錯誤且不產生任何草稿檔案。
- **EC-07** [逾時/斷線]: Chrome CDP 未啟動時 `social_inspect_media(include_draft_preview=True)` 與 `social_stage_post(dry_run=True)` 維持 `100%` 離線成功（`0` Chrome 連線）。
- **EC-08** [逾時/斷線]: `check_session()` 在 JA IG 頁無建立按鈕且見登入 CTA（`ログイン`+`登録する`）時回 `login_required`，不誤判 `authenticated`。
- **EC-09** [資料遺失/損毀]: 圖片缺 EXIF 或場次日曆無對應時，`missing_fields` 列缺漏欄位並以 `<TODO_*>` 標記，不拋 `GuardError`。
- **EC-10** [資料遺失/損毀]: 單批含損毀圖片時記錄 warning，不阻塞其餘批次草稿生成。
- **EC-11** [併發/冪等]: 重複 `save_draft_bundle()` 同一 `batch_id` 採原子替換覆蓋，不殘留 `.tmp` 半成品。
- **EC-12** [併發/冪等]: 多次呼叫 `social_inspect_media(include_draft_preview=True)` 維持 `100%` 唯讀無磁碟寫入。
- **EC-13** [權限/風控]: `JA_CREATE_SELECTORS` 不誤點「再投稿」/「投稿をシェア」；`draft_preview` 與 `dry_run=True` 絕不產生 `confirm_token` 且不呼叫 `social_publish_staged`。
- **EC-14** [權限/風控]: `.runtime/drafts/*.{json,md}` 強制 `0600`（`umask 077`）；MCP 工具數維持 `10` 且單工具描述 `<=320` 字。
- **EC-15** [權限/風控]: `batch_meta.yaml` 含未知欄位、`>65536B`、`schedule_interval_hours<=0`/單獨傳入 `schedule_start` 或 `schedule_interval_hours`、`bool`/`NaN`/`inf`、非法 handle/日期或逃逸 `media_inbox` 之 symlink 立即拋 `GuardError`；合法 `batch_meta.yaml` 不計入 `1..10` 輪播上限。
- **EC-16** [權限/風控]: `batch_meta.yaml`/顯式日期場次與 EXIF 衝突時採顯式值、寫 `warnings` 與 `ready_to_stage=false`；`auto_search_ig=False` 時 `0` Chrome 連線。

## 4. 非功能需求 (NFR-01 ~ NFR-04)

- **NFR-01**: MCP 總工具數 `==10`（`<=10`），單工具描述 `<=320` 字；`social_inspect_media` 預設 `auto_search_ig=False` 維持離線唯讀。
- **NFR-02**: Stage 5 實機對已登入 JA IG 執行 `social_read(target="session")` 回 `authenticated`、`social_read(target="inbox_search:乙醚")` 回候選或 `no_results`（非 `unknown_state`），並針對 `./media_inbox/乙醚/{1,2,3}` 產出 3 批離線草稿。
- **NFR-03**: 全專案行覆蓋率 `>=80%`、核心模組 `>=90%`、`EC-01`~`EC-16` 映射 `100%`、R3 雙跑 `0` Flaky。
- **NFR-04**: Stage 4 掃描 `0` Secrets / `0` Critical-High-Medium / `0` 豁免。
