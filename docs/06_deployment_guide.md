# 部署與維運指南 (`docs/06_deployment_guide.md` — v0.6.1 專案作用域原生 Apple Silicon Metal)

本文件說明 `local-agent-up` **v0.6.1 專案作用域原生 Apple Silicon Metal 架構**的服務拓樸、專案目錄結構、`./scripts/setup_mac.sh` 初始化與舊版遷移流程、`./scripts/agy-daemon` PID 生命週期與個人 Chrome 隔離驗證、`0600` 權限鎖控與 MCP 權限分級，以及健康檢查與 MCP 交握驗收程序。

---

## 1. 架構與原生 PID 拓樸

`v0.6.1` 將所有執行期環境、設定、媒體收件匣、日誌、截圖、排程佇列與 Chrome Profile 完全收斂於本專案目錄內（零全域安裝寫入）。所有網路端點皆嚴格綁定 `127.0.0.1`，並由 `./scripts/agy-daemon` 透過 PID 檔案與專屬 `--user-data-dir` 精準控管生命週期。

```text
+---------------------------------------------------------------------------------+
| macOS Apple Silicon Host (Project-Scoped, 127.0.0.1 Only)                       |
|                                                                                 |
|  ./scripts/agy-local  ---> 唯讀健康預檢 (<= 0.5s, --max-time 0.4)               |
|       │                    └─ http://127.0.0.1:8090/health                      |
|       ▼                                                                         |
|  agy CLI / --sdk      ---> http://127.0.0.1:8090 (gemini_bridge)                |
|       │                         │                                               |
|       │ stdio                   ▼                                               |
|       ▼                    http://127.0.0.1:8080 (llama-server, Metal -ngl 99)  |
|  ./.agents/mcp_config.json (0600, LOCAL_AGENT_CONFIG=./config/settings.yaml)    |
|   └─ social_browser: ./.venv/bin/python -m src.mcp_social_server                |
|                                 │                                               |
|                                 ▼ 127.0.0.1:9222 (CDP)                          |
|  ./scripts/agy-daemon      +--------------------------------------------------+ |
|   ├─ .runtime/llama.pid    | Dedicated Visible Chrome                         | |
|   ├─ .runtime/bridge.pid   | --user-data-dir=<repo>/chrome-profile            | |
|   ├─ .runtime/chrome.pid   +--------------------------------------------------+ |
|   └─ .runtime/scheduler.pid     ▲ (讀取排程並連 CDP :9222)                      |
|                                 └─ ./.runtime/schedule_queue.json (0600 + flock)|
+---------------------------------------------------------------------------------+
```

### 原生服務清單

| Target 組別 | 服務名稱 | 啟動腳本 / 執行模組 | 綁定端點 | 角色與主要設定 |
| :--- | :--- | :--- | :--- | :--- |
| `llm`（預設） | `llama` | `./scripts/start_llama.sh` | `127.0.0.1:8080` | `llama-server`（Metal `-ngl 99`、`--jinja`、`--mmproj-auto`、`-fa on`、`HF_HOME=~/.cache/huggingface`） |
| `llm`（預設） | `bridge` | `./scripts/start_bridge.sh` | `127.0.0.1:8090` | `./.venv/bin/python -m src.gemini_bridge`（Gemini-to-OpenAI Bridge，含 `<mcp_servers>` 保留與 `ServerName="social_browser"` 正規化） |
| `social` | `chrome` | `./scripts/start_chrome.sh` | `127.0.0.1:9222` | 獨立可見 Google Chrome，強制 `--user-data-dir=<repo>/chrome-profile` |
| `social` | `scheduler` | `./.venv/bin/python -m src.scheduler.worker` | 無對外埠號 | 輪詢 `./.runtime/schedule_queue.json`（`0600` + `fcntl.flock`）並連 CDP `:9222` |
| *隨叫隨起* | `mcp` | `./.venv/bin/python -m src.mcp_social_server` | `stdio` | 由 `agy` CLI 依 `./.agents/mcp_config.json` 直接啟動（10 工具，`<= 10` 預算，單描述 `<= 320` 字元） |

