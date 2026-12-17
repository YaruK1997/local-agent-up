# 部署與維運指南 (`docs/06_deployment_guide.md` — v0.4.0 容器化架構)

本文件說明 `local-agent-up` **v0.4.0 全容器化架構**的服務拓樸、持久化掛載、初始化安裝、GPU／macOS Metal 切換、日常維運與安全護欄／故障排除流程。

---

## 1. 架構與容器拓樸

所有容器皆運作於隔離的 Docker Bridge 網路 `local-agent-net`，僅將必要的本地存取介面（`bridge:8090` 與 `novnc:6080`）嚴格綁定至宿主機 `127.0.0.1`；`llama`（`:8080`）與 `chrome` CDP（`:9222`）僅於 `local-agent-net` 內網互通，不對外暴露。

```text
+-----------------------------------------------------------------------------+
| Host (macOS / Linux)                                                        |
|                                                                             |
|  ~/.local/bin/agy-local ---> http://127.0.0.1:8090 (Gemini Bridge)          |
|  ~/.local/bin/agy-daemon --> Docker Compose 控制面 (up/down/status/logs/mcp)|
|  ~/.gemini/config/mcp_config.json ---> social_browser -> `agy-daemon mcp`   |
|  [選用] macOS Metal 混合模式: 本機 llama-server (:8080)                      |
+-----------------------+---------------------------+-------------------------+
                        | 127.0.0.1:8090            | 127.0.0.1:6080 (noVNC)
                        v                           v
+-----------------------------------------------------------------------------+
| Docker Network: local-agent-net (driver: bridge)                            |
|                                                                             |
|  [Profile: llm]                                                             |
|   +-----------+  :8080 (僅內網)  +------------+                              |
|   |   llama   |<----------------|   bridge   |                              |
|   | (CPU/CUDA)|                 | (0.0.0.0:  |                              |
|   +-----------+                 |  8090)     |                              |
|                                 +------------+                              |
|                                       ^ (stdio exec 或 --profile mcp run)    |
|  [Profile: mcp]                       |                                     |
|   +-----------------------------------+-------------------------------+     |
|   | mcp (python -m src.mcp_social_server — 9 tools over stdio)       |     |
|   +-----------------------------------+-------------------------------+     |
|                                       | :9222 (僅內網)                       |
|  [Profile: social]                    v                                     |
|   +---------------+  :9222      +-------------------------+                 |
|   |   scheduler   |------------>|         chrome          |                 |
|   | (worker loop) |             | shm_size: 2gb           |                 |
|   +---------------+             | CDP :9222 + noVNC :6080 |                 |
|                                 +-------------------------+                 |
+-----------------------------------------------------------------------------+
```

### Profile 與服務清單

| Profile | 服務名稱 | 映像 / Dockerfile | 網路與埠號 | 角色與主要設定 |
| :--- | :--- | :--- | :--- | :--- |
| `llm` | `llama` | `${LLAMA_IMAGE:-ghcr.io/ggml-org/llama.cpp:server}` | `expose: "8080"`（僅內網） | 執行 Gemma 4 E4B (`Q8_0`) + `--mmproj-auto`，預設記憶體上限 `10g` |
| `llm` | `bridge` | `local-agent-up:latest` (`Dockerfile`) | `127.0.0.1:${BRIDGE_PORT:-8090}:8090` | Gemini-to-OpenAI Bridge，設定 `extra_hosts: host.docker.internal:host-gateway` |
| `social` | `chrome` | `local-agent-up-chrome:latest` (`docker/Dockerfile.chrome`) | `127.0.0.1:${NOVNC_PORT:-6080}:6080`、`expose: "9222"`（僅內網） | Xvfb + Chromium + x11vnc + websockify/noVNC；強制 `shm_size: "2gb"` 與非空 `VNC_PASSWORD` |
| `social` | `scheduler` | `local-agent-up:latest` | 無對外埠號（內網連 `chrome:9222`） | `python -m src.scheduler.worker`，`depends_on: chrome (service_healthy)` |
| `mcp` | `mcp` | `local-agent-up:latest` | `stdin_open: true`（stdio） | `python -m src.mcp_social_server`，維持精簡 9 個工具（描述 `<= 320` 字元）；由 `agy-daemon mcp` 掛載 |

