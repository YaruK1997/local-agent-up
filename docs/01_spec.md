# 取消全域安裝收斂專案邊界、`gemini_bridge` MCP ServerName 防呆與 `social_inspect_media` 權限白名單修復規格 (`v0.6.1`)

## 1. 功能需求

### FR-01: 取消全域安裝並收斂為專案初始化腳本 (`scripts/setup_mac.sh`, `scripts/install_global.sh`)
- `scripts/setup_mac.sh` 為唯一專案初始化腳本，支援 `--skip-venv`、`--cleanup-global`、`-h|--help`（未定義參數輸出 Usage 並以結束碼 `2` 退出）：
  - 未傳 `--skip-venv`：若 `.venv/` 已存在則重用，否則檢查 `uv`（缺失時以非零結束碼退出）並執行 `uv venv --python 3.12 .venv` 與 `uv pip install --python .venv/bin/python -e ".[dev]"`。
  - 傳入 `--skip-venv`：完整跳過 `uv` 與 `.venv/` 檢查建立（離線沙盒可完成目錄與設定初始化，外部工具檢查不中斷退出）。
  - 建立 `.runtime/logs/`、`.runtime/screenshots/`、`chrome-profile/`、`media_inbox/`、`.agents/`。
  - `.runtime/schedule_queue.json`、`.agents/mcp_config.json`、`.runtime/agy-local-settings.json` 不存在時建立；已存在時保留內容不覆寫（即使原權限為 `0644` 亦一律收緊為 `0600`）：
    - `.runtime/schedule_queue.json` 預設內容：`{"version":1,"jobs":[]}\n`。
    - `.agents/mcp_config.json` 註冊 `mcpServers.social_browser`：`command="<REPO_ROOT>/.venv/bin/python"`、`args=["-m", "src.mcp_social_server"]`、`cwd="<REPO_ROOT>"`、`env={"LOCAL_AGENT_CONFIG": "<REPO_ROOT>/config/settings.yaml"}`。
    - `.runtime/agy-local-settings.json` 之 `permissions.allow` 精確收錄 `5` 個唯讀工具：`mcp(social_browser/social_read)`、`mcp(social_browser/social_inspect_media)`、`mcp(social_browser/browser_open)`、`mcp(social_browser/browser_snapshot)`、`mcp(social_browser/browser_screenshot)`；`permissions.ask` 精確收錄 `5` 個寫入／動作工具：`mcp(social_browser/browser_act)`、`mcp(social_browser/browser_upload)`、`mcp(social_browser/social_stage_post)`、`mcp(social_browser/social_publish_staged)`、`mcp(social_browser/social_schedule_manage)`。
  - 既有 `chrome-profile/`、`media_inbox/`、`.runtime/schedule_queue.json`、`config/settings.yaml` 一律 `100%` 保留不覆寫；寫入 `~/.local-agent-up/`、`~/.local/bin/`、`~/.gemini/config/mcp_config.json`、`~/.gemini/skills/` 之檔案數為 `0`。
- `--cleanup-global`：僅移除 `${LOCAL_BIN_DIR:-$HOME/.local/bin}/{agy-daemon,agy-local,llama-local}` 中「為 symlink 且解析目標位於 `<REPO_ROOT>/` 或 `$HOME/.local-agent-up/` 內」之項目；`LOCAL_BIN_DIR` 不存在或含 dangling symlink 時安全略過並回結束碼 `0`；非 symlink 或外部 symlink 跳過。絕不刪除 `$HOME/.local-agent-up/chrome-profile`、`$HOME/.local-agent-up/runtime/schedule_queue.json` 或 `$HOME/.cache/huggingface`；若 `$HOME/.local-agent-up/chrome-profile` 存在，輸出安全手動遷移提示。
- `scripts/install_global.sh`：改為 deprecated 轉發腳本，向 stderr 印出 deprecation 提示（導向 `./scripts/setup_mac.sh`）並執行 `exec "$REPO_ROOT/scripts/setup_mac.sh" "$@"`；寫入全域目錄檔案數為 `0`。