---

## 2. 專案作用域目錄與備份／設定優先序

所有執行期狀態與資料皆置於本專案根目錄（`<repo>/`），`src/config.py` 以 `LOCAL_AGENT_CONFIG`（若設定但檔案不存在會記錄警告並退回）→ `./config/settings.yaml` 為設定優先順序，並支援 `LOCAL_AGENT_DATA_DIR`、`LOCAL_AGENT_RUNTIME_DIR`、`LOCAL_AGENT_MEDIA_INBOX` 與 `CHROME_PROFILE_DIR` 環境變數覆寫。

| 路徑 | 權限 / 用途說明 |
| :--- | :--- |
| `./.venv/` | Python 3.12 專案虛擬環境（由 `uv` 建立並以 editable 模式安裝 `.[dev]`） |
| `./scripts/` | 控制面與啟動腳本：`setup_mac.sh`、`agy-daemon`、`agy-local`、`start_llama.sh`、`start_bridge.sh`、`start_chrome.sh` |
| `./chrome-profile/` | 專用可見 Chrome 的 Cookie 與 Instagram 登入態（與個人日常瀏覽器完全隔離） |
| `./media_inbox/` | 唯一媒體上傳白名單收件匣（待發佈圖影預設須置於此目錄） |
| `./.runtime/` | `agy-daemon` 啟動時設為 `0700`：`{llama,bridge,chrome,scheduler}.pid`、`logs/`、`screenshots/`、`schedule_queue.json`（`0600` + `fcntl.flock`）、`agy-local-settings.json`（`0600`） |
| `./.agents/mcp_config.json` | 專案級 MCP 設定（`0600`），註冊 `social_browser` 直連 `./.venv/bin/python` 並傳入 `LOCAL_AGENT_CONFIG` |
| `./templates/` | 文案範本 SSOT（含 `ig_cosplay_event_caption.yaml` 與 `ig_cosplay_event_post_prompt.md`） |
| `./config/settings.yaml` | 專案主設定檔（預設全部採用相對路徑 `./chrome-profile`、`./media_inbox`、`./.runtime/*`） |
| `./config/events_calendar.yaml` | 2026 場次日曆（FF / PF / CCF / CWT 等 21 筆場次） |

### 備份／升級與 `v0.6.0` 安全遷移

`./scripts/agy-daemon down` 與重跑 `./scripts/setup_mac.sh` 皆保證 **非破壞性保留** `./chrome-profile/`、`./.runtime/schedule_queue.json` 與既有設定檔的自訂欄位（僅覆寫 `permissions.allow`/`ask` 與 `mcpServers.social_browser`）。

```bash
# 備份（建議先停止服務確保佇列與 Chrome Profile 寫盤完整）
./scripts/agy-daemon down
tar -czf ./local-agent-up-backup-$(date +%Y%m%d).tar.gz \
  chrome-profile media_inbox .runtime/schedule_queue.json config/settings.yaml .agents/mcp_config.json

# 更新程式碼後重新同步專案設定
git pull
./scripts/setup_mac.sh
```

> 模型快取獨立存放於 `~/.cache/huggingface/`（由 `HF_HOME` 控制），重建 `.venv` 時不需重複下載 GGUF 權重。

#### Legacy / 遷移說明（`v0.6.0` 全域安裝 → `v0.6.1` 專案作用域）

`scripts/install_global.sh` 自 `v0.6.1` 起已棄用（僅作為轉呼叫 `./scripts/setup_mac.sh "$@"` 的相容包裝腳本）。若你是既有 `v0.6.0` 使用者，請以**安全手動步驟**遷移：

```bash
# 1. 先停用背景服務
./scripts/agy-daemon down

# 2. （選用）手動複製既有 Chrome Profile 到專案目錄，避免重新登入 Instagram
cp -a ~/.local-agent-up/chrome-profile/. ./chrome-profile/

# 3. 執行專案初始化並清理舊版全域 symlink
./scripts/setup_mac.sh --cleanup-global
```

