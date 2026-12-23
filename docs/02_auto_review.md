# Stage 2 Gate 2 自動對齊審查報告（`v0.7.0`）

> 任務：`T-704`｜審查角色：`W4_REVIEWER_TESTER`（Clean Context）  
> 基準比對：`CP-1` (`5009703bf14d65193321c5a72ed2f2922424ec85`) → `HEAD` (`84f7a9600fac85822d953335f8cf93bfab7359c1`)  
> 規範基準：`docs/01_spec.md`、`docs/01_plan.md`  
> 審查結論：**`PASS`**（`Critical: 0` / `Important: 0` / `Minor: 5`）

---

## 1. AC 對齊審查（`AC-01` ~ `AC-08`）

| AC | 對應 FR | 審查狀態 | 實作證據與摘要 |
| :--- | :--- | :--- | :--- |
| **AC-01** | `FR-01` | PASS | `src/social/publish_history.py:26-55` 以 `65536B` 分塊唯讀 `open("rb")` 計算 SHA-256 並排序集合計算指紋；對 `./media_inbox/` 零搬移/修改/刪除。 |
| **AC-02** | `FR-01` | PASS | `PublishHistoryStore.record_publish()`（`src/social/publish_history.py:180-258`）以 `fcntl.flock(LOCK_EX)`、`umask 077`、`0600` + `fsync` + `os.replace` 原子寫入；記錄 `fingerprint`, `file_hashes`, `batch_id`, `account`, `platform`, `status`, `schedule_mode`, `job_id`, `schedule_at`, `timestamp`。 |
| **AC-03** | `FR-02` | PASS | `PostBatch` 新增預設欄位（`src/social/inbox_discovery.py:55-57`）；`social_inspect_media`（`src/mcp_social_server.py:307`）預設 `include_already_posted=False`；`build_batch_draft`（`src/social/draft_builder.py:751-765`）標記 `already_posted`/`skipped_already_posted=True`、`ready_to_stage=False`，並支援 `force_redraft=True` 覆寫。`social_stage_post`（`dry_run` 與 live 雙路徑）與 `social_publish_staged` / `ScheduleWorker` 均已整合防重發與自動入帳。 |
| **AC-04** | `FR-02` | PASS | 實測枚舉 `src.mcp_social_server.mcp.list_tools()`：總數 **`10`（`<=10`）**，最長描述 `social_inspect_media` = **`195` 字（`<=320`）**。 |
| **AC-05** | `FR-03` | PASS | 實測 `create_app()`：啟動寫入 `.runtime/ui.token`（mode **`0o600`**），關閉即清理；`/health` 回 `200 OK`；無 Token / 錯 Token 回 **`401`**（`hmac.compare_digest`）；惡意 `Origin` / `Host` 回 **`403`**。 |
| **AC-06** | `FR-03` | PASS | 實測 `/api/media/thumbnail`：`..` → `403`、`%2e%2e` → `403`、絕對路徑 → `400`、逃逸 symlink → `403`；合法含 GPS EXIF JPEG 回 `200 image/jpeg` 且 `len(getexif()) == 0`，原檔唯讀未異動。 |
| **AC-07** | `FR-04` | PASS | `PUT /api/batches/{id}/meta` 嚴格白名單攔截未知欄位/非法 `photo_tag_scope`/非法 `schedule_at`/超量 hashtags（實測皆回 `422`），合法編修寫入 `0600` 草稿或 `<=65536B` 原子 `batch_meta.yaml`；`/api/status` 涵蓋 5 態；`POST /api/publish` 嚴查 `body.get("confirmed") is True`（缺/字串 `"true"` 回 `403`、空 Token 回 `400`）。 |
| **AC-08** | `FR-05` | PASS | `scripts/agy-daemon` 支援 `up ui`（loopback 驗證、寫 PID/log、等 `/health` 200）、`status`（顯示 `ui` 與 token mode）、`down`/`down ui`/`down all`（停止 PID 並清除 `.runtime/ui.token`）；預設 `up`/`up llm` 僅 `(llama bridge)`，`up all` 亦不含 `ui`。 |

---

## 2. EC 覆蓋審查（`EC-01` ~ `EC-16`）

