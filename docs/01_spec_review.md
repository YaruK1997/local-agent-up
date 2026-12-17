# Stage 1 R3 規格冷讀審查報告（Round 2 — v0.5.0）

- **審查任務**：`REV-STAGE1`（Clean-Room Spec Cold-Read Review Round 2）
- **審查角色**：`W4_REVIEWER_TESTER`（`clean_room_bypass: true`）
- **審查範圍（僅讀取授權檔案）**：
  - `.scratch/payloads/REV-STAGE1_review_in.json`
  - `docs/00_task_dag.json`
- **Verdict: PASS**
- **Blocking: 0**
- **Non-Blocking Notes: 1**

---

## 1. R1 審查：零歧義與 100% 可量化檢核（FR / AC / NFR）

### 1.1 功能需求（FR-01 .. FR-05）
| 編號 | 量化指標與明確性檢核 | 狀態 |
| :--- | :--- | :---: |
| `FR-01` | 明列移除 6 個根目錄容器化檔案（`Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example`），明確保留標籤 `cp/CP-5-20261217_031133` 與不刪除任何 `cp/CP-*`，並維持 8 項 `.gitignore` 保護路徑。 | PASS |
| `FR-02` | `LOCAL_AGENT_HOME` 預設、4 個 PID 檔、預設目標（`up` 預設 `llm` 啟動 `127.0.0.1:8080` + `127.0.0.1:8090` 與 `0` Chrome 彈窗；`down` 預設 `all`、`SIGTERM` 等待 `5s` ➔ `SIGKILL`）、`chrome-profile` 指令列防誤殺檢查、`0600` 權限、健康等待逾時上限（`llama` `90s` / `LLAMA_START_TIMEOUT`、`bridge` & `chrome` `15s` / `BRIDGE_START_TIMEOUT` & `CHROME_START_TIMEOUT`、`scheduler` `10s`）與 `start_chrome.sh` (`127.0.0.1:9222`) 皆已明確量化。 | PASS |
| `FR-03` | `agy-local` 唯讀 Fail-Fast 檢核上限 `<= 0.5s`（`127.0.0.1:8090/health`），明確區分 `ok` / `loading` (`503`) / `unreachable`，並明定 `--with-llm`、`--with-social`、`--sdk` 與參數透傳行為。 | PASS |
| `FR-04` | `src/browser/cdp_controller.py` 移除 `127.0.0.1:6080` noVNC 指引並改導引 `agy-daemon up social` 與可見本機 Chrome 視窗；`src/config.py` 與 `config/settings.yaml` 保留環境變數覆寫、`GuardError` 校驗、`127.0.0.1` 預設與 2026 `config/events_calendar.yaml`（21 場次）。 | PASS |
| `FR-05` | `scripts/install_global.sh` 定義 Python 3.12 non-editable venv、`bin/start_*.sh`、3 個 `~/.local/bin/` symlink、`mcp_config.json` (`0600`) 直連本機 venv `src.mcp_social_server`、保留使用者資料（`chrome-profile`、`schedule_queue.json`、`config.yaml`），並涵蓋 `SKILL.md`、`README.md`、`docs/06_deployment_guide.md` 同步更新。 | PASS |

### 1.2 驗收標準（AC-01 .. AC-10）
- `AC-01` 至 `AC-10` 均採用結構化 Given -> When -> Then 格式，無模糊形容詞。
- 關鍵數值與行為條件完全可驗證：`0` Chrome 彈窗、`0600` 權限、`<= 0.5s`、`503 LOADING`、不含 `127.0.0.1:6080` / noVNC、`9` 個 MCP 工具（單描述 `<= 320` 字）、`confirm_token` 兩階段確認、`100%` 冪等與保留規則。

