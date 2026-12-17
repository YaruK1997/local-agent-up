# local-agent-up

輕量本地 AI Agent（**`v0.4.0` 全容器化架構**）：以 **`llama.cpp`（`Gemma 4 E4B` `Q8_0` + 視覺 `mmproj`）** 為本地推論核心，透過 **`agy-daemon`** 統一管理 Docker Compose 容器，並串接 **`agy` CLI**（或 Antigravity SDK `--sdk`）與隔離於內網的 **Chrome CDP + noVNC** 瀏覽器，實現零桌面彈窗的本地對話，以及 **Instagram** 安全讀取、範本文案預檢、排程與兩階段圖影上傳。

---

## ⚡ 30 秒指令速查卡（TL;DR）

| 我想做什麼 | 直接執行 / 開啟 | 說明 |
| :--- | :--- | :--- |
| **僅啟動本地 LLM 純對話**（省 RAM、0 瀏覽器彈窗） | `agy-daemon up && agy-local` | 預設僅啟動 `llama` + `bridge`，不彈出 Chrome |
| **啟動含 IG 瀏覽器與排程服務** | `agy-daemon up all` | 需先於 `.env` 設定 `VNC_PASSWORD` |
| **開啟瀏覽器畫面登入 IG / 解 2FA** | 打開 `http://127.0.0.1:6080` | 輸入 `.env` 的 `VNC_PASSWORD` 操作遠端 Chrome |
| **放待上傳的照片／影片** | 放入 `./data/media_inbox/` | 僅允許上傳此白名單資料夾內的圖影檔案 |
| **查看容器健康、模型進度與佇列權限** | `agy-daemon status` | 顯示 `bridge :8090` 健康度與 `0600` 佇列檢查 |
| **看特定服務即時日誌** | `agy-daemon logs llama -f` | 支援 `llama` \| `bridge` \| `chrome` \| `scheduler` \| `mcp` |
| **一鍵全部關閉並釋放記憶體** | `agy-daemon down` | 停止並移除所有容器（保留 `./data/` 資料） |

---

## 🚀 前置需求與首次安裝（5 步上手）

### 前置需求
- **Docker Desktop**（macOS）或 **Docker Engine + Docker Compose v2**（Linux）
- **Antigravity CLI（`agy`）**（或搭配 `--sdk` 使用專案 `.venv/bin/python`）
- 確認 `~/.local/bin` 已加入 `$PATH`（若未加入，可在 `~/.zshrc` 新增 `export PATH="$HOME/.local/bin:$PATH"`）

### 5 步安裝與第一次啟動

```bash
# 1. 建立設定檔並設定 noVNC 密碼（.env 已列入 .gitignore，不會進版控）
cp .env.example .env
# 請編輯 .env，填入非空的 VNC_PASSWORD=<你的自訂密碼>

# 2. 執行輕量全域安裝（建立 ~/.local/bin/{agy-daemon,agy-local}、註冊 MCP 與初始化 ./data/）
./scripts/install_global.sh

# 3. 建置全容器映像（Alpine Multi-stage Non-root，首次約需數分鐘）
docker compose --profile all build

# 4. 背景啟動預設 LLM 核心（llama + bridge，絕不彈出 Chrome）
agy-daemon up

# 5. 確認服務健康狀態（若首次下載模型可搭配 agy-daemon logs llama -f 觀察進度）
agy-daemon status
```

---

## 🎯 四大實戰操作情境

### 情境 A：日常純對話寫程式／問問題（預設不啟用瀏覽器）

不處理社群媒體時，只需啟動 `llm` Profile，完全不會跳出 Chrome 視窗也不佔用瀏覽器記憶體：

```bash
# 1. 確保背景服務已起（已啟動時重複執行安全冪等）
agy-daemon up

# 2. 在電腦任意目錄直接啟動本地對話
agy-local

# 進階：也可單行自動確保 llm 服務就緒後進入對話，或直接帶 prompt
agy-local --with-llm
agy-local --with-llm -p "請用繁體中文簡述這個專案結構"

# 進階：改用 Antigravity SDK 本地 Python REPL（不走 agy CLI）
agy-local --sdk
```

> **提示**：`agy-local` 本身是唯讀 Fail-Fast 前端（預檢 `<= 0.5s`）。若背景服務尚未就緒或仍在載入模型，會立即提示指引並退出，不會偷偷拉起瀏覽器。

---

### 情境 B：Instagram 讀取、範本預檢、排程與安全發文