| EC | 狀態 | 驗證結果 |
| :--- | :--- | :--- |
| **EC-01** | PASS | `compute_batch_fingerprint([])` → `('', [])`；缺檔 `PublishHistoryStore` `list_entries()` → `[]`、`lookup_fingerprint()` → `None`。 |
| **EC-02** | PASS | 缺 `coser_handle` 或空 `media_inbox/` 時，`GET /api/batches`（`src/ui/app.py:666-677`）與 `build_batch_draft` 安全回傳 JSON，無 `500`。 |
| **EC-03** | PASS | 實測 `POST /api/stage`（`>10` 圖、`>2200` 字、`>30` hashtags）與 `PUT /api/batches/{id}/meta`（`35` tags，含/不含 `coser_handle`）均明確回 `422`。 |
| **EC-04** | PASS | `compute_file_sha256` 採 `64KB` 分塊串流；`batch_meta.yaml` 回寫檢查 `MAX_BATCH_META_BYTES`（`65536B`）（`src/ui/app.py:925`）。 |
| **EC-05** | PASS | 實測未知欄位、非法 `photo_tag_scope`、非法 ISO `schedule_at` 皆回 `422` 不寫檔。 |
| **EC-06** | PASS | `UIConfig` 驗證 loopback host（`GuardError` 為 `ValueError` 子類）與整數埠號 `1..65535`（拒斥 `bool`/字串/超界）；實測 `UIConfig(host="0.0.0.0")` 拋出 `ValidationError`（`isinstance(..., ValueError) == True`）。 |
| **EC-07** | PASS | 離線呼叫 `GET /health`、`GET /api/batches`、`GET /api/status` 皆無需 CDP 即可完成。 |
| **EC-08** | PASS | `POST /api/stage`（`src/ui/app.py:1028-1032`）遇 `login_required`/`human_verification_required` 轉為 `PAUSED_AUTH_REQUIRED` 並移除 `confirm_token`，不寫入假 `PUBLISHED`。 |
| **EC-09** | PASS | 實測損毀 JSON 自動備份為 `.corrupt.<ts>`（mode `0o600`）並重建空帳本。 |
| **EC-10** | PASS | 實測損毀圖片回 `400`、不存在檔案回 `404`，無堆疊洩漏。 |
| **EC-11** | PASS | 實測 8 執行緒併發寫入 20 筆 + 重複寫入 `fp_0/j_0`：結果 `20` 筆、mode `0o600`，零遺失且冪等。 |
| **EC-12** | PASS | `scripts/agy-daemon` `start_ui` 先檢查 PID 與 `/health`，失敗自動回收 PID 與 token；`stop_one` 即使 PID 已不存在仍清除 `$UI_TOKEN_FILE`。 |
| **EC-13** | PASS | 實測無/錯 `X-UI-Token` → `401`（`hmac.compare_digest`）；惡意 `Origin`/`Host` → `403`。 |
| **EC-14** | PASS | 實測縮圖阻擋 `..`/`%2e%2e`/絕對路徑/逃逸 symlink（`400/403`）且輸出零 EXIF；`/api/screenshots/%2e%2e%2fsecret.jpg` → `404`（路由攔截）、`..x.png`/`.hidden.png` → `403`。 |
| **EC-15** | PASS | 實測無 `confirmed`、字串 `"true"` → `403`、空 `confirm_token` → `400`；前端 `publishBtn` 預設 `disabled` 須二次勾選才解鎖。 |
| **EC-16** | PASS | `.runtime/publish_history.json`、`.runtime/ui.token`、草稿皆強制 `0600`；`./media_inbox/` 原檔零異動；MCP 10 工具 / max 195 字。 |

- **裸 `except: pass` 掃描**：本次異動檔案中無裸 `except: pass`；僅 2 處限定 `except OSError: pass`（見下方 Minor-5）。

---

## 3. NFR 與架構資安檢查（`NFR-01` ~ `NFR-04`）

- **MCP 工具預算**：總數 `10` 工具（`<=10`），描述長度明細：
  - `browser_open`: 61｜`browser_snapshot`: 83｜`browser_act`: 79｜`browser_upload`: 79｜`browser_screenshot`: 111
  - `social_inspect_media`: 195｜`social_read`: 122｜`social_stage_post`: 180｜`social_publish_staged`: 97｜`social_schedule_manage`: 119