### 1.3 非功能需求（NFR-01 .. NFR-05）
- `NFR-01`：`agy-local` 唯讀檢查 `<= 0.5s`，`0` 次非預期瀏覽器啟動。
- `NFR-02`：`agy-daemon down` `100%` 釋放受管行程與監聽埠，`0` 次誤殺個人 Chrome。
- `NFR-03`：Metal `llama-server` (`8080`) 與 `gemini_bridge` (`8090`) 連續 `3` 次 HTTP `200 OK` Healthcheck，加上 `3` 次本機 venv 9 工具 MCP stdio 交握全數通過。
- `NFR-04`：已完整填入且可量化——全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`、`src/scheduler/`、`src/browser/guards.py`）`>= 90%`、全數 `14` 項邊界條件對應率 `100%`。
- `NFR-05`：Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、`schedule_queue.json` 與 `mcp_config.json` 權限 `0600`、`tests/test_guards_and_bridge.py` `7` 項與全套測試 `100%` 通過。

---

## 2. R2 審查：7 大邊界類別（EC-01 .. EC-14）切片完整性

| 邊界類別 | 對應編號 | 具體測試條件摘要 | 狀態 |
| :--- | :--- | :--- | :---: |
| 空值／缺失 | `EC-01`, `EC-02` | `up` 無參數預設僅啟動 `llm`（0 Chrome、0 scheduler）；`runtime` 或 `schedule_queue.json` 缺失時自動初始化並強制 `0600`。 | PASS |
| 極大值／溢位 | `EC-03`, `EC-04` | 等待逾時上限明確量化（`llama` `90s`、`bridge`/`chrome` `15s`、`scheduler` `10s`，支援環境變數覆寫）並回非零碼與日誌路徑；截圖與日誌集中寫入 `$LOCAL_AGENT_HOME/runtime/{screenshots,logs}`。 | PASS |
| 非法格式 | `EC-05`, `EC-06` | 未知子指令／目標回傳非零退出碼與 Usage；`LLAMA_HOST` / `LLAMA_BASE_URL` / `CHROME_CDP_HOST` 非法協定、含帳密或非法埠號拋出 `GuardError`。 | PASS |
| 逾時／斷線 | `EC-07`, `EC-08` | `llama-server` 回 `503` 時 bridge `/health` 回 `loading` 且 `agy-local` 於 `<= 0.5s` 顯示 `LOADING` 快速退出；`127.0.0.1:9222` 不可達時 MCP 立即導引 `agy-daemon up social`，絕不彈出 Chrome。 | PASS |
| 資料遺失／損毀 | `EC-09`, `EC-10` | Stale PID 自動偵測安全清理不誤報；`down` 與重跑 `install_global.sh` 後 `chrome-profile`、`schedule_queue.json`、`config.yaml` `100%` 保留。 | PASS |
| 併發／冪等 | `EC-11`, `EC-12` | 重複 `up` / `down` 100% 冪等無錯誤退出碼；`mcp` 與 `scheduler` 同時讀寫 `schedule_queue.json` 透過 `fcntl.flock` 維持原子互斥與 `0600`。 | PASS |
| 權限／風控 | `EC-13`, `EC-14` | `down chrome` / `down all` 嚴格比對 `--user-data-dir` 含專用 `chrome-profile` 且服務僅監聽 `127.0.0.1`；維持 `9` 個 MCP 工具（單描述 `<= 320` 字）與 `confirm_token` 兩階段鎖，登入／2FA 由人類於可見 Chrome 完成。 | PASS |

---

## 3. R3 審查：DAG 拓樸、路徑隔離、全追蹤覆蓋與驗證指令

### 3.1 無環性（Acyclicity）與階段拓樸
`docs/00_task_dag.json`（`schema_version: "2.0"`, `project_version: "v0.5.0"`）共定義 7 個任務，拓樸順序清晰且完全無環：
```text
Batch 1 (Parallel):  T-501 (W3_CODER, STAGE_2) ──┐
                     T-502 (W3_CODER, STAGE_2) ──┼─► T-503 ─► T-504 ─► T-505 ─► T-507 (W4, STAGE_2) ─► T-506 (W4, STAGE_3A)