```text
  放圖至 ./data/media_inbox/
        │
        ▼
  [Step 1] social_read(target="session") ──► 若需登入/2FA ──► 開 http://127.0.0.1:6080 人工完成
        │
        ▼ (已登入)
  [Step 2] social_stage_post(...) ──► 產出文案預檢報告 + 預覽截圖 + 單次 confirm_token（絕不自動發文）
        │
        ▼ (人類親眼檢視確認)
  [Step 3] social_publish_staged(confirm_token) ──► 真正點擊「分享 / Schedule」或核准排程
```

1. **啟動社群瀏覽器與排程容器**（需確認 `.env` 已有 `VNC_PASSWORD`）：
   ```bash
   agy-daemon up all
   # 或只額外拉起 social：agy-daemon up social
   ```
2. **首次登入 Instagram（noVNC）**：
   - 用本機瀏覽器開啟 `http://127.0.0.1:6080`，輸入 `.env` 的 `VNC_PASSWORD` 完成登入。
   - 登入態會永久保存於 `./data/chrome-profile/`，之後不需重複登入。
3. **將要發佈的照片／影片放入收件匣**：
   ```bash
   cp ~/Desktop/cosplay_ff47.jpg ./data/media_inbox/
   ```
4. **啟動 `agy-local`（或原本雲端 `agy` 透過全域 MCP）直接用自然語言下指令**：

   - **讀取動態／帳號**：
     > 「先檢查 IG 登入狀態，幫我看首頁最新 5 篇貼文摘要。」
   - **使用範本 + EXIF / 場次 / `@帳號` 防錯預檢發文**（推薦）：
     > 「用 `ig_cosplay_event_v1` 範本幫我準備發文，圖片是 `cosplay_ff47.jpg`，活動資訊 `2026 Aug. 23 FF47 Day3`，coser 是 `@nozomi_cosp`，幫我先暫存預覽並檢查 EXIF 與帳號是否存在。」
   - **預約排程發文**：
     > 「幫我把 `cosplay_ff47.jpg` 排程在 `2026-08-24T20:00:00+08:00` 發佈（`local_queue` 模式），先暫存預覽給我看。」
   - **管理排程佇列**：
     > 「列出目前所有 IG 排程任務。」 / 「取消任務 `<job_id>`。」 / 「重試失敗的排程 `<job_id>`。」
5. **人工核可最後一步**：
   - Agent 呼叫 `social_stage_post` 後，會回傳**預檢報告**（`verification_report`）、**截圖路徑**與一次性的 **`confirm_token`**。
   - 確認文案、標籤、日期與預覽畫面無誤後，回覆「**確認發佈**」，Agent 才會呼叫 `social_publish_staged(confirm_token)`。

---

### 情境 C：切換硬體加速（macOS Metal 混合模式 / Linux CUDA）

| 平台 | 建議模式 | 設定與啟動指令 |
| :--- | :--- | :--- |
| **macOS Apple Silicon（M1–M4）** | **本機 Metal + 容器 Bridge 混合模式**（效能最佳，因 Docker 內無 Metal 透傳） | 1. 本機啟動 `llama-server`（例：`./scripts/start_llama.sh` 監聽 `:8080`）<br>2. 於 `.env` 取消註解 `LLAMA_BASE_URL=http://host.docker.internal:8080/v1`<br>3. 啟動 `agy-daemon up bridge`（需 IG 時再執行 `agy-daemon up social`；**勿用 `up all`**，避免多開容器版 `llama`） |
| **Linux NVIDIA GPU** | **全容器 CUDA 模式**（搭配 `compose.gpu.yml`） | 1. 確認已安裝 NVIDIA Container Toolkit<br>2. `AGY_USE_GPU=1 agy-daemon up`（或 `AGY_USE_GPU=1 agy-daemon up all`） |
| **純 CPU / 跨平台通用** | **預設容器 CPU 模式** | 直接執行 `agy-daemon up` |

---

### 情境 D：單包跨機搬遷（`./data/` + `.env`）

所有模型、媒體、排程佇列與 Instagram 登入態皆集中於 `./data/`（與 `.env` 同列 `.gitignore`，不進 Git）：

```text
./data/
├── models/           # GGUF 模型與 HuggingFace 快取
├── media_inbox/      # 允許上傳的圖影白名單收件匣
├── runtime/          # schedule_queue.json (0600 + flock)、screenshots/、logs/
└── chrome-profile/   # Chrome Cookie 與 Instagram 登入態
```

```bash
# 舊機打包（建議先 agy-daemon down 確保佇列與 Profile 寫盤完整）
agy-daemon down
tar -czf local-agent-data.tar.gz data/ .env

# 新機還原啟動
tar -xzf local-agent-data.tar.gz
./scripts/install_global.sh
docker compose --profile all build
agy-daemon up all
```

---

