# 全容器化與 `agy-daemon` 控制面整合規格 (`v0.4.0`)

## 1. 功能需求

### FR-01: Multi-stage Non-root 容器映像 (`Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`)
- 主映像 `Dockerfile`：採 Python `3.12-slim` Multi-stage build，建置最小 `/opt/venv` 運行環境並於 runtime stage 移除/升級含已知 CVE 之建置套件；建立非 root `USER appuser`（UID `1000`），提供 `bridge`、`scheduler`、`mcp` 共用。
- 瀏覽器映像 `docker/Dockerfile.chrome`：採 `debian:trixie-slim` Multi-stage build，安裝 `chromium` + `xvfb` + `x11vnc` + `novnc` + `websockify` + 繁中/日文字型（`fonts-wqy-zenhei`, `fonts-ipafont-gothic`）；以 `USER appuser` 運行，entrypoint 強制檢查非空 `VNC_PASSWORD`（禁無密碼啟動），僅於 `127.0.0.1:5900` 跑 x11vnc 並透過 `websockify :6080` 暴露 noVNC，Chromium 監聽 `--remote-debugging-port=9222` 且啟用 `/app` 或 `/home/appuser/chrome-profile` 持久化。
- `.dockerignore`：排除 `.git`, `.venv`, `venv`, `data/`, `.scratch`, `.worktrees`, `.env`, `.env.*`, `__pycache__`, `tests`, `docs`, `Workflow-for-Agent`。

### FR-02: Docker Compose 編排與 GPU/Metal 擴充 (`compose.yml`, `compose.gpu.yml`, `.env.example`, `.gitignore`)
- `compose.yml` 定義私有橋接網路 `local-agent-net` 與三組 Profiles（均採 `json-file` `max-size: 10m`, `max-file: 3`）：
  - `llm`（`agy-daemon up` 預設）：`llama`（`ghcr.io/ggml-org/llama.cpp:server`、`expose: ["8080"]` 不綁宿主機、`mem_limit: 10g`、`./data/models:/models`、`healthcheck`）與 `bridge`（`ports: ["127.0.0.1:${BRIDGE_PORT:-8090}:8090"]`、`mem_limit: 1g`、掛載 `./data/{media_inbox,runtime}` 與 `:ro` `./templates`/`./config`）。
  - `social`（按需顯式啟動）：`chrome`（`shm_size: "2gb"`、`mem_limit: 2g`、`ports: ["127.0.0.1:${NOVNC_PORT:-6080}:6080"]`、`expose: ["9222"]` 嚴禁映射至宿主機、`./data/chrome-profile:/home/appuser/chrome-profile`）與 `scheduler`（`mem_limit: 512m`、`depends_on: chrome` healthy、`python -m src.scheduler.worker`）。
  - `mcp`（stdio 容器）：`stdin_open: true`、`mem_limit: 512m`、`python -m src.mcp_social_server`。
- `compose.gpu.yml` 覆寫 `llama` 為 `server-cuda` + `-ngl 99` + NVIDIA GPU reservation；`.env.example` 提供 `VNC_PASSWORD`、`LLAMA_HF_REPO`、`# LLAMA_BASE_URL=http://host.docker.internal:8080/v1`（Mac Metal 覆寫）；`.gitignore` 新增 `data/` 與維持 `.env` 忽略。

### FR-03: 統一控制面 `agy-daemon` 與脫鉤 `agy-local` (`scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh`)
- `scripts/agy-daemon` 封裝 `docker compose`：支援 `up [target]`（無參數預設 `llm`）、`down [target]`（無參數預設 `all`）、`restart [target]`、`status`（列印容器健康與 `./data/runtime/schedule_queue.json` 權限）、`logs <service>`、`mcp`（靜默 stdout，已啟動 `bridge` 用 `exec -T` 否則 `--profile mcp run --rm -T --no-deps mcp`）；啟動前自動初始化 `./data/*` 與 `0600` 佇列，啟動 `social`/`all`/`chrome` 必檢非空 `VNC_PASSWORD`，未知子指令/目標回非零碼與 Usage。
- `scripts/agy-local` 完全脫鉤為唯讀 Fail-Fast CLI（預檢 `<= 0.5s`、0 非預期瀏覽器彈窗）：探測 `127.0.0.1:8090/health`，偵測 `loading`/`503` 或未啟動時直接印出指引並退出（不自啟 Chrome）；支援 `--with-llm`、`--with-social`、`--sdk` 與其餘參數完整透傳 `agy`；`scripts/start_chrome.sh` 改委派 `agy-daemon up social`。

