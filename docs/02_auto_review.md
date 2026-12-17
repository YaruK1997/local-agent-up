# Stage 2 Gate 2 自動對齊審查報告 (`docs/02_auto_review.md`)

- **審查階段**：Stage 2 Gate 2（Clean-Room 自動規格對齊審查）
- **審查角色**：`W4_REVIEWER_TESTER`
- **綜合結論（Verdict）**：`PASS`
- **問題統計**：
  - `Critical`: **0**
  - `Important`: **0**
  - `Minor`: **2**（皆為非阻斷性文件／註解微調建議）
- **審查依據來源**：
  - Part 1（容器、Compose、Python 核心與控制面）：`.scratch/review/gate2_part1.json`（切片 `REV-S2-B1`, `REV-S2-B2a`, `REV-S2-B2b`, `REV-S2-B3a`, `REV-S2-B3b`）
  - Part 2（安裝腳本、Skill 與部署文件）：`.scratch/review/gate2_part2.json`（切片 `REV-S2-B4a`, `REV-S2-B4b`, `REV-S2-B5`, `REV-S2-B6`, `REV-S2-B7`）

```
+------------------------------------------------------------------------+
| Stage 2 Gate 2 綜合判定：PASS                                          |
| Critical: 0  |  Important: 0  |  Minor: 2                              |
+------------------------------------------------------------------------+
  維度 1：AC Alignment (AC-01 ~ AC-10)      --> PASS
  維度 2：EC Coverage  (EC-01 ~ EC-14)      --> PASS (EC-12 既有 flock 歸屬 Stage 3 實測)
  維度 3：NFR & Architecture (NFR-01~05)    --> PASS (NFR-02~05 動態掃描/測試歸屬 Stage 3/4)
  維度 4：Plan Traceability (T-401 ~ T-406) --> PASS (T-407 屬測試與總驗收階段)
```

---

## 1. Acceptance Criteria 對齊結果（AC-01 ~ AC-10）