## 🧩 容器化系統拓樸 (`v0.4.0`)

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
| Docker Network: local-agent-net (內部隔離網路，CDP :9222 絕不暴露於宿主機)   |
|                                                                             |
|  +-----------+  :8080  +------------+  stdio  +-------------------------+   |
|  |   llama   |<--------|   bridge   |<--------| mcp (agy-daemon mcp)    |   |
|  | (CPU/CUDA)|         | (:8090)    |         | (python -m src.mcp_...) |   |
|  +-----------+         +------------+         +------------+------------+   |
|        ^ (或連 host.docker.internal:8080)                  | :9222 (僅內網) |
|                                                            v                |
|  +---------------+  :9222 (僅內網)            +-------------------------+   |
|  |   scheduler   |--------------------------->|         chrome          |   |
|  | (worker loop) |                            | shm_size: 2gb           |   |
|  +---------------+                            | CDP :9222 + noVNC :6080 |   |
|                                               +-------------------------+   |
+-----------------------------------------------------------------------------+
          |                                                   |
          +--> [:rw] ./data/{models,media_inbox,runtime,chrome-profile}
          +--> [:ro] ./templates/  &  ./config/ (容器內只讀防竄改)
```

---

## 🛠️ `agy-daemon` 與 `agy-local` 完整指令參考

### `agy-daemon`（守護程式控制面）

| 指令 | 預設目標 | 說明 |
| :--- | :--- | :--- |
| `agy-daemon up [target]` | `llm` | 背景啟動容器：`llm`（`llama` + `bridge`）、`social`（`chrome` + `scheduler`）、`all` 或單一服務 `llama` / `bridge` / `chrome` / `scheduler` |
| `agy-daemon down [target]` | `all` | 停止並移除指定容器或全部服務（保留 `./data/`） |
| `agy-daemon restart [target]` | `llm` | 重新啟動指定 Profile 或服務 |
| `agy-daemon status` | — | 顯示所有容器健康狀態、`http://127.0.0.1:8090/health` 與 `./data/runtime/schedule_queue.json` 權限 |
| `agy-daemon logs [service] [args]` | 全部 | 查看容器日誌（`llama` \| `bridge` \| `chrome` \| `scheduler` \| `mcp`；可接 `-f`、`--tail 100`） |
| `agy-daemon mcp` | — | 供 `agy` / `mcp_config.json` 透過容器 stdio 執行 9 工具 `social_browser` MCP server |

### `agy-local`（脫鉤唯讀 CLI 前端）

```bash
agy-local [選項] [-- 傳給 agy 的參數...]
```

| 旗標 | 作用 |
| :--- | :--- |
| *（無旗標）* | 唯讀檢核 `127.0.0.1:8090/health`（`<= 0.5s`），就緒即以 `~/.local-agent-up/agy-local-settings.json` 啟動 `agy`；未就緒或 `LOADING` 時立即印出提示退出 |
| `--with-llm` | 先執行 `agy-daemon up llm` 並等待 `bridge /health` 回傳 `200` 後進入 `agy` |
| `--with-social` | 額外執行 `agy-daemon up social` 啟動瀏覽器與排程容器 |
| `--sdk` | 改用專案 `.venv/bin/python -m src.agent_core` 啟動 Antigravity SDK 本地 REPL |
| `--help-local` | 顯示 `agy-local` 本身說明（其餘參數皆原封不動透傳給 `agy`） |

---

## 🔐 noVNC（`http://127.0.0.1:6080`）登入與 2FA 操作指引

容器化 Chrome 不對宿主機開啟視窗，亦不暴露 CDP `9222`。遇以下情況時請透過 noVNC 人工操作：
- 首次部署尚未登入 Instagram
- `social_read(target="session")` 回傳 `login_required` 或 `human_verification_required`
- 排程任務因驗證轉為 `PAUSED_AUTH_REQUIRED`

**操作步驟**：
1. 確認 `.env` 已有非空 `VNC_PASSWORD` 並執行 `agy-daemon up social`。
2. 本機瀏覽器開啟 `http://127.0.0.1:6080`，輸入 `VNC_PASSWORD`。
3. 在畫面中的 Chromium 完成帳號密碼、2FA 驗證碼或 CAPTCHA。
4. 驗證完成後，若為暫停的排程任務，請 Agent 執行 `social_schedule_manage(action="retry", job_id="...")` 恢復為 `SCHEDULED`。

---

## 🩺 常見問題與 1 行排錯表（Troubleshooting）