- `--cleanup-global` **只會移除** `LOCAL_BIN_DIR`（預設 `~/.local/bin`）內指向本 repo 或 `~/.local-agent-up` 的 `agy-daemon`、`agy-local`、`llama-local` 舊符號連結。
- **絕不刪除** `~/.local-agent-up/chrome-profile`、`schedule_queue.json` 或 `~/.cache/huggingface` 模型快取。

---

## 3. 專案初始化細節 (`./scripts/setup_mac.sh`)

執行前請確認已安裝 `llama.cpp`（`brew install llama.cpp`）、`uv`、Python 3.12、Google Chrome 與 `agy` CLI：

```bash
./scripts/setup_mac.sh [--skip-venv] [--cleanup-global]
```

腳本依序執行 4 個階段（對 `~/.local-agent-up/`、`~/.local/bin/`、`~/.gemini/` **零寫入**；僅 `--cleanup-global` 會移除指向本專案或舊家目錄的符號連結）：
1. **`[1/4]` 建立專案目錄與初始化佇列**：建立 `./.runtime/{logs,screenshots}`、`./chrome-profile`、`./media_inbox`、`./.agents`；若 `./.runtime/schedule_queue.json` 不存在則初始化為 `{"jobs": []}` 並強制 `chmod 600`。
2. **`[2/4]` 建置 Python 3.12 `.venv`**：使用 `uv venv --python 3.12 ./.venv` 與 `uv pip install --python ./.venv/bin/python -e ".[dev]"`（若已有 `.venv` 則直接重用；帶 `--skip-venv` 則跳過 `uv` 檢查與安裝）。
3. **`[3/4]` 寫入 `0600` 專案執行設定與 MCP 設定**：
   - 原子寫入（暫存檔 + `chmod 0600` + `os.replace`）`./.runtime/agy-local-settings.json`，寫入精確的 `5 allow` / `5 ask` 權限清單。
   - 原子寫入 `./.agents/mcp_config.json`（保留既有其他 `mcpServers`），將 `social_browser` 設為直連：
     - `command`: `<repo_root>/.venv/bin/python`
     - `args`: `["-m", "src.mcp_social_server"]`
     - `cwd`: `<repo_root>`
     - `env`: `{"LOCAL_AGENT_CONFIG": "<repo_root>/config/settings.yaml"}`
4. **`[4/4]` 選用舊版 symlink 清理（`--cleanup-global`）**：僅解除 `LOCAL_BIN_DIR`（預設 `~/.local/bin`）中指向本 repo 或 `LEGACY_GLOBAL_HOME`（預設 `~/.local-agent-up`）的 `agy-daemon`、`agy-local`、`llama-local` 符號連結，並印出保留路徑與遷移提示。

---

## 4. `./scripts/agy-daemon` PID 生命週期與個人 Chrome 隔離驗證

### 常用控制面指令

```bash
./scripts/agy-daemon up [target]       # 背景啟動 (預設 llm: llama+bridge；可選 social | all | 單一服務)
./scripts/agy-daemon down [target]     # 優雅停止 PID (預設 all；SIGTERM 等待 DAEMON_STOP_TIMEOUT=5s 後 SIGKILL)
./scripts/agy-daemon restart [target]  # 先 down 再 up (預設 llm)
./scripts/agy-daemon status            # 檢視 4 服務 RUNNING/STOPPED、PID、HTTP 狀態與 schedule_queue.json 權限
./scripts/agy-daemon logs [service]    # 查看日誌 (llama | bridge | chrome | scheduler | all；預設 bridge)
./scripts/agy-daemon mcp               # 直連執行 10 工具 stdio MCP server
```

### 日誌、PID 與截圖路徑

