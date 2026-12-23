# local-agent-up

輕量本地 AI Agent（**`v0.6.2` 離線草稿預覽／`dry_run` + `v0.6.1` 專案作用域原生 Apple Silicon Metal + `agy-daemon` PID 脫鉤控制面**）：所有虛擬環境、設定、執行期狀態、Chrome Profile、媒體收件匣與 MCP 設定皆收斂於本專案目錄內（零全域污染），以原生 **`llama.cpp`（Metal `-ngl 99`、`Gemma 4 E4B` `Q8_0` + 視覺 `mmproj`）** 為本地推論核心，透過 **`./scripts/agy-daemon`** 統一管理背景服務 PID 與生命週期，並串接 **`agy` CLI**（或 Antigravity SDK `--sdk`）與**獨立隔離的可見本機 Chrome CDP（`127.0.0.1:9222`）**，實現零無謂彈窗的本地對話，以及 **Instagram** 離線 EXIF／多批次收件匣草稿預覽、雙層 `batch_meta.yaml`、`dry_run=True` 落地 `0600` 草稿、子目錄搜尋找 Coser、日文側欄精準建立投稿偵測、範本與 2026 場次防錯預檢、照片自動標記、排程與兩階段圖影上傳。

> 註：舊版 `v0.4.0` Docker 容器化架構已封存於 Git Tag `cp/CP-5-20261217_031133`。自 `v0.6.1` 起不再進行全域安裝（`./scripts/install_global.sh` 已棄用，僅作為轉呼叫 `./scripts/setup_mac.sh` 的相容包裝腳本）。

---

## ⚡ 30 秒指令速查卡（TL;DR）

| 我想做什麼 | 直接執行 / 開啟 | 說明 |
| :--- | :--- | :--- |
| **首次初始化專案環境** | `./scripts/setup_mac.sh` | 建立 `./.venv`、`./.runtime/`、`./chrome-profile/`、`./media_inbox/` 與 `0600` 設定檔（支援 `--skip-venv`、`--cleanup-global`） |
| **僅啟動本地 LLM 純對話**（省 RAM、0 Chrome 彈窗） | `./scripts/agy-daemon up && ./scripts/agy-local` | 預設僅啟動 `llama`（`:8080`）+ `bridge`（`:8090`），不開啟 Chrome |
| **啟動含 IG 可見瀏覽器與排程服務** | `./scripts/agy-daemon up social` | 開啟獨立隔離的可見 Chrome（`:9222`）與 `scheduler` |
| **按需啟動本機審閱 Web UI（`v0.7.0`）** | `./scripts/agy-daemon up ui` | 僅綁定 `127.0.0.1:8095`，以 `.runtime/ui.token`（`0600`）驗證，預設 `up` 不啟動 |
| **單行自動啟動 LLM + 社群瀏覽器並對話** | `./scripts/agy-local --with-llm --with-social` | 自動確保服務就緒後進入 `agy` CLI |
| **登入 IG / 解 2FA / CAPTCHA** | 切換至可見的專用 Chrome 視窗 | 視窗載入 `./chrome-profile/`，人工完成驗證即可 |
| **放待上傳的照片／影片** | 放入 `./media_inbox/` | 僅允許上傳此白名單收件匣內的圖影檔案 |
| **查看背景 PID、埠號健康與佇列權限** | `./scripts/agy-daemon status` | 顯示 `:8080` / `:8090` / `:9222` HTTP 狀態與 `./.runtime/schedule_queue.json`（`0600`）檢查 |
| **看特定服務即時日誌** | `./scripts/agy-daemon logs llama -f` | 支援 `llama` \| `bridge` \| `chrome` \| `scheduler` \| `ui` \| `all` |
| **一鍵安全關閉背景服務（不傷個人 Chrome）** | `./scripts/agy-daemon down` | 僅依 `--user-data-dir` 停止專用行程，一併停止 `ui` 並清除 `.runtime/ui.token`，保留 `./chrome-profile/` 與 `./.runtime/` 資料 |

---

## 🚀 前置需求與首次安裝（4 步上手）

### 前置需求
- **macOS Apple Silicon（M1–M4）**（建議 16GB–24GB+ 統一記憶體，支援 Metal `-ngl 99`）
- **Homebrew + `llama.cpp`**（`brew install llama.cpp`，提供 `llama-server`）
- **`uv` + Python 3.12**（供 `./.venv` 專案虛擬環境建置與套件安裝）
- **Google Chrome**（`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`）
- **Antigravity CLI（`agy`）**（或搭配 `--sdk` 使用 `./.venv/bin/python`）

