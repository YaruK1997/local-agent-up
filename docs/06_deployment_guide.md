# 部署與維運指南 (`docs/06_deployment_guide.md` — v0.6.0 本機原生 Apple Silicon Metal)

本文件說明 `local-agent-up` **v0.6.0 本機原生 Apple Silicon Metal 架構**的服務拓樸、統一全域家目錄 `~/.local-agent-up/`、`./scripts/install_global.sh` 安裝與升級流程、`agy-daemon` PID 生命週期與個人 Chrome 隔離驗證、檔案權限鎖控，以及健康檢查與 MCP 交握驗收程序。

---

## 1. 架構與原生 PID 拓樸

`v0.5.0` 起移除了容器中介層，`v0.6.0` 延續讓推論、Bridge、專用可見 Chrome 與排程 Worker 直接運行於 macOS Apple Silicon 原生環境，所有網路端點皆嚴格綁定 `127.0.0.1`，並由 `agy-daemon` 透過 PID 檔案與專屬 `--user-data-dir` 精準控管生命週期。

```text
+---------------------------------------------------------------------------------+
| macOS Apple Silicon Host (127.0.0.1 Only)                                       |
|                                                                                 |
|  ~/.local/bin/agy-local  ---> 唯讀健康預檢 (<= 0.5s, --max-time 0.4)            |
|       │                       └─ http://127.0.0.1:8090/health                   |
|       ▼                                                                         |
|  agy CLI / --sdk         ---> http://127.0.0.1:8090 (gemini_bridge)             |
|       │                            │                                            |
|       │ stdio                      ▼                                            |
|       ▼                       http://127.0.0.1:8080 (llama-server, Metal -ngl99)|
|  ~/.gemini/config/mcp_config.json (0600)                                        |
|   └─ social_browser: ~/.local-agent-up/venv/bin/python -m src.mcp_social_server |
|                                    │                                            |
|                                    ▼ 127.0.0.1:9222 (CDP)                       |
|  ~/.local/bin/agy-daemon      +-----------------------------------------------+ |
|   ├─ runtime/llama.pid        | Dedicated Visible Chrome                      | |
|   ├─ runtime/bridge.pid       | --user-data-dir=~/.local-agent-up/chrome-profile|
|   ├─ runtime/chrome.pid       +-----------------------------------------------+ |
|   └─ runtime/scheduler.pid         ▲ (讀取排程並連 CDP :9222)                   |
|                                    └─ ~/.local-agent-up/runtime/schedule_queue.json (0600 + flock)
+---------------------------------------------------------------------------------+
```

### 原生服務清單

| Target 組別 | 服務名稱 | 啟動腳本 / 執行模組 | 綁定端點 | 角色與主要設定 |
| :--- | :--- | :--- | :--- | :--- |
| `llm`（預設） | `llama` | `~/.local-agent-up/bin/start_llama.sh` | `127.0.0.1:8080` | `llama-server`（Metal `-ngl 99`、`--jinja`、`--mmproj-auto`、`-fa on`、`HF_HOME=~/.cache/huggingface`） |
| `llm`（預設） | `bridge` | `~/.local-agent-up/bin/start_bridge.sh` | `127.0.0.1:8090` | `~/.local-agent-up/venv/bin/python -m src.gemini_bridge`（Gemini-to-OpenAI Bridge） |
| `social` | `chrome` | `~/.local-agent-up/bin/start_chrome.sh` | `127.0.0.1:9222` | 獨立可見 Google Chrome，強制 `--user-data-dir=~/.local-agent-up/chrome-profile` |
| `social` | `scheduler` | `~/.local-agent-up/bin/start_scheduler.sh` | 無對外埠號 | `~/.local-agent-up/venv/bin/python -m src.scheduler.worker`，輪詢 `schedule_queue.json` 並連 `:9222` |
| *隨叫隨起* | `mcp` | `~/.local-agent-up/venv/bin/python -m src.mcp_social_server` | `stdio` | 由 `agy` CLI 依 `~/.gemini/config/mcp_config.json` 直接啟動（10 工具，`<= 10` 預算，單描述 `<= 320` 字元） |

---

## 2. 統一全域家目錄 (`~/.local-agent-up/`) 與備份／升級

所有執行期程式碼環境、設定、媒體收件匣、日誌、截圖、排程佇列與 Chrome 登入態皆統一置於 `$LOCAL_AGENT_HOME`（預設 `~/.local-agent-up/`）：