> 註：`compose.yml` 亦定義了 `all` profile，包含 `llama`、`bridge`、`chrome`、`scheduler` 四個常駐服務；`mcp` 則以隨叫隨起（或於運行中的 `bridge` 容器內 `exec -T`）方式透過 stdio 交握。

---

## 2. 持久化目錄、只讀掛載與跨機搬遷

### 持久化目錄（`./data/`）

所有可變狀態與大型權重皆集中於專案根目錄 `./data/`（已列入 `.gitignore`，不進版控）：

| 宿主機路徑 | 容器掛載路徑 | 權限 / 用途說明 |
| :--- | :--- | :--- |
| `./data/models` | `/models` (`llama`) | GGUF 模型權重與 HuggingFace 快取（`LLAMA_CACHE=/models`、`HF_HOME=/models/hf`） |
| `./data/media_inbox` | `/app/media_inbox` | 媒體上傳白名單收件匣（待發佈圖影必須置於此處；亦相容舊版 `~/.local-agent-up/media_inbox/`） |
| `./data/runtime` | `/app/runtime` | 含 `screenshots/`、`logs/` 與排程佇列 `schedule_queue.json`（強制 POSIX `0600` + `fcntl.flock` 鎖控） |
| `./data/chrome-profile` | `/home/appuser/chrome-profile` (`chrome`) | Chromium 持久化登入態、Cookie 與工作階段資料 |

### 只讀掛載與環境設定檔

| 宿主機檔案 / 目錄 | 容器掛載路徑 | 權限 / 說明 |
| :--- | :--- | :--- |
| `./templates` | `/app/templates:ro` | 文案模板（如 `ig_cosplay_event_caption.yaml`），只讀掛載避免容器內誤改 |
| `./config` | `/app/config:ro` | 系統設定 `settings.yaml` 與場次行事曆 `events_calendar.yaml`，只讀掛載 |
| `./.env` | Docker Compose 環境變數來源 | 不進 Git 版控；包含 `VNC_PASSWORD`、模型與埠號覆寫、`LLAMA_BASE_URL` 與記憶體上限 |

### `./data/` 單包跨機搬遷

執行 `agy-daemon down`、移除容器或重建映像後，`./data/chrome-profile`、`./data/models` 與 `./data/runtime/schedule_queue.json` 皆 100% 保留於宿主機。跨機搬遷步驟如下：

1. 在原主機確認排程已暫停並停止服務：`agy-daemon down`。
2. 將專案內的 `./data/` 目錄與 `./.env` 打包複製至新主機的專案根目錄。
3. 在新主機執行 `./scripts/install_global.sh` 與 `agy-daemon up all`（或依需求啟動 `llm` / `social`），即可接續原有模型快取、排程佇列與 Instagram 登入態。

---

## 3. 初始化與安裝

### 步驟 1：建立 `.env` 並設定 `VNC_PASSWORD`

```bash
cp .env.example .env
```

編輯 `.env`：
- 若會啟用 `social` / `chrome` / `all` profile，**務必設定非空的 `VNC_PASSWORD=<你的密碼>`**（`agy-daemon up social` 與容器啟動腳本皆會強制檢查）。
- 依硬體環境調整 `LLAMA_MEM_LIMIT`（預設 `10g`）或 macOS Metal 選項（見第 4 節）。

### 步驟 2：執行全域安裝腳本

```bash
./scripts/install_global.sh
```

