# 專案版本路線圖與規劃基準 (`docs/08_roadmap_and_plans.md`)

> **Single Source of Truth（規劃單一來源）**：本文件彙整 `local-agent-up` 歷代與後續所有版本之功能規格基準、Hotfix 規劃與 Full Auto DAG 設計。**所有後續新增或修訂之版本計畫、Hotfix 藍圖皆必須直接寫入本文件（最新版本置頂）**，不再額外新增 `docs/00_*_plan.md` 散落檔案（`docs/00_task_dag.json` 仍專供 `tools/router.py` 執行期讀寫）。

---

## 版本狀態總覽

| 版本 | 規劃主題 | 狀態 | 備註 / 恢復點 |
| :--- | :--- | :--- | :--- |
| **`v0.5.0`** | **回歸本機原生 Metal 與 `agy-daemon` PID 脫鉤控制面** | **`COMPLETED`** | 已於 `auto/dev` 通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（移除根目錄 Docker 檔案、釋放 ~10.4GB、驗證 3x Metal Healthcheck 與 3x 本機 venv 9 工具 MCP 交握） |
| **`v0.4.0`** | 全容器化與 `agy-daemon` 控制面整合 | `COMPLETED (Archived in Git)` | 已於 `auto/dev` 通過 Stage 1~5（`cp/CP-5-20261217_031133`）；因 macOS Docker VM 缺乏 Metal 加速而於 `v0.5.0` 轉回本機原生 |
| **`v0.3.1`** | `agy-local` 與背景守護程式脫鉤 Hotfix | `INTEGRATED -> v0.5.0` | 原生 Shell PID 脫鉤設計正式於 `v0.5.0` 完整落地 |
| **`v0.3.0`** | IG 文案範本引擎、場次/EXIF/`@帳號`防錯校驗暨日文介面 | `COMPLETED` | 已通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（`cp/CP-5-20261216_105505`） |
| **`v0.2.0`** | IG 排程發文、Hashtag 正規化與內文 `@` 標註 | `COMPLETED` | 已通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（`cp/CP-5-20261216_012442`） |

```text
  [v0.2.0] ──► [v0.3.0] ──► [v0.4.0 (Docker, Archived)] ──► [v0.5.0 COMPLETED (Native Metal + agy-daemon)]
   排程/9工具   範本/EXIF     容器化基線 (cp/CP-5保留)         回歸本機 Metal + PID 控制面 + 零彈窗
```

---

## `[v0.5.0]` 回歸本機原生 Metal 與 `agy-daemon` PID 脫鉤控制面規劃（Completed @ `CP-5`）

本節為 `local-agent-up` **`v0.5.0`** 規劃基準：針對 Apple Silicon（M3 24GB）上 Docker Linux VM 無法透傳 Metal GPU（導致 `llama.cpp` 僅能跑 CPU 推論、noVNC 軟體渲染延遲、且額外佔用 8GB 重複模型空間）之痛點，於 `auto/dev` 正向演進回**全本機原生執行架構**，同時完整保留 `agy-daemon` 生命週期脫鉤、不彈窗 `agy-local`、2026 台灣場次日曆表（FF/PF/CCF/CWT）與所有 `v0.2.0`/`v0.3.0` 安全護欄。

### 1. `/grill-me` 已確認之四大架構決策

