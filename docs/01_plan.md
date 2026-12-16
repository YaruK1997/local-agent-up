# 全容器化與 `agy-daemon` 控制面整合 — 技術架構與實作計畫 (`v0.4.0`)

## 1. 模組分層與平行 Worktree DAG (`T-401` ~ `T-407`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-401`** | Batch 1 | `W3_CODER` | `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore` | Multi-stage Non-root Python 3.12 主映像（`USER appuser`）＋ Chromium/Xvfb/x11vnc/noVNC 非 root 密碼強制瀏覽器映像（繁中/日文字型）＋ `.dockerignore` |
| **`T-402`** | Batch 1 | `W3_CODER` | `compose.yml`, `compose.gpu.yml`, `.env.example`, `.gitignore` | `local-agent-net`、`llm`/`social`/`mcp` profiles、`127.0.0.1` 埠綁定、CDP `9222` 僅 `expose`、`shm_size: 2gb`、`mem_limit`、日誌輪替、`./data/` 與 `:ro` 掛載、GPU/Metal 範本、`data/` 入 `.gitignore` |
| **`T-403`** | Batch 1 | `W3_CODER` | `src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`, `config/settings.yaml` | 環境變數覆寫與 `./data/` 路徑解析、主機/URL `GuardError` 校驗、CDP 內網 IPv4 解析與 `agy-daemon up social` / `127.0.0.1:6080` 指引、bridge `0.0.0.0` 監聽與 `/health` `loading` 偵測 |
| **`T-404`** | Batch 2 | `W3_CODER` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | `agy-daemon` (`up`預設`llm` / `down`預設`all` / `restart` / `status` / `logs` / `mcp` stdio)、`0600` 佇列初始化、VNC 密碼檢核；`agy-local` 唯讀 Fail-Fast (`<=0.5s`) 與參數透傳；`start_chrome.sh` 委派 |
| **`T-405`** | Batch 2 | `W3_CODER` | `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` | 輕量全域安裝（`~/.local/bin/{agy-daemon,agy-local}` symlink、`mcp_config.json` 指向 `agy-daemon mcp`）、更新 noVNC 2FA SOP 與 `./data/` 跨機搬遷說明 |
| **`T-406`** | Batch 3 | `W3_CODER` | `docs/06_deployment_guide.md` | 同步容器化部署、Profiles 維運、GPU/Metal 切換、noVNC 2FA 與 `./data/` 搬遷指南 |
| **`T-407`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

## 2. 關鍵安全與相容架構決策

1. **零桌面彈窗與最小權限隔離**：
   - `agy-daemon up` 預設僅啟 `llm`；`agy-local` 預設唯讀 Fail-Fast 不啟動任何容器；`chrome` 僅於顯式執行 `agy-daemon up social` 或 `agy-local --with-social` 時啟動。
   - `compose.yml` 所有宿主機映射埠強制 `127.0.0.1:`，CDP `:9222` 僅 `expose` 於 `local-agent-net`，`noVNC` 僅綁 `127.0.0.1:6080` 且嚴禁無密碼啟動。
2. **避免 `src/config.py` 與 `src/browser/guards.py` 循環匯入**：
   - `guards.py` 頂層匯入 `AppConfig`，故 `config.py` 驗證函式採用函式內延遲匯入 `from src.browser.guards import GuardError`。
3. **無痛向後相容與 9 工具預算**：
   - 環境變數未設定時，`load_config()` 100% 維持既有預設行為；`src/mcp_social_server.py` 維持 `9` 工具（描述 `<= 320` 字）與兩階段 `confirm_token` 安全門鎖。