| 路徑 | 權限 / 用途說明 |
| :--- | :--- |
| `~/.local-agent-up/venv/` | Python 3.12 non-editable 獨立虛擬環境（從專案打包安裝 `src` 與相依套件） |
| `~/.local-agent-up/bin/` | 原生啟動腳本：`start_llama.sh`、`start_bridge.sh`、`start_chrome.sh`、`start_scheduler.sh` |
| `~/.local-agent-up/chrome-profile/` | 專用可見 Chrome 的 Cookie 與 Instagram 登入態（與個人日常瀏覽器完全隔離） |
| `~/.local-agent-up/media_inbox/` | 媒體上傳白名單收件匣（待發佈圖影預設須置於此目錄） |
| `~/.local-agent-up/runtime/` | 執行期狀態：`{llama,bridge,chrome,scheduler}.pid`、`logs/`、`screenshots/`、`schedule_queue.json`（強制 `0600` + `fcntl.flock`） |
| `~/.local-agent-up/templates/` | 同步自專案 `./templates/*.yaml` 之文案範本（含 `ig_cosplay_event_caption.yaml`） |
| `~/.local-agent-up/config/events_calendar.yaml` | 2026 場次日曆（FF / PF / CCF / CWT 等 21 筆場次） |
| `~/.local-agent-up/config.yaml` | 全域執行設定檔（首次安裝由 `config/settings.yaml` 渲染路徑產生，升級時保留） |
| `~/.local-agent-up/agy-local-settings.json` | `agy-local` 傳給 `agy --settings` 的模型與 MCP 權限設定 |

### 升級與備份／還原流程

`agy-daemon down` 與重跑 `./scripts/install_global.sh` 皆保證 **100% 非破壞性保留** `~/.local-agent-up/chrome-profile/`、`~/.local-agent-up/runtime/schedule_queue.json` 與既有 `~/.local-agent-up/config.yaml`（除非明確傳入 `--force`）。

```bash
# 備份（建議先停止服務確保佇列與 Chrome Profile 寫盤完整）
agy-daemon down
tar -czf ~/local-agent-up-backup-$(date +%Y%m%d).tar.gz \
  -C "$HOME" .local-agent-up .gemini/config/mcp_config.json

# 還原或升級至新版程式碼
git pull
./scripts/install_global.sh
# 若需強制覆寫 config.yaml 為新版預設值：
# ./scripts/install_global.sh --force
```

> 模型快取獨立存放於 `~/.cache/huggingface/`（由 `HF_HOME` 控制），重新安裝或升級 `venv` 時不需重複下載 GGUF 權重。

---

## 3. 全域安裝細節 (`./scripts/install_global.sh`)

執行安裝前請確認已安裝 `llama.cpp`（`brew install llama.cpp`）、Python 3.12、Google Chrome 與 `agy` CLI：

```bash
./scripts/install_global.sh
```

腳本依序執行 6 個階段：
1. **建立目錄與初始化佇列**：建立 `~/.local-agent-up/{bin,config,templates,media_inbox,chrome-profile,runtime/logs,runtime/screenshots}`、`~/.local/bin` 與 `~/.gemini/{config,skills}`；若 `schedule_queue.json` 不存在則初始化為 `{"version":1,"jobs":[]}` 並強制 `chmod 600`。
2. **安裝 Python 3.12 non-editable venv**：於 `~/.local-agent-up/venv` 建立虛擬環境並執行 `pip install <repo_root>`（支援 `SKIP_VENV_INSTALL=1` 跳過重裝）。
3. **同步範本與設定**：複製 `templates/*.yaml` 與 `config/events_calendar.yaml`；若 `config.yaml` 尚未存在（或帶 `--force`）則將 `profile_dir`、`media_inbox_dir`、`screenshots_dir`、`queue_file`、`pid_file`、`templates_dir`、`events_calendar_path` 寫入絕對路徑，並產出 `agy-local-settings.json`。
4. **安裝原生啟動腳本**：寫入 `~/.local-agent-up/bin/{start_llama.sh,start_bridge.sh,start_chrome.sh,start_scheduler.sh}` 並設為可執行。
5. **建立全域 CLI Symlink**：建立 `~/.local/bin/agy-daemon`、`~/.local/bin/agy-local` 與 `~/.local/bin/llama-local`。
6. **設定 `mcp_config.json`（`0600`）與同步 `SKILL.md`**：
   - 安全合併更新 `~/.gemini/config/mcp_config.json`（保留既有的其他 `mcpServers`），將 `social_browser` 設為直連：
     - `command`: `~/.local-agent-up/venv/bin/python`
     - `args`: `["-m", "src.mcp_social_server"]`
     - `env`: `{"LOCAL_AGENT_CONFIG": "~/.local-agent-up/config.yaml"}`
   - 透過暫存檔 + `os.chmod(..., 0o600)` + `os.replace` 原子寫入，確保 `mcp_config.json` 權限為 `0600`。
   - 同步 `.agents/skills/social-browser/SKILL.md` 至 `~/.gemini/skills/social-browser/SKILL.md` 與 `~/.gemini/config/skills/social-browser/SKILL.md`。