`install_global.sh` 預設執行輕量安裝（不主動建立本機 `~/.local-agent-up/venv`）：
1. 建立 `./data/{models,media_inbox,runtime,runtime/screenshots,runtime/logs,chrome-profile}`，若 `./data/runtime/schedule_queue.json` 不存在則初始化為 `{"jobs": []}` 並強制 `chmod 0600`。
2. 建立 `~/.local/bin/agy-daemon` 與 `~/.local/bin/agy-local` 的全域 symlink（可於任意工作目錄直接執行）。
3. 安全合併更新 `~/.gemini/config/mcp_config.json`：保留既有的其他 `mcpServers`，將 `social_browser` 指向 `~/.local/bin/agy-daemon`（`args: ["mcp"]`），檔案權限強制設為 `0600`。
4. 同步 `.agents/skills/social-browser/SKILL.md` 至 `~/.gemini/config/skills/social-browser/SKILL.md`，並同步 `templates/*.yaml`、`config/events_calendar.yaml` 與 `agy-local-settings.json` 至 `~/.local-agent-up/`（若無 `~/.local-agent-up/config.yaml` 則建立預設檔）。

常用參數：
- `./scripts/install_global.sh --force`：強制覆寫既有的 `~/.local-agent-up/config.yaml`。
- `./scripts/install_global.sh --with-host-venv`：額外建立舊版主機端 Python 3.12 venv（`~/.local-agent-up/venv`）與主機端啟動腳本（`~/.local-agent-up/bin/start_*.sh`）。

---

## 4. GPU 與 Apple Silicon Metal 後端切換

### Linux NVIDIA CUDA（Container GPU）

使用 `AGY_USE_GPU=1` 讓 `agy-daemon` 自動疊加 `compose.gpu.yml`（切換為 `ghcr.io/ggml-org/llama.cpp:server-cuda`、啟用 `-ngl 99` 並保留 NVIDIA GPU 裝置資源）：

```bash
AGY_USE_GPU=1 agy-daemon up
# 或同時啟動 llm + social
AGY_USE_GPU=1 agy-daemon up all
```

### macOS Apple Silicon（Metal 混合模式）

Docker Desktop for macOS 無法將 Metal GPU 透傳進 Linux 容器。為發揮 Apple Silicon 統一記憶體效能，可於宿主機執行原生 Metal `llama-server`，再讓容器內的 `bridge` 連回宿主機：

1. 在宿主機啟動 `llama-server` 監聽 `8080` 埠（例如 `./scripts/start_llama.sh`）。
2. 編輯專案 `.env`，取消註解並設定：
   ```env
   LLAMA_BASE_URL=http://host.docker.internal:8080/v1
   ```
3. 啟動 `bridge`（或連同 `social` 一起啟動）：
   ```bash
   agy-daemon up bridge
   # 若需同時使用瀏覽器與排程：
   agy-daemon up bridge && agy-daemon up social
   ```
   `bridge` 容器會透過 `extra_hosts: host.docker.internal:host-gateway` 存取宿主機的 Metal `llama-server`。

---

## 5. 日常維運、映像建置與健康檢查

### `agy-daemon` 控制面指令

```bash
agy-daemon up [target]       # 背景啟動服務（target: llm[預設] | social | all | llama | bridge | chrome | scheduler）
agy-daemon down [target]     # 停止並移除容器（預設: all）
agy-daemon restart [target]  # 重啟服務（預設: llm）
agy-daemon status            # 顯示容器狀態、http://127.0.0.1:8090/health 與 schedule_queue.json 權限
agy-daemon logs [service]    # 查看日誌（service: llama | bridge | chrome | scheduler | mcp，可接 -f / --tail）
agy-daemon mcp               # 透過容器內 stdio 啟動或附掛 9 工具 MCP server
```

### `agy-local` 啟動旗標

```bash
agy-local [選項] [-- 傳給 agy 的參數...]
```

- `agy-local`：檢查 `bridge /health` 就緒後，以 `~/.local-agent-up/agy-local-settings.json` 啟動 `agy` CLI。
- `agy-local --with-llm`：自動先執行 `agy-daemon up llm` 並等待 `http://127.0.0.1:8090/health` 回傳 `200` 後再啟動 `agy`。
- `agy-local --with-social`：自動呼叫 `agy-daemon up social` 啟動瀏覽器與排程容器。
- `agy-local --sdk`：改由專案 `.venv/bin/python -m src.agent_core` 啟動 Antigravity SDK 本地 Agent REPL。

### 映像建置、健康檢查與弱點掃描