### 4 步初始化與第一次啟動

```bash
# 1. 安裝本機原生 Metal llama.cpp（若尚未安裝）
brew install llama.cpp

# 2. 初始化專案作用域環境（建立 .venv、.runtime/、chrome-profile/、media_inbox/ 與 0600 MCP 設定）
./scripts/setup_mac.sh
# 若已有 .venv 可跳過安裝：./scripts/setup_mac.sh --skip-venv

# 3. 背景啟動預設 LLM 核心（llama + bridge，0 Chrome 彈窗）
./scripts/agy-daemon up

# 4. 確認服務健康狀態與佇列權限（若首次下載模型可用 ./scripts/agy-daemon logs llama -f 觀察進度）
./scripts/agy-daemon status
```

> **模型快取**：`llama-server` 預設共用 `~/.cache/huggingface`（透過 `HF_HOME`），不重複下載或複製大型權重；首次啟動預設拉取 `ggml-org/gemma-4-E4B-it-GGUF:Q8_0` 與 `--mmproj-auto`。
>
> **腳本棄用註記**：`scripts/install_global.sh` 自 `v0.6.1` 起已棄用，執行時僅會印出 `[DEPRECATED]` 警告並轉呼叫 `./scripts/setup_mac.sh "$@"`。

### Legacy / 遷移說明（`v0.6.0` 全域安裝 → `v0.6.1` 專案作用域）

若你先前已使用 `v0.6.0` 全域安裝，可依以下**非破壞性手動步驟**保留 IG 登入狀態並清理舊符號連結：

```bash
# 1. 先停止既有背景服務，避免 Chrome Profile 寫入一半
./scripts/agy-daemon down

# 2. （選用）手動複製舊版 Chrome 登入態到專案目錄，免重新登入 Instagram
cp -a ~/.local-agent-up/chrome-profile/. ./chrome-profile/

# 3. 執行專案初始化並安全清理舊版 symlink（--cleanup-global）
./scripts/setup_mac.sh --cleanup-global
```

- `--cleanup-global` **僅移除** `~/.local/bin/` 底下指向本 repo 或 `~/.local-agent-up` 的舊版符號連結（`agy-daemon`、`agy-local`、`llama-local`）。
- 絕不刪除 `~/.local-agent-up/chrome-profile`、`schedule_queue.json` 或 Hugging Face 模型快取（`~/.cache/huggingface`）。

---

## 🧩 系統拓樸 (`v0.6.1` 專案作用域原生 Metal + PID 控制面)

```text
+---------------------------------------------------------------------------------+
| macOS Apple Silicon Host (Project-Scoped, Native Metal, 127.0.0.1 Only)         |
|                                                                                 |
|  ./scripts/agy-local ---> 唯讀 Fail-Fast 健康預檢 (<= 0.5s)                     |
|       │                   └─ 連線 http://127.0.0.1:8090 (gemini_bridge)         |
|       │                      帶入 ./.runtime/agy-local-settings.json (0600)     |
|       │                                                                         |
|  ./.agents/mcp_config.json (mode 0600, LOCAL_AGENT_CONFIG=./config/settings.yaml)|
|       └─ social_browser ---> ./.venv/bin/python -m src.mcp_social_server        |
|                              (10 tools, <=10 budget, <=320 chars/tool)          |
|                                                                                 |
|  ./scripts/agy-daemon (PID 控制面: ./.runtime/*.pid)                            |
|   ├── [target: llm (預設)]                                                      |
|   │    ├─ llama  (127.0.0.1:8080, ./scripts/start_llama.sh, Metal -ngl 99)      |
|   │    └─ bridge (127.0.0.1:8090, ./scripts/start_bridge.sh, Gemini Bridge)     |
|   └── [target: social]                                                          |
|        ├─ chrome    (127.0.0.1:9222 CDP, ./scripts/start_chrome.sh, 可見隔離)   |
|        └─ scheduler (./.venv/bin/python -m src.scheduler.worker, flock + 0600)  |
+---------------------------------------------------------------------------------+
          │
          ▼ 專案根目錄 (./ — 零全域寫入)
          ├── scripts/        setup_mac.sh / agy-daemon / agy-local / start_{llama,bridge,chrome}.sh
          ├── .venv/          Python 3.12 專案虛擬環境（由 uv 建立）
          ├── .agents/        mcp_config.json (0600) / skills/social-browser/SKILL.md
          ├── chrome-profile/ 專用 Chrome Cookie 與 IG 登入態（與個人瀏覽器完全隔離）
          ├── media_inbox/    唯一允許上傳的圖影白名單收件匣
          ├── .runtime/       {llama,bridge,chrome,scheduler}.pid、logs/、screenshots/、drafts/ (0600)、
          │                   schedule_queue.json (0600)、agy-local-settings.json (0600)
          ├── templates/      ig_cosplay_event_caption.yaml (ig_cosplay_event_v1) 等文案範本
          └── config/         settings.yaml（主設定 SSOT）/ events_calendar.yaml (21 筆場次) /
                              known_handles.yaml.example（可複製為 gitignored known_handles.local.yaml）
```

