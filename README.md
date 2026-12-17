# local-agent-up

輕量本地 AI Agent 專案（**v0.4.0 全容器化架構**）：以 **`llama.cpp` (`Gemma 4 E4B` `Q8_0` + 視覺 `mmproj`)** 作為本地推論核心，透過 **`agy-daemon`** 統一控制 Docker Compose 服務面，並串接 **`agy` CLI**（或 Antigravity SDK `--sdk`）與隔離於內網的 **Chrome CDP + noVNC** 容器，實現社群媒體（預設 **Instagram**）的安全讀取、模板文案生成、排程與圖影上傳。

## 容器化系統拓樸 (`v0.4.0`)

```text
+-----------------------------------------------------------------------------+
| Host (macOS / Linux)                                                        |
|                                                                             |
|  ~/.local/bin/agy-local ---> http://127.0.0.1:8090 (Gemini-to-OpenAI Bridge)|
|  ~/.local/bin/agy-daemon --> Docker Compose 控制面 (up/down/status/logs/mcp)|
|  ~/.gemini/config/mcp_config.json ---> social_browser -> `agy-daemon mcp`   |
|  ~/.gemini/config/skills/social-browser/SKILL.md                            |
|                                                                             |
|  [選用] macOS Metal 混合模式: host-native llama-server (:8080)              |
+-----------------------+---------------------------+-------------------------+
                        | 127.0.0.1:8090            | 127.0.0.1:6080 (noVNC)
                        v                           v
+-----------------------------------------------------------------------------+
| Docker Network: local-agent-net (內部隔離網路)                              |
|                                                                             |
|  +-----------+  :8080  +------------+  stdio  +-------------------------+   |
|  |   llama   |<--------|   bridge   |<--------| mcp (agy-daemon mcp)    |   |
|  | (CPU/CUDA)|         | (:8090)    |         | (python -m src.mcp_...) |   |
|  +-----------+         +------------+         +------------+------------+   |
|        ^ (或連 host.docker.internal:8080)                  | :9222 (僅內網) |
|                                                            v                |
|  +---------------+  :9222 (僅內網)            +-------------------------+   |
|  |   scheduler   |--------------------------->|         chrome          |   |
|  | (worker loop) |                            | CDP :9222 + noVNC :6080 |   |
|  +---------------+                            +-------------------------+   |
+-----------------------------------------------------------------------------+
                        |                           |
                        v                           v
+-----------------------------------------------------------------------------+
| ./data/ (單一跨機搬遷目錄，不入 Git 版控)                                   |
|  ├── models/          (GGUF 模型與 HuggingFace 快取)                        |
|  ├── media_inbox/     (媒體上傳白名單收件匣 -> 容器 /app/media_inbox)       |
|  ├── runtime/         (schedule_queue.json [0600]、screenshots/、logs/)     |
|  └── chrome-profile/  (Chrome 持久化登入態)                                 |
+-----------------------------------------------------------------------------+
```

## 快速開始

1. **建立環境設定檔（`.env` 不入 Git 版控）**
   ```bash
   cp .env.example .env
   ```
   - 若要啟用 `social`（Chrome + Scheduler），請先於 `.env` 設定非空的 `VNC_PASSWORD=<你的密碼>`。
   - 若為 macOS Apple Silicon 並欲使用本機 Metal 加速，請參考下方「Linux CUDA 與 macOS Metal 切換」。

2. **執行輕量全域安裝**
   ```bash
   ./scripts/install_global.sh
   ```
   `install_global.sh` 預設不強制重建本機 `~/.local-agent-up/venv`（若確實需要本機 host venv 才加 `--with-host-venv`），僅執行以下輕量同步：
   - 初始化專案 `./data/{models,media_inbox,runtime,runtime/screenshots,runtime/logs,chrome-profile}`，並於 `./data/runtime/schedule_queue.json` 不存在時建立 `{"jobs": []}`（強制 `chmod 0600`）。
   - 於 `~/.local/bin/` 建立 `agy-daemon` 與 `agy-local` 的全域 symlink。
   - 安全合併更新 `~/.gemini/config/mcp_config.json`（保留既有其他 `mcpServers`，僅設定 `social_browser` 指向 `~/.local/bin/agy-daemon mcp`，維持 `0600` 權限）。
   - 同步 `.agents/skills/social-browser/SKILL.md` 至 `~/.gemini/config/skills/social-browser/SKILL.md`。
   - 同步 `templates/*.yaml`、`config/events_calendar.yaml`、`agy-local-settings.json` 至 `~/.local-agent-up/`（傳入 `--force` 可覆寫 `~/.local-agent-up/config.yaml`）。

3. **啟動服務並開始互動**
   ```bash
   # 僅啟動 LLM 核心 (llama + bridge)
   agy-daemon up

   # 或一次啟動全部服務 (llm + social)
   agy-daemon up all

   # 在任意目錄啟動 agy CLI 連接本地模型
   agy-local
   ```