| 決策維度 | 確認方案 | 設計理由 |
| :--- | :--- | :--- |
| **1. 目標架構** | **全本機原生（Metal `llama-server` + 本機 Python venv + 原生 Chrome CDP）＋ `agy-daemon` 脫鉤控制面** | 恢復 Apple M3 Metal 滿血推論速度與原生瀏覽器流暢度，同時根治 `v0.3.0` 每次執行 `agy-local` 反覆彈出 Chrome 的問題 |
| **2. Git 版控與 Docker 檔案處置** | **在 `auto/dev` 正向演進 `v0.5.0` 並移除根目錄 Docker 檔案** | 移除 `Dockerfile`、`docker/`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example`，避免雙軌維護；完整保留 Git 歷史與不可變 `v0.4.0` 標籤 `cp/CP-5-20261217_031133` 隨時可查閱 |
| **3. 持久化路徑與磁碟清理** | **統一回歸 `~/.local-agent-up/` 全域家目錄，並清理重複的 `./data/` 與容器映像** | 直接沿用既有的 `~/.local-agent-up/chrome-profile`（327MB，已登入 IG）、`~/.cache/huggingface`（8.5GB GGUF）與 `~/.local-agent-up/runtime/schedule_queue.json`（`0600`），釋放 8GB+ 重複模型與容器空間 |
| **4. 進程管理與 MCP 模式** | **原生 PID 檔控制 ＋ 嚴格隔離個人 Chrome ＋ 本機 venv stdio MCP** | `agy-daemon up` 預設僅開 `llama` + `bridge`（0 Chrome 彈窗）；`down chrome` 嚴格比對 `--user-data-dir=~/.local-agent-up/chrome-profile` 絕不誤殺個人 Chrome；`mcp_config.json` 直連 `~/.local-agent-up/venv/bin/python -m src.mcp_social_server` 毫秒啟動 |

### 2. 本機原生脫鉤架構與控制流圖 (ASCII)

```text
+----------------------------------------------------------------------------------------------+
| macOS Host (Apple M3 24GB — 全本機原生執行，無 Docker VM 開銷)                               |
|                                                                                              |
|  (A) 守護程式控制面: ~/.local/bin/agy-daemon {up|down|restart|status|logs} [target]          |
|       ├─ llm (up 預設)    = llama-server (:8080, Metal -ngl 99) + gemini_bridge (:8090)      |
|       ├─ social (顯式按需) = 專用 Chrome CDP (:9222) + ScheduleWorker (0600 + flock)          |
|       └─ all (down 預設)  = llm + social (一鍵優雅終止並釋放所有記憶體，不誤殺個人 Chrome)     |
|                                                                                              |
|  (B) 脫鉤唯讀前端: ~/.local/bin/agy-local [--with-llm] [--with-social] [--sdk] [agy args...] |
|       └─ 預設唯讀 Fail-Fast 健康檢查 (127.0.0.1:8090/health <= 0.5s，絕不擅自彈出 Chrome)     |
|                                                                                              |
|  (C) 本機高速 MCP: ~/.gemini/config/mcp_config.json                                          |
|       └─ social_browser -> ~/.local-agent-up/venv/bin/python -m src.mcp_social_server        |
|          (9 工具 <=320字、毫秒啟動、連 127.0.0.1:9222、遇未啟動明確提示 agy-daemon up social) |
|                                                                                              |
|  (D) 統一全域資料家目錄: ~/.local-agent-up/ (與 ~/.cache/huggingface 共享單一份 GGUF)         |
|       ├─ venv/ | bin/ | config.yaml | agy-local-settings.json | templates/ | config/         |
|       ├─ chrome-profile/ (327MB 持久化 IG 登入態) | media_inbox/ (媒體白名單收件匣)          |
|       └─ runtime/{*.pid, logs/, screenshots/, schedule_queue.json [0600 + flock]}            |
+----------------------------------------------------------------------------------------------+
```

### 3. 功能需求 (`FR-01` ~ `FR-05`)

- **`FR-01` 移除根目錄 Docker 檔案與精簡 `.gitignore`**：
  - 移除 `Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example`（保留不可變 Git 歷史與 `cp/CP-5-20261217_031133` 標籤）。
  - 維持 `.gitignore` 保護 `.env`、`.runtime/`、`chrome-profile/`、`*.gguf`、`data/`、`media_inbox/*`、`.scratch/`、`.worktrees/`。
- **`FR-02` 本機原生 PID 控制面 `scripts/agy-daemon` 與安全 `scripts/start_chrome.sh`**：
  - `scripts/agy-daemon` 改為純本機原生守護進程管理器（使用 `~/.local-agent-up/runtime/{llama,bridge,chrome,scheduler}.pid` 與 `~/.local-agent-up/runtime/logs/*.log`）：
    - `up [llm|social|all|llama|bridge|chrome|scheduler]`（無參數預設 **`llm`**，啟動 Metal `llama-server` + `gemini_bridge`，**0 Chrome 彈窗**）。
    - `down [llm|social|all|llama|bridge|chrome|scheduler]`（無參數預設 **`all`**，優雅 `SIGTERM` ➔ 逾時 `SIGKILL` 並清除 PID 檔；關閉 `chrome` 時**強制檢查行程指令列含專用 `chrome-profile` 路徑**，絕不誤殺使用者個人 Chrome）。
    - `restart [target]`、`status`（列印四項服務存活/PID/埠健康與 `~/.local-agent-up/runtime/schedule_queue.json` `0600` 權限）、`logs [service] [args...]`。
    - 保留 `mcp` 子指令直接 `exec ~/.local-agent-up/venv/bin/python -m src.mcp_social_server` 作為向下相容入口。
    - 自動清理過期 stale PID，確保重複 `up` / `down` 100% 冪等；非法子指令或目標回非零碼與 Usage。
  - `scripts/start_chrome.sh` 回歸原生 macOS 專用 Chrome CDP (`127.0.0.1:9222`) 啟動器，加入已運行偵測與防重複彈窗鎖控，並寫入 `chrome.pid`。
- **`FR-03` 脫鉤唯讀 Fail-Fast `scripts/agy-local`**：
  - 維持預設唯讀 Fail-Fast 健康檢核（`<= 0.5s` 檢查 `127.0.0.1:8090/health`，準確辨識 `ok` / `loading` (`503`) / `unreachable`，絕不彈出 Chrome）。
  - 支援 `--with-llm`（先執行 `agy-daemon up llm` 並等待就緒）、`--with-social`（額外執行 `agy-daemon up social`）、`--sdk`（呼叫 `~/.local-agent-up/venv/bin/python -m src.agent_core`）與完整參數透傳 `agy`。
- **`FR-04` 本機原生組態、CDP 引導與 2026 場次表整合 (`src/browser/cdp_controller.py`, `src/config.py`, `src/gemini_bridge.py`, `config/events_calendar.yaml`)**：
  - `src/browser/cdp_controller.py`：CDP 不可達錯誤訊息改為引導執行 `agy-daemon up social`（並於需要登入／2FA 時在可見的本機專用 Chrome 視窗完成，移除 `127.0.0.1:6080` noVNC 指引）。
  - 保留 `src/config.py` 環境變數覆寫與 `GuardError` 校驗、`src/gemini_bridge.py` `/health` 區分 `ok`/`loading`(`503`)/`unreachable`、以及完整 2026 `config/events_calendar.yaml`（FF/PF/CCF/CWT 共 21 場次）。
- **`FR-05` 本機全域安裝與文件同步 (`scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md`, `docs/06_deployment_guide.md`)**：
  - `scripts/install_global.sh` 回歸完整安裝 `~/.local-agent-up/venv`（non-editable Python 3.12）、安裝 `bin/{start_llama.sh,start_bridge.sh,start_chrome.sh,start_scheduler.sh}`、建立 `~/.local/bin/{agy-daemon,agy-local,llama-local}` symlink、同步 `templates/*.yaml` 與 2026 `config/events_calendar.yaml`、將 `~/.gemini/config/mcp_config.json` 的 `social_browser` 改回直連 `~/.local-agent-up/venv/bin/python -m src.mcp_social_server`（`0600` 權限），並同步 `SKILL.md`。
  - 更新 `SKILL.md`、`README.md`（保留高易用性速查卡、四大情境與排錯表，改寫為本機原生 Metal 與可見 Chrome 2FA 操作）與 `docs/06_deployment_guide.md`。

### 4. 七大類邊界條件 (`EC-01` ~ `EC-14`)

1. **空值／缺失**：
   - `EC-01`：`agy-daemon up` 無參數預設僅啟動 `llm`（`llama` + `bridge`，0 Chrome、0 scheduler）。
   - `EC-02`：`~/.local-agent-up/runtime` 或 `schedule_queue.json` 缺失時自動初始化並強制 `0600` 權限。
2. **極大值／溢位**：
   - `EC-03`：單一服務超過等待上限未就緒時（如 `llama` 啟動逾時或 `bridge` 無法連線）清楚回報非零錯誤碼與日誌路徑，不無限掛起。
   - `EC-04`：截圖與日誌集中寫入 `~/.local-agent-up/runtime/{screenshots,logs}`，不污染使用者執行 `agy-local` 的任意工作目錄。
3. **非法格式**：
   - `EC-05`：未知 `agy-daemon` 子指令或非法服務目標名稱回傳非零退出碼與完整 Usage。
   - `EC-06`：`LLAMA_HOST` / `LLAMA_BASE_URL` / `CHROME_CDP_HOST` 設為非法協定、含帳密或非法埠號時拋出 `GuardError`。
4. **逾時／斷線**：
   - `EC-07`：`llama-server` 載入模型回傳 HTTP `503` 時，bridge `/health` 回報 `loading` 且 `agy-local` 於 `<= 0.5s` 清楚顯示 `LOADING` 並快速退出。
   - `EC-08`：`social` 未啟動（`127.0.0.1:9222` 不可達）時，MCP 呼叫立即回傳「請執行 `agy-daemon up social`」指引，絕不自動彈出 Chrome。
5. **資料遺失／損毀**：
   - `EC-09`：PID 檔殘留無效/過期行程編號（stale PID）時，`agy-daemon status`/`up`/`down` 自動偵測並安全清理，不誤報存活或報錯。
   - `EC-10`：執行 `agy-daemon down` 與重跑 `./scripts/install_global.sh` 後，`~/.local-agent-up/chrome-profile`、`~/.local-agent-up/runtime/schedule_queue.json` 與既有 `config.yaml` 100% 保留。
6. **併發／冪等**：
   - `EC-11`：重複執行 `agy-daemon up` 或 `agy-daemon down` 保持 100% 冪等（不重複拉起多個 `llama-server` 或 Chrome 視窗，無錯誤退出碼）。
   - `EC-12`：本機 `mcp` 行程與背景 `scheduler` 同時讀寫 `~/.local-agent-up/runtime/schedule_queue.json` 時透過 `fcntl.flock` 維持原子互斥與 `0600` 權限。
7. **權限／風控**：
   - `EC-13`：`agy-daemon down chrome` / `down all` 嚴格比對 `--user-data-dir` 含專用 `chrome-profile` 才終止行程，100% 隔離不誤殺使用者個人 Chrome；所有本機服務僅監聽 `127.0.0.1`。
   - `EC-14`：嚴格維持 `9` 個 MCP 工具（單描述 `<= 320` 字元）與 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段安全門鎖；遇登入／2FA 一律暫停交由人類於可見本機 Chrome 視窗完成。

### 5. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：`agy-local` 唯讀健康檢查耗時 `<= 0.5s`，且 **0 次**非預期瀏覽器啟動。
- `NFR-02`：`agy-daemon down` 100% 釋放受管行程（`llama`/`bridge`/`chrome`/`scheduler`）與監聽埠，且 0 次誤殺個人 Chrome。
- `NFR-03`：本機原生 Metal `llama-server` (`8080`)、`gemini_bridge` (`8090`) 連續 **3 次** HTTP `200 OK` Healthcheck 與 **3 次**本機 venv 9 工具 MCP stdio 交握全數通過。
- `NFR-04`：全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、7 類 14 項邊界對應率 `100%`。
- `NFR-05`：Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、`schedule_queue.json` 與 `mcp_config.json` 權限 `0600`、`tests/test_guards_and_bridge.py` 7 項與既有全套測試 100% 通過。

### 6. 建議階段 2 平行 Worktree DAG (`T-501` ~ `T-507`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-501`** | Batch 1 | `W3_CODER` | `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`, `compose.yml`, `compose.gpu.yml`, `.env.example` | 移除根目錄 Docker 容器檔案（保留 Git 歷史與 `cp/CP-5-20261217_031133` 標籤） |
| **`T-502`** | Batch 1 | `W3_CODER` | `src/browser/cdp_controller.py`, `src/config.py`, `config/settings.yaml` | 更新 CDP 不可達指引為本機 `agy-daemon up social` 與可見 Chrome 視窗（移除 noVNC 引用），保留環境變數覆寫與 `GuardError` 校驗 |
| **`T-503`** | Batch 2 | `W3_CODER` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | 實作本機原生 PID 版 `agy-daemon`（含個人 Chrome 隔離保護）、脫鉤唯讀 `agy-local` 與防重複彈窗 `start_chrome.sh` |
| **`T-504`** | Batch 2 | `W3_CODER` | `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md` | 回歸本機 `~/.local-agent-up/venv` 全域安裝、`mcp_config.json` 直連本機 venv、2026 場次表同步與本機可見 Chrome 2FA SOP |
| **`T-505`** | Batch 3 | `W3_CODER` | `README.md`, `docs/06_deployment_guide.md` | 同步本機原生 Metal + `agy-daemon` 高易用性操作手冊與維運部署指南 |
| **`T-506`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_daemon_and_container.py` (移除或改名為 `tests/test_native_daemon_cli.py`), `docs/03_test_plan.md` | 重寫離線確定性原生 PID 守護程式、`agy-local` Fail-Fast、個人 Chrome 防誤殺、安裝沙盒與 `EC-01`~`EC-14` 測試套件 |
| **`T-507`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

### 7. Stage 5 本機原生 Metal 探針與磁碟清理驗收清單

1. 確認本機 Docker 容器全數停止，清理重複的專案 `./data/`（釋放 ~8GB 重複模型與空白 Profile）與本專案 Docker 映像（`local-agent-up:latest`、`local-agent-up-chrome:latest`）。
2. 執行 `./scripts/install_global.sh` 完成 `~/.local-agent-up/` 全域安裝（驗證 `~/.local/bin/{agy-daemon,agy-local,llama-local}`、`~/.gemini/config/mcp_config.json` `0600` 直連本機 venv、`events_calendar.yaml` 含 2026 場次）。
3. 執行 `agy-daemon up`（預設 `llm`）：確認本機 Metal `llama-server` (`8080`) 與 `gemini_bridge` (`8090`) 啟動且 **0 Chrome 彈窗**；連續 **3 次** `http://127.0.0.1:8080/health` 與 `http://127.0.0.1:8090/health` 回傳 `HTTP 200 OK`。
4. 執行 `agy-daemon status` 確認所有狀態與 `~/.local-agent-up/runtime/schedule_queue.json` `0600` 權限；連續 **3 次** 本機 venv 9 工具 MCP stdio 交握通過。
5. 執行 `agy-daemon down` 確認所有受管 PID 與監聽埠（`8080`/`8090`）100% 釋放且個人 Chrome 不受影響。

---

## `[v0.4.0]` 全容器化與 `agy-daemon` 控制面整合規劃（Completed @ `CP-5` — Archived in Git）

本節為 `local-agent-up` **`v0.4.0`** 全容器化暨 `agy-daemon` 脫鉤架構基準（接續 `v0.3.0` 基線，整併並升級 `[v0.3.1]` 脫鉤設計為單一控制面），供全新 `/goal` 會話於隔離分支直接推進 Stage 1 ~ `CP-5` 與 Stage 5 容器探針驗證。

### 1. `/grill-me` 已確認之六大架構決策

| 決策維度 | 確認方案 | 設計理由 |
| :--- | :--- | :--- |
| **1. 容器化邊界** | **全容器化 (`llama`, `bridge`, `chrome/noVNC`, `scheduler`, `mcp`)** | 全數組件納入 Docker Compose，優先追求 Mac / Linux 伺服器跨平台可移植性 |
| **2. 與 `agy-daemon` 整合** | **統一控制面 (`agy-daemon` 封裝 Docker Compose Profiles)** | 由 `agy-daemon` 直接驅動 `docker compose --profile {llm,social}`，避免本機 PID 與容器雙軌腳本維護 |
| **3. MCP 執行模式** | **容器內 stdio (`docker compose exec -T` / `run --rm -T`)** | 本機免裝 Python / Playwright，100% 沿用現有 `social_browser` 9 工具 stdio 協定與測試 |
| **4. 持久化掛載** | **專案目錄相對路徑 `./data/`** | `./data/{models,media_inbox,runtime,chrome-profile}`（列 `.gitignore`）+ `./templates` & `./config` `:ro`，整包資料夾可直接搬遷 |
| **5. `llama-server` 後端** | **主 `compose.yml` 官方 CPU 映像 + `compose.gpu.yml` + Metal 覆寫** | 預設 `ghcr.io/ggml-org/llama.cpp:server`（多架構 CPU）；提供 Linux CUDA `compose.gpu.yml` 與 `.env` 接本機 Metal (`host.docker.internal:8080`) |
| **6. 瀏覽器安全邊界** | **`noVNC` 僅綁 `127.0.0.1:6080` + `.env` VNC 密碼；CDP `:9222` 僅內網** | 徹底根治桌面反覆彈窗；CDP 僅限 `local-agent-net` 內網互通，並配置 `shm_size: 2gb` 與記憶體上限 |

### 2. 全容器化拓樸與控制流圖 (ASCII)

```text
+---------------------------------------------------------------------------------------------+
| Host (macOS / Linux)                                                                        |
|  ├─ ./data/{models,media_inbox,runtime,chrome-profile}  (gitignored, 單包可搬遷, 0600 佇列)   |
|  ├─ ./templates/, ./config/ (只讀 :ro 掛入容器)         ├─ .env (VNC_PASSWORD, gitignored)   |
|  ├─ agy-daemon {up|down|restart|status|logs|mcp}  ──► docker compose --profile {llm,social} |
|  └─ agy-local [--with-llm] [--with-social] [--sdk] ──► 唯讀健康檢查 127.0.0.1:8090/health   |
+---------------------------------------------------------------------------------------------+
                │                                    ▲ (僅綁 127.0.0.1:8090 & 127.0.0.1:6080)
                ▼                                    │
+---------------------------------------------------------------------------------------------+
| Docker 私有網路 `local-agent-net`                                                             |
|                                                                                             |
|  [Profile: llm (agy-daemon up 預設)]                                                         |
|   ├─ llama (:8080, 僅內網 / 可選覆寫 host.docker.internal:8080) ◄── 掛 ./data/models         |
|   └─ bridge (:8090 -> 綁 127.0.0.1:8090) ──► 連 llama:8080                                   |
|                                                                                             |
|  [Profile: social (顯式按需啟動，絕不隨 agy-local 自動彈出)]                                   |
|   ├─ chrome (Chromium + Xvfb + x11vnc + noVNC -> 綁 127.0.0.1:6080 + 密碼; CDP :9222 僅內網) |
|   └─ scheduler (無對外埠) ──► 連 chrome:9222 + 讀寫 ./data/runtime/schedule_queue.json (0600) |
|                                                                                             |
|  [MCP Stdio (由 agy CLI 透過 `agy-daemon mcp` 呼叫 `docker compose` 啟動)]                 |
|   └─ mcp_social_server (9 工具 <=320字) ──► 連 chrome:9222 + flock 讀寫 ./data/runtime      |
+---------------------------------------------------------------------------------------------+
```

### 3. 功能需求 (`FR-01` ~ `FR-05`)

- **`FR-01` Multi-stage Non-root 容器映像 (`Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`)**
  - 主映像 `Dockerfile`：Python 3.12-slim Multi-stage build，僅安裝運行所需套件、建立非 root `USER appuser`（UID/GID 可對齊宿主權限），服務於 `bridge`、`scheduler` 與 `mcp` stdio，符合 [`tools/run_stage4.py`](file:///Users/yaru/Desktop/side-project/local-agent-up/tools/run_stage4.py) `CONFIG-DOCKER-NON-ROOT` 檢核。
  - 瀏覽器映像 `docker/Dockerfile.chrome`：安裝 Chromium + Xvfb + x11vnc + noVNC + 字型（繁中／日文渲染完整），非 root 使用者運行、強制透過 `VNC_PASSWORD` 驗證連線並支援 `shm_size: 2gb`。
  - `.dockerignore`：排除 `.git`、`.venv`、`data/`、`.scratch`、`.worktrees`、`.env`、`__pycache__`。

- **`FR-02` Docker Compose 編排與 GPU/Metal 擴充 (`compose.yml`, `compose.gpu.yml`, `.env.example`)**
  - `compose.yml` 定義私有網路 `local-agent-net` 與兩大 Profiles：
    - `llm` Profile：`llama`（`ghcr.io/ggml-org/llama.cpp:server`，健康探針 `/health`）與 `bridge`（僅綁 `127.0.0.1:8090:8090`）。
    - `social` Profile：`chrome`（`shm_size: "2gb"`、僅綁 `127.0.0.1:6080:6080`、CDP `:9222` 僅限 `local-agent-net` 暴露不綁宿主機）與 `scheduler`（`depends_on: chrome`）。
  - 統一掛載：`./data/models:/models`、`./data/media_inbox:/app/media_inbox`、`./data/runtime:/app/runtime`、`./data/chrome-profile:/home/appuser/chrome-profile`、`./templates:/app/templates:ro`、`./config:/app/config:ro`。
  - 各服務皆設定明確 `mem_limit` 與 `healthcheck`；`compose.gpu.yml` 提供 Linux NVIDIA CUDA (`server-cuda` + `deploy.resources.reservations.devices`)；`.env.example` 提供 `VNC_PASSWORD`、`LLAMA_HF_REPO`、`LLAMA_BASE_URL`（預留切換 `http://host.docker.internal:8080/v1` 接本機 Metal）範本。

- **`FR-03` 統一守護程式控制面 `agy-daemon` 與脫鉤版 `agy-local` (`scripts/agy-daemon`, `scripts/agy-local`)**
  - `agy-daemon` 封裝 `docker compose`：
    - `up [llm|social|all|llama|bridge|chrome|scheduler]`（**無參數預設 `llm`**，0 瀏覽器彈窗）
    - `down [llm|social|all|...]`（**無參數預設 `all`**，一鍵停止並釋放全部容器記憶體）
    - `restart [target]`、`status`（列印容器健康與 `./data/runtime/schedule_queue.json` 權限）、`logs <service>`
    - `mcp`（以 `docker compose exec -T` 或 `run --rm -T` 啟動 `python -m src.mcp_social_server` 供 `agy` CLI 走 stdio 連線）
  - `agy-local` 完全脫鉤為輕量唯讀前端：
    - 預設僅檢查 `127.0.0.1:8090/health`（及 `8080` / `LLAMA_BASE_URL` 就緒狀態）；未就緒時不擅自起容器，直接輸出 `agy-daemon up` / `agy-local --with-llm` 指引並退出。
    - 選配旗標：`--with-llm`（先執行 `agy-daemon up llm`）、`--with-social`（額外執行 `agy-daemon up social`）、`--sdk`（於容器或對應環境啟動 `src.agent_core`），其餘參數完整透傳 `agy`。

- **`FR-04` 容器感知組態與安全適配 (`src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`)**
  - [`src/config.py`](file:///Users/yaru/Desktop/side-project/local-agent-up/src/config.py)：支援讀取環境變數 `LOCAL_AGENT_DATA_DIR`、`LLAMA_HOST`/`LLAMA_PORT`/`LLAMA_BASE_URL`、`BRIDGE_HOST`/`BRIDGE_PORT`、`CHROME_CDP_HOST`/`CHROME_CDP_PORT`，預設相對路徑可無縫對應 `./data/` 與容器內 `/app/runtime`；`BrowserConfig.allowed_domains` 維持白名單檢核。
  - [`src/browser/cdp_controller.py`](file:///Users/yaru/Desktop/side-project/local-agent-up/src/browser/cdp_controller.py)：支援連線 `http://chrome:9222`（容器內網），未啟動時錯誤訊息清楚引導 `agy-daemon up social`（並於提示中附 `http://127.0.0.1:6080` noVNC 人工登入指引）。
  - [`src/gemini_bridge.py`](file:///Users/yaru/Desktop/side-project/local-agent-up/src/gemini_bridge.py)：支援 `BRIDGE_HOST=0.0.0.0` 容器內監聽（實際對外埠仍由 `compose.yml` 鎖死 `127.0.0.1:8090`）。

- **`FR-05` 跨機安裝同步、`.gitignore` 保護與文件更新 (`scripts/install_global.sh`, `.gitignore`, `SKILL.md`, `README.md`, `docs/06_deployment_guide.md`)**
  - `.gitignore` 新增 `data/` 與 `.env`（保留 `.env.example`），防止模型檔、IG Profile Cookie 與 VNC 密碼誤入 Git 版控。
  - [`scripts/install_global.sh`](file:///Users/yaru/Desktop/side-project/local-agent-up/scripts/install_global.sh) 同步安裝輕量 `agy-daemon` / `agy-local` 包裝腳本至 `~/.local/bin/`，並更新 `agy-local-settings.json` / MCP 指向 `agy-daemon mcp`。
  - 更新 [`.agents/skills/social-browser/SKILL.md`](file:///Users/yaru/Desktop/side-project/local-agent-up/.agents/skills/social-browser/SKILL.md)（遇 `login_required` / 2FA 時指引使用者開啟 `http://127.0.0.1:6080` noVNC 完成驗證）、[`README.md`](file:///Users/yaru/Desktop/side-project/local-agent-up/README.md) 與 [`docs/06_deployment_guide.md`](file:///Users/yaru/Desktop/side-project/local-agent-up/docs/06_deployment_guide.md)。

### 4. 七大類邊界條件 (`EC-01` ~ `EC-14`)

1. **空值／缺失**：
   - `EC-01`：`agy-daemon up` 無參數預設僅啟 `llm` Profile（0 Chrome、0 scheduler）。
   - `EC-02`：`.env` 缺失或 `VNC_PASSWORD` 為空時，`agy-daemon up social` 拒絕啟動 `chrome` 並提示從 `.env.example` 設定密碼（禁止無密碼啟動 noVNC）。
2. **極大值／溢位**：
   - `EC-03`：Chromium 強制配置 `shm_size: 2gb` 與容器 `mem_limit`，防止 `/dev/shm` 不足崩潰或模型推論 OOM 拖垮宿主機。
   - `EC-04`：截圖寫入 `./data/runtime/screenshots` 並限制容器日誌大小（`json-file` `max-size: 10m`, `max-file: 3`），防磁碟寫滿。
3. **非法格式**：
   - `EC-05`：未知 `agy-daemon` 子指令或非法服務目標名稱回傳非零退出碼與完整 Usage。
   - `EC-06`：`LLAMA_HOST` / `CHROME_CDP_HOST` 設為非法協定或 `DomainGuard` 未允許網域時拋出 `GuardError`。
4. **逾時／斷線**：
   - `EC-07`：`llama` 載入模型回傳 HTTP `503` 時，`agy-local` 清楚顯示 `LOADING` 並快速失敗退出（不無限阻塞）。
   - `EC-08`：`social` Profile 未啟動時，MCP 呼叫 `social_read` / `social_stage_post` 立即回傳「請執行 `agy-daemon up social`」指引，絕不自動起容器或彈窗。
5. **資料遺失／損毀**：
   - `EC-09`：首次啟動前自動初始化 `./data/{models,media_inbox,runtime,chrome-profile}` 並確保 `schedule_queue.json` 權限為 `0600`。
   - `EC-10`：執行 `docker compose down` 並重建映像後，`./data/chrome-profile`（IG 登入狀態）、`./data/models`（GGUF）與 `./data/runtime/schedule_queue.json` 100% 保留。
6. **併發／冪等**：
   - `EC-11`：重複執行 `agy-daemon up` 或 `agy-daemon down` 保持 100% 冪等（無重複容器或錯誤碼）。
   - `EC-12`：`mcp` 容器（stdio）與 `scheduler` 容器同時讀寫 `./data/runtime/schedule_queue.json` 時透過 `fcntl.flock` 維持原子互斥不損毀。
7. **權限／風控**：
   - `EC-13`：所有 Dockerfile 強制 Non-root `USER`；所有對外埠強制 `127.0.0.1:` 綁定；CDP `9222` 嚴禁暴露至宿主機或 `0.0.0.0`。
   - `EC-14`：`trivy image` 掃描 `0 High/Critical`；維持 `9` 個 MCP 工具（描述 `<= 320` 字元）與兩階段 `confirm_token` 人工核可；遇 2FA 僅能透過 `127.0.0.1:6080` noVNC 由人類親自完成。

### 5. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：`agy-local` 唯讀健康檢查（服務已就緒時）耗時 `<= 0.5s`，且 **0 次**非預期瀏覽器啟動。
- `NFR-02`：`Dockerfile` 與 `docker/Dockerfile.chrome` 均通過 Multi-stage + Non-root 檢核，且 `trivy image --severity HIGH,CRITICAL` 回傳 **0 阻擋弱點**。
- `NFR-03`：容器化後連續 **3 次** Healthcheck（`bridge:8090/health` HTTP `200 OK`）與 **3 次**容器內 9 工具 MCP stdio 交握全數通過。
- `NFR-04`：全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、`EC-01`~`EC-14` 對應率 `100%`。
- `NFR-05`：Stage 4 資安掃描 0 Secrets / 0 Critical-High-Medium 弱點、`.env` 與 `data/` 不入 Git 版控。

### 6. 建議階段 2 平行 Worktree DAG (`T-401` ~ `T-407`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-401`** | Batch 1 | `W3_CODER` | `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore` | 建置 Python 3.12 Non-root 主映像與 Chromium + noVNC 密碼保護瀏覽器映像 |
| **`T-402`** | Batch 1 | `W3_CODER` | `compose.yml`, `compose.gpu.yml`, `.env.example`, `.gitignore` | 編排 `llm` / `social` profiles、`local-agent-net`、`./data/` 掛載、`127.0.0.1` 埠綁定與 GPU override |
| **`T-403`** | Batch 1 | `W3_CODER` | `src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`, `config/settings.yaml` | 支援環境變數與 `./data/` 路徑解析、容器內網 `chrome:9222` 連線與 noVNC/daemon 錯誤引導 |
| **`T-404`** | Batch 2 | `W3_CODER` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | 實作 `agy-daemon` (`up/down/restart/status/logs/mcp`) 與脫鉤版 `agy-local` (`--with-llm`, `--with-social`, `--sdk`) |
| **`T-405`** | Batch 2 | `W3_CODER` | `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` | 更新輕量安裝腳本（symlink `agy-daemon` / `agy-local`）、noVNC 2FA SOP 與跨機搬遷說明 |
| **`T-406`** | Batch 3 | `W3_CODER` | `tests/test_daemon_and_container.py` (Stage 3A/2), `docs/06_deployment_guide.md` | 撰寫 CLI／Compose／Config 容器化離線測試並更新部署與維運指南 |
| **`T-407`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

### 7. Stage 5 容器化與健康探針驗收清單

1. `docker compose build` 成功建置 Non-root 主映像與 `chrome` noVNC 映像。
2. `trivy image --severity HIGH,CRITICAL` 掃描雙映像皆為 **0 弱點**（符合 `multi_agent_workflow_full_auto.md` Stage 5 規範）。
3. `agy-daemon up` 預設僅啟動 `llm`（確認 `chrome` 未啟動、無彈窗），`agy-local` 順利啟動連線並執行純對話。
4. `agy-daemon up social` 啟動 `chrome` + `scheduler`，`http://127.0.0.1:6080` 可由 VNC 密碼開啟操作 IG 登入，且 `http://127.0.0.1:9222` 僅限容器內網無法從宿主機外連。
5. 連續 **3 次** `bridge` HTTP `200` Healthcheck 與 **3 次** `agy-daemon mcp` stdio 9 工具交握通過；`agy-daemon down` 一鍵完整釋放容器與資源。

---

## `[v0.3.1]` `agy-local` 與背景守護程式脫鉤 Hotfix 規劃（Superseded / Integrated into `v0.4.0`）

> 本節保留原 `v0.3.1` 本機 Shell 脫鉤設計紀錄；經設計訪談確認後，控制面已直接升級整合進 `[v0.4.0]` 由 `agy-daemon` 封裝 Docker Compose Profiles 統一管理（避免本機 PID 與容器雙軌維護）。

### 1. 背景與問題根因

原 `scripts/install_global.sh` 安裝於 `~/.local-agent-up/bin/agy-local` 的啟動腳本將互動式 CLI 入口與所有背景守護進程強耦合：每次執行 `agy-local` 皆無條件拉起 `llama-server` (`8080`)、專用可見 `Chrome CDP` (`9222` 直接開啟 Instagram)、`ScheduleWorker` 與 `gemini_bridge` (`8090`)，導致專用瀏覽器反覆彈窗、記憶體（~8.5 GB）與 CPU 持續消耗，且缺乏統一關閉指令。

### 2. Before / After 架構對比 (ASCII)

```text
[Before — 單體強耦合 (v0.3.0 現況)]
  agy-local
     ├── 強制啟動 llama-server (:8080, ~8.5GB)
     ├── 強制彈出 Chrome CDP (:9222 -> instagram.com)  <-- 反覆彈窗！
     ├── 強制啟動 scheduler worker (持續輪詢)
     ├── 強制啟動 gemini_bridge (:8090)
     └── exec agy / agent_core  (無統一 down / status 管理)

[After — 生命週期與 CLI 完全脫鉤 (v0.3.1 設計)]
  (A) 守護程式控制面: agy-daemon {up|down|restart|status|logs} [target]
       ├─ llm    = llama (:8080) + bridge (:8090)        [up 預設僅開 llm]
       ├─ social = chrome (:9222) + scheduler            [按需顯式啟動]
       └─ all    = llm + social                          [down 預設全關釋放]
            ▲
            │ 唯讀健康檢查 (Fail-Fast，預設不擅自開 Chrome / 守護程式)
            │
  (B) 互動式 CLI 前端: agy-local [--with-llm] [--with-social] [--sdk] [agy args...]
       ├─ 預設: 僅檢查 8080 & 8090 是否健康 -> 就緒即進 agy；未就緒提示 `agy-daemon up llm`
       ├─ --with-llm    : 僅在需要時拉起 llama + bridge（仍不彈 Chrome）
       └─ --with-social : 額外顯式啟動 chrome + scheduler（專用於 IG 任務）
```

### 3. 原定需求、邊界與建議 DAG 摘要

- **功能需求 (`FR-01`~`FR-04`)**：
  - `FR-01`：`scripts/agy-daemon` 支援 `up/down/restart/status/logs`，`up` 預設 `llm`、`down` 預設 `all`；以 `~/.local-agent-up/runtime/{llama,bridge,chrome,scheduler}.pid` 優雅關閉（`down chrome` 僅比對專用 `chrome-profile`，不誤殺個人 Chrome）。
  - `FR-02`：`agy-local` 預設唯讀 Fail-Fast，支援 `--with-llm` / `--with-social` / `--sdk` 與參數透傳。
  - `FR-03`：`start_chrome.sh` 雙重防重複彈窗鎖與 `CHROME_BACKGROUND=1`；`cdp_controller.py` 引導 `agy-daemon up chrome`。
  - `FR-04`：`install_global.sh`、`tests/test_daemon_cli.py` 與文件同步。
- **邊界條件 (`EC-01`~`EC-10`)**：含空參數預設、重複 `up` 冪等、stale PID 清理、隔離個人瀏覽器、`503 LOADING` 與 Port 衝突區分、MCP 未啟用 `9222` 不偷彈窗、旗標透傳及維持 `9` 工具（`<= 320` 字）／`0600` 佇列安全紅線。
- **非功能需求 (`NFR-01`~`NFR-04`)**：`agy-local` 預檢 `<= 0.5s` 且 0 瀏覽器彈出、`down` 100% 釋放埠與 PID、維持覆蓋率 `>= 80%/90%` 與 Stage 4 0 弱點。
- **原建議 DAG (`T-311`~`T-315`)**：`T-311` (`start_chrome.sh`, `agy-daemon`)、[`T-312`] (`agy-local`, `cdp_controller.py`)、`T-313` (`install_global.sh`)、`T-314` (`test_daemon_cli.py`)、`T-315` (文件與實機安裝) — 已由 `v0.4.0` `T-401`~`T-407` 全面涵蓋接替。

---

## `[v0.3.0]` IG 文案範本引擎、場次與帳號防錯校驗暨日文介面支援（Completed @ `CP-5`）

本節記錄 `v0.3.0` 之設計基準，接續 `v0.2.0` 基線（`CP-5` / `main` @ `9b75380`）並以 [`templates/ig_cosplay_event_caption.yaml`](file:///Users/yaru/Desktop/side-project/local-agent-up/templates/ig_cosplay_event_caption.yaml) 為範本藍圖，已於 `auto/dev` 分支完成 Stage 1 ~ `CP-5`。

### 1. 功能需求 (`FR-01` ~ `FR-04`)

- **`FR-01` 文案範本渲染引擎與單一來源防呆 (`src/social/template_engine.py`)**
  - 載入 `templates/*.yaml`（預設支援 `ig_cosplay_event_v1`），支援輸入結構化 `template_id` + `template_vars`（如 `year`, `month_abbr`, `day`, `event_code`, `day_num`, `coser_handle`, `extra_hashtags`, `collaborator`）。
  - **單一來源衍生（Single Source of Truth）**：由 `event_code`（如 `FF47`、`CWT68`、`PF41`）自動產生正文 `{event_code}` 與小寫場次 Hashtag `#{event_code_lower}`，合併 `hashtags_template` 後經既有 `build_caption(...)` 正規化與總數／總字元檢查（`<= 30`、`<= 2,200`）。
  - 渲染後強制掃描殘留佔位符（`{` / `}`）與未知欄位，任何缺漏或未解析佔位符立即拋出 `GuardError`。

- **`FR-02` 場次日曆表 × 圖片 EXIF 交叉校驗 (`src/social/verifier.py`, `config/events_calendar.yaml`)**
  - 建立本機場次行事曆檔 `config/events_calendar.yaml`（可擴充定義 `FF`、`CWT`、`PF` 等場次系列之 `event_code`、起訖日期 `dates` 與對應 `Day1`/`Day2`/`Day3` 映射）。
  - 檢查 `(year, month_abbr, day)` 與 `event_code + Day{day_num}` 是否完全吻合，且檢查 `event_code` 與實際傳入 Hashtag 清單一致（無跨場次錯置如內文 `FF48` 卻含 `#ff47`）。
  - 透過 `Pillow` 讀取 `media_inbox/` 圖片之 EXIF `DateTimeOriginal`（軟性檢查，若無 EXIF 僅標註 `exif_status="missing"` 不阻擋）：若拍攝日期與文案場次日期跨日／跨場次（超過設定容許天數，預設僅提示或依嚴格模式阻擋），於 `verification_report` 產出明確告警供發佈前人類審核。

- **`FR-03` `@帳號` 真實性預檢、協作者支援與 IG 日文介面適配 (`src/social/verifier.py`, `src/platforms/instagram.py`)**
  - **帳號預檢與本機 Coser 名冊快取（可選）**：支援透過 `InstagramWebAdapter.read_content("@<handle>")`（或受控帳號查核器）驗證帳號是否存在（非 `Sorry, this page isn't available` / 找不到頁面）、擷取顯示名稱／Bio 摘要並比對 `config/known_handles.yaml`（若有設定別名/角色快取），於預檢報告回傳每個 `@handle` 的 `verified_exists`、`display_name` 與警示。
  - **IG 日文介面多語系完整適配**：於 `src/platforms/instagram.py` 擴充日文 UI 標籤（`CREATE_LABELS` 加入 `"作成"`、`"新規投稿"`；`POST_SUBMENU_LABELS` 加入 `"投稿"`；`NEXT_LABELS` 加入 `"次へ"`；`SHARE_LABELS` 加入 `"シェア"`；`SCHEDULE_LABELS` 加入 `"スケジュール"`；`ADVANCED_SETTINGS_LABELS` 加入 `"詳細設定"`；`SCHEDULE_TOGGLE_SELECTORS` 加入 `"この投稿を予約する"` / `"日時指定"`；`caption_selectors` 加入 `"キャプションを入力"` 等），確保日文版 Chrome 上 `check_session()` 不再誤判 `unknown_state` 且完整發文／排程流程可運作。
  - **協作者（Collab）選配支援**：`stage_post` 擴充選填 `collaborator: str | None = None`（經 `validate_and_normalize_mention` 驗證格式後於發文 Modal 點擊「共同投稿者 / Tag people -> Invite collaborator / コラボレーターを招待」輸入並停於預覽前截圖；若找不到按鈕則記為 `collaborator_status="manual_required"` 提示人工補加，絕不靜默失敗）。

- **`FR-04` 維持精簡 9 工具 MCP、預檢報告與全域配置同步 (`src/mcp_social_server.py`, `src/config.py`, `scripts/install_global.sh`)**
  - **工具總數嚴格維持 `9` 個**（不新增第 10 個工具以守住 `Gemma 4 E4B` `<= 10` 預算），每項工具描述 `<= 320` 字元。
  - 擴充 `social_stage_post` 支援選填 `template_id`、`template_vars`、`collaborator` 與 `verify_before_stage: bool = True`：先執行 `FR-01`~`FR-03` 檢核，將結構化 `verification_report`（含場次比對、EXIF 比對、`@handle` 存在性、`resolved_mentions` / `unresolved_mentions`、`collaborator_status`）連同預覽截圖與 `confirm_token` 一併回傳給使用者做兩階段人工確認。
  - 更新 `src/config.py`、`config/settings.yaml`、`scripts/install_global.sh`（安裝並同步 `templates/`、`config/events_calendar.yaml` 至 `~/.local-agent-up/`）、`.agents/skills/social-browser/SKILL.md` 與 `README.md`。

### 2. 七大類邊界條件基準 (`EC-01` ~ `EC-14`)

1. **空值/缺失**：`EC-01` 未知 `template_id` 或缺少必填欄位（如 `coser_handle`、`event_code`）拋出 `GuardError`；`EC-02` 圖片無 EXIF `DateTimeOriginal` 時僅記錄 `exif_status="missing"`，不阻擋合法排程或發文。
2. **極大值/溢位**：`EC-03` 範本預設標籤加上 `extra_hashtags` 超過 `30` 個或總字元 `> 2,200` 拋 `GuardError`；`EC-04` `template_vars` 與外部參數合併後總 `@mentions` 超過 `20` 個拋 `GuardError`。
3. **非法格式**：`EC-05` 渲染後仍殘留 `{...}` 佔位符或 `event_code` 不符格式時拋 `GuardError`；`EC-06` `(year, month_abbr, day)` 為無效曆法日期（如 `Feb. 30`）或英文月份縮寫無法解析時拋 `GuardError`。
4. **逾時/斷線**：`EC-07` 預檢帳號存在性時若 Chrome CDP 斷線或查詢逾時（`> 5s`），於 `verification_report` 標記 `handle_check="timeout_unverified"` 並附警示，禁止假報已驗證通過；`EC-08` 協作者搜尋逾時或無精確匹配時按 `Escape` 收合浮層並回報 `collaborator_status="manual_required"`。
5. **資料遺失/損毀**：`EC-09` `config/events_calendar.yaml` 或範本 YAML 損毀時拋出明確 `GuardError`（不可靜默跳過卻回傳 `verified=true`）；`EC-10` 場次日曆查無該 `event_code` 時標記 `event_calendar_status="unknown_event"` 提示人工確認。
6. **併發/冪等**：`EC-11` 多筆使用相同範本與場次排程透過 `local_queue` 存檔時，保留渲染後完整 `caption` 與 `verification_report` 摘要，不因重複渲染改變原始確認內容；`EC-12` 未傳 `template_id` 時 `social_stage_post` 行為與 `v0.2.0` 100% 一致。
7. **權限/風控**：`EC-13` `verify_before_stage` 查詢帳號時遇 `login_required` 或 `human_verification_required` 立即暫停交由人工於可見 Chrome 視窗處理，絕不繞過；`EC-14` `verification_report` 若含嚴重警示（如場次日期不符、帳號不存在 `404`）仍禁止自動呼叫 `social_publish_staged`，必須呈現完整警告待人類明確核可（或於 `strict_verify=true` 時直接阻擋 staging）。

### 3. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：MCP 總工具數維持 **`9 <= 10`**，單工具描述 **`<= 320`** 字元。
- `NFR-02`：全專案行覆蓋率 **`>= 80%`**、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）**`>= 90%`**、`EC-01`~`EC-14` 對應率 **`100%`**。
- `NFR-03`：預檢帳號存在性與 EXIF 讀取皆有離線 Mock 測試，Stage 3B R3 雙跑 0 Flaky。
- `NFR-04`：日文、英文、繁體中文 IG Web 介面皆能正確通過 `check_session()` 與 `stage_post` / `publish_staged`。
- `NFR-05`：Stage 4 資安掃描 0 Secrets / 0 Critical-High-Medium 弱點、嚴格維持兩階段人工確認、100% 向後相容 `v0.2.0` 測試套件。

### 4. 階段 2 平行 Worktree DAG 基準 (`T-301` ~ `T-307`)

- `T-301` (Batch 1, `W3`): `src/social/template_engine.py`, `src/social/__init__.py` (`depends_on: []`)
- `T-302` (Batch 1, `W3`): `src/social/verifier.py`, `config/events_calendar.yaml` (`depends_on: []`)
- `T-303` (Batch 1, `W3`): `src/config.py`, `config/settings.yaml` (`depends_on: []`)
- `T-304` (Batch 2, `W3`): `src/platforms/base.py`, `src/platforms/instagram.py` (`depends_on: ["T-301", "T-302", "T-303"]`)
- `T-305` (Batch 2, `W3`): `src/scheduler/models.py`, `src/scheduler/store.py`, `src/scheduler/worker.py` (`depends_on: ["T-303"]`)
- `T-306` (Batch 3, `W3`): `src/mcp_social_server.py`, `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` (`depends_on: ["T-304", "T-305"]`)
- `T-307` (Gate 2, `W4`): `prepare-review --stage 2`（乾淨上下文，0 Critical / 0 Important ➔ `CP-2`）

---

## `[v0.2.0]` Instagram 排程發文、Hashtag 與內文 `@` 標註（Completed @ `CP-5`）

本節記錄 `v0.2.0` 規劃基準，已完成並合併至 `main`（`9b75380`）。

### 1. 功能需求 (`FR-01` ~ `FR-04`)

- **`FR-01` Hashtag 格式化與防呆 (`src/social/caption_builder.py`)**
  - 支援 `hashtags: list[str]` 與 `hashtag_placement: "block" | "inline"`（預設 `"block"`：正文後空兩行附掛）。
  - 自動補齊單一 `#` 前綴、去除多餘 `#` 與空白、保留合法 Unicode（中/英/日/韓/數字/`_`）、大小寫無關去重。
  - 合併正文後強制檢查：總 Hashtag 數 **`≤ 30`**、總 Caption 長度 **`≤ 2,200`** 字元；超限拋出 `GuardError`。

- **`FR-02` 內文 `@` 標註提及 (`caption_builder.py` + `src/platforms/instagram.py`)**
  - 支援 `mentions: list[str]`（正規化為 `@handle` 並去重）與 `mention_mode: "typeahead" | "plain"`（預設 `"typeahead"`）。
  - 格式校驗 `^[A-Za-z0-9._]{1,30}$`（禁止連續 `..` 或結尾 `.`）、單篇上限 **`≤ 20`** 個。
  - 在 Meta Lexical 編輯器分段輸入 `@handle`：等待建議選單 `≤ 1.5s`，**僅於找到大小寫無關精確帳號匹配時點擊綁定**；若無精確匹配或逾時，按 `Escape` 關閉浮層並保留純文字（絕不誤點第一位推薦帳號），並回傳 `resolved_mentions` 與 `unresolved_mentions`。

- **`FR-03` IG 雙引擎排程發文 (`src/scheduler/` + `src/platforms/instagram.py`)**
  - **`local_queue`（預設，個人與專業帳號通用）**：
    - 持久化佇列 `~/.local-agent-up/runtime/schedule_queue.json`（權限 `0600` + `fcntl.flock` 排他鎖 + `tmp` + `os.replace` 原子寫入）與背景守護行程 `src/scheduler/worker.py`。
    - 嚴格維持兩階段人工確認：`social_stage_post(..., schedule_at=ISO8601)` 僅建立 `PENDING_APPROVAL` 並回傳預覽與 `confirm_token`；呼叫 `social_publish_staged(confirm_token)` 確認後才轉為 `SCHEDULED`。
    - 到期執行前重新檢查 IG Session（遇未登入或 2FA 轉為 `PAUSED_AUTH_REQUIRED` 停下通知，絕不嘗試繞過），失敗最多重試 `2` 次。
  - **`ig_native`（選配，IG 專業/創作者帳號）**：
    - 於發文 Modal 展開「進階設定 / Advanced settings」➔ 開啟「排程這則貼文 / Schedule this post」➔ 驗證目標時間介於 **`+20 分鐘 ~ +75 天`** ➔ 填入時間後停在「排程 / Schedule」按鈕前截圖並回傳 `confirm_token`。
    - 若個人帳號無原生排程開關，明確回傳 `status="native_schedule_unavailable"` 並引導改用 `local_queue`（絕不誤按立即分享）。

- **`FR-04` 精簡 9 工具 MCP 與全域部署整合 (`src/mcp_social_server.py`)**
  - 擴充 `social_stage_post` 支援 `hashtags`, `mentions`, `mention_mode`, `schedule_at`, `schedule_mode`。
  - 新增第 9 個工具 `social_schedule_manage(action="list" | "cancel" | "status" | "retry", job_id=None)`（總工具數嚴格為 `9` 個，符合 4B 模型預算 `≤ 10`）。
  - 更新 `scripts/install_global.sh`（加入 `start_scheduler.sh`）、`.agents/skills/social-browser/SKILL.md` 與 `README.md`。

### 2. 七大類邊界條件基準 (`EC-01` ~ `EC-14`)

1. **空值/缺失**：`EC-01` 空/純空白 Hashtag 靜默忽略；`EC-02` 無時區 `schedule_at` 自動套用 `default_timezone`（預設 `Asia/Taipei`）。
2. **極大值/溢位**：`EC-03` 合併 Hashtag > 30 拋 `GuardError`；`EC-04` 總長 > 2,200 字元或 `@mentions` > 20 拋 `GuardError`。
3. **非法格式**：`EC-05` 非法 `@handle` 拒絕；`EC-06` 過去時間 / 非法 ISO-8601 / `ig_native` 超出 `+20m ~ +75d` 拒絕。
4. **逾時/斷線**：`EC-07` typeahead 超時 `> 1.5s` 送 `Escape` 保留純文字；`EC-08` 到期 CDP/網路失敗退避重試上限 2 次後標記 `FAILED`。
5. **資料遺失/損毀**：`EC-09` 到期前 `media_inbox` 檔案遺失標記 `FAILED_MEDIA_MISSING`；`EC-10` `schedule_queue.json` 原子寫入，損毀自動備份 `.corrupt.{ts}`。
6. **併發/冪等**：`EC-11` `fcntl.flock` 原子轉態 `SCHEDULED -> RUNNING` 防重複發文；`EC-12` 重複使用 `confirm_token` 或取消已執行任務明確拒絕。
7. **權限/風控**：`EC-13` 到期遇未登入或 2FA 轉 `PAUSED_AUTH_REQUIRED` 嚴禁繞過；`EC-14` 個人帳號誤用 `ig_native` 回傳 `native_schedule_unavailable`。

### 3. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：排程輪詢間隔 ≤ 15s，觸發偏移 ≤ 30s。
- `NFR-02`：MCP 總工具數 `9 ≤ 10`，單工具描述 `≤ 320` 字元。
- `NFR-03`：全專案行覆蓋率 `≥ 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`≥ 90%`、`EC-01`~`EC-14` 對應率 `100%`。
- `NFR-04`：`schedule_queue.json` 權限 `0600`、所有媒體路徑再經 `MediaGuard` 檢查、0 硬編碼密鑰。
- `NFR-05`：既有 `tests/test_guards_and_bridge.py` 7 項測試維持 100% 通過，未傳新參數時完全向後相容。

### 4. 階段 2 平行 Worktree DAG 基準 (`T-201` ~ `T-207`)

- `T-201` (Batch 1, `W3`): `src/social/__init__.py`, `src/social/caption_builder.py` (`depends_on: []`)
- `T-202` (Batch 1, `W3`): `src/scheduler/__init__.py`, `src/scheduler/models.py`, `src/scheduler/store.py` (`depends_on: []`)
- `T-203` (Batch 1, `W3`): `src/config.py`, `config/settings.yaml` (`depends_on: []`)
- `T-204` (Batch 2, `W3`): `src/platforms/base.py`, `src/platforms/instagram.py` (`depends_on: ["T-201", "T-203"]`)
- `T-205` (Batch 2, `W3`): `src/scheduler/worker.py` (`depends_on: ["T-202", "T-203"]`)
- `T-206` (Batch 3, `W3`): `src/mcp_social_server.py`, `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` (`depends_on: ["T-204", "T-205"]`)
- `T-207` (Gate 2, `W4`): `prepare-review --stage 2`（乾淨上下文，0 Critical / 0 Important ➔ `CP-2`）