---

## 🎯 四大實戰操作情境

### 情境 A：日常純對話寫程式／問問題（預設 0 Chrome 彈窗）

不處理社群媒體時，只需啟動 `llm` 服務組，完全不會跳出 Chrome 視窗也不佔用瀏覽器記憶體：

```bash
# 1. 背景啟動 llama (:8080) + bridge (:8090)（冪等執行，已啟動會直接通過）
./scripts/agy-daemon up

# 2. 在專案目錄啟動本地對話
./scripts/agy-local

# 進階：單行自動確保 llm 服務就緒後進入對話，或直接帶 prompt
./scripts/agy-local --with-llm
./scripts/agy-local --with-llm -p "請用繁體中文簡述這個專案結構"

# 進階：改用 Antigravity SDK 本地 Python REPL（不走 agy CLI）
./scripts/agy-local --sdk
```

> **提示**：`./scripts/agy-local` 本身是唯讀 Fail-Fast 前端（預檢逾時 `0.4s`，整體 `<= 0.5s`）。若背景服務未啟動或 `llama-server` 正在載入模型，會立即顯示明確提示並退出，不會在背景偷偷開啟瀏覽器。

---

### 情境 B：讀取與互動 Instagram（專用可見 Chrome + Session 先檢）

1. **啟動社群瀏覽器與排程 worker**（或使用 `./scripts/agy-local --with-social`）：
   ```bash
   ./scripts/agy-daemon up social
   ```
   系統會開啟一個獨立的可見 Google Chrome 視窗（使用 `./chrome-profile/` 並監聽 `127.0.0.1:9222`），**不會干擾你日常使用的個人 Chrome 視窗**。
2. **首次登入或遇 2FA / CAPTCHA**：
   - Agent 會先呼叫 `social_read(target="session")`。
   - 若回傳 `login_required` 或 `human_verification_required`，Agent 會立刻暫停，請你**直接切換到該可見的專用 Chrome 視窗**手動登入或完成 2FA。登入態將持續保存於 `./chrome-profile/`。
3. **透過自然語言讀取 IG**：
   > 「先檢查 IG 登入狀態，幫我看首頁最新 5 篇貼文摘要。」
   > 「讀取 `@nozomi_cosp` 最近 3 篇貼文的文字與標籤。」

---

### 情境 C：範本與 2026 場次防錯發文（兩階段 `confirm_token` 安全鎖）

```text
  放圖至 ./media_inbox/（可選雙層 batch_meta.yaml：<subdir>/ 共享 + <subdir>/<grandchild>/ 覆寫）
        │
        ▼
  [Step 0] social_inspect_media(include_draft_preview=True, auto_search_ig=False)
        │   └─ 離線唯讀 EXIF/場次/批次與草稿預覽 (0 Chrome、0 寫檔；auto_search_ig=True 僅連既有 CDP)
        │
        ▼ (選用：離線保存草稿檔)
  [Step 0.5] social_stage_post(..., dry_run=True)
        │   └─ 0 Chrome、0 上傳、零 confirm_token；驗證通過後 0600 寫入 ./.runtime/drafts/<slug>.{json,md}
        │
        ▼
  [Step 1] social_read(target="session") ──► 若需登入/2FA ──► 於可見專用 Chrome 視窗人工完成
        │
        ▼ (已登入且人工確認缺漏/候選 handle)
  [Step 2] social_stage_post(...)
        │   ├─ 範本 SSOT：templates/ig_cosplay_event_caption.yaml (ig_cosplay_event_v1)
        │   │             自動衍生 #cosplay #{event_code_lower} #コスプレ 與預設協作者 yaru_tsukumo
        │   ├─ 場次日曆防錯：核對 config/events_calendar.yaml (21 筆 FF/PF/CCF/CWT，含 2026 全年 16 場)
        │   ├─ EXIF & @帳號預檢：比對拍攝日與場次日、檢查 @mentions / collaborator 存在性
        │   └─ 產出 verification_report + 預覽截圖 + 單次 confirm_token（絕不自動發文）
        ▼ (人類親眼檢視確認)
  [Step 3] social_publish_staged(confirm_token) ──► 真正點擊「分享 / Schedule」
```