| 項目 | 狀態 | 關鍵對齊證據 |
| :--- | :--- | :--- |
| **AC-01** | `PASS` | `Dockerfile` 與 `docker/Dockerfile.chrome` 皆採 Multi-stage（`builder -> runtime`）建置並以非 root `USER appuser`（uid/gid 1000）執行；`Dockerfile` 移除 `pip`/`setuptools`/`wheel`（`trivy image` 動態掃描將於 Stage 3/4 執行）。 |
| **AC-02** | `PASS` | `compose.yml` 所有宿主機埠僅綁定 `127.0.0.1:`（`bridge` `8090`、`chrome` noVNC `6080`）；CDP `9222` 僅 `expose` 於 `local-agent-net`；`chrome` 含 `shm_size: "2gb"`；`./templates` 與 `./config` 掛載 `:ro`；`.gitignore` 與 `.dockerignore` 均納入 `data/` 與 `.env*`。 |
| **AC-03** | `PASS` | `scripts/agy-daemon` `cmd_up` 預設目標為 `llm`，僅啟動 `--profile llm`（0 Chrome / 0 scheduler）；`ensure_data_dirs()` 與 `scripts/install_global.sh` 初始化 `./data/*` 並強制 `schedule_queue.json` 權限為 `0600`；`scripts/start_chrome.sh` 委派至 `agy-daemon up social`。 |
| **AC-04** | `PASS` | `scripts/agy-daemon` `require_vnc_password()` 於 `social`/`all`/`chrome` 目標檢查環境變數與 `.env` 內之 `VNC_PASSWORD`，缺失或為空即印出 `.env.example` 設定提示並 `exit 1`；`docker/Dockerfile.chrome` entrypoint 亦於 `VNC_PASSWORD` 為空時拒絕啟動並 `exit 1`。 |
| **AC-05** | `PASS` | `scripts/agy-daemon` `cmd_down` 預設目標為 `all`；`cmd_status` 顯示容器狀態、bridge `/health` 與 `schedule_queue.json` `0600` 權限；未知子指令、非法目標或非法 `logs` 服務名稱皆輸出錯誤與 Usage 至 stderr 並回傳 `exit 2`。 |
| **AC-06** | `PASS` | `scripts/agy-local` `check_bridge_health()` 採唯讀 `curl --max-time 0.4`（或 `0.25`）進行 Fail-Fast（不彈 Chrome），不可達或遇 `503`/`loading` 時快速提示 `agy-daemon up` / `LOADING` 並 `exit 1`；就緒時支援 `--with-llm`、`--with-social`、`--sdk` 與完整參數透傳至 `agy`。 |
| **AC-07** | `PASS` | `src/config.py` `load_config()` 支援 `LOCAL_AGENT_DATA_DIR` 對應 `./data/*` 路徑，並以 `_validate_service_host` / `_validate_service_url` / `_validate_port` 驗證 `LLAMA_*`、`BRIDGE_*`、`CHROME_CDP_*`，非法協定、含帳密主機或無效埠皆拋 `GuardError`。 |
| **AC-08** | `PASS` | `src/browser/cdp_controller.py` `_resolve_cdp_url()` 將服務名解析為內網 IPv4；CDP 不可達時拋出含 `agy-daemon up social` 與 `http://127.0.0.1:6080` 指引之 `RuntimeError`。`src/gemini_bridge.py` `/health` 準確反映 `llama` `ok` (`200`) / `loading` (`503`) / `unreachable`。 |
| **AC-09** | `PASS` | `scripts/agy-daemon` `cmd_mcp` 將 `ensure_data_dirs` 重導至 `/dev/null` 並以 `exec -T` / `run --rm -T --no-deps` 維持乾淨 stdio；`scripts/install_global.sh`、`SKILL.md`、`README.md` 與 `docs/06_deployment_guide.md` 一致註冊並對齊 9 個 MCP 工具（`<= 320` 字）與兩階段 `confirm_token` 人工核可（`src/mcp_social_server.py` 實作於 Gate 3 stdio 測試實測驗證）。 |
| **AC-10** | `PASS` | `scripts/install_global.sh` 建立 `~/.local/bin/agy-daemon` 與 `~/.local/bin/agy-local` symlink，以原子寫入安全合併 `~/.gemini/config/mcp_config.json`（`social_browser` 指向 `agy-daemon mcp`、`chmod 0600`），並同步 `SKILL.md`、`README.md`、`docs/06_deployment_guide.md` 至 `v0.4.0`。 |

---

## 2. Edge Cases 覆蓋結果（EC-01 ~ EC-14）