- **前端純原生與 XSS/CDN 檢查**：`src/ui/templates/index.html` 靜態掃描 `innerHTML` / `outerHTML` / `document.write` / `insertAdjacentHTML` / `eval(` / `new Function` / `http(s)://` / CDN 連結 → **0 筆命中**；全面使用 `textContent` 與 `createElement`。
- **FastAPI 安全邊界**：僅允許 loopback 綁定；強制 `Host`/`Origin`（`403`）；`X-UI-Token` 使用 `hmac.compare_digest`（`401`）；`confirm_token` 與嚴格 `confirmed is True`（`400/403`）；HTML 回應不嵌入 token。
- **帳本原子性**：`fcntl.flock` + `umask 077` + `fsync` + `os.replace` + `0600` + `.corrupt.<ts>` 復原；`./media_inbox/` 全程唯讀。
- **Daemon 隔離性**：預設 `up`/`up llm` 不啟動 Chrome 亦不啟動 UI；`down`/`down ui` 停止 PID 並刪除 `.runtime/ui.token`。
- **NFR-02 / NFR-03 / NFR-04**：屬 Stage 3B / 4 / 5 門檻項目，將於後續關卡執行驗證。

---

## 4. 計畫可追蹤性（Plan Traceability）

`git diff --name-only CP-1..HEAD` 共計 **14 個檔案**，與 `docs/01_plan.md` 允許清單 100% 吻合（其餘 4 檔為 `T-704` 與 `T-705`）：

- **`T-701` (5/5)**: `src/social/publish_history.py`, `src/social/draft_builder.py`, `src/social/inbox_discovery.py`, `src/mcp_social_server.py`, `src/scheduler/worker.py`
- **`T-703` (6/6)**: `scripts/agy-daemon`, `src/config.py`, `config/settings.yaml`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`
- **`T-702` (3/3)**: `src/ui/__init__.py`, `src/ui/app.py`, `src/ui/templates/index.html`
- **禁改路徑檢核**：`Workflow-for-Agent/`、`gates.yml`、`.security-allowlist.yml`、`./media_inbox/`、`./chrome-profile/` → **0 異動**（工作區僅有 Router 產生之 `docs/cache/*`、`docs/checkpoints.json`、`docs/stage_state.json` 未提交更新）。

---

## 5. Minor 觀察項目（不阻擋 Gate 2）

1. **`src/ui/app.py:214`** — `if parsed.path not in ("", "")` 重複字面值 typo（應為 `("", "/")`）；目前行為更嚴格，無資安風險。
2. **`src/ui/app.py:766`** — `media_thumbnail` 使用 `_validate_relative_inbox_path()` 而未直接重用 `MediaGuard(app_cfg).validate_inbox_subpath(...)`（目前實作對編碼穿越/絕對路徑更嚴格，建議後續統一並補齊 `max_media_size_mb` 一致性）。
3. **`src/social/inbox_discovery.py:435`** — `discover_inbox_batches()` 參數預設 `include_already_posted: bool = True`（仍會標記 `already_posted=True` 供下游跳過草稿就緒），而 `social_inspect_media` 與 `GET /api/batches` 預設為 `False`；建議於 docstring 註記差異。
4. **`src/ui/templates/index.html:935`** — 切換 `forceRedraftToggle` 會觸發 `loadBatches()` 並呼叫 `populateMetaForm(updated)`，可能覆蓋使用者尚未儲存的表單編輯；另 `src/ui/app.py:629` CSP 含 `'unsafe-inline'`（因單檔內嵌 script/style，已由 `default-src 'self'` 與零 `innerHTML` 緩解）。
5. **`src/social/publish_history.py:102`、`src/ui/app.py:159`** — 各有一處限定型 `except OSError: pass`（分別為 lock 檔 `chmod` 與關閉時清除 token 檔之 best-effort 處理），非裸 `except: pass` 亦不影響資料一致性。

---

## 6. 結論

- **Critical**：`0`
- **Important**：`0`
- **Minor**：`5`
- **Verdict**：**`PASS`**（准予進入 `CP-2` 與 Stage 3A `T-705`）
