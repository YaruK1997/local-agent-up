# 回歸本機原生 Metal 與 `agy-daemon` PID 脫鉤控制面規格 (`v0.5.0`)

## 1. 功能需求

### FR-01: 移除根目錄 Docker 檔案與維持 `.gitignore` 保護
- 移除根目錄容器化檔案：`Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example`（保留不可變 Git 歷史與 `cp/CP-5-20261217_031133` 標籤，不刪除任何 `cp/CP-*` 標籤）。
- 維持 `.gitignore` 保護 `.env`、`.runtime/`、`chrome-profile/`、`*.gguf`、`data/`、`media_inbox/*`、`.scratch/`、`.worktrees/`。

### FR-02: 本機原生 PID 控制面 `scripts/agy-daemon` 與安全 `scripts/start_chrome.sh`
- `scripts/agy-daemon` 改為純本機原生守護進程管理器（預設家目錄 `LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$HOME/.local-agent-up}"`，使用 `$LOCAL_AGENT_HOME/runtime/{llama,bridge,chrome,scheduler}.pid` 與 `$LOCAL_AGENT_HOME/runtime/logs/*.log`）：
  - `up [llm|social|all|llama|bridge|chrome|scheduler]`（無參數預設 **`llm`**，啟動 Metal `llama-server` (`127.0.0.1:8080`) + `gemini_bridge` (`127.0.0.1:8090`)，**0 Chrome 彈窗**）。
  - `down [llm|social|all|llama|bridge|chrome|scheduler]`（無參數預設 **`all`**，優雅 `SIGTERM` 等待 `5s` ➔ 逾時 `SIGKILL` 並清除 PID 檔；關閉 `chrome` 時**強制檢查行程指令列含專用 `chrome-profile` 路徑**，絕不誤殺使用者個人 Chrome）。
  - `restart [target]`、`status`（列印四項服務存活/PID/埠健康與 `$LOCAL_AGENT_HOME/runtime/schedule_queue.json` `0600` 權限）、`logs [service] [args...]`。
  - 保留 `mcp` 子指令直接 `exec "$LOCAL_AGENT_HOME/venv/bin/python" -m src.mcp_social_server` 作為向下相容入口（stdout 零雜訊）。
  - 自動初始化 `$LOCAL_AGENT_HOME/runtime/{logs,screenshots}` 與 `schedule_queue.json` (`0600`)；自動清理過期 stale PID，確保重複 `up` / `down` 100% 冪等；健康等待上限為 `llama` `90s`（可由 `LLAMA_START_TIMEOUT` 覆寫）、`bridge`/`chrome` `15s`（`BRIDGE_START_TIMEOUT`/`CHROME_START_TIMEOUT`）、`scheduler` `10s`，逾時明確回非零碼與日誌路徑；非法子指令或目標回非零碼與 Usage。
- `scripts/start_chrome.sh` 回歸原生 macOS 專用 Chrome CDP (`127.0.0.1:9222`) 啟動器，加入已運行偵測與防重複彈窗鎖控（`chrome.pid` + `chrome-profile` 比對），預設使用 `$LOCAL_AGENT_HOME/chrome-profile` 並寫入 `chrome.pid`。

### FR-03: 脫鉤唯讀 Fail-Fast `scripts/agy-local`
- 維持預設唯讀 Fail-Fast 健康檢核（`<= 0.5s` 檢查 `127.0.0.1:8090/health`，準確辨識 `ok` / `loading` (`503`) / `unreachable`，絕不擅自啟動守護程式或彈出 Chrome）。
- 支援 `--with-llm`（先執行 `agy-daemon up llm` 並等待就緒）、`--with-social`（額外執行 `agy-daemon up social`）、`--sdk`（呼叫 `$LOCAL_AGENT_HOME/venv/bin/python -m src.agent_core`）與完整參數透傳 `agy`。

### FR-04: 本機原生組態、CDP 引導與 2026 場次表整合 (`src/browser/cdp_controller.py`, `src/config.py`, `config/settings.yaml`)
- `src/browser/cdp_controller.py`：CDP 不可達錯誤訊息改為引導執行 `agy-daemon up social`（並於需要登入／2FA 時在可見的本機專用 Chrome 視窗完成，徹底移除 `127.0.0.1:6080` noVNC 指引）；保留 IPv4 解析與現有連線管理。
- `src/config.py` 與 `config/settings.yaml`：保留環境變數覆寫（`LOCAL_AGENT_DATA_DIR`, `LLAMA_HOST/PORT/BASE_URL`, `BRIDGE_HOST/PORT`, `CHROME_CDP_HOST/PORT`）與 `GuardError` 校驗，維持本機 `127.0.0.1` 預設值與 2026 `config/events_calendar.yaml`（21 場次）。

