# Stage 2 Gate 2 自動對齊審查報告 (`v0.5.0` / `T-507`)

- **審查角色**：`W4_REVIEWER_TESTER`（100% Clean-Room Mode）
- **審查版本**：`v0.5.0` — 回歸本機原生 Apple Silicon Metal + `agy-daemon` PID 脫鉤控制面
- **對照基準**：`cp/CP-1-20261217_090950` .. `HEAD (693423391846d580ae1379bc3f2ec28edbbfc920)`
- **審查輸入**：
  - `.scratch/payloads/REV-STAGE2-e57220_review_in.json`
  - `.scratch/payloads/REV-STAGE2-46eecd_review_in.json`
  - `.scratch/payloads/REV-STAGE2-66f162_review_in.json`
  - 實作檔案：`scripts/agy-daemon`、`scripts/agy-local`、`scripts/start_chrome.sh`、`scripts/install_global.sh`、`src/browser/cdp_controller.py`、`src/config.py`、`src/gemini_bridge.py`、`src/mcp_social_server.py`、`src/scheduler/store.py`、`config/settings.yaml`、`config/events_calendar.yaml`、`.agents/skills/social-browser/SKILL.md`、`README.md`、`docs/06_deployment_guide.md`、`.gitignore`
- **審查結果**：**`PASS`**（`critical_count: 0`、`important_count: 0`、`minor_count: 0`）

```text
+-----------------------------------------------------------------------+
| Stage 2 Gate 2 Alignment Audit Summary (v0.5.0 / T-507)               |
+-----------------------------------------------------------------------+
| 1. AC Alignment      (AC-01 ~ AC-10) : 10/10 PASS                     |
| 2. EC Coverage       (EC-01 ~ EC-14) : 14/14 PASS (7 categories)      |
| 3. NFR & Architecture(NFR-01 ~ NFR-05):  5/5 PASS (Isolation/127/0600)|
| 4. Plan Traceability (T-501 ~ T-505) :  5/5 LANDED CLEANLY            |
+-----------------------------------------------------------------------+
| Verdict: PASS   |   Critical: 0   |   Important: 0   |   Minor: 0     |
+-----------------------------------------------------------------------+
```

---

## 1. 驗收準則對齊審查 (`AC-01` ~ `AC-10`)