#### 內建 IG 發文範本對照（`templates/ig_cosplay_event_caption.yaml`）
- **範本檔路徑**：`./templates/ig_cosplay_event_caption.yaml`
- **標準發文 Prompt 範本**：`./templates/ig_cosplay_event_post_prompt.md`（內建自動查找 EXIF／場次表 ＋ 缺漏變數 `/grill-me` 釐清 ＋ 預設 `ig_native` 排程範本）
- **範本識別碼（`template_id`）**：`ig_cosplay_event_v1`
- **預設渲染設定**：`hashtag_placement: block`、`mention_mode: typeahead`、`aspect_ratio: original`
- **必填欄位（6 項）**：`year`（4 位數西元年）、`month_abbr`（含句點英文月份縮寫，如 `Aug.`）、`day`（`1`–`31`）、`event_code`（如 `FF47`）、`day_num`（場次天數 `1`/`2`/`3`）、`coser_handle`（**不含前導 `@`**，如 `nozomi_cosp`）
- **選填欄位（3 項）**：`extra_hashtags`（預設 `[]`，總標籤數 `<= 30`）、`collaborator`（**預設 `yaru_tsukumo`**）、`photo_tag_handle`（**預設自動對齊 `coser_handle`**，支援照片自動標記與 `manual_required` 降級回報）
- **實際渲染輸出範例**：
  ```text
  2026 Aug. 23 FF47 Day3

  In Frame: @nozomi_cosp

  #cosplay #ff47 #コスプレ
  ```

1. **將要發佈的照片／影片放入專案收件匣**：
   ```bash
   cp ~/Desktop/cosplay_ff47.jpg ./media_inbox/
   ```
2. **呼叫 Agent 執行範本與預檢暫存**：
   > 「用 `templates/ig_cosplay_event_caption.yaml`（`ig_cosplay_event_v1`）幫我準備發文，圖片是 `cosplay_ff47.jpg`，活動資訊 `2026 Aug. 23 FF47 Day3`，`coser_handle` 是 `nozomi_cosp`（維持預設協作者 `yaru_tsukumo`），幫我先暫存預覽並檢查 EXIF 與帳號是否存在。」
3. **人工核可最後一步**：
   - Agent 呼叫 `social_stage_post` 後，會回傳**預檢報告**（`verification_report`）、**截圖路徑**（位於 `./.runtime/screenshots/`）與一次性的 **`confirm_token`**。
   - 確認無誤後回覆「**確認發佈**」，Agent 才會呼叫 `social_publish_staged(confirm_token)`。

---

### 情境 D：預約排程發文與佇列管理（`local_queue` / `ig_native`）

支援本機排程佇列（`local_queue`，儲存於 `./.runtime/schedule_queue.json`，強制 `0600` + `fcntl.flock` + 原子寫入）與 IG 專業帳號原生排程（`ig_native`，`+20m ~ +75d`）：

1. **暫存排程貼文**：
   > 「幫我把 `cosplay_ff47.jpg` 排程在 `2026-08-24T20:00:00+08:00` 發佈（`local_queue` 模式），先暫存預覽給我看。」
2. **核准進入 `SCHEDULED`**：
   - 檢視預覽截圖與時間無誤後回覆「確認排程」，Agent 呼叫 `social_publish_staged(confirm_token)` 將任務轉為 `SCHEDULED`（由 `./scripts/agy-daemon up social` 背景的 `scheduler` worker 到點自動執行）。