| 項目 | 路徑 |
| :--- | :--- |
| PID 檔 | `./.runtime/{llama,bridge,chrome,scheduler}.pid` |
| 服務日誌 | `./.runtime/logs/{llama,bridge,chrome,scheduler}.log` |
| 發文預覽截圖 | `./.runtime/screenshots/` |
| 排程佇列 | `./.runtime/schedule_queue.json`（POSIX `0600` + `fcntl.flock` + 原子寫入） |
| `agy` 設定檔 | `./.runtime/agy-local-settings.json`（POSIX `0600`） |
| 專案 MCP 設定 | `./.agents/mcp_config.json`（POSIX `0600`） |

### 個人 Chrome 隔離機制與驗證步驟

`scripts/start_chrome.sh` 與 `scripts/agy-daemon` 透過 `is_chrome_pid_ours` 嚴格比對 `ps -ww -p <pid> -o command=` 是否包含 `--user-data-dir=<repo>/chrome-profile`：
- **啟動隔離**：若已有個人 Chrome 開啟中，專用 Chrome 仍會以獨立 `--user-data-dir` 與 `--remote-debugging-port=9222` 啟動。
- **關閉隔離**：`./scripts/agy-daemon down` / `down social` / `down chrome` 只會停止命令列明確帶有專用 `chrome-profile` 路徑的 PID；若 PID 檔指向非專用行程，將印出警告並跳過 `kill`。

**現場驗證指令**：

```bash
# 1. 記下個人 Chrome 主程式 PID（不帶專案 chrome-profile）
pgrep -fl "Google Chrome" | grep -v "chrome-profile"

# 2. 啟動並關閉專用 Chrome
./scripts/agy-daemon up social
./scripts/agy-daemon status
./scripts/agy-daemon down social

# 3. 再次檢查個人 Chrome PID 仍然存活未受影響
pgrep -fl "Google Chrome" | grep -v "chrome-profile"
```

---

## 5. 安全護欄、MCP 權限分級與可見本機 Chrome 2FA 接手

- **權限最小化與鎖控**：
  - `./.runtime/` 由 `agy-daemon` 設為 `0700`。
  - `./.agents/mcp_config.json`、`./.runtime/agy-local-settings.json` 與 `./.runtime/schedule_queue.json` 皆強制 `0600` 權限；佇列讀寫全程使用 `fcntl.flock` 互斥鎖與暫存檔原子替換（`os.replace`）。
- **10 工具 MCP 預算與 `5 allow` / `5 ask` 權限分級**：
  - `permissions.allow`（5 項唯讀工具）：
    - `mcp(social_browser/social_read)`
    - `mcp(social_browser/social_inspect_media)`
    - `mcp(social_browser/browser_open)`
    - `mcp(social_browser/browser_snapshot)`
    - `mcp(social_browser/browser_screenshot)`
  - `permissions.ask`（5 項寫入／外部動作工具）：
    - `mcp(social_browser/browser_act)`
    - `mcp(social_browser/browser_upload)`
    - `mcp(social_browser/social_stage_post)`
    - `mcp(social_browser/social_publish_staged)`
    - `mcp(social_browser/social_schedule_manage)`
- **`gemini_bridge.py` `<mcp_servers>` 保留與 `ServerName` 護欄**：
  - `extract_system_text` 在 `slim_system_prompt` 截斷長系統提示時，會完整保留 `<mcp_servers>...</mcp_servers>` 區塊並附加 `ServerName="social_browser"` 提示。
  - `normalize_mcp_tool_args` 在同步與串流回應中，會對全部 10 個已知 `social_browser` 工具之 `call_mcp_tool` 呼叫強制補齊 `ServerName="social_browser"`。
  - Agent 呼叫 `call_mcp_tool` 時仍必須主動指定 `ServerName="social_browser"`。
- **兩階段確認鎖與可見本機 Chrome 2FA 人工接手**：
  - 發文與排程入列一律先由 `social_stage_post` 執行範本／場次／EXIF／`@帳號` 預檢並產生預覽截圖與單次 `confirm_token`，經人類核可後才由 `social_publish_staged(confirm_token)` 執行。
  - 當 `social_read(target="session")` 回報 `login_required` 或 `human_verification_required`，或排程任務轉為 `PAUSED_AUTH_REQUIRED` 時，Agent 必須立即暫停，由人類切換至專用可見 Chrome 視窗（`./chrome-profile/`）完成登入、2FA 或 CAPTCHA。
  - 驗證完成後，若為暫停的排程任務，請呼叫 `social_schedule_manage(action="retry", job_id="...")` 恢復為 `SCHEDULED`。