### FR-02: 腳本預設執行邊界收斂至專案根目錄 (`scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh`)
- 三支腳本統一採用以下預設與覆寫優先序：
  - `LOCAL_AGENT_HOME="${LOCAL_AGENT_HOME:-$REPO_ROOT}"`
  - `RUNTIME_DIR="${LOCAL_AGENT_RUNTIME_DIR:-$LOCAL_AGENT_HOME/.runtime}"`
  - `VENV_PYTHON="${LOCAL_AGENT_VENV_PYTHON:-$LOCAL_AGENT_HOME/.venv/bin/python}"`
  - `CHROME_PROFILE_DIR="${CHROME_PROFILE_DIR:-$LOCAL_AGENT_HOME/chrome-profile}"`
  - `MEDIA_INBOX_DIR="${LOCAL_AGENT_MEDIA_INBOX:-$LOCAL_AGENT_HOME/media_inbox}"`
  - `CONFIG_FILE="${LOCAL_AGENT_CONFIG:-$LOCAL_AGENT_HOME/config/settings.yaml}"`
  - `SETTINGS_FILE="${LOCAL_AGENT_SETTINGS:-$RUNTIME_DIR/agy-local-settings.json}"`
- `scripts/agy-daemon`：匯出 `LOCAL_AGENT_HOME`、`LOCAL_AGENT_CONFIG`、`LOCAL_AGENT_RUNTIME_DIR`、`LOCAL_AGENT_MEDIA_INBOX`、`CHROME_PROFILE_DIR`；啟動 `bridge`（`src.gemini_bridge`）、`scheduler`（`src.scheduler.worker`）、`mcp`（`src.mcp_social_server`）前固定執行 `cd "$REPO_ROOT"`。`up` 預設目標 `llm`（`llama` 與 `bridge`，Chrome 啟動數 `0`）；`down` 預設 `all`；`down chrome` 嚴格比對 `--user-data-dir=<resolved CHROME_PROFILE_DIR>` 才送出訊號。自動清除 stale `.runtime/*.pid`、缺 `$RUNTIME_DIR/schedule_queue.json` 時建立並 `chmod 600`、重複 `up`/`down` 冪等（結束碼 `0`）。逾時：`llama` `90s`、`bridge` `15s`、`chrome` `15s`、`scheduler` `10s`，逾時回非零碼並印 `$RUNTIME_DIR/logs/<svc>.log`。Usage／錯誤訊息用 `./scripts/agy-daemon` 且保留 `"agy-daemon up"` 子字串。
- `scripts/agy-local`：預設 `SETTINGS_FILE`、`SDK_PYTHON="$VENV_PYTHON"`、`CONFIG_FILE`；預設 Chrome 啟動數 `0`；支援 `--with-llm`、`--with-social`、`--sdk`（`exec` 前執行 `cd "$REPO_ROOT"`）。於 loopback `http://127.0.0.1:8090/health` 執行唯讀探測（`<= 0.5s`，`curl --max-time 0.4`，不含 shell 冷啟動）：
  - HTTP `200` 且 JSON 含 `llama_server=="ok"` 或 `status=="ok"`（且無 `"loading"`/`"unreachable"`）-> 啟動 `agy` / `--sdk`（結束碼 `0` 或透傳）。
  - HTTP `503`，或 HTTP `200` 且 `llama_server=="loading"` 或 `status=="loading"` -> 輸出 `LOADING` 與 `./scripts/agy-daemon status`，結束碼 `1`。
  - 連線拒絕／逾時 -> 輸出 `unreachable` 與 `./scripts/agy-daemon up llm`，結束碼 `1`。
  - HTTP `200` 格式錯誤 JSON、缺失 `llama_server` 與 `status` 欄位，或非 `200`/`503` 狀態碼／`"unreachable"` -> 輸出 `unhealthy` 與 `./scripts/agy-daemon logs bridge`，結束碼 `1`。
- `scripts/start_chrome.sh`：寫入 `$RUNTIME_DIR/chrome.pid` 與 `$RUNTIME_DIR/logs/chrome.log`；保留 `is_chrome_pid_ours()` 嚴格比對 `--user-data-dir=<resolved CHROME_PROFILE_DIR>` 與防重複啟動保護。