3. **日常佇列管理**（透過 `social_schedule_manage`）：
   > 「列出目前所有 IG 排程任務。」 / 「取消任務 `<job_id>`。」 / 「重試失敗的排程 `<job_id>`。」

---

## 🛠️ `./scripts/agy-daemon` 與 `./scripts/agy-local` 完整指令參考

### `./scripts/agy-daemon`（原生 PID 守護控制面）

| 指令 | 預設目標 | 說明 |
| :--- | :--- | :--- |
| `./scripts/agy-daemon up [target]` | `llm` | 背景啟動服務：`llm`（`llama` + `bridge`，零 Chrome／零 UI）、`social`（`chrome` + `scheduler`）、`ui`（本機審閱面板 `127.0.0.1:8095`）、`all` 或單一服務 `llama` / `bridge` / `chrome` / `scheduler` |
| `./scripts/agy-daemon down [target]` | `all` | 優雅停止背景服務 PID（`all` 與 `ui` 會一併清除 `.runtime/ui.token`；`chrome` 嚴格比對 `--user-data-dir=./chrome-profile` 才關閉，絕不誤殺個人 Chrome；保留專案資料） |
| `./scripts/agy-daemon restart [target]` | `llm` | 重新啟動指定目標或單一服務 |
| `./scripts/agy-daemon status` | — | 顯示 5 項原生服務（含 `ui`）`RUNNING/STOPPED` 與 PID、`:8080` / `:8090` / `:9222` / `:8095` HTTP 狀態與 `./.runtime/schedule_queue.json`、`.runtime/ui.token` 權限 |
| `./scripts/agy-daemon logs [service] [args]` | `bridge` | 查看服務日誌（`llama` \| `bridge` \| `chrome` \| `scheduler` \| `ui` \| `all`；可接 `-f`、`-n 100`） |
| `./scripts/agy-daemon mcp` | — | 透過 `./.venv/bin/python -m src.mcp_social_server` 執行 10 工具 stdio MCP Server |

> 前景除錯可直接執行 `./scripts/start_llama.sh`、`./scripts/start_bridge.sh` 或 `./scripts/start_chrome.sh`。

### `./scripts/agy-local`（脫鉤唯讀 Fail-Fast CLI 前端）

```bash
./scripts/agy-local [選項] [-- 傳給 agy 的參數...]
```

| 旗標 | 作用 |
| :--- | :--- |
| *（無旗標）* | 唯讀預檢 `http://127.0.0.1:8090/health`（`<= 0.5s`），就緒即帶入 `./.runtime/agy-local-settings.json` 啟動 `agy`；未就緒或 `LOADING` 立即印出指引退出 |
| `--with-llm` | 先執行 `./scripts/agy-daemon up llm` 並等待就緒後啟動 `agy` |
| `--with-social` | 額外執行 `./scripts/agy-daemon up social` 啟動可見 Chrome 與排程 worker |
| `--sdk` | 改用 `./.venv/bin/python -m src.agent_core` 啟動 Antigravity SDK 本地 REPL |
| `--help-local` | 顯示 `./scripts/agy-local` 說明（其餘參數原封不動透傳給 `agy`） |

---

## 🔐 可見本機 Chrome 登入與 2FA 操作指引

當遇以下情況時，請於本機可見的專用 Chrome 視窗完成人工驗證（**嚴禁任何自動繞過登入或 CAPTCHA**）：
- 首次初始化尚未登入 Instagram
- `social_read(target="session")` 回傳 `login_required` 或 `human_verification_required`
- 背景排程任務因驗證轉為 `PAUSED_AUTH_REQUIRED`

**操作步驟**：
1. 確認已執行 `./scripts/agy-daemon up social`（專用可見 Chrome 視窗已開啟於桌面，使用 `./chrome-profile/`）。
2. 直接切換至該專用 Chrome 視窗，手動輸入帳號密碼、2FA 驗證碼或完成安全性驗證。
3. 驗證完成並看到 Instagram 首頁後即可回到對話繼續讀取／暫存；若為暫停的排程任務，請 Agent 執行 `social_schedule_manage(action="retry", job_id="...")` 恢復為 `SCHEDULED`。

---

## 🛡️ MCP 權限分級與 `gemini_bridge.py` 護欄

`./scripts/setup_mac.sh` 產生的 `./.runtime/agy-local-settings.json`（`0600`）將 **10 個 `social_browser` 工具** 明確分級：