| 邊界編號 | 類別 | 狀態 | 檢核證據 |
| :--- | :--- | :--- | :--- |
| **EC-01** | 空值/缺失 | `PASS` | `agy-daemon up` 無參數預設 `llm` Profile（0 Chrome、0 scheduler）。 |
| **EC-02** | 空值/缺失 | `PASS` | `.env` 缺失或 `VNC_PASSWORD` 為空時，`agy-daemon up social/all/chrome` 與 `chrome-entrypoint.sh` 雙重拒絕啟動（且不阻擋 `up llm`）。 |
| **EC-03** | 極大值/溢位 | `PASS` | `compose.yml` `chrome` 強制配置 `shm_size: "2gb"`，五服務皆明確設定 `mem_limit`。 |
| **EC-04** | 極大值/溢位 | `PASS` | 截圖掛載寫入 `./data/runtime/screenshots`；`compose.yml` `x-logging` 統一設定 `json-file`（`max-size: 10m`, `max-file: 3`）。 |
| **EC-05** | 非法格式 | `PASS` | `agy-daemon` 對未知子指令、非法目標與非法 `logs` 服務回傳 `exit 2` 與完整 Usage。 |
| **EC-06** | 非法格式 | `PASS` | `src/config.py` 對非法協定、含帳密或無效主機/埠拋 `GuardError`；`cdp_controller.py` `perform_action()` 於 `connect()` 前以 `GuardError` 阻擋非法輸入。 |
| **EC-07** | 逾時/斷線 | `PASS` | `gemini_bridge.py` `/health` 對 HTTP `503` 回傳 `llama_server="loading"`；`agy-local` 快速辨識 `503`/`loading` 並於 `<= 0.4s` 超時內退出。 |
| **EC-08** | 逾時/斷線 | `PASS` | `cdp_controller.py` 不可達時立即提示執行 `agy-daemon up social` 與 `127.0.0.1:6080`；`SKILL.md` SOP 指示代理立刻停止並回報指引，絕不自動起容器或彈窗。 |
| **EC-09** | 資料遺失/損毀 | `PASS` | `agy-daemon` 與 `install_global.sh` 自動初始化 `./data/{models,media_inbox,runtime,chrome-profile}` 並強制 `schedule_queue.json` 權限為 `0600`。 |
| **EC-10** | 資料遺失/損毀 | `PASS` | `compose.yml` 將 `chrome-profile`、`models` 與 `runtime` 持久掛載至 `./data/*`；`README.md` 與 `docs/06_deployment_guide.md` 詳述重建保留與單目錄遷移步驟。 |
| **EC-11** | 併發/冪等 | `PASS` | `ensure_data_dirs()` 使用 `mkdir -p` 與存在性檢查，搭配 `docker compose up -d` / `down --remove-orphans` 維持多次執行冪等。 |
| **EC-12** | 併發/冪等 | `PASS` *(Gate 3 實測)* | `compose.yml` 已配置 `mcp` 與 `scheduler` 共用 `./data/runtime:/app/runtime`；`fcntl.flock` 實作位於既有 `src/scheduler/`（非本階段修改切片），將於 Gate 3 併發測試驗證。 |
| **EC-13** | 權限/風控 | `PASS` | 兩份 Dockerfile 皆採 Non-root `USER appuser`；宿主機埠全綁定 `127.0.0.1:`；CDP `9222` 嚴禁暴露至宿主機或 `0.0.0.0`。 |
| **EC-14** | 權限/風控 | `PASS` *(Gate 3/4 實測)* | `install_global.sh`、`SKILL.md`、`README.md` 與 `docs/06_deployment_guide.md` 維持 9 工具預算（`<= 320` 字）、`confirm_token` 兩階段核可與 `127.0.0.1:6080` 人工 2FA；`trivy image` 掃描將於 Gate 3/4 執行。 |

---

## 3. 非功能性需求與架構檢核（NFR-01 ~ NFR-05 & Architecture）

| 項目 | 靜態對齊狀態 | 說明與證據 |
| :--- | :--- | :--- |
| **NFR-01** | `PASS` | `scripts/agy-local` 唯讀健康檢查 `curl --max-time 0.4`（或 `0.15 + 0.25 = 0.4s`）符合 `<= 0.5s` 預算，且失敗與就緒路徑皆 `0` 次非預期瀏覽器啟動。 |
| **NFR-02** | `PASS` *(待 Gate 3/4 掃描)* | `Dockerfile` 與 `docker/Dockerfile.chrome` 均通過 Multi-stage + Non-root `USER appuser` 靜態檢核；`trivy image --severity HIGH,CRITICAL` 將於 Gate 3/4 實測。 |
| **NFR-03** | `PASS` *(待 Gate 3 實測)* | `compose.yml`、`gemini_bridge.py` 與 `agy-daemon mcp` stdio 通道已就位；連續 3 次 `/health` 與 3 次容器內 9 工具 MCP stdio 交握將於 Gate 3 執行。 |
| **NFR-04** | `PASS` *(待 Gate 3 實測)* | 7 類 14 項邊界靜態對應率 `100%`；覆蓋率指標（全專案 `>= 80%`、核心模組 `>= 90%`）將於 Gate 3 執行 `pytest --cov` 驗證。 |
| **NFR-05** | `PASS` *(待 Gate 3/4 實測)* | `.env` 與 `data/` 已排除於 `.gitignore`；全套程式碼無硬編碼真實密鑰（`agy-local` 之 `GEMINI_API_KEY="local-llama-cpp"` 為本地橋接佔位符）；資安掃描與測試將於 Gate 3/4 驗證。 |
| **架構與依賴** | `PASS` | `src/config.py` 於驗證函式內延遲匯入 `GuardError`，消除與 `src/browser/guards.py`（模組頂層匯入 `AppConfig`）之循環匯入風險；Linux CUDA (`compose.gpu.yml`) 與 macOS Metal 混合模式（`host.docker.internal:8080/v1`）架構分離清晰。 |