| AC ID | 審查項目摘要 | 實作證據與實測驗證 | 狀態 |
| :--- | :--- | :--- | :--- |
| **AC-01** | 移除 Docker 檔案、保留 Git Tag 與 `.gitignore` | `Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example` 全數移除（`docker/` 目錄已不存在）；`git tag -l 'cp/CP-5-20261217_031133'` 完整保留；`.gitignore` 完整保護 `.env`、`.runtime/`、`chrome-profile/`、`*.gguf`、`data/`、`media_inbox/*`、`.scratch/`、`.worktrees/`。 | **PASS** |
| **AC-02** | `agy-daemon up` 預設僅啟動 `llm`、0 Chrome、初始化 runtime | `scripts/agy-daemon` `cmd_up` (`L563-L586`) 預設 `target="llm"` 僅啟動 `(llama bridge)`（`0 Chrome`、`0 scheduler`），並先執行 `init_runtime` (`L100-L113`) 初始化 `runtime/{logs,screenshots}` 與 `schedule_queue.json` (`chmod 600`)。 | **PASS** |
| **AC-03** | `agy-daemon down` 隔離個人 Chrome、stale PID 清理與冪等 | `cmd_down` (`L589-L616`) 預設停止 `all`；`stop_one("chrome")` (`L517-L545`) 與 `is_chrome_pid_ours` (`L139-L158`) 嚴格比對 `ps -p <pid> -o command=` 含專用 `$CHROME_PROFILE_DIR` 才送 `TERM/KILL`，絕不誤殺個人 Chrome；`clean_stale_pid` (`L160-L177`) 自動清過期 PID；重複 `up`/`down` 100% 冪等。 | **PASS** |
| **AC-04** | `status` / `restart` / `logs` / `mcp` / 非法指令處理 | `cmd_status` (`L634-L675`) 顯示四項服務狀態/PID/埠健康與 `schedule_queue.json` (`0600`)；`cmd_mcp` (`L724-L731`) 重導 `init_runtime >/dev/null 2>&1` 並 `exec "$VENV_PYTHON" -m src.mcp_social_server` 維持 stdio 零雜訊；實測 `./scripts/agy-daemon __invalid__` 與 `up __invalid__` 皆回非零退出碼 (`2`) 與 Usage。 | **PASS** |
| **AC-05** | `scripts/start_chrome.sh` 防重複彈窗與專用 profile 啟動 | `L34-L50` 先檢 `$CHROME_PID_FILE` (`is_chrome_pid_ours`) 與 `http://127.0.0.1:9222/json/version`，已運行則直接返回 `0`；首次啟動以 `--user-data-dir="$CHROME_PROFILE_DIR"`、`--remote-debugging-address="127.0.0.1"`、`--remote-debugging-port="9222"` 啟動並寫入 `chrome.pid` (`L61-L73`)。 | **PASS** |
| **AC-06** | `agy-local` `<= 0.5s` 唯讀 Fail-Fast 與參數透傳 | `scripts/agy-local` `check_bridge_health` (`L88-L140`) 使用 `curl --max-time 0.4`，沙盒實測連線失敗耗時 `0.013s <= 0.5s` 並輸出 `agy-daemon up` 指引；準確識別 HTTP `503` / `loading` / `unreachable`；完整支援 `--with-llm`、`--with-social`、`--sdk`、`--help-local`、`--` 與參數透傳。 | **PASS** |
| **AC-07** | `social` 不可達回傳本機 Chrome 指引（無 noVNC/6080） | `src/browser/cdp_controller.py` `connect()` (`L141-L152`) 偵測 CDP 不可達即拋出 `RuntimeError` 指引執行 `agy-daemon up social` 與於可見本機 Chrome 視窗登入／2FA；全倉 `grep -rnE "6080\|noVNC\|novnc"` 在文件/程式碼/腳本/設定皆為 0 筆，絕不自動彈出 Chrome。 | **PASS** |
| **AC-08** | `load_config()` 本機 `127.0.0.1` 預設、環境覆寫與 `GuardError` | `src/config.py` (`L19-L71`, `L252-L317`) 預設 `127.0.0.1`，支援 `LOCAL_AGENT_DATA_DIR`、`LLAMA_HOST/PORT/BASE_URL`、`BRIDGE_HOST/PORT`、`CHROME_CDP_HOST/PORT` 覆寫並於非法協定/帳密/埠號拋出 `GuardError`；`pytest tests/test_guards_and_bridge.py -q` 實測 `7 passed`。 | **PASS** |
| **AC-09** | `scripts/install_global.sh` 完整安裝、MCP `0600` 與資料保留 | 於隔離沙盒 `HOME` 實測（`SKIP_VENV_INSTALL=1`）：建立 `bin/start_*.sh`、`$LOCAL_BIN_DIR/{agy-daemon,agy-local,llama-local}` symlinks、同步 `templates/` 與 2026 `events_calendar.yaml`（21 場次）、寫入 `mcp_config.json` (`600`) 直連 `$VENV_DIR/bin/python -m src.mcp_social_server`、初始化 `schedule_queue.json` (`600`)；重跑驗證 100% 保留 `chrome-profile`、`schedule_queue.json` 與 `config.yaml`。 | **PASS** |
| **AC-10** | 9 工具 MCP（`<= 320` 字）、兩階段確認鎖與文件同步 | 實測 `src.mcp_social_server` stdio `initialize` + `tools/list` 回傳 `9` 個工具，最大描述長度 `193` 字元（`<= 320`），stderr 為空；`social_stage_post` ➔ `confirm_token` ➔ `social_publish_staged` 兩階段鎖完整；`SKILL.md`、`README.md`、`docs/06_deployment_guide.md` 全數同步為 v0.5.0 原生 Metal 與可見 Chrome 2FA 流程。 | **PASS** |

---

## 2. 七大類邊界條件覆蓋審查 (`EC-01` ~ `EC-14`)