## `agy-daemon` 控制面指令

| 指令 | 說明 |
| :--- | :--- |
| `agy-daemon up [target]` | 背景啟動容器服務。`target` 可為 `llm`（預設，`llama` + `bridge`）、`social`（`chrome` + `scheduler`）、`all`，或單一服務 `llama` / `bridge` / `chrome` / `scheduler`。 |
| `agy-daemon down [target]` | 停止並移除容器（預設 `all`）。 |
| `agy-daemon restart [target]` | 重新啟動指定 Profile 或服務（預設 `llm`）。 |
| `agy-daemon status` | 檢視容器狀態、檢查 `http://127.0.0.1:8090/health`，以及 `./data/runtime/schedule_queue.json` 檔案權限。 |
| `agy-daemon logs [service]` | 查看服務日誌（`llama` \| `bridge` \| `chrome` \| `scheduler` \| `mcp`；可附加 `-f` / `--tail` 等參數）。 |
| `agy-daemon mcp` | 透過容器內 stdio 掛載 `social_browser` MCP server（供 `agy` / `mcp_config.json` 呼叫）。 |

## `agy-local` 啟動旗標

在任何目錄直接執行 `agy-local`（預設不自動拉起容器，若尚未啟動會提示執行 `agy-daemon up`）：

```bash
agy-local [選項] [-- 傳給 agy 的參數...]
```

- `--with-llm`：自動呼叫 `agy-daemon up llm` 並等待 `bridge /health` 就緒後再啟動 `agy`。
- `--with-social`：自動呼叫 `agy-daemon up social` 啟動瀏覽器與排程容器。
- `--sdk`：改用專案 `.venv/bin/python -m src.agent_core` 啟動 Antigravity SDK 本地 Agent REPL，不透過 `agy` CLI。
- `--help-local`：顯示 `agy-local` 本身選項說明。

## Linux CUDA 與 macOS Metal 切換說明

- **Linux NVIDIA GPU (CUDA)**：搭配 `compose.gpu.yml` 啟用 `ghcr.io/ggml-org/llama.cpp:server-cuda` 與 GPU 資源保留：
  ```bash
  AGY_USE_GPU=1 agy-daemon up
  # 或啟動全部服務
  AGY_USE_GPU=1 agy-daemon up all
  ```
- **macOS Apple Silicon (Metal 混合模式)**：Docker 容器內無 Metal 透傳，建議在本機直接啟動 `llama-server`（使用 Metal `-ngl 99`），再讓 `bridge` 容器連回宿主機：
  1. 本機啟動 `llama-server` 監聽 Port `8080`（例如 `./scripts/start_llama.sh` 或確認主機 `8080` 可由容器連入）。
  2. 編輯 `.env` 取消註解：
     ```env
     LLAMA_BASE_URL=http://host.docker.internal:8080/v1
     ```
  3. 啟動 `bridge`（`agy-daemon up bridge`，如需 IG 操作可再加 `agy-daemon up social`；避免使用 `up all` 額外拉起容器版 `llama`），`bridge` 容器透過 `extra_hosts: host.docker.internal:host-gateway` 轉發至宿主機 Metal `llama-server`。

## noVNC (`http://127.0.0.1:6080`) 登入與 2FA 操作指引

容器化 Chrome 僅於 Docker 內網暴露 CDP `9222`，人類視覺檢視與登入驗證統一經由綁定本機 `127.0.0.1:6080` 的 **noVNC** 進行：

1. 確認 `.env` 已設定 `VNC_PASSWORD` 後啟動社群瀏覽器 Profile：
   ```bash
   agy-daemon up social
   ```
2. 使用本機瀏覽器開啟 `http://127.0.0.1:6080`，輸入 `.env` 中的 `VNC_PASSWORD`。
3. 首次使用或遇 `login_required` / `human_verification_required`（登入、2FA、CAPTCHA）時，直接在 noVNC 視窗手動完成驗證。登入態會持久化保存於 `./data/chrome-profile/`。

## `./data/` 單包跨機搬遷說明

所有可變狀態與模型皆集中於專案根目錄 `./data/`（已列入 `.gitignore`）：

```text
./data/
├── models/           # GGUF 模型與 HuggingFace 快取
├── media_inbox/      # 待上傳圖影檔案
├── runtime/          # schedule_queue.json (0600)、screenshots/、logs/
└── chrome-profile/   # Chrome Cookie 與 Instagram 登入態
```

跨機搬遷時僅需打包複製 `./data/` 與 `.env` 至目標機器，執行 `./scripts/install_global.sh` 與 `agy-daemon up all`，即可完整接續原有模型快取、排程佇列與登入狀態（亦向下相容舊版 `~/.local-agent-up/media_inbox/` 路徑設定）。

## v0.3 模板引擎、預檢驗證與日文 IG 支援