---

## 6. Stage 5 原生健康檢查與 MCP 探測驗收程序

部署完成後，可依下列步驟執行完整驗收（對應原生環境 NFR 與 AC 檢查）：

### (1) 連續 3 次 HTTP `200 OK` Healthcheck

```bash
./scripts/agy-daemon up all

for i in 1 2 3; do
  echo "=== Healthcheck #$i ==="
  curl -sf http://127.0.0.1:8080/health && echo ""
  curl -sf http://127.0.0.1:8090/health && echo ""
  curl -sf http://127.0.0.1:9222/json/version | head -n 5
done
```

預期：`:8080/health` 與 `:8090/health` 連續 3 次皆回傳 HTTP `200 OK`（且 `bridge` 回應內 `llama_server` 為 `ok`），`:9222/json/version` 回傳專用 Chrome 資訊。

### (2) 連續 3 次專案 `.venv` 10 工具 MCP stdio 交握與 `social_inspect_media` 離線探測

```bash
for i in 1 2 3; do
  echo "=== MCP Probe #$i ==="
  LOCAL_AGENT_CONFIG="./config/settings.yaml" \
    ./.venv/bin/python - <<'PY'
import json, subprocess

proc = subprocess.Popen(
    ["./.venv/bin/python", "-m", "src.mcp_social_server"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
)
msgs = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "probe", "version": "1.0"}
    }},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
]
out, err = proc.communicate("\n".join(json.dumps(m) for m in msgs) + "\n", timeout=10)
lines = [json.loads(line) for line in out.strip().splitlines() if line.strip()]
tools = lines[-1]["result"]["tools"]
names = {t["name"] for t in tools}
max_desc = max(len(t.get("description", "")) for t in tools)
print(f"tools={len(tools)}, max_desc_len={max_desc}")
assert len(tools) == 10, f"Expected 10 tools, got {len(tools)}"
assert "social_inspect_media" in names, "Missing social_inspect_media tool"
assert max_desc <= 320, f"Tool description exceeds 320 chars: {max_desc}"
PY
done

# 離線驗證 social_inspect_media（不啟動 Chrome，確認 EXIF + GPS 脫敏與多批次探勘正常）
LOCAL_AGENT_CONFIG="./config/settings.yaml" \
  ./.venv/bin/python - <<'PY'
import asyncio, json
from src.mcp_social_server import social_inspect_media

res = json.loads(asyncio.run(social_inspect_media(path=None, include_camera_exif=True)))
assert res["status"] == "ok", res
print(f"social_inspect_media ok: mode={res['mode']}, batches={len(res.get('batches', []))}")
PY
```

### (3) 權限與 `./scripts/agy-local` Fail-Fast 檢查

```bash
# 確認關鍵檔案權限皆為 0600
stat -f '%Lp %N' \
  ./.agents/mcp_config.json \
  ./.runtime/agy-local-settings.json \
  ./.runtime/schedule_queue.json

# 確認 daemon 狀態與 CLI 說明
./scripts/agy-daemon status
./scripts/agy-local --help-local
```

---

## 7. `v0.7.0` 本機審閱 Web UI（`127.0.0.1:8095`）與 SHA-256 防重發維運

### 啟動、狀態檢視與關閉

預設 `./scripts/agy-daemon up` / `up llm` 維持僅啟動 `llama + bridge`（零 Chrome、零 UI）；審閱面板採按需啟動：

```bash
# 按需啟動本機審閱 Web UI（僅允許 loopback: 127.0.0.1 / localhost / ::1）
./scripts/agy-daemon up ui

# 檢查 ui RUNNING/STOPPED、:8095/health 與 .runtime/ui.token (0600) 權限
./scripts/agy-daemon status
./scripts/agy-daemon logs ui -n 50

# 僅關閉 UI（同時移除 .runtime/ui.token）或一併關閉所有服務
./scripts/agy-daemon down ui
./scripts/agy-daemon down
```