```
`REV-STAGE1_review_in.json` 之 `dag_traceability` 與 `docs/00_task_dag.json` 在 `task_id`、`stage`、`worker_role`、`depends_on` 與 `spec_refs` 上完全一致。

### 3.2 `allowed_paths` 批次互斥性（Disjointness）
| 任務 | `depends_on` | `allowed_paths` | 與同批／其餘任務交集 |
| :--- | :--- | :--- | :---: |
| `T-501` | `[]` | `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`, `compose.yml`, `compose.gpu.yml`, `.env.example` | `∅` |
| `T-502` | `[]` | `src/browser/cdp_controller.py`, `src/config.py`, `config/settings.yaml` | `∅` |
| `T-503` | `["T-501", "T-502"]` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | `∅` |
| `T-504` | `["T-503"]` | `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md` | `∅` |
| `T-505` | `["T-504"]` | `README.md`, `docs/06_deployment_guide.md` | `∅` |
| `T-507` | `["T-505"]` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | `∅` |
| `T-506` | `["T-507"]` | `tests/test_daemon_and_container.py`, `tests/test_native_daemon_cli.py`, `docs/03_test_plan.md` | `∅` |

同批並行任務 `T-501` 與 `T-502` 路徑完全互斥，且全部 7 個任務兩兩 `allowed_paths` 交集皆為空集。

### 3.3 需求全覆蓋率（Traceability Coverage）
- `traceability_index.selected_ids` 包含全部 34 項 ID：`FR-01..05`（5 項）、`AC-01..10`（10 項）、`EC-01..14`（14 項）、`NFR-01..05`（5 項），`missing_ids: []`。
- STAGE_2 實作任務 `T-501..T-505` 已覆蓋全數 `FR-01..05`、`AC-01..10`、`EC-01..14` 及 `NFR-01, NFR-02, NFR-03, NFR-05`；覆蓋率／測試指標 `NFR-04` 由 `T-507`（Gate 2 自動審查）與 `T-506`（Stage 3A 測試套件重寫）承接，且 `T-507` 與 `T-506` 皆完整涵蓋全部 34 項 ID。

### 3.4 驗證指令（`verification_cmd`）有效性
- `T-501`：以 `test ! -e` 逐一驗證 6 個 Docker 檔案移除，並以 `git tag -l` + `grep -q` 驗證 `cp/CP-5-20261217_031133` 保留，語法有效。
- `T-502`：使用專案明確路徑 `.venv/bin/python -m py_compile`、`! grep -q '6080'` 與 `.venv/bin/python -m pytest tests/test_guards_and_bridge.py -q`，語法與環境路徑皆有效。
- `T-503`：`bash -n` 檢查三支腳本語法並驗證 `! scripts/agy-daemon __invalid__ >/dev/null 2>&1` 非零退出碼，語法有效。
- `T-504`：`bash -n scripts/install_global.sh`、`! grep -q '6080' .agents/skills/social-browser/SKILL.md` 與 `grep -q 'src.mcp_social_server' scripts/install_global.sh`，語法有效。
- `T-505`：`test -s` 確認非空並檢查 `README.md` 與 `docs/06_deployment_guide.md` 無 `127.0.0.1:6080`，語法有效。
- `T-507`：使用 `.venv/bin/python -c` 載入 `.scratch/review/stage2_gate_result.json` 並斷言 `d['verdict']=='PASS'`，語法有效。
- `T-506`：使用 `.venv/bin/python -m pytest tests/test_native_daemon_cli.py tests/test_guards_and_bridge.py -q`，語法有效。

---

## 4. 非阻塞觀察（Non-Blocking Notes）

1. **[Info / Convention]** `T-507` 與 `T-506` 的 `isolation.mode` 設為 `"MAIN_READ_ONLY"`，同時在 `allowed_paths` 列出審查／測試輸出檔（`docs/02_auto_review.md`、`.scratch/review/stage2_gate_result.json` 與 `tests/*`、`docs/03_test_plan.md`）。此為 `W4_REVIEWER_TESTER` 僅產出驗證／審查產物、不修改 `src/` 與 `scripts/` 之工作流程慣例，不影響並行安全與 DAG 正確性。

---

## 5. 最終結論

**Verdict: PASS**（0 Blocking）
Stage 1 R3 規格切片與 `docs/00_task_dag.json` 通過 Round 2 獨立冷讀審查，可進入下一階段執行。