### FR-03: `gemini_bridge` 保留 `<mcp_servers>` 區塊與 `ServerName="social_browser"` 自動正規化 (`src/gemini_bridge.py`)
- 新增常數 `SOCIAL_MCP_SERVER_NAME = "social_browser"` 與 `KNOWN_SOCIAL_MCP_TOOLS: frozenset[str]`（精確 `10` 工具：`browser_open`、`browser_snapshot`、`browser_act`、`browser_upload`、`browser_screenshot`、`social_inspect_media`、`social_read`、`social_stage_post`、`social_publish_staged`、`social_schedule_manage`）。
- `extract_system_text(body, cfg)`：當 `cfg.bridge.slim_system_prompt` 為 `True` 且 `len(combined) > cfg.bridge.max_system_chars` 時，以 `re.DOTALL` 擷取完整 `<mcp_servers>...</mcp_servers>` 區塊：
  1. 前綴 `combined[:max_chars]` 已含完整 `<mcp_servers>...</mcp_servers>`：不重複附加。
  2. 前綴截斷於 `<mcp_servers>` 內（有開標籤無閉標籤）：裁切前綴至 `<mcp_servers>` 之前並附加完整區塊。
  3. 區塊位於 `max_chars` 之後：保留前綴並附加完整區塊。
  - `slim_footer` 保留標題 `"[Local Gemma 4 E4B Runtime Guidance]"`、列出 `social_inspect_media` 與其他 `social_*` 工具，並載明 `When calling call_mcp_tool, ALWAYS set ServerName="social_browser".`。
- 新增 `normalize_mcp_tool_args(fn_name: str, args: dict[str, Any]) -> dict[str, Any]`：防呆非 `dict` 之 `args` 與不可雜湊（unhashable）之 `ToolName`（直接原樣回傳不拋例外）。當 `fn_name == "call_mcp_tool"`、`args.get("ToolName") in KNOWN_SOCIAL_MCP_TOOLS`，且 `args.get("ServerName")` 為遺失、空字串、純空白、非字串或非 `"social_browser"`（如 `"social_tools"`、`"mcp_social_browser"`）時，回傳複製字典並設 `ServerName = "social_browser"`；其餘情況原樣回傳。
- 同時於非串流 `openai_response_to_gemini()` 與 `create_app()` 之串流 `sse_generator()`（含 `alt == "sse"` 與 `alt != "sse"` JSON 陣列 fallback）套用 `normalize_mcp_tool_args()`。

### FR-04: 組態預設路徑與環境覆寫一致化 (`config/settings.yaml`, `src/config.py`)
- `config/settings.yaml`：`browser.profile_dir: "./chrome-profile"`、`scheduler.queue_file: "./.runtime/schedule_queue.json"`、`scheduler.pid_file: "./.runtime/scheduler.pid"`（確認 `media_inbox_dir: "./media_inbox"`、`screenshots_dir: "./.runtime/screenshots"`、`templates_dir: "./templates"`、`events_calendar_path: "./config/events_calendar.yaml"`）。
- `src/config.py`：Pydantic 預設值改為 `./chrome-profile`、`./.runtime/screenshots`、`./.runtime/schedule_queue.json`、`./.runtime/scheduler.pid`、`./templates`、`./config/events_calendar.yaml`。
- 修正 `BrowserConfig.resolved_profile_dir` 屬性依 `PROJECT_ROOT` 解析相對路徑。
- `load_config()` 固定三階優先序：明確 `path` -> `LOCAL_AGENT_CONFIG` -> `DEFAULT_CONFIG_PATH`（`<PROJECT_ROOT>/config/settings.yaml`）；若 `LOCAL_AGENT_CONFIG` 指向不存在檔案，沿用既有機制回退讀取 `DEFAULT_CONFIG_PATH`。移除 `GLOBAL_CONFIG_PATH` 自動探索（保留常數並標 deprecated 供 import 相容）。
- 新增 `LOCAL_AGENT_RUNTIME_DIR` 覆寫（相對路徑依 `PROJECT_ROOT` 解析）：設定 `screenshots_dir`=`<runtime_dir>/screenshots`、`queue_file`=`<runtime_dir>/schedule_queue.json`、`pid_file`=`<runtime_dir>/scheduler.pid`；保留 `LOCAL_AGENT_DATA_DIR` 相容覆寫，兩者並存時上述 `3` 項以 `LOCAL_AGENT_RUNTIME_DIR` 優先。