### 組態覆寫、資安驗證與防重發帳本

| 項目 | 預設值 / 路徑 | 說明 |
| :--- | :--- | :--- |
| `UI_HOST` / `UI_PORT` | `127.0.0.1` / `8095` | 覆寫 `config/settings.yaml` 的 `ui.host` / `ui.port`；非 loopback（如 `0.0.0.0`）一律被 `src/config.py` 與 `agy-daemon` 拒絕 |
| Token 驗證檔 | `./.runtime/ui.token`（`0600`） | 啟動時產生，關閉時由 `agy-daemon down ui` / `down` 自動刪除；`/api/*` 強制 `X-UI-Token` 與 `Host`/`Origin` CSRF 檢核 |
| UI PID / Log | `./.runtime/ui.pid`、`./.runtime/logs/ui.log` | 由 `agy-daemon` 控管生命週期，支援冪等 `up ui` / `down ui` |
| 防重發帳本 | `./.runtime/publish_history.json`（`0600`） | 以 `fcntl.flock` 原子記錄已發／`ig_native` 排程批次 SHA-256 集合指紋（絕不異動 `./media_inbox/` 原檔）；支援 `LOCAL_AGENT_RUNTIME_DIR` / `LOCAL_AGENT_DATA_DIR` 覆寫 |

### 回滾與殘留清理

若 UI 啟動失敗或須強制重置殘留狀態：

```bash
./scripts/agy-daemon down ui
rm -f ./.runtime/ui.pid ./.runtime/ui.token
# 如需檢視或備份防重發帳本（請勿刪除除非確定要清除防重發紀錄）
stat -f '%Lp %N' ./.runtime/publish_history.json
```

---

## 8. 常見故障排除

| 現象 / 錯誤訊息 | 可能原因 | 處置方式 |
| :--- | :--- | :--- |
| `ERROR: 'uv' is required to create .../.venv` | 系統未安裝 `uv` | 安裝 `uv` 後重跑 `./scripts/setup_mac.sh`，或若 `.venv` 已存在可加 `--skip-venv` |
| `llama-server` 啟動逾時或 `HTTP 503 LOADING` | 首次從 HuggingFace 下載 `gemma-4-E4B-it-GGUF:Q8_0` 或載入 Metal 記憶體中 | 執行 `./scripts/agy-daemon logs llama -f` 觀察進度；必要時可調高 `LLAMA_START_TIMEOUT`（預設 `90` 秒） |
| `start_chrome.sh` 找不到 Chrome 執行檔 | Chrome 安裝路徑非預設 `/Applications/Google Chrome.app/...` | 匯出 `CHROME_BIN=/path/to/Chrome` 或於 `./config/settings.yaml` 調整 `chrome_executable` |
| `./scripts/agy-local` 立即退出報錯 `Local bridge is unreachable` | `bridge` 未啟動（採 `<= 0.5s` 唯讀 Fail-Fast 設計） | 執行 `./scripts/agy-daemon up` 或改以 `./scripts/agy-local --with-llm` 自動拉起服務 |
| `schedule_queue.json` 權限非 `0600` | 手動複製或編輯導致權限變更 | 執行 `chmod 600 ./.runtime/schedule_queue.json`（或執行 `./scripts/agy-daemon status` 檢查） |
| `mcp_social_server` 啟動失敗、`ServerName` 錯誤或工具數不符 | `.venv` / `.agents/mcp_config.json` 過舊，或未指定 `ServerName="social_browser"` | 重跑 `./scripts/setup_mac.sh` 同步直連設定，並確認 `call_mcp_tool` 帶入 `ServerName="social_browser"` |
| `Media path ... is outside allowed media_inbox` | 圖影未放在專案白名單目錄 | 將檔案複製到 `./media_inbox/` 後只傳入檔名（例如 `photo.jpg`） |