| 現象 / 錯誤訊息 | 原因 | 立即處置 |
| :--- | :--- | :--- |
| `agy-daemon: command not found` | `~/.local/bin` 尚未加入 `$PATH` 或未安裝 | 執行 `./scripts/install_global.sh` 並加入 `export PATH="$HOME/.local/bin:$PATH"` |
| `agy-local` 顯示 `llama-server is currently LOADING` | `llama` 容器正在首次下載 GGUF 模型或載入記憶體（`503`） | 執行 `agy-daemon logs llama -f` 等候下載載入完成，看到健康為 `ok` 後再執行 `agy-local` |
| `ERROR: VNC_PASSWORD is required` | 啟動 `social` / `all` / `chrome` 時 `.env` 缺少 `VNC_PASSWORD` | 執行 `cp .env.example .env` 並填入非空 `VNC_PASSWORD=<密碼>` 後再重跑 `agy-daemon up social` |
| `Cannot reach Chrome CDP ... agy-daemon up social` | 尚未啟動 `social` Profile（本架構預設不彈 Chrome） | 執行 `agy-daemon up social`，並以 `agy-daemon status` 確認 `chrome` 為 `healthy` |
| `Read-only file system`（修改容器內 `/app/templates` 或 `/app/config`） | 安全設計：範本與設定以 `:ro` 只讀掛載進容器 | 請直接在宿主機專案目錄修改 `./templates/` 或 `./config/`，無需進容器寫入 |
| `Media path ... is outside allowed media_inbox` | 圖影未放在收件匣白名單目錄 | 將檔案複製到 `./data/media_inbox/` 後只傳入檔名（例如 `photo.jpg`） |
| `docker compose build` 出現 `No services to build` | `compose.yml` 所有服務皆使用 Profile 分組 | 建置時請明確加上 `--profile all`：`docker compose --profile all build` |

---

## ✨ 功能特色（`v0.3` / `v0.2` 完整保留）

- **文案範本引擎與 SSOT（`templates/ig_cosplay_event_caption.yaml`、`src/social/template_engine.py`）**：`social_stage_post` 支援 `template_id`（如 `ig_cosplay_event_v1`）與 `template_vars`，從 `event_code`（如 `FF47`）單一來源衍生 `#ff47`，驗證真實曆法日期（擋下 `Feb. 30`）與零殘留 `{placeholder}`。
- **場次日曆 × EXIF × `@帳號` 預檢（`src/social/verifier.py`、`config/events_calendar.yaml`）**：預設 `verify_before_stage=True`，自動核對 `event_code` / `Day{N}` / 日期與標籤、比對照片 EXIF `DateTimeOriginal`（無 EXIF 僅軟性警示）、預檢 `@mentions` 與 `collaborator` 帳號存在性並於 `verification_report` 回傳。
- **多語系 IG Web 支援（`en` / `zh-TW` / `ja`）**：完整適配日文 IG UI 標籤（作成／投稿／次へ／シェア／予約投稿／共同投稿者／キャプション／404 與登入偵測）及協作者邀請（失敗自動降級回報 `collaborator_status="manual_required"`）。
- **Hashtag 正規化與 `@` Mention Typeahead**：自動補 `#`、去重、上限 `<= 30` Tags、總長 `<= 2,200` 字；`typeahead` 模式等待 `<= 1.5s` 僅點擊精確匹配帳號（上限 `<= 20` Mentions）。
- **雙引擎排程發文**：預設 `local_queue`（`./data/runtime/schedule_queue.json`，強制 `0600` + `fcntl.flock` + 原子寫入）與選配專業帳號 `ig_native`（`+20m ~ +75d`）。
- **9 工具 MCP 預算**：維持精簡 9 個 `social_browser` 工具（含 `social_schedule_manage`，單工具描述皆 `<= 320` 字元），專為輕量本地模型最佳化。

## 🔒 安全護欄

- **Non-root 零高危映像**：主映像（`python:3.12-alpine`）與瀏覽器映像（`alpine:latest`）皆採 Multi-stage Non-root（`USER appuser`），經 `trivy image --severity HIGH,CRITICAL` 掃描 **0 阻擋弱點**。
- **最小網路暴露**：宿主機僅綁定 `127.0.0.1:8090`（Bridge）與 `127.0.0.1:6080`（noVNC，強制密碼）；Chrome CDP `:9222` 與 `llama :8080` 僅限 `local-agent-net` 內網互通。
- **兩階段人工核可**：`social_stage_post` 僅填寫並截圖回傳單次 `confirm_token`；必須人類明確同意後呼叫 `social_publish_staged(confirm_token)` 才會發佈或核准排程。
- **嚴禁繞過驗證**：遇登入、2FA 或 CAPTCHA 一律暫停交由人類於 noVNC (`http://127.0.0.1:6080`) 完成，絕不自動繞過。