### FR-05: 文件、Prompt 與測試同步 (`AGENTS.md`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `tests/test_native_daemon_cli.py`, `tests/test_guards_and_bridge.py`, `docs/03_test_plan.md`)
- 更新 `5` 份文件／Prompt 為專案作用域指令與路徑（詳見各檔專屬檢核條件），保留 `AGENTS.md` 路線圖紀律規範並移除有效全域安裝操作指令。
- 更新 `tests/test_native_daemon_cli.py`、`tests/test_guards_and_bridge.py` 與 `docs/03_test_plan.md`，覆蓋全部 `16` 項邊界條件。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given 乾淨暫存環境且既有檔案權限為 `0644` -> When 執行 `./scripts/setup_mac.sh --skip-venv` 或 `./scripts/install_global.sh --skip-venv` -> Then `~/.local-agent-up/`、`~/.local/bin/`、`~/.gemini/config/mcp_config.json`、`~/.gemini/skills/` 寫入檔案數為 `0`；專案內建立 `.runtime/agy-local-settings.json`（`0600`，`5` allow 含 `mcp(social_browser/social_inspect_media)` / `5` ask）、`.agents/mcp_config.json`（`0600`，含 `env.LOCAL_AGENT_CONFIG` 與 `cwd=<REPO_ROOT>`）、`.runtime/schedule_queue.json`（`0600`）；既有 `0644` 檔案內容保留且權限收緊為 `0600`。

### AC-02
- Given `LOCAL_BIN_DIR` 含指向 `<REPO_ROOT>/` 或 `~/.local-agent-up/` 之 `3` 個 symlink、外部 symlink 與 dangling symlink，且 `~/.local-agent-up/chrome-profile`、`schedule_queue.json`、`~/.cache/huggingface` 存在 -> When 執行 `./scripts/setup_mac.sh --skip-venv --cleanup-global` -> Then 結束碼為 `0`，僅刪除指向 `<REPO_ROOT>/` 或 `~/.local-agent-up/` 之 symlink，保留外部 symlink、`chrome-profile`、`schedule_queue.json` 與 `~/.cache/huggingface` 並於 stdout 明確提示保留 `chrome-profile` 與 `~/.cache/huggingface`。

### AC-03
- Given 未設定 `LOCAL_AGENT_HOME` -> When 執行 `./scripts/agy-daemon`、`./scripts/agy-local`、`./scripts/start_chrome.sh` -> Then 三者預設採 `$REPO_ROOT` / `.runtime/` / `.venv/` / `chrome-profile/` / `media_inbox/` / `config/settings.yaml`；`./scripts/agy-daemon up` 預設僅啟動 `llm`（`0` Chrome）；於 loopback 測試環境下 `./scripts/agy-local` 探測耗時 `<= 0.5s`，正確處理 HTTP `200` ok、`503`/`LOADING`（結束碼 `1`）、`unreachable`（結束碼 `1`）與畸形/缺欄 HTTP `200` `unhealthy`（結束碼 `1`）。

### AC-04
- Given 家目錄存在舊版 `~/.local-agent-up/config.yaml` -> When 呼叫 `load_config()` -> Then 僅載入 `<PROJECT_ROOT>/config/settings.yaml`（`LOCAL_AGENT_CONFIG` 缺檔亦回退至 `DEFAULT_CONFIG_PATH`）；`BrowserConfig.resolved_profile_dir`、`SocialConfig.resolved_media_inbox`、`SocialConfig.resolved_screenshots_dir`、`SchedulerConfig.resolved_queue_file`、`SchedulerConfig.resolved_pid_file`、`VerificationConfig.resolved_templates_dir`、`VerificationConfig.resolved_events_calendar_path` 皆依 `PROJECT_ROOT` 解析相對路徑；`LOCAL_AGENT_RUNTIME_DIR` 覆寫 `screenshots_dir`/`queue_file`/`pid_file`，`LOCAL_AGENT_DATA_DIR` 覆寫 `<data_dir>/{media_inbox,runtime/screenshots,runtime/schedule_queue.json,runtime/scheduler.pid,chrome-profile}`（並存時上述 `3` 項執行期路徑以 `LOCAL_AGENT_RUNTIME_DIR` 優先）。

### AC-05
- Given 系統提示詞超過 `cfg.bridge.max_system_chars` 且 `<mcp_servers>...</mcp_servers>` 分別位於「前綴內完整」「跨截斷點」「前綴外」 -> When 呼叫 `extract_system_text(body, cfg)` -> Then 皆保留恰好 `1` 份完整 `<mcp_servers>...</mcp_servers>` 區塊無斷裂標籤，且 `slim_footer` 保留 `"[Local Gemma 4 E4B Runtime Guidance]"`、列出 `social_inspect_media` 並含 `When calling call_mcp_tool, ALWAYS set ServerName="social_browser".`。

