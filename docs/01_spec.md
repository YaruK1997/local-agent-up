# v0.7.0 規格書：本機輕量審閱 Web UI（`127.0.0.1:8095`）暨 SHA-256 防重發歷史帳本

> 版本：`v0.7.0`｜分支：`auto/dev`｜基線：`CP-0`｜單一來源：`docs/08_roadmap_and_plans.md`

## 1. 功能需求 (FR-01 ~ FR-05)

- **FR-01** (`src/social/publish_history.py`): 以 `64KB` 分塊唯讀計算每張圖 SHA-256 與排序無關之集合指紋 `compute_batch_fingerprint(paths)->(fp, hashes)`（**絕不搬移/修改/刪除 `./media_inbox/` 原檔**）；實作 `PublishHistoryStore(history_file)` 以 `fcntl.flock` + `umask 077`（`0600`）原子寫入 `.runtime/publish_history.json`，記錄 `fingerprint, file_hashes, batch_id, timestamp, account, platform, status(PUBLISHED|SCHEDULED), schedule_mode, job_id`；損毀 JSON 備份 `.corrupt.<ts>` 後安全復原。
- **FR-02** (`src/social/inbox_discovery.py`, `src/social/draft_builder.py`, `src/mcp_social_server.py`, `src/scheduler/worker.py`): `PostBatch` 新增預設欄 `already_posted:bool=False`, `fingerprint:str|None=None`, `publish_history_entry:dict|None=None`；掃描與離線草稿預設標記 `already_posted=true` 並跳過（`skipped_already_posted=true, ready_to_stage=false`），支援 `include_already_posted=True` 與 `force_redraft=True` 顯式覆寫；貼文進入 `PUBLISHED`（`social_publish_staged` / `ScheduleWorker`）或 `ig_native` 排程確認（`SCHEDULED`）後自動寫入歷史帳本；嚴守 **`10` 工具（`<=10`）與單描述 `<=320` 字**。
- **FR-03** (`src/ui/__init__.py`, `src/ui/app.py`): 沿用 FastAPI/uvicorn（零重型前端依賴），`create_app(...)` 強制僅綁定 loopback `127.0.0.1:8095`（拒絕 `0.0.0.0`/非本機）；啟動產生高熵 `secrets.token_urlsafe(32)` 寫入 `.runtime/ui.token`（`0600`），關閉時清理；`/api/*` 強制 `X-UI-Token`（`hmac.compare_digest`）與嚴格 `Host`/`Origin` CSRF 白名單（禁跨站回 `403`、缺/錯 Token 回 `401`）；縮圖 `/api/media/thumbnail` 經 `MediaGuard` 防 `..`/symlink 穿越，以 Pillow 重編輸出脫敏縮圖（零 EXIF GPS）。
- **FR-04** (`src/ui/app.py`, `src/ui/templates/index.html`): 純原生 HTML/CSS/JS（零 CDN、零 `innerHTML` XSS，用 `textContent`）；檢視 `./media_inbox/` 批次縮圖輪播（含 `carousel_aspect_warning`, `already_posted`）、EXIF 與場次比對；線上編修 `coser_handle`, `extra_hashtags`, `collaborator`, `photo_tag_scope`, `schedule_at`（白名單驗證後回寫 `batch_meta.yaml` 或 `.runtime/drafts/` `0600`）；顯示 `schedule_queue.json` + `publish_history.json` 五態（`DRAFT`/`PENDING_APPROVAL`/`SCHEDULED`/`PUBLISHED`/`PAUSED_AUTH_REQUIRED`）；**嚴守兩階段發文**：`POST /api/stage` 僅回預覽截圖 URL 與單次 `confirm_token`，必須人工二次勾選/點擊確認（`confirmed=true`）才呼叫 `POST /api/publish` 轉呼 `social_publish_staged(confirm_token)`，絕無單鍵直發。
- **FR-05** (`scripts/agy-daemon`, `src/config.py`, `config/settings.yaml`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`): `src/config.py` 新增 `UIConfig`（強制 loopback、`port=8095`、`token_file`, `pid_file`）與 `SocialConfig.publish_history_file`（支援環境變數覆蓋）；`agy-daemon` 新增 `up ui`（寫 `.runtime/ui.pid` 與 `.runtime/logs/ui.log`、等 `/health` 200）、`status` 顯示 `ui`、`down`（含 `down ui`/`down all`）釋放 PID 與清除 `.runtime/ui.token`（預設 `up`/`up llm` 維持 `llama bridge` 零 Chrome/零 UI）；同步 3 份文件與技能指南。

## 2. 驗收條件 (AC-01 ~ AC-08)

- **AC-01** (FR-01): Given 同一組 `./media_inbox/` 圖片以不同順序傳入；When 計算 `compute_batch_fingerprint()`；Then 回傳完全相同之 SHA-256 集合指紋且原檔 mtime/內容/路徑零異動。
- **AC-02** (FR-01): Given 貼文確認進入 `PUBLISHED` 或 `ig_native` `SCHEDULED`；When 呼叫 `record_publish()`；Then 以 `flock` + `umask 077` 原子寫入 `.runtime/publish_history.json`（mode `0600`）含指紋、`batch_id`、時間戳、帳號、平台與狀態。
- **AC-03** (FR-02): Given 批次指紋已存在帳本；When `discover_inbox_batches` / `build_batch_draft` / `social_inspect_media` 執行預設掃描；Then 標記 `already_posted=true` 並跳過草稿就緒；帶 `include_already_posted=True` 或 `force_redraft=True` 時可顯式檢視/重產草稿。
- **AC-04** (FR-02): Given MCP server 啟動；When 枚舉註冊工具；Then 工具總數 `==10`（`<=10`）且每支描述字元數 `<=320`。
- **AC-05** (FR-03): Given Web UI 啟動；When 請求 `/api/*` 無 Token、錯 Token 或帶惡意 `Origin`/`Host`；Then 缺/錯 Token 回 `401`、惡意 `Origin`/`Host` 回 `403`、`/health` 回 `200 OK`、`.runtime/ui.token` mode 為 `0600`。
- **AC-06** (FR-03): Given 請求 `/api/media/thumbnail?path=...` 含 `..`/絕對路徑/逃逸 symlink 或合法 JPEG 含 GPS EXIF；When 後端處理；Then 穿越請求回 `400/403` 攔截；合法圖回傳 `image/jpeg` 縮圖且無 GPS/EXIF 殘留、原檔零異動。
- **AC-07** (FR-04): Given Web UI 編修表單與兩階段發佈 API；When 呼叫 `PUT /api/batches/{id}/meta`、`POST /api/stage`、`POST /api/publish`；Then 非白名單欄回 `400/422`、合法編修寫 `0600` 草稿或 `batch_meta.yaml`；未經 `confirm_token` 且 `confirmed=true` 之 `POST /api/publish` 一律拒斥（`400/403`），狀態介面完整涵蓋 5 態。
- **AC-08** (FR-05): Given `scripts/agy-daemon`；When 執行 `up ui`、`status`、`down`；Then `up ui` 啟動 `127.0.0.1:8095`（寫 PID/log/0600 token）、`down` 停止 PID 並清除 `.runtime/ui.token`，預設 `up` 不啟動 Chrome 亦不啟動 UI。

## 3. 邊界條件 (EC-01 ~ EC-16)

- **EC-01** [空值/缺漏]: `compute_batch_fingerprint([])` 空清單或缺少 `publish_history.json` 時安全回傳空/預設結果不崩潰。
- **EC-02** [空值/缺漏]: `batch_id` 缺 `coser_handle` 或 `media_inbox/` 為空時，UI `/api/batches` 與草稿仍正常回傳 JSON，無 `500`。
- **EC-03** [極大值/溢位]: `extra_hashtags` 合計 `>30` 個或 `caption >2200` 字或 `media_paths >10` 張時，UI 編修與 `stage` 明確拒斥（`400/422`）。
- **EC-04** [極大值/溢位]: 大檔案（如 `>64KB`）以分塊串流計算 SHA-256，記憶體常數級不 OOM；`batch_meta.yaml` 回寫嚴守 `<=65536B`。
- **EC-05** [非法格式]: `PUT /api/batches/{id}/meta` 含未知欄位、非法 `coser_handle`、`photo_tag_scope` 或非法 ISO `schedule_at` 時回 `400/422` 不寫檔。
- **EC-06** [非法格式]: `UIConfig.host` 設為 `0.0.0.0` 或公網 IP 時 `load_config()` 拋 `ValueError` 拒絕綁定；非整數/超界埠號亦拒斥。
- **EC-07** [逾時/斷線]: Chrome CDP 未啟動時 `social_inspect_media(include_already_posted=True)`、`GET /health`、`GET /api/batches`、`GET /api/status` 維持 `100%` 離線可用。
- **EC-08** [逾時/斷線]: `POST /api/stage` 若遇 `login_required`/2FA 或 CDP 斷線時安全回報 `PAUSED_AUTH_REQUIRED` 或錯誤訊息，不崩潰、不寫入假 `PUBLISHED` 紀錄。
- **EC-09** [資料遺失/損毀]: `.runtime/publish_history.json` 內容損毀（非合法 JSON）時自動備份為 `.corrupt.<ts>`（`0600`）並重建空帳本不遺失證據。
- **EC-10** [資料遺失/損毀]: 縮圖 API 遇損毀圖片或不存在檔案時回 `400/404`，不導致 UI 崩潰或洩漏堆疊。
- **EC-11** [併發/冪等]: 多執行緒/多行程併發呼叫 `record_publish()` 時受 `fcntl.flock` 序列化保護，零紀錄遺失且重複寫入同指紋+`job_id` 冪等不膨脹。
- **EC-12** [併發/冪等]: 重複啟動或停止 `agy-daemon up ui` / `down ui` 具備冪等性，不殘留 stale PID 或孤兒 `.runtime/ui.token`。
- **EC-13** [權限/風控]: 缺 `X-UI-Token` 或錯誤 Token 呼叫任一 `/api/*` 一律回 `401`（`hmac.compare_digest`）；帶 `Origin: https://evil.example` 或惡意 `Host` 一律回 `403`。
- **EC-14** [權限/風控]: 縮圖 `/api/media/thumbnail` 與 `/api/screenshots/{file}` 阻擋 `..`、`%2e%2e`、絕對路徑及逃逸 symlink（`400/403`），輸出縮圖脫敏 GPS EXIF。
- **EC-15** [權限/風控]: `POST /api/publish` 未提供 `confirm_token` 或 `confirmed!=true` 時一律拒斥（`400/403`），UI 絕不提供單鍵直發或繞過 `social_publish_staged`。
- **EC-16** [權限/風控]: `.runtime/publish_history.json`、`.runtime/ui.token`、`.runtime/drafts/*` 強制 `0600`；`./media_inbox/` 原檔零異動；MCP 工具數 `==10` 且單描述 `<=320` 字。

## 4. 非功能需求 (NFR-01 ~ NFR-04)

- **NFR-01**: MCP 總工具數 `==10`（`<=10`），單工具描述 `<=320` 字；Web UI 零重型前端/CDN 依賴、純原生 HTML/CSS/JS。
- **NFR-02**: Stage 3B 全專案行覆蓋率 `>=80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>=90%`、`EC-01`~`EC-16` 映射 `100%`、R3 雙跑 `0` Flaky。
- **NFR-03**: Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium / `0` 豁免。
- **NFR-04**: Stage 5 實測 3x MCP stdio 10 工具、3x `http://127.0.0.1:8095/health` `200 OK`、`.runtime/ui.token` `0600`、`401/403` 防護、讀 `./media_inbox/乙醚/{1,2,3}` 原檔零異動，`down` 後全部 `STOPPED` 且埠 `8095` 與 token 釋放。