### FR-05: 本機全域安裝與文件同步 (`scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md`, `docs/06_deployment_guide.md`)
- `scripts/install_global.sh` 回歸完整安裝 `$LOCAL_AGENT_HOME/venv`（non-editable Python 3.12）、安裝 `bin/{start_llama.sh,start_bridge.sh,start_chrome.sh,start_scheduler.sh}`、建立 `~/.local/bin/{agy-daemon,agy-local,llama-local}` symlink、同步 `templates/*.yaml` 與 2026 `config/events_calendar.yaml`、將 `~/.gemini/config/mcp_config.json` 的 `social_browser` 改回直連 `$LOCAL_AGENT_HOME/venv/bin/python -m src.mcp_social_server`（`0600` 權限），保留既有 `chrome-profile`、`schedule_queue.json` 與 `config.yaml`，並同步 `SKILL.md`。
- 更新 `.agents/skills/social-browser/SKILL.md`（本機可見 Chrome 2FA SOP，移除 noVNC）、`README.md`（保留速查卡、四大情境與排錯表，改為本機原生 Metal 與可見 Chrome 操作）與 `docs/06_deployment_guide.md`。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given 專案根目錄 -> When 檢查 Docker 檔案與 Git 標籤 -> Then `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`, `compose.yml`, `compose.gpu.yml`, `.env.example` 皆已移除，且既有 `cp/CP-5-20261217_031133` 標籤完好保留、`.gitignore` 保護規則完整。

### AC-02
- Given 無參數執行 `agy-daemon up` -> When 檢視啟動目標與 runtime 目錄 -> Then 僅啟動本機 Metal `llama` (`127.0.0.1:8080`) 與 `bridge` (`127.0.0.1:8090`)，0 Chrome 彈窗、0 scheduler，且自動初始化 `runtime/{logs,screenshots}` 與 `schedule_queue.json` (`0600`)。

### AC-03
- Given 執行 `agy-daemon down` / `down chrome` 與存在個人 Chrome 行程 -> When 檢視終止行為 -> Then `down` 預設停止 `all` 並清除 PID 檔；`down chrome` 僅終止指令列含專用 `chrome-profile` 之行程，100% 不誤殺個人 Chrome；stale PID 自動清理且重複 `up`/`down` 100% 冪等。

### AC-04
- Given 執行 `agy-daemon status` / `restart` / `logs` / `mcp` / 未知指令 -> When 檢視輸出與退出碼 -> Then `status` 顯示四項服務 PID/埠健康與 `schedule_queue.json` `0600` 權限；`mcp` 直連本機 venv Python 靜默 stdio；非法指令或目標回非零碼與 Usage。

### AC-05
- Given 執行 `scripts/start_chrome.sh` -> When 專用 Chrome 已在執行或首次啟動 -> Then 已執行時偵測防重複彈窗並直接返回，首次啟動以 `$LOCAL_AGENT_HOME/chrome-profile` 監聽 `127.0.0.1:9222` 並寫入 `chrome.pid`。

### AC-06
- Given `bridge` 未啟動或 `llama` 回傳 `503 LOADING` -> When 執行 `agy-local` -> Then `<= 0.5s` 唯讀 Fail-Fast 退出（0 Chrome 彈窗）並顯示 `LOADING` 或 `agy-daemon up` 指引；支援 `--with-llm`、`--with-social`、`--sdk` 與完整參數透傳 `agy`。

### AC-07
- Given `social` 未啟動（`127.0.0.1:9222` 不可達）-> When 呼叫 `ChromeCDPController` 或 MCP 工具 -> Then 立即回傳指引執行 `agy-daemon up social` 與本機可見 Chrome 視窗登入（不含 `127.0.0.1:6080` 或 noVNC 字樣），絕不自動彈出 Chrome。

### AC-08
- Given 設定 `LOCAL_AGENT_DATA_DIR`、`LLAMA_HOST/BASE_URL`、`CHROME_CDP_HOST` -> When 呼叫 `load_config()` -> Then 正確載入本機預設 `127.0.0.1` 與環境變數覆寫；非法協定、含帳密或非法埠號時拋出 `GuardError`。

### AC-09
- Given 執行 `scripts/install_global.sh`（實機或沙盒 `HOME`）-> When 檢視 `~/.local-agent-up/`、`~/.local/bin/` 與 `~/.gemini/config/mcp_config.json` -> Then 建立 venv、`bin/start_*.sh`、`agy-daemon`/`agy-local`/`llama-local` symlink、同步 `templates/` 與 2026 `events_calendar.yaml`、`mcp_config.json` (`0600`) 直連本機 venv `src.mcp_social_server`，且 100% 保留既有 `chrome-profile`/`schedule_queue.json`/`config.yaml`。