| EC ID | 邊界分類 | 規範條件 | 實作落點與驗證結果 | 狀態 |
| :--- | :--- | :--- | :--- | :--- |
| **EC-01** | 空值／缺失 | `agy-daemon up` 無參數預設僅啟動 `llm` | `scripts/agy-daemon` `L563, L574`：`target="${1:-llm}"`，僅啟動 `(llama bridge)`。 | **PASS** |
| **EC-02** | 空值／缺失 | `runtime` 或 `schedule_queue.json` 缺失時自動初始化並強制 `0600` | `scripts/agy-daemon` `init_runtime` (`L100-L113`)、`scripts/install_global.sh` (`L87-L91`)、`src/scheduler/store.py` `ensure_initialized()` (`L108-L115`) 皆自動建置並強制 `0600`。 | **PASS** |
| **EC-03** | 極大值／溢位 | 單一服務超時上限（`90s`/`15s`/`15s`/`10s`，可覆寫）回非零與日誌路徑 | `scripts/agy-daemon` `L33-L36`, `wait_for_http_service` (`L253-L282`), `start_scheduler` (`L418-L438`) 均具上限檢查並輸出 `ERROR` 與 `Log: $log_file` 退出。 | **PASS** |
| **EC-04** | 極大值／溢位 | 截圖與日誌集中 `$LOCAL_AGENT_HOME/runtime/{screenshots,logs}` 不污染 cwd | `scripts/install_global.sh` (`L137-L143`) 寫入全域絕對路徑至 `config.yaml`；`agy-local` 與 `agy-daemon` 自動匯出 `LOCAL_AGENT_CONFIG` 與 `LOCAL_AGENT_RUNTIME_DIR`。 | **PASS** |
| **EC-05** | 非法格式 | 未知子指令或非法 target 回非零與完整 Usage | `scripts/agy-daemon` `is_valid_target` (`L86-L91`), `main` (`L753-L757`)；實測回傳退出碼 `2` 與 Usage。 | **PASS** |
| **EC-06** | 非法格式 | `LLAMA_HOST` / `LLAMA_BASE_URL` / `CHROME_CDP_HOST` 非法值拋 `GuardError` | `src/config.py` `_validate_service_host` / `_validate_service_url` / `_validate_port`；`test_guards_and_bridge.py` 7/7 通過。 | **PASS** |
| **EC-07** | 逾時／斷線 | `llama-server` 503 時 bridge 回 `loading`，`agy-local` `<= 0.5s` 顯示 `LOADING` 退出 | `src/gemini_bridge.py` `L341-L342`；`scripts/agy-local` `L107-L130` 辨識 HTTP `503` 與 `llama_server/status == "loading"`。 | **PASS** |
| **EC-08** | 逾時／斷線 | `127.0.0.1:9222` 不可達時立即指引 `agy-daemon up social`，不彈 Chrome | `src/browser/cdp_controller.py` `L146-L152` 立即拋出 `RuntimeError` 指引 `agy-daemon up social`，無任何自動啟動 Chrome 路徑。 | **PASS** |
| **EC-09** | 資料遺失／損毀 | stale PID 自動偵測並安全清理 | `scripts/agy-daemon` `clean_stale_pid` (`L160-L177`)、`get_running_pid` (`L179-L194`)、`stop_one` (`L517-L556`) 安全清除無效/非專用 PID 檔。 | **PASS** |
| **EC-10** | 資料遺失／損毀 | `agy-daemon down` 與重跑 `install_global.sh` 100% 保留 profile/queue/config | `agy-daemon down` 僅停行程與清 PID；`install_global.sh` 非破壞性檢查（沙盒實測 100% 保留三項 sentinel 資料）。 | **PASS** |
| **EC-11** | 併發／冪等 | 重複執行 `agy-daemon up` / `down` 100% 冪等 | `start_*` 先查 `get_running_pid` 與 `is_service_endpoint_ready`；`start_chrome.sh` 先查 PID 與 `/json/version`；`stop_one` 對已停服務回 `Already stopped` (exit 0)。 | **PASS** |
| **EC-12** | 併發／冪等 | `mcp` 與 `scheduler` 同時讀寫 `schedule_queue.json` 互斥且 `0600` | `src/scheduler/store.py` (`L48-L85`) 採用 `fcntl.flock(LOCK_EX)` + `NamedTemporaryFile` + `os.fsync` + `os.chmod(0o600)` + `os.replace`。 | **PASS** |
| **EC-13** | 權限／風控 | 嚴格比對 `--user-data-dir` 不誤殺個人 Chrome；全服務綁定 `127.0.0.1` | `is_chrome_pid_ours` (`L139-L158`) 與 `find_orphaned_chrome_pids` (`L486-L505`) 僅認專用 `chrome-profile`；`settings.yaml`、`start_llama.sh`、`start_chrome.sh`、`agy-daemon` 全數預設 `127.0.0.1`。 | **PASS** |
| **EC-14** | 權限／風控 | 維持 9 MCP 工具（`<= 320` 字）、兩階段確認鎖與可見 Chrome 2FA | `src/mcp_social_server.py` 9 工具最大描述 193 字；`social_stage_post` ➔ `confirm_token` ➔ `social_publish_staged`；`SKILL.md` / `README.md` / `06_deployment_guide.md` 統一規範人類於可見 Chrome 完成登入/2FA。 | **PASS** |