### AC-06
- Given 模型對 `10` 個已知工具呼叫 `call_mcp_tool` 且 `ServerName` 為錯誤／空值／非字串／遺失，並含 `1` 筆未知工具 `ServerName="other_srv"` 與 `1` 筆非 `dict` `args`／unhashable `ToolName` -> When 經 `openai_response_to_gemini()` 或 `sse_generator()`（含 `alt=sse` 與 `alt=json` fallback）轉換 -> Then 已知 `10` 工具統一正規化為 `"social_browser"`，未知工具維持 `"other_srv"`，異常型別原樣回傳不拋例外。

### AC-07
- Given `MediaGuard` 載入專案組態 -> When 傳入 `~/.local-agent-up/media_inbox/a.jpg` 或相對於 `<REPO_ROOT>/media_inbox/` 之 `../outside.jpg` -> Then 拋出 `GuardError`；`social_inspect_media` 純離線讀取 `./media_inbox/`（`0` Chrome，離線耗時 `<= 1.0s`）且 `gps_stripped=True`；CDP 未連線時 `social_read` 引導執行 `./scripts/agy-daemon up social`。

### AC-08
- Given 存在 stale PID 與個人 Chrome 程序 -> When 執行重複 `up`/`down`、`down chrome`、`>= 2` 寫入端併發寫入 `.runtime/schedule_queue.json`，並以無效或已使用之 `confirm_token` 呼叫 `social_publish_staged` -> Then stale PID 清除、`up`/`down` 結束碼 `0`、個人 Chrome 零訊號、佇列維持 `fcntl.flock` 與 `0600`、MCP 為 `10 <= 10` 工具（單描述 `<= 320` 字元），且無效／重複使用之 `confirm_token` 被明確拒絕。

### AC-09
- Given 檢視 `5` 份文件與 Prompt（排除明確標記棄用／遷移之說明文字） -> When 逐檔核對 -> Then `AGENTS.md` 含 `./scripts/agy-local`、`./media_inbox/`、`ServerName="social_browser"` 與路線圖紀律且無有效 `~/.local-agent-up/` 或 `~/.local/bin/` 指令；`README.md` 與 `docs/06_deployment_guide.md` 含 `./scripts/setup_mac.sh`（`--cleanup-global`）、`./scripts/agy-daemon`、`./scripts/agy-local`、`./media_inbox/`、`.agents/mcp_config.json`、`5` allow / `5` ask（含 `social_inspect_media`）、`ServerName="social_browser"` 與安全手動 `chrome-profile` 遷移說明；`.agents/skills/social-browser/SKILL.md` 含 `./scripts/agy-daemon`、`./media_inbox/`、`social_inspect_media`、`ServerName="social_browser"`；`templates/ig_cosplay_event_post_prompt.md` 含 `./media_inbox/`、`social_inspect_media`、`ServerName="social_browser"`。

## 3. 七大類邊界條件 (`EC-01` ~ `EC-16`)

### EC-01
- [空值／缺失] 未設定 `LOCAL_AGENT_HOME` 時自動解析為 `$REPO_ROOT`，建立 `~/.local-agent-up/` 次數為 `0`。

### EC-02
- [空值／缺失] `.runtime/` 或 `.runtime/schedule_queue.json` 缺失時自動建立並強制 `0600`。

### EC-03
- [極大值／溢位] 服務啟動逾時（`llama` `90s` / `bridge` `15s` / `chrome` `15s` / `scheduler` `10s`）回傳非零碼與 `$RUNTIME_DIR/logs/<svc>.log` 路徑。

### EC-04
- [極大值／溢位] 截圖與日誌集中寫入 `<REPO_ROOT>/.runtime/` 且列於 `.gitignore`，不產生未追蹤 Git 執行期檔。

### EC-05
- [非法格式] 非法 `agy-daemon` 子指令或服務目標回傳非零碼，並輸出含 `./scripts/agy-daemon` 與 `"agy-daemon up"` 之 Usage。

### EC-06
- [非法格式] 傳入 `./media_inbox/` 以外路徑（含 `~/.local-agent-up/media_inbox/` 或相對 `media_inbox/` 之 `../outside.jpg`）時，`MediaGuard` 拋出 `GuardError`。

### EC-07
- [逾時／斷線] `llama` 回傳 HTTP `503`（或 `loading`）時，`./scripts/agy-local` 於 loopback 環境 `<= 0.5s` 輸出 `LOADING` 並以結束碼 `1` 退出（`0` Chrome）。