### AC-10
- Given 本機 venv 執行 `src.mcp_social_server` 與檢視文件 -> When 呼叫 `tools/list` 與檢查 `SKILL.md`/`README.md`/`06_deployment_guide.md` -> Then 維持 `9` 工具（單描述 `<= 320` 字）與兩階段 `confirm_token` 確認，且所有文件已完整更新為本機原生 Metal 與可見 Chrome 2FA 流程。

## 3. 七大類邊界條件

### EC-01
- [空值／缺失] `agy-daemon up` 無參數預設僅啟動 `llm`（`llama` + `bridge`，0 Chrome、0 scheduler）。

### EC-02
- [空值／缺失] `$LOCAL_AGENT_HOME/runtime` 或 `schedule_queue.json` 缺失時自動初始化並強制 `0600` 權限。

### EC-03
- [極大值／溢位] 單一服務超過等待上限未就緒時（`llama` 預設 `90s`、`bridge`/`chrome` `15s`、`scheduler` `10s`，可由環境變數覆寫）清楚回報非零錯誤碼與日誌路徑，不無限掛起。

### EC-04
- [極大值／溢位] 截圖與日誌集中寫入 `$LOCAL_AGENT_HOME/runtime/{screenshots,logs}`，不污染使用者執行 `agy-local` 的任意工作目錄，避免磁碟散落檔案膨脹。

### EC-05
- [非法格式] 未知 `agy-daemon` 子指令或非法服務目標名稱回傳非零退出碼與完整 Usage。

### EC-06
- [非法格式] `LLAMA_HOST` / `LLAMA_BASE_URL` / `CHROME_CDP_HOST` 設為非法協定、含帳密或非法埠號時拋出 `GuardError`。

### EC-07
- [逾時／斷線] `llama-server` 載入模型回傳 HTTP `503` 時，bridge `/health` 回報 `loading` 且 `agy-local` 於 `<= 0.5s` 清楚顯示 `LOADING` 並快速退出。

### EC-08
- [逾時／斷線] `social` 未啟動（`127.0.0.1:9222` 不可達）時，MCP 呼叫立即回傳「請執行 `agy-daemon up social`」指引，絕不自動彈出 Chrome。

### EC-09
- [資料遺失／損毀] PID 檔殘留無效/過期行程編號（stale PID）時，`agy-daemon status`/`up`/`down` 自動偵測並安全清理，不誤報存活或報錯。

### EC-10
- [資料遺失／損毀] 執行 `agy-daemon down` 與重跑 `./scripts/install_global.sh` 後，`$LOCAL_AGENT_HOME/chrome-profile`、`$LOCAL_AGENT_HOME/runtime/schedule_queue.json` 與既有 `config.yaml` 100% 保留。

### EC-11
- [併發／冪等] 重複執行 `agy-daemon up` 或 `agy-daemon down` 保持 100% 冪等（不重複拉起多個 `llama-server` 或 Chrome 視窗，無錯誤退出碼）。

### EC-12
- [併發／冪等] 本機 `mcp` 行程與背景 `scheduler` 同時讀寫 `$LOCAL_AGENT_HOME/runtime/schedule_queue.json` 時透過 `fcntl.flock` 維持原子互斥與 `0600` 權限。

### EC-13
- [權限／風控] `agy-daemon down chrome` / `down all` 嚴格比對 `--user-data-dir` 含專用 `chrome-profile` 才終止行程，100% 隔離不誤殺使用者個人 Chrome；所有本機服務僅監聽 `127.0.0.1`。

### EC-14
- [權限／風控] 嚴格維持 `9` 個 MCP 工具（單描述 `<= 320` 字元）與 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段安全門鎖；遇登入／2FA 一律暫停交由人類於可見本機 Chrome 視窗完成。

## 4. 非功能需求

### NFR-01
- `agy-local` 唯讀健康檢查耗時 `<= 0.5s`，且 **0 次**非預期瀏覽器啟動。

### NFR-02
- `agy-daemon down` 100% 釋放受管行程（`llama`/`bridge`/`chrome`/`scheduler`）與監聽埠，且 0 次誤殺個人 Chrome。

### NFR-03
- 本機原生 Metal `llama-server` (`8080`)、`gemini_bridge` (`8090`) 連續 **3 次** HTTP `200 OK` Healthcheck 與 **3 次**本機 venv 9 工具 MCP stdio 交握全數通過。

### NFR-04
- 全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、全數 14 項邊界條件對應率 `100%`。

### NFR-05
- Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、`schedule_queue.json` 與 `mcp_config.json` 權限 `0600`、`tests/test_guards_and_bridge.py` 7 項與全套測試 100% 通過。