| 權限層級 | 數量 | 工具清單（精確名稱） |
| :--- | :--- | :--- |
| `permissions.allow`（唯讀免詢問） | 5 | `mcp(social_browser/social_read)`、`mcp(social_browser/social_inspect_media)`、`mcp(social_browser/browser_open)`、`mcp(social_browser/browser_snapshot)`、`mcp(social_browser/browser_screenshot)` |
| `permissions.ask`（寫入／外部動作須確認） | 5 | `mcp(social_browser/browser_act)`、`mcp(social_browser/browser_upload)`、`mcp(social_browser/social_stage_post)`、`mcp(social_browser/social_publish_staged)`、`mcp(social_browser/social_schedule_manage)` |

- **Bridge `<mcp_servers>` 保留與 `ServerName` 正規化**：`src/gemini_bridge.py` 在精簡長系統提示（`slim_system_prompt`）時會完整保留 `<mcp_servers>...</mcp_servers>` 區塊，並在 `call_mcp_tool`（同步與串流回應）針對全部 10 個已知 `social_browser` 工具自動強制補齊 `ServerName="social_browser"`。
- **Agent Prompt 規範**：呼叫 `call_mcp_tool` 操作上述任何工具時，一律顯式指定 `ServerName="social_browser"`。

---

## 🩺 常見問題與 1 行排錯表（Troubleshooting）

| 現象 / 錯誤訊息 | 原因 | 立即處置 |
| :--- | :--- | :--- |
| `No such file or directory: ./.venv/bin/python` | 尚未執行專案環境初始化 | 執行 `./scripts/setup_mac.sh`（需要 `uv` 與 Python 3.12） |
| `Local LLM is currently LOADING (HTTP 503)` | `llama-server` 正在首次下載 GGUF 模型或載入 Metal 記憶體 | 執行 `./scripts/agy-daemon logs llama -f` 觀察進度，待 `./scripts/agy-daemon status` 顯示 `:8080 -> HTTP 200` 後重試 |
| `Local bridge is unreachable at http://127.0.0.1:8090/health` | 背景 LLM 服務尚未啟動 | 執行 `./scripts/agy-daemon up`（或直接用 `./scripts/agy-local --with-llm`） |
| `Cannot reach Chrome CDP ... agy-daemon up social` | 尚未啟動 `social` 服務組（預設不彈 Chrome） | 執行 `./scripts/agy-daemon up social`，並以 `./scripts/agy-daemon status` 確認 `:9222 -> HTTP 200` |
| `Media path ... is outside allowed media_inbox` | 圖影未放在收件匣白名單目錄 | 將檔案複製到 `./media_inbox/` 後只傳入檔名（例如 `photo.jpg`） |
| 擔心 `./scripts/agy-daemon down` 關掉我自己的個人瀏覽器 | 誤以為會 `killall Chrome` | 放心：`./scripts/agy-daemon` 僅關閉命令列明確包含 `--user-data-dir=<repo>/chrome-profile` 的專用行程 |
| `MCP social_browser` 無法連線或找不到套件 | `./.agents/mcp_config.json` 過舊或 `.venv` 尚未同步 | 重新執行 `./scripts/setup_mac.sh` 重建直連 `./.venv/bin/python` 與 `LOCAL_AGENT_CONFIG=./config/settings.yaml` |

---

## ✨ 核心功能與安全護欄