- **Caption 模板引擎與 SSOT（`templates/ig_cosplay_event_caption.yaml`、`src/social/template_engine.py`）**：`social_stage_post` 支援 `template_id`（例如 `ig_cosplay_event_v1`）與 `template_vars`，統一渲染活動日期、Cosplayer `@handle` 與同步活動 Hashtag（如 `FF47` → `#ff47`），嚴格驗證日曆日期合法性並阻擋未解析的 `{placeholder}`。
- **活動日曆 × 照片 EXIF 交叉驗證（`src/social/verifier.py`、`config/events_calendar.yaml`）**：預設啟用 `verify_before_stage=True`，自動核對 `event_code`、`Day{N}`、活動日期與活動 Hashtag 是否一致，並比對照片 EXIF `DateTimeOriginal`（允許 `±1` 天誤差；無 EXIF 時僅提示警告不阻擋）。
- **`@handle` 存在性預檢與 Collaborator 共同投稿**：自動預檢 `@mentions` 與 `collaborator` 帳號是否存在（遇未登入或 2FA 立即暫停並引導至 `http://127.0.0.1:6080` 交由人工處理），將結構化 `verification_report` 隨預覽截圖與 `confirm_token` 一併回傳，須經使用者明確確認後才可呼叫 `social_publish_staged`。支援 IG Collaborator 自動搜尋邀請（失敗時回報 `collaborator_status="manual_required"`）。
- **日文版 Instagram Web（`ja`）完整支援**：於既有英文／繁體中文介面外，新增日文 IG 標籤與提示偵測（作成／投稿／次へ／シェア／予約投稿／共同投稿者／キャプション／404 與登入提示）。
- **全域參考檔同步（`scripts/install_global.sh`）**：執行安裝或更新時會自動將 `templates/*.yaml` 與 `config/events_calendar.yaml` 同步至 `~/.local-agent-up/`，並支援 `agy-local-settings.json` 權限與模型組態同步。

## v0.2 排程、Hashtag 與 @Mention 功能

- **9 工具 MCP (`social_browser`)**：維持精簡 9 個工具且單一描述皆 `<= 320` 字元，於既有 8 工具外提供 `social_schedule_manage`（支援 `list` / `status` / `cancel` / `retry`，並遮罩 `confirm_token`）。
- **Hashtag 正規化**：`social_stage_post` 支援 `hashtags` 與 `hashtag_placement`（`block` 換行區塊或 `inline` 行內接續），自動補 `#`、大小寫無關去重、上限 30 個，並驗證總文案長度 `<= 2200` 字元。
- **`@` Mention Typeahead 綁定**：支援 `mentions` 與 `mention_mode`（預設 `typeahead` 逐段輸入 `@handle` 並點選 Instagram 下拉選單完成真實標籤綁定，或使用 `plain` 純文字模式；上限 20 個）。
- **雙引擎排程發佈**：
  - **`local_queue`（預設）**：接受未來 ISO-8601 `schedule_at`（未含時區預設為 `Asia/Taipei`），建立 `PENDING_APPROVAL` 任務並產出預覽縮圖與單次 `confirm_token`；經使用者確認呼叫 `social_publish_staged` 後轉為 `SCHEDULED`，儲存於 `./data/runtime/schedule_queue.json`（權限強制 `0600`、`fcntl.flock` 鎖控）。
  - **`ig_native`（專業 / 創作者帳號）**：支援 Instagram 原生排程開關（`+20 分鐘` 至 `+75 天`），於發佈前暫停回傳預覽截圖待確認。
- **排程容器與狀態查詢**：`scheduler` 容器隨 `agy-daemon up social` / `agy-daemon up all` 啟動，可透過 `agy-daemon logs scheduler` 或 `agy-daemon status` 檢視運作與佇列狀態。

## 安全護欄

- **媒體上傳白名單**：容器預設僅允許上傳 `./data/media_inbox/`（掛載為 `/app/media_inbox`，亦相容舊版 `~/.local-agent-up/media_inbox/`）核准的圖片／影片檔。
- **兩階段發佈確認**：`social_stage_post` 僅完成選圖、裁切比例與文案填入並回傳預覽截圖與 `confirm_token`；必須經人類明確確認後呼叫 `social_publish_staged(confirm_token)` 才會點擊最終「分享 / Share」。
- **網路與存取隔離**：所有宿主機暴露埠號（`bridge:8090`、`novnc:6080`）嚴格綁定 `127.0.0.1`；Chrome CDP `9222` 僅於 `local-agent-net` 內網開放；啟動 `social` Profile 前強制檢查 `VNC_PASSWORD`。
- **人工接手驗證**：遇到登入頁、2FA 或 CAPTCHA 安全驗證時立即暫停，交由使用者於 `http://127.0.0.1:6080` (noVNC) 親自操作，絕不自動起容器或繞過驗證。