### FR-04: 容器感知組態與橋接健康檢核 (`src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`, `config/settings.yaml`)
- `src/config.py`：支援環境變數 `LOCAL_AGENT_DATA_DIR`、`LLAMA_HOST`/`LLAMA_PORT`/`LLAMA_BASE_URL`、`LLAMA_MODEL_ALIAS`、`BRIDGE_HOST`/`BRIDGE_PORT`、`CHROME_CDP_HOST`/`CHROME_CDP_PORT` 覆寫；校驗主機名稱與 URL 格式，非法協定/含空白或帳密拋 `GuardError`；`LOCAL_AGENT_DATA_DIR` 解析 `./data/{media_inbox,runtime,chrome-profile}`。
- `src/browser/cdp_controller.py`：`_resolve_cdp_url()` 於非 `localhost`/`127.0.0.1` 主機（如 `chrome`）解析 IPv4 避免 Chromium Host Header 403；CDP 斷線錯誤明確引導 `agy-daemon up social` 與 `http://127.0.0.1:6080` noVNC。
- `src/gemini_bridge.py`：支援 `BRIDGE_HOST=0.0.0.0` 監聽，`/health` 查詢 `llama.health_url` 區分回傳 `"ok"` / `"loading"`（HTTP `503`）/ `"unreachable"`。

### FR-05: 全域安裝同步與文件更新 (`scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md`, `docs/06_deployment_guide.md`)
- `scripts/install_global.sh` 輕量化：初始化 `./data/*`、於 `~/.local/bin/` 建立 `agy-daemon` 與 `agy-local` symlink、更新 `~/.gemini/config/mcp_config.json`（保留既有 server 並將 `social_browser` 指向 `agy-daemon mcp`）、同步 `SKILL.md`、`agy-local-settings.json`、`templates/*.yaml` 與 `events_calendar.yaml`。
- 更新 `.agents/skills/social-browser/SKILL.md`（遇 `login_required`/2FA 引導至 `http://127.0.0.1:6080` noVNC）、`README.md` 與 `docs/06_deployment_guide.md`（含 `./data/` 跨機搬遷、GPU/Metal 切換與維運 SOP）。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given `Dockerfile` 與 `docker/Dockerfile.chrome` -> When 檢查指令與建置執行 -> Then 皆採 Multi-stage 且最終為非 root `USER appuser`（`trivy image` 0 High/Critical）。

### AC-02
- Given `compose.yml` 與 `compose.gpu.yml` -> When 解析服務拓樸與埠映射 -> Then 所有宿主機埠僅綁 `127.0.0.1:`、CDP `9222` 僅 `expose` 於 `local-agent-net`、`chrome` 含 `shm_size: 2gb`、`./templates` & `./config` 為 `:ro`、`data/` 與 `.env` 列入 `.gitignore`。

### AC-03
- Given 無參數執行 `agy-daemon up` -> When 檢視啟動目標與 `./data/` -> Then 僅啟動 `llm` profile（0 Chrome/scheduler）、初始化 `./data/*` 且 `schedule_queue.json` 權限 `0600`。

### AC-04
- Given 缺失 `.env` 或 `VNC_PASSWORD` 為空 -> When 執行 `agy-daemon up social`（或 `chrome`/`all`） -> Then 拒絕啟動並回傳非零退出碼與 `.env.example` 設定提示。

### AC-05
- Given 執行 `agy-daemon down` / `restart` / `status` / `logs` / 未知指令 -> When 檢視動作與退出碼 -> Then `down` 預設停止 `all`、`status` 顯示健康與 `0600` 權限、非法指令回非零碼與 Usage。

### AC-06
- Given `bridge` 未啟動或 `llama` 回傳 `503 LOADING` -> When 執行 `agy-local` -> Then `<= 0.5s` 唯讀 Fail-Fast 退出（不彈 Chrome）並提示 `agy-daemon up` / `LOADING`；就緒時完整透傳參數至 `agy`（支援 `--with-llm`, `--with-social`, `--sdk`）。

### AC-07
- Given 設定 `LOCAL_AGENT_DATA_DIR`、`LLAMA_BASE_URL`、`BRIDGE_HOST`、`CHROME_CDP_HOST` -> When `load_config()` 載入並對非法 URL 校驗 -> Then 正確對應容器與 `./data/` 路徑；非法協定或含帳密主機拋 `GuardError`。

### AC-08
- Given `CHROME_CDP_HOST=chrome` 且未啟動 `social` -> When 呼叫 `ChromeCDPController` 或 `gemini_bridge` `/health` -> Then 解析內網 IPv4 並回傳 `agy-daemon up social` + `127.0.0.1:6080` 指引；bridge `/health` 準確反映 `llama` `ok`/`loading`/`unreachable`。

### AC-09
- Given 執行 `agy-daemon mcp` 進行容器內 stdio 交握 -> When 呼叫 `tools/list` -> Then stdout 無多餘雜訊、精確回傳 `9` 工具（單描述 `<= 320` 字）且保留兩階段 `confirm_token` 人工核可。

### AC-10
- Given 執行 `scripts/install_global.sh` -> When 檢視 `~/.local/bin/`、`mcp_config.json` 與文件 -> Then 已建立 `agy-daemon`/`agy-local` symlink、`social_browser` 指向 `agy-daemon mcp`、`SKILL.md`/`README.md`/`06_deployment_guide.md` 同步完成。

## 3. 七大類邊界條件