---

## 4. `agy-daemon` PID 生命週期與個人 Chrome 隔離驗證

### 常用控制面指令

```bash
agy-daemon up [target]       # 背景啟動 (預設 llm: llama+bridge；可選 social | all | 單一服務)
agy-daemon down [target]     # 優雅停止 PID (預設 all；SIGTERM 等待 DAEMON_STOP_TIMEOUT=5s 後 SIGKILL)
agy-daemon restart [target]  # 先 down 再 up (預設 llm)
agy-daemon status            # 檢視 4 服務 RUNNING/STOPPED、PID、HTTP 狀態與 schedule_queue.json 權限
agy-daemon logs [service]    # 查看日誌 (llama | bridge | chrome | scheduler | all；預設 bridge)
agy-daemon mcp               # 直連執行 10 工具 stdio MCP server
```

### 日誌、PID 與截圖路徑

| 項目 | 路徑 |
| :--- | :--- |
| PID 檔 | `~/.local-agent-up/runtime/{llama,bridge,chrome,scheduler}.pid` |
| 服務日誌 | `~/.local-agent-up/runtime/logs/{llama,bridge,chrome,scheduler}.log` |
| 發文預覽截圖 | `~/.local-agent-up/runtime/screenshots/` |
| 排程佇列 | `~/.local-agent-up/runtime/schedule_queue.json`（POSIX `0600` + `fcntl.flock` + 原子寫入） |

### 個人 Chrome 隔離機制與驗證步驟

`scripts/start_chrome.sh` 與 `scripts/agy-daemon` 透過 `is_chrome_pid_ours` 嚴格比對 `ps -p <pid> -o command=` 是否包含 `--user-data-dir=~/.local-agent-up/chrome-profile`：
- **啟動隔離**：若已有個人 Chrome 開啟中，專用 Chrome 仍會以獨立 `--user-data-dir` 與 `--remote-debugging-port=9222` 啟動。
- **關閉隔離**：`agy-daemon down` / `agy-daemon down social` / `agy-daemon down chrome` 只會停止命令列帶有專用 `chrome-profile` 路徑的 PID；若 PID 檔指向非專用行程，將印出警告並跳過 `kill`。

**現場驗證指令**：

```bash
# 1. 記下個人 Chrome 主程式 PID（不帶 ~/.local-agent-up/chrome-profile）
pgrep -fl "Google Chrome" | grep -v "chrome-profile"

# 2. 啟動並關閉專用 Chrome
agy-daemon up social
agy-daemon status
agy-daemon down social

# 3. 再次檢查個人 Chrome PID 仍然存活未受影響
pgrep -fl "Google Chrome" | grep -v "chrome-profile"
```

---

## 5. 安全護欄與可見本機 Chrome 2FA 接手

- **權限最小化與鎖控**：
  - `~/.gemini/config/mcp_config.json` 強制 `0600` 權限。
  - `~/.local-agent-up/runtime/schedule_queue.json` 強制 `0600` 權限，所有讀寫皆使用 `fcntl.flock` 互斥鎖與暫存檔原子替換（`os.replace`）。
- **10 工具 MCP 與兩階段確認鎖**：
  - `src.mcp_social_server` 僅暴露 10 個工具（`browser_open`、`browser_snapshot`、`browser_act`、`browser_upload`、`browser_screenshot`、`social_inspect_media`、`social_read`、`social_stage_post`、`social_publish_staged`、`social_schedule_manage`），嚴守 `<= 10` 預算且單工具描述皆 `<= 320` 字元。
  - 發文與排程入列一律先由 `social_stage_post` 執行範本／場次／EXIF／`@帳號` 預檢並產生預覽截圖與單次 `confirm_token`，經人類核可後才由 `social_publish_staged(confirm_token)` 執行。