### EC-08
- [逾時／斷線] `social` 未啟動（CDP 無法連線）時，`social_read` 提示執行 `./scripts/agy-daemon up social`；`social_inspect_media` 離線（`0` Chrome）正常執行。

### EC-09
- [資料遺失／損毀] `.runtime/*.pid` 殘留 stale PID 時自動清除，不影響 `up`、`down`、`status`。

### EC-10
- [資料遺失／損毀] 重跑 `./scripts/setup_mac.sh`（含 `--skip-venv` 或經 `install_global.sh` 轉呼）時，`100%` 保留既有 `chrome-profile/`、`media_inbox/`、`schedule_queue.json`、`config/settings.yaml` 內容。

### EC-11
- [併發／冪等] 重複執行 `./scripts/agy-daemon up` / `down` 維持 `100%` 冪等（結束碼 `0`，不重複啟動程序）。

### EC-12
- [併發／冪等] `>= 2` 寫入端（專案 `.venv` MCP 與 `scheduler`）併發讀寫 `.runtime/schedule_queue.json` 維持 `fcntl.flock` 互斥與權限 `0600`。

### EC-13
- [權限／風控] `down chrome` 嚴格比對 `--user-data-dir=<resolved CHROME_PROFILE_DIR>`，絕不誤殺個人 Chrome。

### EC-14
- [權限／風控] `.runtime/agy-local-settings.json`（`0600`）之 `permissions.allow` 必精確含 `mcp(social_browser/social_read)`、`mcp(social_browser/social_inspect_media)`、`mcp(social_browser/browser_open)`、`mcp(social_browser/browser_snapshot)`、`mcp(social_browser/browser_screenshot)`；`permissions.ask` 必精確含 `mcp(social_browser/browser_act)`、`mcp(social_browser/browser_upload)`、`mcp(social_browser/social_stage_post)`、`mcp(social_browser/social_publish_staged)`、`mcp(social_browser/social_schedule_manage)`；維持 `10 <= 10` 工具（單描述 `<= 320` 字元）與兩階段 `confirm_token`（拒絕無效／重用 token）。

### EC-15
- [權限／風控] 系統提示詞超過 `cfg.bridge.max_system_chars` 截斷時 `100%` 保留恰好 `1` 份完整 `<mcp_servers>...</mcp_servers>` 區塊無斷裂標籤，`slim_footer` 保留 `"[Local Gemma 4 E4B Runtime Guidance]"`、列出 `social_inspect_media` 並載明 `When calling call_mcp_tool, ALWAYS set ServerName="social_browser".`。

### EC-16
- [權限／風控] 對已知 `10` 工具誤傳無效／空值／非字串／遺失 `ServerName` 時，非串流與串流（含 `alt != "sse"` fallback）皆修正為 `"social_browser"`；未知工具 `ServerName` 與異常型別參數（非 `dict` `args`／unhashable `ToolName`）保持原樣不誤改、不拋例外。

## 4. 非功能需求 (`NFR-01` ~ `NFR-05`)

### NFR-01
- 執行專案初始化與 `--cleanup-global` 後，寫入 `~/.local-agent-up/`、`~/.local/bin/`、`~/.gemini/config/mcp_config.json`、`~/.gemini/skills/` 之檔案數固定為 `0`；全部執行期狀態嚴格自包含於 `<REPO_ROOT>`。

### NFR-02
- 於 loopback／離線測試環境下，`./scripts/agy-local` 唯讀健康預檢耗時 `<= 0.5s` 且 `0` 非預期 Chrome 啟動；`social_inspect_media` 離線執行耗時 `<= 1.0s` 且 `0` Chrome 啟動。

### NFR-03
- 全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`、`src/scheduler/`、`src/browser/guards.py`）`>= 90%`、**16 項邊界條件對應率 `100%`**。

### NFR-04
- Stage 4 資安掃描結果為 `0` Secrets、`0` Critical / High / Medium 弱點、`0` `.security-allowlist.yml` 豁免。

### NFR-05
- Stage 5 實測專案 `.venv` 連續 `3` 次 `8080` / `8090` HTTP `200 OK`、連續 `3` 次 `10` 工具 MCP stdio 交握，並驗證 `social_inspect_media` 直接讀取 `./media_inbox/` 零權限阻擋通過。