---

## 4. Plan Traceability（T-401 ~ T-407）

| 任務編號 | 涵蓋檔案 | 狀態 | 備註 |
| :--- | :--- | :--- | :--- |
| **T-401** | `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore` | `PASS` | Multi-stage、Non-root `appuser`、Xvfb/x11vnc/noVNC/Chromium |
| **T-402** | `compose.yml`, `compose.gpu.yml`, `.env.example`, `.gitignore` | `PASS` | `127.0.0.1:` 埠綁定、CDP 僅 `expose`、`shm_size: 2gb`、`json-file` 日誌輪替 |
| **T-403** | `config/settings.yaml`, `src/config.py`, `src/gemini_bridge.py`, `src/browser/cdp_controller.py` | `PASS` | 環境變數覆寫、`GuardError` 校驗、IPv4 CDP 解析、`/health` `loading` 偵測 |
| **T-404** | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | `PASS` | `llm` 預設啟動、空 `VNC_PASSWORD` 阻擋、`0600` 佇列、`<=0.5s` Fail-Fast |
| **T-405** | `.agents/skills/social-browser/SKILL.md` | `PASS` | 9 工具 / `confirm_token` / `127.0.0.1:6080` noVNC 與停止指引對齊 |
| **T-406** | `scripts/install_global.sh`, `README.md`, `docs/06_deployment_guide.md` | `PASS` | symlink、`mcp_config.json` 原子合併、手冊同步 `v0.4.0` |
| **T-407** | （Stage 3 測試與驗收任務） | `PENDING_STAGE_3` | 將由 Stage 3 整合測試、覆蓋率與容器健康檢查完成最終驗證 |

---

## 5. 非阻斷性問題明細（Minor Findings = 2）

1. **`F-P1-001`（Minor / `.env.example` L25-L27）**：
   - `.env.example` 註解寫道 `Leave empty for passwordless local noVNC (127.0.0.1 only)`，與 `AC-04` / `EC-02`「`VNC_PASSWORD` 為空時拒絕無密碼啟動 noVNC」及實際程式邏輯不一致。
   - **影響評估**：實作（`scripts/agy-daemon` 與 `docker/Dockerfile.chrome`）皆已嚴格拒絕空密碼，僅模板註解過時，不構成安全或功能阻斷；建議後續順手更新該行註解文字即可。
2. **`MIN-S2P2-01`（Minor / `README.md`）**：
   - `README.md` 在「Linux CUDA 與 macOS Metal 切換說明」步驟 3 寫到 `啟動 bridge（或 agy-daemon up bridge / agy-daemon up all）`，在 macOS Metal 混合模式下若執行 `agy-daemon up all` 會額外啟動容器版 `llama`；`docs/06_deployment_guide.md` 已正確建議使用 `agy-daemon up bridge`（或 `agy-daemon up bridge && agy-daemon up social`）。
   - **影響評估**：非阻斷性文件描述微瑕，建議後續補充區分說明即可。