- **可見本機 Chrome 2FA 人工接手**：
  - 當 `social_read(target="session")` 回報 `login_required` 或 `human_verification_required`，或排程任務轉為 `PAUSED_AUTH_REQUIRED` 時，Agent 必須立即暫停，由人類直接切換至桌面上的專用可見 Chrome 視窗完成登入、2FA 或 CAPTCHA。
  - 驗證完成後，若為暫停的排程任務，請呼叫 `social_schedule_manage(action="retry", job_id="...")` 恢復為 `SCHEDULED`。

---

## 6. Stage 5 原生健康檢查與 MCP 探測驗收程序

部署完成後，可依下列步驟執行完整驗收（對應原生環境 NFR 與 AC 檢查）：

### (1) 連續 3 次 HTTP `200 OK` Healthcheck

```bash
agy-daemon up all

for i in 1 2 3; do
  echo "=== Healthcheck #$i ==="
  curl -sf http://127.0.0.1:8080/health && echo ""
  curl -sf http://127.0.0.1:8090/health && echo ""
  curl -sf http://127.0.0.1:9222/json/version | head -n 5
done
```

預期：`:8080/health` 與 `:8090/health` 連續 3 次皆回傳 HTTP `200 OK`（且 `bridge` 回應內 `llama_server` 為 `ok`），`:9222/json/version` 回傳專用 Chrome 資訊。

### (2) 連續 3 次本機 venv 10 工具 MCP stdio 交握與 `social_inspect_media` 離線 EXIF 探測

```bash
for i in 1 2 3; do
  echo "=== MCP Probe #$i ==="
  LOCAL_AGENT_CONFIG="$HOME/.local-agent-up/config.yaml" \
    "$HOME/.local-agent-up/venv/bin/python" - <<'PY'
import json, subprocess, os

proc = subprocess.Popen(
    [os.path.expanduser("~/.local-agent-up/venv/bin/python"), "-m", "src.mcp_social_server"],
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
LOCAL_AGENT_CONFIG="$HOME/.local-agent-up/config.yaml" \
  "$HOME/.local-agent-up/venv/bin/python" - <<'PY'
import asyncio, json
from src.mcp_social_server import social_inspect_media

res = json.loads(asyncio.run(social_inspect_media(path=None, include_camera_exif=True)))
assert res["status"] == "ok", res
print(f"social_inspect_media ok: mode={res['mode']}, batches={len(res.get('batches', []))}")
PY
```

### (3) 權限與 `agy-local` Fail-Fast 檢查

```bash
# 確認關鍵檔案權限皆為 0600
stat -f '%Lp %N' "$HOME/.gemini/config/mcp_config.json" "$HOME/.local-agent-up/runtime/schedule_queue.json"

# 確認 agy-daemon status 與 agy-local --help-local
agy-daemon status
agy-local --help-local
```

---

## 7. 常見故障排除

| 現象 / 錯誤訊息 | 可能原因 | 處置方式 |
| :--- | :--- | :--- |
| `llama-server` 啟動逾時或 `HTTP 503 LOADING` | 首次從 HuggingFace 下載 `gemma-4-E4B-it-GGUF:Q8_0` 或載入 Metal 記憶體中 | 執行 `agy-daemon logs llama -f` 觀察下載／載入進度；必要時可調高 `LLAMA_START_TIMEOUT`（預設 `90` 秒） |
| `start_chrome.sh` 找不到 Chrome 執行檔 | Chrome 安裝路徑非預設 `/Applications/Google Chrome.app/...` | 匯出 `CHROME_BIN=/path/to/Chrome` 或於 `~/.local-agent-up/config.yaml` 調整 `chrome_executable` |
| `agy-local` 立即退出報錯 `Local bridge is unreachable` | `bridge` 未啟動（`agy-local` 採 `<= 0.5s` 唯讀 Fail-Fast 設計） | 執行 `agy-daemon up` 或改以 `agy-local --with-llm` 自動拉起服務 |
| `schedule_queue.json` 權限非 `0600` | 手動複製或編輯導致權限變更 | 執行 `chmod 600 ~/.local-agent-up/runtime/schedule_queue.json`（或執行 `agy-daemon status` 自動修復） |
| `mcp_social_server` 啟動失敗或工具數不符 | 全域 `venv` 過舊或設定檔指向錯誤 | 重新執行 `./scripts/install_global.sh` 更新 `~/.local-agent-up/venv` 與 `mcp_config.json` |