- **文案範本引擎與 SSOT（`templates/ig_cosplay_event_caption.yaml`、`src/social/template_engine.py`）**：`social_stage_post` 支援 `template_id`（預設 `ig_cosplay_event_v1`）與 `template_vars`（6 必填欄位 + 3 選填欄位，含預設協作者 `yaru_tsukumo`、`aspect_ratio: original`），從 `event_code`（如 `FF47`）單一來源衍生 `#cosplay #{event_code_lower} #コスプレ`，驗證真實曆法日期（擋下 `Feb. 30`）與零殘留 `{placeholder}`。
- **場次日曆 × EXIF × `@帳號` 預檢（`src/social/verifier.py`、`config/events_calendar.yaml`）**：內建 **21 筆** FF / PF / CCF / CWT 場次日曆（含 2026 全年 16 場與 2024–2025 / 2027 基準場次）；預設 `verify_before_stage=True`，自動核對 `event_code` / `Day{N}` / 日期與標籤、比對照片 EXIF `DateTimeOriginal`（無 EXIF 僅軟性警示）、預檢 `@mentions` 與 `collaborator` 帳號存在性並於 `verification_report` 回傳。
- **多語系 IG Web 支援（`en` / `zh-TW` / `ja`）**：完整適配日文 IG UI 標籤（作成／投稿／次へ／シェア／予約投稿／共同投稿者／キャプション／404 與登入偵測），`v0.6.2` 強化日文側欄精準建立鈕選擇器 `svg[aria-label="投稿"]`（避免寬鬆文字誤擊）與直開視窗／子選單雙分支，協作者邀請失敗自動降級回報 `collaborator_status="manual_required"`。
- **Hashtag 正規化與 `@` Mention Typeahead**：自動補 `#`、去重、上限 `<= 30` Tags、總長 `<= 2,200` 字；`typeahead` 模式等待 `<= 1.5s` 僅點擊精確匹配帳號（上限 `<= 20` Mentions）。
- **離線 EXIF／多批次草稿預覽、`batch_meta.yaml` 與 `dry_run` 草稿落地（`v0.6.2`）**：唯讀工具 `social_inspect_media(include_draft_preview=True, auto_search_ig=False)` 支援零 Chrome／零寫檔讀取 GPS 脫敏 EXIF、反查場次日曆、探索 `<subdir>/<grandchild>` 批次並載入雙層 `batch_meta.yaml`（16 鍵白名單；`<subdir>/` 共享 + `<subdir>/<grandchild>/` 覆寫，支援錯開排程 `schedule_start`/`schedule_interval_hours`），搭配 `config/known_handles.yaml.example`（複製為 gitignored `known_handles.local.yaml`）僅做候選提示不盲選；`social_stage_post(..., dry_run=True)` 免開 Chrome／免上傳／零 `confirm_token`，驗證並以 `0600` 原子寫入 `./.runtime/drafts/<slug>.{json,md}`（`schedule_mode`/`aspect_ratio`/`hashtag_placement`/`mention_mode` 預設 `None` 避免覆寫 Layer 2/3）；`social_read(target="inbox_search:<subdir>")` 整合 `config/known_handles.local.yaml`（複製自 `config/known_handles.yaml.example`）與 IG 搜尋提供 Top-5 候選交由 `/grill-me` 確認；`social_stage_post` 支援 `photo_tag_handles` 與 `photo_tag_scope`（`first` / `all`）自動標記照片（失敗降級回報 `photo_tag_status="manual_required"`）。
- **專案作用域 10 工具 MCP 預算與權限鎖**：`./.agents/mcp_config.json`（強制 `0600` 權限，`LOCAL_AGENT_CONFIG` 指向 `./config/settings.yaml`）直連 `./.venv/bin/python -m src.mcp_social_server`，維持精簡 **10 個** `social_browser` 工具（`5 allow` / `5 ask`，嚴守 `<= 10` 預算、單工具描述 `<= 320` 字元），並搭配 `gemini_bridge.py` `<mcp_servers>` 保留與 `ServerName="social_browser"` 正規化護欄。
- **兩階段人工核可與個人瀏覽器隔離**：`social_stage_post` 僅填寫並截圖回傳單次 `confirm_token`；必須人類明確同意後呼叫 `social_publish_staged(confirm_token)` 才會發佈或核准排程。專用 Chrome 與 `schedule_queue.json`（`0600` + `fcntl.flock` + 原子寫入）完全隔離於專案目錄內，不外露網路埠號（全綁定 `127.0.0.1`）。
- **本機輕量審閱 Web UI 與 SHA-256 防重發歷史帳本（`v0.7.0`）**：透過 `./scripts/agy-daemon up ui` 按需啟動於 `127.0.0.1:8095`（僅允許 loopback 綁定，支援 `UI_HOST` / `UI_PORT`），每次啟動自動產生高熵 `.runtime/ui.token`（`0600`，`down` 時清除）並強制 `X-UI-Token` 與 `Host`/`Origin` CSRF 防護。以 `.runtime/publish_history.json`（`0600` + `fcntl.flock`）記錄已發／`ig_native` 已排程批次之 SHA-256 集合指紋（**絕不搬移、修改或刪除 `./media_inbox/` 原檔**），重複掃描自動標記 `already_posted` 並預設跳過；Web UI 同樣嚴守兩階段發文紅線（須經 `confirm_token` 與二次確認才會發佈）。