```bash
# 建置 Alpine Multi-stage + Non-root (appuser) 雙容器映像
docker compose --profile all build

# 驗證 Bridge 與後端健康狀態（正常回傳 HTTP 200 JSON，含 llama_server 狀態）
curl -sf http://127.0.0.1:8090/health

# 檢視完整容器狀態與佇列權限（應為 600）
agy-daemon status

# 資安掃描：確認無 HIGH / CRITICAL 阻擋弱點（實測皆為 0 弱點）
trivy image --severity HIGH,CRITICAL --exit-code 1 local-agent-up:latest
trivy image --severity HIGH,CRITICAL --exit-code 1 local-agent-up-chrome:latest
```

---

## 6. 安全護欄、noVNC 2FA 人工接手與故障排除

### 兩階段發佈與預檢護欄

- **兩階段人工核可**：無論立即發文、`local_queue` 排程或 `ig_native` 原生排程，皆必須先呼叫 `social_stage_post`（可傳入 `template_id`、`template_vars`、`collaborator`、`verify_before_stage`）取得結構化預檢報告 `verification_report`、預覽截圖與單次使用 `confirm_token`；經人類明確確認後，才可呼叫 `social_publish_staged(confirm_token)` 完成發佈或將排程核准為 `SCHEDULED`。
- **多語系介面與排程管理**：`InstagramWebAdapter` 完整支援 `ja` / `en` / `zh-TW` 介面偵測；已排程任務可透過 `social_schedule_manage`（`list` / `status` / `cancel` / `retry`）管理，輸出之 `confirm_token` 永遠遮罩處理。

### noVNC（`http://127.0.0.1:6080`）登入與 2FA 人工接手

當 `social_read(target="session")` 回報 `login_required` / `human_verification_required`，或排程任務因驗證轉為 `PAUSED_AUTH_REQUIRED` 時：

1. 確認 `social` profile 運行中（若未啟動可執行 `agy-daemon up social`）。
2. 於本機瀏覽器開啟 `http://127.0.0.1:6080`。
3. 輸入 `.env` 中設定的 `VNC_PASSWORD` 登入 noVNC 畫面。
4. 在遠端 Chromium 視窗內由人類親自完成帳號登入、2FA 二次驗證或 CAPTCHA（嚴禁自動繞過）。
5. 驗證完成後，對話可重新讀取／暫存；若為先前暫停的排程任務，執行 `social_schedule_manage(action="retry", job_id="...")` 恢復為 `SCHEDULED`。

### 常見故障排除

| 現象 / 錯誤訊息 | 可能原因 | 處置方式 |
| :--- | :--- | :--- |
| `HTTP 503` / `llama-server is currently LOADING` | `llama` 容器正在下載 GGUF 模型或載入記憶體（`503 LOADING`） | 執行 `agy-daemon logs llama -f` 觀察下載／載入進度，待健康檢查轉為 `200 OK` 後再執行 `agy-local`。 |
| `ERROR: VNC_PASSWORD is required` | 啟動 `social` / `chrome` / `all` 時未設定非空 `VNC_PASSWORD` | 確認 `.env` 已設定非空的 `VNC_PASSWORD=<密碼>`（或於指令前匯出環境變數），再重試 `agy-daemon up social`。 |
| CDP 不可達 / 提示執行 `agy-daemon up social` | `chrome` 容器未啟動、仍在啟動中或 `/dev/shm` 不足導致崩潰 | 執行 `agy-daemon up social`，並以 `agy-daemon logs chrome` 與 `agy-daemon status` 確認 `chrome` 處於 `healthy` 狀態（`compose.yml` 已設定 `shm_size: "2gb"`）。 |
| `llama-server is unreachable from bridge` | `llama` 容器未啟動、發生 OOM，或 macOS Metal 模式下宿主機 `:8080` 未啟動 | 執行 `agy-daemon logs llama` 檢查是否記憶體不足（可調整 `LLAMA_MEM_LIMIT`）；若使用 macOS Metal，確認本機 `llama-server` 已啟動且 `.env` 正確設定 `LLAMA_BASE_URL=http://host.docker.internal:8080/v1`。 |