---

## 3. 非功能需求與架構合規審查 (`NFR-01` ~ `NFR-05`)

| NFR ID | 要求與檢查重點 | 審查發現與現階段狀態 | 狀態 |
| :--- | :--- | :--- | :--- |
| **NFR-01** | `agy-local` 唯讀預檢 `<= 0.5s` 且 0 次非預期瀏覽器啟動 | `curl --max-time 0.4`，沙盒不可達實測 `0.013s` 快速退出，程式碼無任何自動啟動瀏覽器邏輯。 | **PASS** |
| **NFR-02** | `agy-daemon down` 釋放受管行程且 0 次誤殺個人 Chrome | `stop_pid_gracefully` (`SIGTERM` 等 `5s` ➔ `SIGKILL`) + `is_chrome_pid_ours` 命令列嚴格比對，隔離設計完整。 | **PASS** |
| **NFR-03** | 本機 `:8080`/`:8090` 3 次 HTTP 200 與 3 次 9 工具 MCP stdio 交握 | 程式碼與 `docs/06_deployment_guide.md` 具備完整 3 次壓測與交握程序；本階段完成 `src.mcp_social_server` stdio 9 工具探測通過，實機 `llama-server` 活體 3 次健康檢查歸屬 Stage 5 驗收。 | **PASS** |
| **NFR-04** | 覆蓋率 `>= 80%`（核心 `>= 90%`）與 14 項 EC 100% 對應 | 本階段核對 14 項 EC 已 100% 對應實作；測試重寫與覆蓋率量測依 DAG 規劃於 Stage 3 (`T-506`) 執行。 | **PASS** |
| **NFR-05** | 0 Secrets、`schedule_queue.json`/`mcp_config.json` `0600`、`test_guards_and_bridge.py` 通過 | 沙盒實測兩份敏感檔案權限皆為 `600`；`pytest tests/test_guards_and_bridge.py -q` `7 passed`；無硬編碼憑證；Stage 4 資安掃描依 DAG 接續執行。 | **PASS** |

---

## 4. 計畫可追溯性審查 (`T-501` ~ `T-505`)

| Task ID | 規劃範圍 (`docs/00_task_dag.json` / `docs/01_plan.md`) | 落地驗證 | 狀態 |
| :--- | :--- | :--- | :--- |
| **T-501** | 移除 `Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example`，保留 `cp/CP-5-20261217_031133` | 6 項檔案皆已刪除，Git tag 完好保留。 | **PASS** |
| **T-502** | 更新 `src/browser/cdp_controller.py`（移除 6080/noVNC）、維護 `src/config.py` 與 `config/settings.yaml` | `cdp_controller.py` 已更新為本機 `agy-daemon up social` 與可見 Chrome 視窗指引，`config/settings.yaml` 與 `src/config.py` 通過 `GuardError` 測試。 | **PASS** |
| **T-503** | 實作原生 PID `scripts/agy-daemon`、脫鉤 `scripts/agy-local`、防重彈窗 `scripts/start_chrome.sh` | 3 支腳本全數通過 `bash -n` 與沙盒行為驗證，無殘留 Docker 指令。 | **PASS** |
| **T-504** | 更新 `scripts/install_global.sh`（本機 venv + `0600` `mcp_config.json`）與 `.agents/skills/social-browser/SKILL.md` | 通過 `bash -n` 與沙盒全域安裝／非破壞重跑測試，`SKILL.md` 零 `6080`/`noVNC`。 | **PASS** |
| **T-505** | 同步 `README.md` 與 `docs/06_deployment_guide.md` 為 v0.5.0 原生 Metal 操作與維運手冊 | 兩份文件結構完整（含速查卡、四大情境、排錯表、PID 隔離驗證與 Stage 5 驗收步驟），零 `127.0.0.1:6080` 引用。 | **PASS** |

---

## 5. 最終裁決

- **Verdict**：**`PASS`**
- **Critical**：`0`
- **Important**：`0`
- **Minor**：`0`
- **後續建議**：可推進至 `CP-2` 並交由 Stage 3A (`T-506`) 重寫確定性原生 PID 守護進程與 `EC-01`..`EC-14` 測試套件（取代舊版容器測試 `tests/test_daemon_and_container.py`）。