### EC-01
- [空值/缺失] `agy-daemon up` 無參數預設僅啟 `llm` Profile（0 Chrome、0 scheduler）。

### EC-02
- [空值/缺失] `.env` 缺失或 `VNC_PASSWORD` 為空時，`agy-daemon up social` 與 `chrome` entrypoint 皆拒絕無密碼啟動 noVNC。

### EC-03
- [極大值/溢位] Chromium 強制配置 `shm_size: 2gb` 與各服務明確 `mem_limit`，防止 `/dev/shm` 不足或 OOM。

### EC-04
- [極大值/溢位] 截圖寫入 `./data/runtime/screenshots` 並限制容器日誌 `json-file` (`max-size: 10m`, `max-file: 3`)。

### EC-05
- [非法格式] 未知 `agy-daemon` 子指令或非法服務目標名稱回傳非零退出碼與完整 Usage。

### EC-06
- [非法格式] `LLAMA_HOST`/`LLAMA_BASE_URL`/`CHROME_CDP_HOST` 設為非法協定、含帳密或 `DomainGuard` 未允許網域時拋 `GuardError`。

### EC-07
- [逾時/斷線] `llama` 載入模型回 HTTP `503` 時，bridge `/health` 標記 `loading` 且 `agy-local` 快速顯示 `LOADING` 並退出（不無限阻塞）。

### EC-08
- [逾時/斷線] `social` Profile 未啟動時，MCP 呼叫立即回傳「請執行 `agy-daemon up social`」與 `127.0.0.1:6080` 指引，絕不自動起容器或彈窗。

### EC-09
- [資料遺失/損毀] 首次啟動前自動初始化 `./data/{models,media_inbox,runtime,chrome-profile}` 並強制 `schedule_queue.json` 權限為 `0600`。

### EC-10
- [資料遺失/損毀] 執行 `agy-daemon down` 並重建映像後，`./data/chrome-profile`、`./data/models` 與 `./data/runtime/schedule_queue.json` 100% 保留。

### EC-11
- [併發/冪等] 重複執行 `agy-daemon up` 或 `agy-daemon down` 保持 100% 冪等（無重複容器或錯誤碼）。

### EC-12
- [併發/冪等] `mcp` 容器（stdio）與 `scheduler` 容器同時讀寫 `./data/runtime/schedule_queue.json` 時透過 `fcntl.flock` 維持原子互斥與 `0600` 權限。

### EC-13
- [權限/風控] 所有 Dockerfile 強制 Non-root `USER`；所有對外埠強制 `127.0.0.1:` 綁定；CDP `9222` 嚴禁暴露至宿主機或 `0.0.0.0`。

### EC-14
- [權限/風控] `trivy image` 掃描 0 High/Critical；維持 9 個 MCP 工具（描述 `<= 320` 字元）與 `confirm_token` 兩階段人工核可；2FA 僅能透過 `127.0.0.1:6080` noVNC 由人類親自完成。

## 4. 非功能需求

### NFR-01
- `agy-local` 唯讀健康檢查（就緒與失敗路徑）耗時 `<= 0.5s`，且 `0` 次非預期瀏覽器啟動。

### NFR-02
- `Dockerfile` 與 `docker/Dockerfile.chrome` 均通過 Multi-stage + Non-root 檢核，且 `trivy image --severity HIGH,CRITICAL` 回傳 `0` 阻擋弱點。

### NFR-03
- 容器化後連續 `3` 次 `bridge:8090/health` HTTP `200 OK` 與 `3` 次容器內 9 工具 MCP stdio 交握全數通過。

### NFR-04
- 全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、7 類 14 項邊界對應率 `100%`。

### NFR-05
- Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、`.env` 與 `data/` 不入 Git 版控、`test_guards_and_bridge.py` 7 項與既有全套測試 100% 通過。

## 5. `FR × NFR` 衝突決策
- `VNC_PASSWORD` 強制檢核 vs `agy-daemon up llm` 零門檻啟動：不在 `compose.yml` 使用 `${VNC_PASSWORD:?}`（避免 Compose 跨 profile 阻擋 `llm`），改於 `scripts/agy-daemon` 啟動 `social`/`all`/`chrome` 前與 `docker/Dockerfile.chrome` entrypoint 雙重強制檢查。
- 容器內 `chrome:9222` vs Chromium CDP Host Header 檢查：於 `ChromeCDPController._resolve_cdp_url()` 解析為內網 IPv4，兼顧 `expose: ["9222"]` 隔離與免開放外部 Host。
- Trivy 0 High/Critical vs Python runtime 套件掃描：於 builder 階段升級建置工具並於 runtime 保持最小依賴，不新增 `.security-allowlist.yml` 豁免。

## 6. 追溯矩陣 (`T-R{1|2}-{AC|EC}`)
- `tests/test_daemon_and_container.py`: `T-R1-AC01..10`, `T-R2-EC01..14`
- `tests/test_guards_and_bridge.py` + `v0.2.0`/`v0.3.0` 既有測試: 向後相容 100% 通過
