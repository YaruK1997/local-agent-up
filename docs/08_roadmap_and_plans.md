# 專案版本路線圖與規劃基準 (`docs/08_roadmap_and_plans.md`)

> **Single Source of Truth（規劃單一來源）**：本文件彙整 `local-agent-up` 歷代與後續所有版本之功能規格基準、Hotfix 規劃與 Full Auto DAG 設計。**所有後續新增或修訂之版本計畫、Hotfix 藍圖皆必須直接寫入本文件（最新版本置頂）**，不再額外新增 `docs/00_*_plan.md` 散落檔案（`docs/00_task_dag.json` 仍專供 `tools/router.py` 執行期讀寫）。

---

## 版本狀態總覽

| 版本 | 規劃主題 | 狀態 | 備註 / 恢復點 |
| :--- | :--- | :--- | :--- |
| **`v0.10.0`** | **選配官方 `chrome-devtools-mcp` 開發／除錯伴生掛載（共掛 `127.0.0.1:9222`）** | `ROADMAP` | 僅於開發／IG 改版排錯／Web UI（`:8095`）前端除錯按需啟用（`--browserUrl=http://127.0.0.1:9222 --no-usage-statistics --no-performance-crux`，選配 `--slim`）；**絕不取代 `social_browser` 或灌入 Gemma 4 E4B 預設 10 工具預算** |
| **`v0.9.0`** | **互動式 Coser 與作品標籤記憶庫（`known_handles.local.yaml` ＋ `hashtag_presets.local.yaml`）** | `ROADMAP` | 審閱 Web UI（`:8095`）一鍵記憶 `coser_handle`/別名與作品標籤組（`flock`+`0600`+`.gitignore`），離線草稿自動命中帶出建議值（維持 `needs_confirm=true`、零雲端同步、維持 `10 <= 10` MCP 工具） |
| **`v0.8.0`** | **Gemma 4 E4B 視覺輔助選圖、首圖排序與角色／作品 `extra_hashtags` 建議** | `ROADMAP` | 本機視覺模型唯讀分析 `./media_inbox/` 圖片，於草稿輸出建議首圖排序與候選 `extra_hashtags`（不直接覆寫、須人工確認） |
| **`v0.7.3`** | **維運穩定度強化：Chrome 孤兒 PID 自癒、IG UI Selector 健康巡檢與 2027 場次日曆** | `ROADMAP` | 原規劃編號 `v0.6.3` 順延重編；自動同步／清理脫鉤的專用 `chrome-profile` 孤兒 PID（解決 `chrome.pid` 遺失誤判 `STOPPED`）、唯讀巡檢 EN/ZH-TW/JA 側欄與 Modal selector 漂移告警、補齊 2027 台灣場次日曆（FF/CWT/PF/CCF） |
| **`v0.7.5`** | **Hotfix：Gemma 4 Thinking 模式熱切換開關（策略 A：Bridge 請求層主控 ＋ Server 預算兜底）** | `ROADMAP` | 解決 `llama-server --jinja` 預設開啟 Gemma 4 Thinking 導致單輪消耗 800–2,142 tokens（90–236s）與 M3 Air 熱降頻痛點；採策略 A，於 `settings.yaml` / `config.py` 新增 `enable_thinking`（預設 `false`）與 `thinking_budget`，由 `gemini_bridge.py` 注入 `chat_template_kwargs` 動態熱切換（免重載模型）並相容 `thinkingConfig` 覆寫 |
| **`v0.7.4`** | **Hotfix：專案級 `social-browser` Plugin 封裝與 `gemini_bridge` MCP `ServerName` 自動偵測** | **`COMPLETED`** | 修正 `agy` CLI 不掃描散落 `.agents/mcp_config.json` 之問題：封裝 `.agents/plugins/social-browser/`（零全域寫入），實測 `bridge.log` `incoming=15 -> 18` 並出現 `call_mcp_tool`；補上 `detect_social_mcp_server_name()` 自動適配 `social-browser_social_browser` 命名空間（`bash -n` 通過、`pytest` 2 檔共 `103 passed in 31.02s`，Exit `0`） |
| **`v0.7.3`** | **Hotfix：鎖定 `agy-local` 啟動目錄、過濾 4B Bridge 噪音工具暨轉發觀測日誌** | **`COMPLETED`** | 修正 Gemma 4 E4B 誤用 `manage_task`／腦補「無法同步呼叫 MCP」問題：強制 `agy-local` `cd "$REPO_ROOT"` 必載 `.agents/mcp_config.json`、`gemini_bridge.py` 剔除 10 個噪音工具並記錄轉發工具清單與缺漏告警（`bash -n` 通過、`pytest` 4 檔共 `114 passed in 30.46s`，Exit `0`） |
| **`v0.7.2`** | **建立草稿前 Chatbox 交互式必要參數確認（專案硬閘門 ＋ Prompt 提問規則）** | **`COMPLETED`** | 混合架構（維持 `10 <= 10` MCP 工具、描述 `<= 320` 字）：`build_batch_draft()` 輸出精簡 `required_prompts`、`social_stage_post(dry_run=True)` 新增 `require_complete: bool = False` 硬閘門阻擋缺漏落盤、`02_task_ig_workflow.md` Task A 規範 Chatbox 一次收齊缺漏參數（`pytest` 5 檔共 `141 passed in 2.95s`，Exit `0`） |
| **`v0.7.1`** | **Hotfix：`coser_handle` 頂層參數補齊、`.runtime/drafts/` 雙向同步、`@handle` 正規化與 4B Bridge 防呆** | **`COMPLETED`** | 修復 `social_stage_post(dry_run=True)` 缺頂層 `coser_handle`、草稿與預覽／Web UI 單向斷鏈、`gemini_bridge` 未正規化 `template_vars` JSON 字串與前導 `@` 之問題（維持 `10` 工具 / 描述 `<= 320` 字；`pytest` 5 檔共 `141 passed in 3.26s`，Exit `0`） |
| **`v0.7.0`** | **本機輕量審閱 Web UI（`127.0.0.1:8095`）暨 SHA-256 防重發歷史帳本** | **`COMPLETED`** | 已於 `auto/dev` 通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（最終 commit/push 依規範暫緩待人類檢閱；SHA-256 只讀集合指紋、`flock`+`0600` `.runtime/publish_history.json`、FastAPI `:8095` + `0600` `ui.token` + `401/403` CSRF + `MediaGuard` GPS 脫敏縮圖 + 兩階段 `confirm_token`、維持 `10` 工具 / 最大描述 `195` 字、Stage 3B 覆蓋率 `90.66%` / Exit `0`、Stage 4 Exit `0`、Stage 5 實測 3x `/health 200` + 原檔 SHA-256 零異動） |
| **`v0.6.2`** | **IG 日文新版側欄相容修復（`svg[aria-label="投稿"]`）、離線貼文草稿自動生成（`draft`）與多批次預覽** | **`COMPLETED`** | 已於 `auto/dev` 通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（最終 commit/push 依規範暫緩待人類檢閱；修復 JA 側欄 `svg[aria-label="投稿"]`、`お知らせをオンにする` 通知彈窗與 `/explore/` 搜尋覆蓋層；新增 `draft_builder.py` / 雙層 `batch_meta.yaml` / `dry_run=True` `0600` 落盤、維持 `10` 工具 / 最大描述 `191` 字；Stage 3B/4 Exit `0`、實機 `session: authenticated` 與 `inbox_search:乙醚: no_results` 通過） |
| **`v0.6.1`** | **取消全域安裝收斂專案邊界、`gemini_bridge` MCP ServerName 防呆與 `social_inspect_media` 權限白名單修復** | **`COMPLETED`** | 已於 `auto/dev` 通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（最終 commit/push 依規範暫緩待人類檢閱；`0` 全域寫入、5 allow 含 `social_inspect_media` / 5 ask、`<mcp_servers>` 截斷保留與雙路徑 `ServerName="social_browser"` 正規化、Stage 3B/4 Exit `0`、3x `8080/8090` `200 OK` 與 3x 10 工具 MCP stdio 實測通過） |
| **`v0.6.0`** | **EXIF/媒體檢視 MCP 工具（`social_inspect_media`）、`media_inbox` 子目錄找 Coser、孫目錄多批次佇列暨照片自動標記** | **`COMPLETED`** | 已於 `auto/dev` 通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（`cp/CP-5-20261217_130745`；新增第 10 工具 `social_inspect_media` 含 GPS 脫敏、子目錄 IG 搜尋找 Coser、孫目錄多批次佇列、預設照片自動標記與 10 張輪播檢核） |
| **`v0.5.0`** | **回歸本機原生 Metal 與 `agy-daemon` PID 脫鉤控制面** | **`COMPLETED`** | 已於 `auto/dev` 通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（`cp/CP-5-20261217_093004`；移除根目錄 Docker 檔案、釋放 ~10.4GB、驗證 3x Metal Healthcheck 與 3x 本機 venv 9 工具 MCP 交握） |
| **`v0.4.0`** | 全容器化與 `agy-daemon` 控制面整合 | `COMPLETED (Archived in Git)` | 已於 `auto/dev` 通過 Stage 1~5（`cp/CP-5-20261217_031133`）；因 macOS Docker VM 缺乏 Metal 加速而於 `v0.5.0` 轉回本機原生 |
| **`v0.3.1`** | `agy-local` 與背景守護程式脫鉤 Hotfix | `INTEGRATED -> v0.5.0` | 原生 Shell PID 脫鉤設計正式於 `v0.5.0` 完整落地 |
| **`v0.3.0`** | IG 文案範本引擎、場次/EXIF/`@帳號`防錯校驗暨日文介面 | `COMPLETED` | 已通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（`cp/CP-5-20261216_105505`） |
| **`v0.2.0`** | IG 排程發文、Hashtag 正規化與內文 `@` 標註 | `COMPLETED` | 已通過 Stage 1~5 並建立 `CP-0` ~ `CP-5`（`cp/CP-5-20261216_012442`） |

```text
  [v0.6.1 COMPLETED] ──► [v0.6.2 COMPLETED] ──► [v0.7.0~v0.7.4 COMPLETED] ──► [v0.7.5 HOTFIX] ──► [v0.7.3 ROADMAP] ──► [v0.8.0 ROADMAP] ──► [v0.9.0 ROADMAP] ──► [v0.10.0 ROADMAP]
   專案自包含+ServerName  JA側欄+離線草稿     Web UI/Handle/閘門/Plugin    Thinking熱切換     PID自癒+巡檢+2027    Gemma4視覺選圖/標籤  Coser/標籤記憶庫   DevTools除錯伴生
   排程/9工具   範本/EXIF     容器化(封存)         原生Metal    EXIF MCP+自動標記      取消全域安裝+專案自包含+權限白名單
```

---

## `[v0.7.5]` Hotfix：Gemma 4 Thinking 模式熱切換開關（策略 A・Roadmap）

> **分類判定：`Hotfix`（Patch 版號 `v0.7.5`）**
> - 針對既有執行效能與延遲痛點修補（`.runtime/logs/llama.log` 實測 `llama-server --jinja` 預設開啟 Gemma 4 Thinking，單輪常消耗 `800–2,142 tokens` / `90–236s`，並於無風扇 M3 Air 觸發熱降頻至 `7–8 t/s`、偶發 `2 t/s`）。
> - 變更邊界小且完全向下相容（零新增 MCP 工具、維持 `10 <= 10` 工具預算與既有 API 契約），符合本專案 `v0.7.1`/`v0.7.3`/`v0.7.4` Bridge 調校類 Hotfix 慣例。

> **設計策略（策略 A：動態熱切換）**：`llama-server` 維持 `--reasoning auto`（免重載模型），由 `config/settings.yaml`（與環境變數）作為單一設定來源，透過 `src/gemini_bridge.py` 在每次請求注入 `chat_template_kwargs.enable_thinking` 控制開關，修改設定後僅需 `agy-daemon restart bridge`（約 1 秒）即刻生效。

```text
  config/settings.yaml (llama.enable_thinking=false, thinking_budget=null)
        │  ▲ (Env override: LLAMA_ENABLE_THINKING / LLAMA_THINKING_BUDGET)
        ▼
  src/gemini_bridge.py :: build_openai_payload()
    ├─ 優先序：generationConfig.thinkingConfig.thinkingBudget (0=關 / >0=開) > cfg.llama.enable_thinking
    ├─ 注入 payload["chat_template_kwargs"] = {"enable_thinking": thinking_enabled}
    ├─ 過濾空白 reasoning_content（避免關閉時回傳空白 thought: true part）
    └─ GET /health 曝露 enable_thinking 狀態供維運觀測
        │
        ▼
  llama-server v1.1.1+ (:8080, --jinja, --reasoning auto; 若設 LLAMA_THINKING_BUDGET 則帶 --reasoning-budget)
```

- **修補範圍**：
  1. `config/settings.yaml`、`src/config.py`：`LlamaConfig` 新增 `enable_thinking: bool = False` 與 `thinking_budget: int | None = None`，於 `load_config()` 補上 `LLAMA_ENABLE_THINKING`（嚴格布林解析，非法值拋 `GuardError`）與 `LLAMA_THINKING_BUDGET`（允許 `None` 或 `>= 0` 整數）覆寫驗證。
  2. `src/gemini_bridge.py`：`build_openai_payload()` 依優先序（`generationConfig.thinkingConfig` > `cfg.llama.enable_thinking`）注入 `chat_template_kwargs: {"enable_thinking": ...}`；`openai_response_to_gemini()` 與 `sse_generator()` 過濾僅含空白的 `reasoning_content`；`GET /health` 回傳補上 `"enable_thinking"`。
  3. `scripts/start_llama.sh`：維持 `--reasoning auto` 以支援 Bridge 動態熱切換；選配支援 `LLAMA_THINKING_BUDGET`（有設值時附加 `--reasoning-budget`）。
  4. `tests/test_guards_and_bridge.py`：新增 `enable_thinking` 預設關閉／開啟、`thinkingConfig.thinkingBudget` 覆寫、空白 `reasoning_content` 過濾、`/health` 欄位與環境變數非法值拋 `GuardError` 測試。
- **驗收與安全紅線**：
  - 維持 **`10 <= 10` MCP 工具**與單描述 `<= 320` 字元，不更動任何發佈／核可門鎖。
  - 驗證指令：`bash -n scripts/start_llama.sh && .venv/bin/pytest -q tests/test_guards_and_bridge.py`；實機跑 `tests/test_tool_calling_e4b.py` 確認關閉 Thinking 後不輸出 `thought: true` 且 `social_read` 工具呼叫維持通過。

---

## `[v0.7.4]` Hotfix：專案級 `social-browser` Plugin 封裝與 `gemini_bridge` `ServerName` 自動偵測

> **根因摘要**：`v0.7.3` 的觀測日誌證實 `agy` CLI 啟動時回報 `call_mcp_tool missing from agy declarations`（`incoming=15`）且 `agy mcp list` 為空——因 `agy` CLI 不會自動掃描散落的 `.agents/mcp_config.json`，必須包裝為專案級 Plugin `.agents/plugins/social-browser/`（零全域寫入）。掛載後 `bridge.log` 實測升級為 `incoming=18` 且 `forwarded` 出現 `call_mcp_tool`、`list_resources`、`read_resource`，並由 `gemini_bridge.py` 自動偵測命名空間後的 `ServerName`（`social-browser_social_browser` 或 `social_browser`）。

```text
  .agents/plugins/social-browser/
    ├── plugin.json               ({"name": "social-browser", "version": "0.7.4"})
    ├── mcp_config.example.json   (去路徑範本)
    └── mcp_config.json           (0600, gitignored, 由 scripts/setup_mac.sh 同步產生)
          │
          ▼
  agy-local ──► incoming=18 (含 call_mcp_tool, 0 warning)
          │
          ▼
  gemini_bridge.detect_social_mcp_server_name()
    ├─ 優先選用 "social_browser"
    └─ 若僅有 Plugin 命名空間 ➔ 自動適配 "social-browser_social_browser"
```

- **修補範圍**：
  1. `.agents/plugins/social-browser/{plugin.json, mcp_config.example.json, mcp_config.json (0600)}` 與 `.gitignore`。
  2. `scripts/setup_mac.sh`：同步產生專案級 Plugin manifest 與 `0600` `mcp_config.json`（保留原 `.agents/mcp_config.json` 與 5 allow / 5 ask 權限不變）。
  3. `src/gemini_bridge.py`：新增 `detect_social_mcp_server_name()` 並串接 `extract_system_text()`、`normalize_mcp_tool_args()`、`openai_response_to_gemini()` 與串流 `sse_generator()`。
  4. `tests/test_guards_and_bridge.py`：驗證命名空間偵測、`ServerName` 正規化、Plugin manifest、`.gitignore` 與 `setup_mac.sh`。
  5. `scripts/agy-local`：預設附加 `--no-server`（置於 `--settings` 之前，顯式傳入 `--server` 或 `--no-server` 時不重複附加），確保互動模式穩定載入專案級 MCP Plugin。
- **驗證指令**：
  - `bash -n scripts/setup_mac.sh && .venv/bin/pytest -q tests/test_guards_and_bridge.py tests/test_native_daemon_cli.py`

---

## `[v0.7.3]` Hotfix：鎖定 `agy-local` 啟動目錄、過濾 4B Bridge 噪音工具暨轉發觀測日誌

> **根因摘要**：`./scripts/agy-local` 預設 `agy` 模式未執行 `cd "$REPO_ROOT"`（非根目錄啟動時吃不到 `.agents/mcp_config.json`）；且 `src/gemini_bridge.py` 僅以 `max_tools=12` 排序截斷，未濾除 `manage_task`／`invoke_subagent` 等噪音工具，導致 Gemma 4 E4B 誤把 `call_mcp_tool` 結構塞進 `manage_task` 並產生「無法同步呼叫 MCP」幻覺。

```text
  [修復後流程]
    ./scripts/agy-local ──► 強制 cd "$REPO_ROOT" ──► 必載 .agents/mcp_config.json
                                                              │
                                                              ▼
    gemini_bridge.convert_tools()
      ├─ 剔除 BLOCKED_4B_NOISE_TOOLS (manage_task, invoke_subagent, swarm...)
      ├─ 優先保留 call_mcp_tool / read_file / write_file / run_command
      └─ INFO 記錄 forwarded=[...]；若缺 call_mcp_tool ➔ WARNING 明確告警
```

- **修補範圍**：
  1. `scripts/agy-local`：於 `exec "$AGY_BIN"` 前強制執行 `cd "$REPO_ROOT"`。
  2. `src/gemini_bridge.py`：新增 `BLOCKED_4B_NOISE_TOOLS` 黑名單濾除噪音工具，並記錄轉發清單與缺 `call_mcp_tool` 警告日誌。
  3. `tests/test_guards_and_bridge.py`：驗證噪音工具剔除、`call_mcp_tool` 保留與缺失告警、以及 `scripts/agy-local` 內含 `cd "$REPO_ROOT"`。
- **驗證指令**：
  - `bash -n scripts/agy-local && .venv/bin/pytest -q tests/test_guards_and_bridge.py tests/test_native_daemon_cli.py tests/test_v071_coser_handle_sync_hotfix.py tests/test_v072_pre_draft_interactive_gate.py`

---

## `[v0.7.2]` 建立草稿前 Chatbox 交互式必要參數確認（混合方案・Completed）

> **定位**：採「**專案輕量硬閘門 ＋ Prompt 精簡提問規則**」混合架構。程式端擋住殘缺草稿並輸出結構化缺漏清單；Prompt 端規範 Gemma 4 E4B 在 Chatbox 以編號清單一次收齊必要參數，避免長對話偷跑落盤 `@<TODO_COSER_HANDLE>`。
> - **硬限制對齊**：維持 **`10 <= 10` MCP 工具**（零新增問答工具）、工具描述 **`<= 320` 字**、`config/settings.yaml` `max_system_chars: 3200`、完整向下相容既有 `dry_run=True` 測試（預設 `require_complete=False`）。
> - **預估工時**：約 **30–40 分鐘**（實作 ＋ 回歸測試）。

```text
  [1. 離線掃描與缺漏偵測]
    social_inspect_media(include_draft_preview=True, auto_search_ig=False)
          │
          ▼ (build_batch_draft 輸出 missing_fields + required_prompts)
  ┌─ missing_fields 非空 或 needs_confirm == true？
  │   ├─ 是 ──► [2. Chatbox 交互確認（Prompt 規則）]
  │   │          一次條列缺漏/衝突項目 + 自動偵測值/候選，暫停等使用者回覆
  │   │          (若 4B 模型誤偷跑 social_stage_post(dry_run=True, require_complete=True)，
  │   │           後端拒絕寫入 .runtime/drafts/，回傳 status="needs_input" + required_prompts)
  │   └─ 否 ──► [3. 安全落地完整 0600 草稿]
  │              social_stage_post(..., coser_handle=..., dry_run=True, require_complete=True)
  │                └─ draft_saved=True，零 @<TODO_COSER_HANDLE>
```

- **變更範圍與觸及檔案**：
  1. `src/social/draft_builder.py`：於 `build_batch_draft()` 回傳 dict 新增 `required_prompts: list[dict[str, Any]]`，僅針對 `missing_fields` 或衝突／待確認項目產生精簡條目（欄位：`field`、`reason`、`current_value`、`suggested_value`、`example`）。
  2. `src/mcp_social_server.py`：`social_stage_post(...)` 新增選填參數 `require_complete: bool = False`（docstring 維持 `<= 320` 字）。當 `dry_run=True` 且 `require_complete=True` 且 `draft["missing_fields"]` 非空時，**絕不寫入 `.runtime/drafts/`**，直接回傳 `status: "needs_input"`、`draft_saved: False`、`missing_fields` 與 `required_prompts`（預設 `False` 保留既有測試向下相容）。
  3. `templates/prompts/02_task_ig_workflow.md`：更新 Task A 規則：檢視 `missing_fields` / `required_prompts`，有缺漏時以單一編號清單附上已偵測預設值／候選值向使用者一次問完並暫停；收到確認後再以 `dry_run: true, require_complete: true` 呼叫 `social_stage_post`。
  4. `tests/test_v072_pre_draft_interactive_gate.py`：新增回歸測試，涵蓋 `required_prompts` 結構與內容、`require_complete=True` 阻擋落盤並回傳 `needs_input`、`require_complete=False` 向下相容、完整參數成功回傳 `draft_saved=True`、以及 `10` 工具 / `<= 320` 字上限。
- **驗證指令**：
  - `.venv/bin/pytest -q tests/test_v072_pre_draft_interactive_gate.py tests/test_v071_coser_handle_sync_hotfix.py tests/test_v062_draft_and_ja_nav.py tests/test_v070_ui_and_publish_history.py`（全部通過且 Exit `0`）。

---

## `[v0.7.1]` Hotfix：`coser_handle` 頂層參數補齊、`.runtime/drafts/` 雙向同步與 4B Bridge 防呆

> **根因摘要**：`social_stage_post(dry_run=True)` 原本缺乏頂層 `coser_handle` 參數（需巢狀於 `template_vars`），且 `social_stage_post(dry_run=True)`、`social_inspect_media` 與 Web UI `GET /api/batches` 皆只讀 `batch_meta.yaml` 而未回讀 `.runtime/drafts/<slug>.json`，導致二次部分更新或重整時 `coser_handle` 被洗回 `null`、標題預覽殘留 `@<TODO_COSER_HANDLE>`。

```text
  [修復後 4 層優先序（高 ➔ 低）]
    1. explicit_overrides (本次呼叫頂層 coser_handle / template_vars / 其他顯式參數)
    2. saved_draft        (.runtime/drafts/<slug>.json 已存草稿欄位；拒絕 symlink 與路徑逃逸)
    3. batch_meta.yaml    (雙層靜態設定)
    4. EXIF / 場次日曆 / 預設值
```

- **修補範圍**：
  - `src/social/draft_builder.py`：新增唯讀 `load_saved_draft_overrides(batch_id, drafts_dir, ...)`，僅擷取 `explicit` / `saved_draft` 欄位（以及非空 `coser_handle`、`extra_hashtags`），維持 `_validate_handle` 對 `batch_meta.yaml` 與 Web UI `PUT /meta` 的嚴格 `@` 拒絕驗證不變。
  - `src/mcp_social_server.py`：`social_stage_post` 補齊頂層選填 `coser_handle`、支援 JSON 字串 `template_vars` 與入口前導 `@` 正規化（衝突時拋出 `GuardError`）；`social_stage_post(dry_run=True)` 與 `social_inspect_media(include_draft_preview=True)`（單檔／批次）全面合併 `load_saved_draft_overrides`，嚴守 **`10 <= 10` MCP 工具**與 docstring **`<= 320` 字**。
  - `src/ui/app.py`：`GET /api/batches` 與 `PUT /api/batches/{batch_id}/meta`（`target="draft"`）同步回讀 `.runtime/drafts/<slug>.json`（寫入 `batch_meta.yaml` 時仍僅合併既有 `batch_meta.yaml`）。
  - `src/gemini_bridge.py`：`normalize_mcp_tool_args` 針對 `social_stage_post` 自動將 JSON 字串 `template_vars` 轉 dict、去除 `coser_handle` 前導 `@` 並鏡像補進 `template_vars["coser_handle"]`。
  - `templates/prompts/02_task_ig_workflow.md`：Task A 補齊 `coser_handle` 輸入欄位與 `dry_run: true` JSON 範例。
- **驗證清單（`tests/test_v071_coser_handle_sync_hotfix.py`）**：
  - 頂層 `coser_handle` 與 `@coser_handle` 正常渲染並清除 `@<TODO_COSER_HANDLE>`。
  - 兩階段部分更新（先填 `coser_handle`，再補 `schedule_at`）不遺失 `coser_handle`。
  - `social_inspect_media(include_draft_preview=True)` 與 Web UI `GET /api/batches` 回讀 `.runtime/drafts/` 一致。
  - `gemini_bridge.normalize_mcp_tool_args` 解析 JSON 字串 `template_vars`、去除前導 `@` 並同步至 `template_vars`。
  - symlink 草稿 JSON 安全忽略、MCP 工具數維持 `10 <= 10` 且描述 `<= 320` 字。

---

## `[v0.10.0]` 選配官方 `chrome-devtools-mcp` 開發／除錯伴生掛載規劃（Roadmap）

> **可行性結論：部分可行（僅適合「開發／除錯伴生軌」，絕不取代 `social_browser`）**。
> - **環境已就緒**：本機已具備 Node.js `v22.23.4` 與 `npx 10.9.9`（滿足 Node.js >= 20 LTS），且支援 `--browserUrl=http://127.0.0.1:9222` 直接共掛既有專用 `chrome-profile`。
> - **不可取代 `social_browser` 之硬限制**：(1) 完整模式暴露 `30–60` 個工具，會撐爆 `Gemma 4 E4B` 的 `10` 工具預算與 `max_tools: 12` 視窗（即使 `--slim` 僅剩 `navigate/evaluate/screenshot` 3 工具也缺 IG 上傳／EXIF／草稿能力）；(2) 缺乏 `DomainGuard`、`MediaGuard` 與兩階段 `confirm_token` 安全護欄；(3) 不具 EXIF、場次日曆、防重發帳本與兩段式發文流程。

```text
  ┌─ [日常發佈軌 — 預設] ──────────────────────────────────────────────────┐
  │  Gemma 4 E4B / agy-local ──► social_browser (10 工具, Domain/MediaGuard)│
  └──────────────────────────────────┬────────────────────────────────────┘
                                     ▼ (共用 127.0.0.1:9222 專用 chrome-profile)
                            [Visible Chrome CDP]
                                     ▲
  ┌─ [開發／除錯軌 — 按需選配] ───────┴────────────────────────────────────┐
  │  高階雲端模型 / 工程排錯 ──► chrome-devtools-mcp (--browserUrl + 禁遙測) │
  │                              (IG 改版 Selector / Network / :8095 前端)  │
  └───────────────────────────────────────────────────────────────────────┘
```

- **核心範圍（暫定，啟動 Stage 1 前再以 `/grill-me` 細化）**：
  - **選配 MCP 範本與前置檢查（`.agents/mcp_devtools.example.json`, `scripts/agy-daemon`）**：
    - 提供專案內範本：透過 `npx -y chrome-devtools-mcp@latest --browserUrl=http://127.0.0.1:9222 --no-usage-statistics --no-performance-crux` 掛載既有專用 Chrome（另註明 `--slim` 低 Token 模式供輕量排查）。
    - 於 `./scripts/agy-daemon` 加入選配 `Node.js >= 20 LTS` 健檢（未安裝不阻斷日常 `social_browser` 運作）。
  - **嚴格隔離 `Gemma 4 E4B` 預設工具預算**：
    - 絕不預設載入 `.runtime/agy-local-settings.json` 白名單；`social_browser` 維持嚴格 **`10 <= 10` MCP 工具**與 5 allow / 5 ask 權限邊界。
  - **雙場景除錯 Runbook**：
    - **IG 前端改版排錯**：結合 `take_snapshot`、`list_console_messages`、`list_network_requests` 快速定位新語系／新版側欄與 Modal selector 漂移，反哺 `src/platforms/instagram.py` 與 `v0.7.3` Selector 巡檢。
    - **本機審閱 Web UI（`127.0.0.1:8095`）除錯**：診斷前端排版、JS 錯誤、縮圖載入與 `ui.token` / CSRF `401/403` 請求細節。
  - **資安與隱私紅線**：
    - 強制啟用 `--no-usage-statistics` 與 `--no-performance-crux`（零遙測與零 CrUX URL 外傳）。
    - 僅允許連接 loopback `http://127.0.0.1:9222` 專用 `chrome-profile`，**嚴禁使用 `--autoConnect` 誤掛個人日常 Chrome**。
    - 對 `evaluate_script` 維持顯式核准門檻（不可無人值守任意注入 JS）。

---

## `[v0.9.0]` 互動式 Coser 與作品標籤記憶庫規劃（Roadmap）

> 定位：承接 `v0.7.0` 審閱面板與 `v0.8.0` 視覺建議，將人工確認後的 `coser_handle`、別名與作品／場次常用標籤組沉澱為本機記憶庫；所有自動命中結果皆標示 `needs_confirm=true`，**絕不未經確認寫入最終貼文或自動發佈**。

```text
  [Web UI :8095 審閱確認後]
    ├─ 點「記住 Coser」──► POST /api/memory/handles  ──► config/known_handles.local.yaml   (0600 + flock, gitignored)
    └─ 點「存標籤組」  ──► POST /api/memory/presets  ──► config/hashtag_presets.local.yaml (0600 + flock, gitignored)
                                                               │
                                                               ▼ (下次掃描 ./media_inbox/<子目錄>/)
  [inbox_discovery.py + draft_builder.py]
    └─ 自動命中 ➔ 帶出 suggested_coser_handle + suggested_hashtags (維持 needs_confirm=true，不自動定案)
```

- **核心範圍（暫定，啟動 Stage 1 前再以 `/grill-me` 細化）**：
  - **本機記憶庫原子讀寫層（新增 `src/social/memory_store.py`）**：
    - 採 `fcntl.flock` ＋ `umask 077`（`0600`）原子寫入，單檔 `<= 64KB`，`yaml.safe_load` / `safe_dump`，阻擋 `..` 與 symlink 逃逸。
    - `config/known_handles.local.yaml`（向下相容 `config/known_handles.yaml.example`，新增選填 `default_hashtags: list[str]`）與 `config/hashtag_presets.local.yaml`（`presets.<preset_id>.{title, tags}`）；兩檔均列 `.gitignore`，絕不寫入 `*.example`。
  - **掃描與草稿引擎自動帶出（`src/social/inbox_discovery.py`, `src/social/draft_builder.py`）**：
    - `match_known_handles()` 命中時同步回傳 `default_hashtags`。
    - `build_batch_draft()` 填入 `suggested_hashtags`（維持 `needs_confirm=true`、`ready_to_stage=false`，合併後仍嚴守 `<= 30` 標籤與 `<= 2200` 字上限，原始照片零異動）。
  - **Web UI 互動式記憶 API（`src/ui/app.py`, `src/ui/templates/index.html`）**：
    - 新增受 `ui.token` ＋ `Host/Origin` CSRF 保護之 loopback API：`GET/POST /api/memory/handles` 與 `GET/POST/DELETE /api/memory/presets`，支援一鍵記憶 Coser／別名與一鍵勾選套用標籤組。
  - **工具預算、資安與測試防線（`tests/test_v090_memory_store.py`）**：
    - 嚴守 `10 <= 10` MCP 工具預算與全程 `127.0.0.1` 本機離線（零雲端同步）。
    - 驗證非法 `@handle`／路徑逃逸拒寫、`flock` 併發與 `0600` 權限、舊版無 `default_hashtags` 向下相容、`<= 30` 標籤上限及未授權 `401/403`。

---

## `[v0.8.0]` Gemma 4 E4B 視覺輔助選圖、首圖排序與角色／作品 Hashtags 建議規劃（Roadmap）

> 定位：承接 `v0.7.0` 審閱面板，以本機 Metal Gemma 4 E4B 視覺推論加速選圖與標籤建議；所有建議皆標示 `needs_confirm=true`，**絕不未經確認寫入最終貼文或自動發佈**。

- **核心範圍（暫定，啟動 Stage 1 前再以 `/grill-me` 細化）**：
  - 批次圖片視覺品質／構圖／清晰度評分與輪播首圖推薦排序（保留原始檔名與原檔不動）。
  - 角色／作品／場景視覺辨識，產生候選 `extra_hashtags`（總標籤數仍嚴守 `<= 30` 與 `<= 2200` 字上限），併入草稿與 Web UI 供一鍵勾選套用。
  - **工具預算**：維持 `10 <= 10` MCP 工具（擴充草稿引擎或由本機審閱 Web UI 呼叫 `llama-server`）。
  - **隱私紅線**：全程 `127.0.0.1` 本機 Metal 推論，零雲端上傳圖片。

---

## `[v0.7.3]` 維運穩定度強化：Chrome 孤兒 PID 自癒、IG UI Selector 健康巡檢與 2027 場次日曆規劃（Roadmap）

> `/grill-me`（2026-12-23）規劃，排定於 `v0.7.2` 之後、`v0.8.0` 之前執行（原規劃編號 `v0.6.3` 順延重編），優先把日常維運穩定度打牢。

- **Chrome 孤兒 PID 自動偵測自癒 (`scripts/agy-daemon`, `scripts/start_chrome.sh`)**：
  - 解決 `chrome.pid` 遺失或 Chrome 自動重啟（如 `2026-12-22` 實測 PID `1109 → 32185`）導致 `./scripts/agy-daemon status` 誤顯示 `STOPPED` 問題。
  - `status` 與 `up social` 偵測 `9222` 已回應且行程符合 `--user-data-dir=<REPO_ROOT>/chrome-profile`（`ps -ww` + macOS `/private/*` 比對，絕不碰個人 Chrome）時，自動同步寫回 `.runtime/chrome.pid` 並回報 `RECOVERED_PID`；啟動前若遇指向不存在 PID 的 `Singleton*` 殘留鎖檔則安全清理。
- **IG UI Selector 唯讀健康巡檢 (`scripts/agy-daemon check-ui` / `src/platforms/instagram.py`)**：
  - 唯讀偵測目前可見 Chrome 內 IG Web 語系（EN / ZH-TW / JA）之關鍵側欄與導覽 selector（建立／搜尋／首頁／登入態），輸出 JSON 健檢報告與缺漏警告（**0 寫入、0 點擊發文**），避免 IG 前端改版直到發文當下才發現 `unknown_state`。
- **2027 台灣場次日曆擴充 (`config/events_calendar.yaml`)**：
  - 補齊 2027 全年台灣主要同人／Cosplay 場次（FF / CWT / CWT-T / CWT-K / PF / CCF），維持既定 YAML schema 與日期防錯驗證，同步涵蓋離線測試。

---

## `[v0.7.0]` 本機輕量審閱 Web UI（`127.0.0.1:8095`）暨 SHA-256 防重發歷史帳本規劃（Completed @ `CP-5`）

> `/grill-me`（2026-12-23）已鎖定架構、防重發策略與本機資安邊界；暫緩 Threads 多平台擴充。

- **架構與操作體驗**：
  - 沿用現有 FastAPI / uvicorn（無重型前端依賴），獨立綁定 **`127.0.0.1:8095`**，透過 **`./scripts/agy-daemon up ui`** 按需啟動、`down` 一併優雅釋放（不影響預設 `up` 零彈窗原則）。
  - 視覺化檢視 `./media_inbox/` 各批次縮圖輪播（含 `carousel_aspect_warning`）、EXIF 與場次比對結果、直接編修 `coser_handle` / `extra_hashtags` / `collaborator` / `photo_tag_scope` / `schedule_at`（回寫 `batch_meta.yaml` 或 `.runtime/drafts/`）。
  - 整合 `schedule_queue.json` 與 `publish_history.json` 任務狀態追蹤（`DRAFT` / `PENDING_APPROVAL` / `SCHEDULED` / `PUBLISHED` / `PAUSED_AUTH_REQUIRED`）。
- **防重發歷史帳本（不動原始照片）**：
  - **絕不搬移或刪除 `./media_inbox/` 內任何原始照片**。
  - 貼文進入 `PUBLISHED` 或 `ig_native` 排程確認後，以 `fcntl.flock` + `umask 077`（`0600`）寫入 `.runtime/publish_history.json`，記錄每批圖片之 SHA-256 集合指紋、`batch_id`、時間戳、帳號與狀態；後續掃描自動標記 `already_posted` 並預設跳過（仍支援顯式覆寫重新產草稿）。
- **本機資安防線**：
  - 強制綁定 `127.0.0.1:8095` + 每次啟動產生隨機 Session Token（`.runtime/ui.token`，`0600`）+ 嚴格 `Host` / `Origin` CSRF 檢核；所有縮圖讀取經 `MediaGuard` 防路徑穿越。
  - **嚴守兩階段紅線**：Web UI 僅將確認後的草稿送入 `social_stage_post` 顯示預覽截圖與單次 `confirm_token`，須再次點擊「確認排程／發佈」才呼叫 `social_publish_staged(confirm_token)`。

---

## `[v0.6.2]` IG 日文新版側欄相容修復（`svg[aria-label="投稿"]`）、離線貼文草稿自動生成與多批次預覽規劃（Completed @ `CP-5`）

本節為 `local-agent-up` **`v0.6.2`** 規劃基準：針對 `2026-12-22` 實機檢測 `./media_inbox/乙醚/{1,2,3}` 自動生成草稿能力時實證之三大缺口——(1) **已登入 IG 日文版側欄建立按鈕為 `svg[aria-label="投稿"]`（`CREATE_LABELS` 僅列 `作成/新規投稿/新しい投稿`），導致 `check_session()`、`social_read(target="inbox_search:乙醚")` 與 `social_stage_post()` 全面卡死在 `unknown_state`**、(2) **缺乏免開 Chrome 的獨立貼文草稿生成／落盤能力**（`render_template()` 目前綁死於需開 Chrome 且必填 `coser_handle` 的 `social_stage_post` 內，缺欄位即拋 `GuardError`）、(3) **`config/known_handles.yaml` 尚未建立且 `src/agent_core.py` 系統提示詞仍停在舊版**——規劃於**嚴守 `10 <= 10` MCP 工具預算**與唯讀／寫入權限邊界下補齊端到端自動草稿生成流水線。

### 1. 實機現況 vs `[v0.6.2]` 目標流程 (ASCII)

```text
[現況 — 2026-12-22 實測]
  ./media_inbox/乙醚/{1,2,3} (各 3 張 SONY ILCE-7M4)
    ├─ ✅ social_inspect_media (離線) -> 成功辨識 CWT74 Day1 (2026 Dec. 12), GPS 已脫敏
    ├─ ❌ social_read(target="session")          -> unknown_state (JA 側欄是 svg[aria-label="投稿"])
    ├─ ❌ social_read(target="inbox_search:乙醚") -> unknown_state, 0 位候選
    ├─ ❌ known_handles.yaml                     -> 未建立 (known_handles_path: null)
    └─ ❌ 獨立草稿工具 / dry_run                  -> 不存在 (缺 coser_handle 就拋 GuardError)

[目標 — v0.6.2 離線草稿 + JA 側欄修復]
  social_inspect_media(..., template_id="ig_cosplay_event_v1", include_draft_preview=True)
    ├─ [唯讀・0 Chrome・permissions.allow]
    │    ├─ 自動代入 EXIF + events_calendar.yaml (5/6 必填欄就緒)
    │    ├─ 優先查 config/known_handles.yaml (命中則 6/6 就緒，ready_to_stage=true)
    │    └─ 缺 coser_handle -> 產出含 @<TODO_COSER_HANDLE> 標記的草稿 + missing_fields 清單
    ▼
  social_read(target="session" | "inbox_search:<子目錄>")
    └─ 修復 svg[aria-label="投稿"] 精確側欄偵測 (避免誤撞 "再投稿" / "投稿をシェア") -> 取得 Top-5 候選
    ▼
  social_stage_post(..., dry_run=True)  [permissions.ask・0 Chrome・不發 confirm_token]
    └─ 完整驗證並寫入 .runtime/drafts/<batch_id>.{json,md} (0600，供人工審閱後再正式 stage)
```

### 2. `/grill-me` 已確認之自動化抓取傳入參數規格契約（2026-12-23 定案）

#### (A) 三層覆蓋優先序與雙層 `batch_meta.yaml` 繼承

```text
  [Layer 1 最高] MCP / CLI 顯式傳入參數
       ▲  (覆蓋)
  [Layer 2 中間] 目錄內選填 batch_meta.yaml（單檔 <= 64KB，yaml.safe_load，防 .. / symlink 逃逸）
       │          ├─ <grandchild>/batch_meta.yaml  (批次專屬，逐欄覆蓋父層)
       │          └─ <subdir>/batch_meta.yaml      (共用層，如 coser_handle / collaborator / schedule_start)
       ▲  (補齊)
  [Layer 3 自動] EXIF DateTimeOriginal ➔ config/events_calendar.yaml
                  ➔ config/known_handles.yaml (僅作 suggested_coser_handle，不自動定案)
                  ➔ 範本預設 (collaborator="yaru_tsukumo", aspect_ratio="original", schedule_mode="ig_native")
```

#### (B) `batch_meta.yaml` 允許欄位白名單（未知欄位立即拋 `GuardError`）

| 欄位 | 型別 / 預設 | 說明與驗證 |
| :--- | :--- | :--- |
| `template_id` | `str`（預設 `"ig_cosplay_event_v1"`） | 須存在於 `templates/`，否則拋 `GuardError` |
| `coser_handle` | `str \| null` | 不含 `@`，須符合 `^[A-Za-z0-9._]{1,30}$`（禁 `..`/結尾 `.`） |
| `year` / `month_abbr` / `day` | `int` / `str` / `int` | 選填覆蓋；若與 EXIF 不一致則採顯式值並附 `warnings` + `ready_to_stage=false` |
| `event_code` / `day_num` | `str` / `int` | 場次覆蓋（如 `"CWT74"` / `1`）；衝突處理同上 |
| `extra_hashtags` | `list[str]`（預設 `[]`） | 逐欄覆蓋父層；合併後總數 `<= 30` 且總字數 `<= 2200` |
| `collaborator` | `str \| null` | 預設 `"yaru_tsukumo"`；設 `""` 或 `null` 可關閉 |
| `photo_tag_handle` | `str \| null` | 未指定時預設對齊 `coser_handle`；顯式 `""`/`null` 可停用 |
| `photo_tag_scope` | `"first" \| "all"` | 預設 `"first"` |
| `aspect_ratio` | `"original" \| "1:1" \| "4:5" \| "16:9"` | 預設 `"original"` |
| `schedule_mode` | `"ig_native" \| "local_queue"` | 預設 `"ig_native"` |
| `schedule_at` | ISO-8601 `str \| null` | 預設 `null`（待確認）；優先於自動錯開計算 |
| `schedule_start` | ISO-8601 `str \| null` | 僅與 `schedule_interval_hours` 併用時，對同 `<subdir>` 多批依字典序自動錯開計算建議 `schedule_at` |
| `schedule_interval_hours` | `int \| float \| null` | 須 `> 0`（如 `24`）；單獨傳入或 `<= 0` 拋 `GuardError` |

> 註：`batch_meta.yaml` **不計入**輪播圖影張數（`1..10`）亦不會被當作上傳素材；若 `batch_meta.yaml` 指向 `media_inbox/` 以外或為逃逸 symlink，一律拋 `GuardError`。

#### (C) MCP 工具傳入參數介面（嚴守 `10 <= 10` 工具 / 單描述 `<= 320` 字）

- **`social_inspect_media`**（`permissions.allow`，維持預設 **100% 離線・0 Chrome**）：
  - 既有：`path: str | None = None`、`include_camera_exif: bool = True`
  - 新增選填：`include_draft_preview: bool = False`、`template_id: str | None = None`、`auto_search_ig: bool = False`（僅設 `true` 且缺 `coser_handle` 與未命中 `known_handles.yaml` 時，才連既有 `127.0.0.1:9222` 抓 Top-5 候選；絕不自動彈出 Chrome，遇 `login_required`/2FA 暫停回報）、`schedule_start: str | None = None`、`schedule_interval_hours: float | None = None`。
  - 註：若 `coser_handle` 僅由 `known_handles.yaml` 命中，回填 `suggested_coser_handle` 並保持草稿為 `@<TODO_COSER_HANDLE>` + `needs_confirm=true` + `ready_to_stage=false`。
- **`social_stage_post`**（`permissions.ask`）：
  - 新增選填：`dry_run: bool = False`（為 `true` 時免開 Chrome、免上傳、不發 `confirm_token`，依三層優先序驗證並寫入 `.runtime/drafts/<slug>.{json,md}` mode `0600`，回傳 `status="draft_saved"`）。

### 3. 功能需求 (`FR-01` ~ `FR-05`)

- **`FR-01` IG 日文新版側欄相容修復 (`src/platforms/instagram.py`)**：
  - `check_session()` 新增**精確限定**之側欄建立圖示選擇器 `svg[aria-label="投稿"]`（及 `a[aria-label="投稿"]` / `[role="link"][aria-label="投稿"]`；**嚴禁使用寬鬆 `button:has-text("投稿")`**，防止誤中動態牆的「再投稿」或「…の投稿をシェア」）。
  - 保留既有 EN / ZH-TW / JA `CREATE_LABELS` 作為回退；針對點擊 `svg[aria-label="投稿"]` 後可能直接開啟 Create Modal 或展開子選單（「投稿」/「Live」）兩種 DOM 行為皆做確定性判斷。
  - 針對實機 JA 側欄確認 `svg[aria-label="検索"]` 可正常觸發 `search_accounts()` 並回傳候選清單（遇 `login_required`/2FA 仍維持立即暫停）。
- **`FR-02` 獨立離線草稿引擎與 `batch_meta.yaml` 載入器 (`src/social/draft_builder.py`)**：
  - 新增 `load_batch_meta(subdir, grandchild, inbox_root)`：載入雙層 `<subdir>/batch_meta.yaml` ＋ `<grandchild>/batch_meta.yaml`（`<= 64KB`、`yaml.safe_load`、白名單校驗、未知欄位／非法格式／路徑穿越／逃逸 symlink 立即拋 `GuardError`；`batch_meta.yaml` 不計入輪播媒體上限）。
  - 新增 `build_batch_draft(...)`：套用「MCP/CLI 顯式參數 ＞ `batch_meta.yaml` ＞ 自動抓取（EXIF / `events_calendar.yaml` / `known_handles.yaml` / 範本預設）」三層優先序。若 `known_handles.yaml` 命中僅列為 `suggested_coser_handle`（`needs_confirm=true`、`ready_to_stage=false`）；若 `batch_meta.yaml` 與 EXIF 日期／場次衝突則採顯式值並寫入 `warnings` + `ready_to_stage=false`；若同時提供 `schedule_start` + `schedule_interval_hours`（`> 0`）則依批次字典序計算建議 `schedule_at`（否則維持 `null`、`schedule_mode="ig_native"`）。
  - 若缺漏必填欄位（例如 `coser_handle`），回傳 `status="needs_input"`、`missing_fields`、`draft_caption`（以 `<TODO_COSER_HANDLE>` 清楚標記待補位）與 `carousel_aspect_warning`，**不拋出 `GuardError`**。
  - 提供 `save_draft_bundle(draft, drafts_dir)`：於 `.runtime/drafts/` 以 `umask 077`（`0600`）原子寫入 `<slug>.json` 與 `<slug>.md`（阻擋 `..` 與 symlink 逃逸），絕不產生 `confirm_token`。
- **`FR-03` MCP 工具零增量整合 (`src/mcp_social_server.py`)**：
  - 嚴格維持 **`10 <= 10` MCP 工具預算**與單工具描述 **`<= 320` 字元**（不新增第 11 個工具）：
    - `social_inspect_media`（維持 `permissions.allow`，預設 100% 離線 `0` Chrome）：新增選填 `include_draft_preview: bool = False`、`template_id: str | None = None`、`auto_search_ig: bool = False`（僅 `true` 且缺 `coser_handle`＋未命中 `known_handles.yaml` 時才連既有 `9222` 抓 Top-5 候選，絕不自動彈窗）、`schedule_start: str | None = None`、`schedule_interval_hours: float | None = None`；不寫檔。
    - `social_stage_post`（維持 `permissions.ask`）：新增選填 `dry_run: bool = False`；為 `true` 時免開 Chrome、免上傳、不註冊 `confirm_token`，直接呼叫 `draft_builder` 驗證並寫出 `.runtime/drafts/<batch_id>.{json,md}`（`0600`）回傳 `status="draft_saved"`。
- **`FR-04` 常用 Coser 對照範本與 SDK 提示同步 (`config/known_handles.yaml.example`, `src/agent_core.py`)**：
  - 新增 `config/known_handles.yaml.example` 示範格式（`handles:` 映射顯示名稱／別名／角色至 `@handle`），不追蹤個人實際名單進 Git。
  - 更新 `src/agent_core.py` `LOCAL_SYSTEM_INSTRUCTIONS` 補齊 `social_inspect_media`、`inbox_search:`、`ServerName="social_browser"` 與「先草稿預覽 ➔ 人工確認 ➔ 暫存 `confirm_token`」流程。
- **`FR-05` 文件與離線測試同步 (`README.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `tests/`)**：
  - 補充離線草稿預覽與 `dry_run=True` 操作指令；新增 JA `svg[aria-label="投稿"]`（含不誤中「再投稿」/「投稿をシェア」負面測試）、`draft_builder` 缺欄標記、`0600` 落盤防逃逸、`10 <= 10` 工具預算與 `dry_run` 零 Chrome/零 `confirm_token` 測試。

### 4. 七大類邊界條件 (`EC-01` ~ `EC-16`)

1. **空值／缺失**：`EC-01` `coser_handle` 缺漏時 `build_batch_draft` 回 `status="needs_input"` 與 `missing_fields=["coser_handle"]`（不崩潰）；`EC-02` `config/known_handles.yaml` 不存在或 `known_handles_path: null` 時安全回傳空候選，不影響離線草稿生成。
2. **極大值／溢位**：`EC-03` 單批 `> 10` 張圖時標記 `exceeds_carousel_limit=true` 與 `ready_to_stage=false`（`dry_run=True` 拒絕標示就緒）；`EC-04` `extra_hashtags` 合併後超過 `30` 個或總字數 `> 2200` 時明確回報驗證錯誤。
3. **非法格式**：`EC-05` `batch_id` 或草稿檔名含 `..`/`/` 或 symlink 逃逸出 `.runtime/drafts/` 時拋 `GuardError`；`EC-06` 傳入未知 `template_id` 時回報明確錯誤不產生損毀檔案。
4. **逾時／斷線**：`EC-07` Chrome CDP 未啟動時 `social_inspect_media(include_draft_preview=True)` 與 `social_stage_post(dry_run=True)` 仍 `100%` 離線成功（`0` Chrome 連線）；`EC-08` `check_session()` 在 JA IG 頁未見建立按鈕且見登入 CTA 時仍正確回 `login_required`，不誤判 `authenticated`。
5. **資料遺失／損毀**：`EC-09` 圖片缺 EXIF 或場次日曆無對應時，草稿將 `year/month_abbr/day/event_code/day_num` 列入 `missing_fields` 並標註 `<TODO_*>`；`EC-10` 單批損毀圖片不阻塞其餘批次草稿生成。
6. **併發／冪等**：`EC-11` 重複執行 `save_draft_bundle` 同一 `batch_id` 採原子寫入覆蓋不殘留半成品；`EC-12` 多次 `include_draft_preview=True` 呼叫維持 100% 唯讀無磁碟副作用。
7. **權限／風控**：`EC-13` `svg[aria-label="投稿"]` 精確選擇器絕不誤點動態牆「再投稿」或「投稿をシェア」，`dry_run=True` 與 `draft_preview` **絕不發出 `confirm_token`** 且絕不自動呼叫 `social_publish_staged`；`EC-14` `.runtime/drafts/*` 強制 `0600`（`umask 077`），MCP 工具數維持 `10 <= 10` 且單描述 `<= 320` 字；`EC-15` `batch_meta.yaml` 含未知欄位、超過 `64KB`、`schedule_interval_hours <= 0`／缺 `schedule_start`、或為指向 `media_inbox/` 外之 symlink 時立即拋 `GuardError`（且合法 `batch_meta.yaml` 不計入 `1..10` 張輪播媒體上限）；`EC-16` `batch_meta.yaml` 日期／場次與圖片 EXIF 衝突時，採顯式值並寫入 `warnings` + `ready_to_stage=false` 待人工確認，`auto_search_ig=False` 時 `0` Chrome 連線。

### 5. 非功能需求 (`NFR-01` ~ `NFR-04`)

- `NFR-01`：MCP 總工具數維持 `10 <= 10`，單工具描述 `<= 320` 字元；`social_inspect_media` 預設 `auto_search_ig=False` 維持 100% 離線唯讀。
- `NFR-02`：Stage 5 實機對已登入 JA IG 執行 `social_read(target="session")` 回傳 `authenticated`、`social_read(target="inbox_search:乙醚")` 正常回傳候選或 `no_results`（非 `unknown_state`），並針對 `./media_inbox/乙醚/{1,2,3}` 產出 3 批離線草稿。
- `NFR-03`：全專案行覆蓋率 `>= 80%`、核心模組 `>= 90%`、`EC` 16/16 `100%`、R3 雙跑 `0` Flaky。
- `NFR-04`：Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium、`0` 豁免。

### 6. 建議階段 2 平行 Worktree DAG (`T-621` ~ `T-625`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-621`** | Batch 1 | `W3_CODER` | `src/platforms/instagram.py` | 修復 JA IG 側欄 `svg[aria-label="投稿"]` 精確選擇器（含直接開 Modal／展開子選單雙分支，不誤撞「再投稿」/「投稿をシェア」） |
| **`T-622`** | Batch 1 | `W3_CODER` | `src/social/draft_builder.py`, `src/social/inbox_discovery.py`, `config/known_handles.yaml.example`, `src/agent_core.py` | 新增雙層 `batch_meta.yaml` 載入器（白名單/<=64KB/防逃逸/不計輪播上限）與離線草稿引擎（三層優先序、缺欄 `<TODO_*>`、`schedule_start`+`interval` 錯開、`0600` 原子落盤）、`known_handles.yaml.example` 與同步 `agent_core.py` 系統提示 |
| **`T-623`** | Batch 2 | `W3_CODER` | `src/mcp_social_server.py`, `README.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md` | 串接 `social_inspect_media(include_draft_preview, template_id, auto_search_ig, schedule_start, schedule_interval_hours)` 與 `social_stage_post(dry_run=True)`（維持 `10 <= 10` 工具 / `<= 320` 字）並同步文件 |
| **`T-624`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |
| **`T-625`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_v062_draft_and_ja_nav.py`, `docs/03_test_plan.md` | 撰寫 JA 側欄精確比對、雙層 `batch_meta.yaml`、三層優先序、衝突 `warnings`、`schedule_start` 錯開、`auto_search_ig` 預設離線、`dry_run` 防逃逸與 `EC-01`~`EC-16` 離線測試套件 |

---

## `[v0.6.1]` 取消全域安裝收斂專案邊界、`gemini_bridge` MCP ServerName 防呆與 `social_inspect_media` 權限白名單修復規劃（Completed @ `CP-5`）

本節為 `local-agent-up` **`v0.6.1`** 規劃基準：針對實機操作 `v0.6.0` 與 `log/Log_premission_denied_20261218.log` 發現之三大痛點——(1) 全域安裝 `~/.local-agent-up/` 與專案目錄 `./media_inbox/` 雙軌並存導致 `MediaGuard` 跨目錄權限衝突、(2) `agy-local-settings.json` 的 `permissions.allow` 漏列 `mcp(social_browser/social_inspect_media)`、(3) **`src/gemini_bridge.py` 粗暴截斷 `combined[:3200]` 切掉 `<mcp_servers>` 區塊，導致 Gemma 4 幻覺傳入 `ServerName="social_tools"` 被 `agy` CLI 全部阻擋**——全面**取消全域安裝**收斂至專案自包含邊界，並從根源修復 Bridge 的 MCP ServerName 保留與自動正規化。

### 1. Before / After 執行邊界對比 (ASCII)

```text
[Before — v0.5.0/v0.6.0 全域安裝雙軌衝突]
  ~/.local-agent-up/ (venv, config.yaml, media_inbox/, agy-local-settings.json [漏 social_inspect_media])
  ~/.local/bin/{agy-daemon, agy-local, llama-local}
  ~/.gemini/config/mcp_config.json (全域註冊)
        ▲  ❌ 使用者把照片放進 <repo>/media_inbox/ ➔ MediaGuard 判定 outside ~/.local-agent-up/media_inbox/
        └─ ❌ Gemma 4 呼叫 social_inspect_media ➔ permissions.allow 漏列被擋

[After — v0.6.1 專案自包含單一範圍 (Project-Scoped Only)]
  <REPO_ROOT>/
   ├─ .venv/                       (專案唯一 Python 3.12 執行環境，無 ~/.local-agent-up/venv 複製)
   ├─ scripts/agy-daemon           (直接讀寫 <REPO_ROOT>/.runtime/{*.pid, logs/, screenshots/, schedule_queue.json [0600]})
   ├─ scripts/agy-local            (直接載入 <REPO_ROOT>/.runtime/agy-local-settings.json，唯讀 Fail-Fast <= 0.5s)
   ├─ scripts/start_chrome.sh      (直接使用 <REPO_ROOT>/chrome-profile/，嚴格比對隔離個人 Chrome)
   ├─ config/settings.yaml         (單一組態來源：media_inbox=./media_inbox、events_calendar=./config/events_calendar.yaml)
   ├─ media_inbox/                 (唯一媒體白名單收件匣，支援 <子目錄>/<孫目錄> 多批次佇列)
   ├─ templates/                   (ig_cosplay_event_caption.yaml & ig_cosplay_event_post_prompt.md)
   └─ .runtime/agy-local-settings.json
       └─ permissions.allow 完整收錄 5 個唯讀 MCP 工具：
          ├─ mcp(social_browser/social_read)
          ├─ mcp(social_browser/social_inspect_media)  ◄── 補齊！
          ├─ mcp(social_browser/browser_open)
          ├─ mcp(social_browser/browser_snapshot)
          └─ mcp(social_browser/browser_screenshot)
```

### 2. 功能需求 (`FR-01` ~ `FR-04`)

- **`FR-01` 取消全域安裝並收斂為專案初始化腳本 (`scripts/setup_mac.sh`, `scripts/install_global.sh`, `AGENTS.md`)**：
  - 取消建立 `~/.local-agent-up/`、`~/.local/bin/{agy-daemon,agy-local,llama-local}` 全域 symlink 與 `~/.gemini/skills/social-browser/` 全域複製（移除或將 `scripts/install_global.sh` 改為/替換為專案內初始化腳本 `scripts/setup_project.sh`，並提供可選 `--cleanup-global` 協助安全移除舊版 `~/.local/bin/` symlink，**絕不刪除使用者既有 `chrome-profile` 與模型快取**）。
  - 專案內 MCP 設定指向 `<REPO_ROOT>/.venv/bin/python -m src.mcp_social_server`（帶 `LOCAL_AGENT_CONFIG=<REPO_ROOT>/config/settings.yaml`），不再污染全域 `~/.local-agent-up/`。
  - 補齊 `.runtime/agy-local-settings.json`（及產生邏輯）之 `permissions.allow` 清單，納入 **`"mcp(social_browser/social_inspect_media)"`**，確保 Gemma 4 呼叫 5 個唯讀 MCP 工具皆零阻擋，同時保留 5 個寫入／動作工具（`browser_act`, `browser_upload`, `social_stage_post`, `social_publish_staged`, `social_schedule_manage`）於 `permissions.ask`。
- **`FR-02` `scripts/agy-daemon`、`scripts/agy-local`、`scripts/start_chrome.sh` 全面改以專案根目錄為預設邊界**：
  - `LOCAL_AGENT_HOME` 預設改為專案根目錄 `$REPO_ROOT`（不再預設 `$HOME/.local-agent-up`）；所有執行期檔（`*.pid`, `logs/`, `screenshots/`, `schedule_queue.json` `0600`）集中於 `<REPO_ROOT>/.runtime/`（已列 `.gitignore`）。
  - `VENV_PYTHON` 預設改為 `<REPO_ROOT>/.venv/bin/python`；`CHROME_PROFILE_DIR` 預設改為 `<REPO_ROOT>/chrome-profile`（`down chrome` 仍嚴格比對 `--user-data-dir=<REPO_ROOT>/chrome-profile`，100% 不誤殺個人 Chrome）。
  - `scripts/agy-local` 預設讀取 `<REPO_ROOT>/.runtime/agy-local-settings.json`，維持 `<= 0.5s` 唯讀 Fail-Fast 與 `--with-llm` / `--with-social` / `--sdk` 旗標。
  - 模型快取 `HF_HOME` 維持預設或可選指向專案 `.runtime/hf-cache`（由環境變數覆寫），不再寫入 `~/.local-agent-up/`。
- **`FR-03` `gemini_bridge.py` 保留 `<mcp_servers>` 與 `ServerName="social_browser"` 雙重防呆 (`src/gemini_bridge.py`)**：
  - `extract_system_text()` 於 `slim_system_prompt=True` 截斷長系統提示詞時，先以正規式擷取並**完整保留原始 `<mcp_servers>...</mcp_servers>` 區塊**（絕不因 `max_system_chars` 截斷而遺失伺服器名稱）。
  - 於 `slim_footer` 明確註記：`When calling call_mcp_tool, ALWAYS set ServerName="social_browser"`，並補列 `social_inspect_media`。
  - 於 `openai_response_to_gemini()`（及串流 SSE tool call 轉換）加入防呆正規化：當偵測到 `call_mcp_tool` 之 `ToolName` 屬於本專案已知 10 個 `social_*` / `browser_*` 工具，但模型幻覺傳入錯誤 `ServerName`（如 `social_tools`、`mcp_social_browser` 或空值）時，自動修正為 `"social_browser"`（不影響其他未知 MCP 伺服器之合法呼叫）。
- **`FR-04` 組態與路徑解析一致化 (`config/settings.yaml`, `src/config.py`)**：
  - 確認 `config/settings.yaml` 所有相對路徑（`media_inbox`, `.runtime/screenshots`, `.runtime/schedule_queue.json`, `chrome-profile`, `templates`, `config/events_calendar.yaml`）均以專案根目錄解析，杜絕全域與專案路徑分歧導致 `MediaGuard` 誤擋。
- **`FR-05` 文件、Prompt 與測試同步 (`README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `AGENTS.md`, `tests/`)**：
  - 更新所有文件指令由全域 `agy-daemon` / `~/.local-agent-up/media_inbox/` 改為專案內 `./scripts/agy-daemon`、`./scripts/agy-local` 與 `./media_inbox/`。
  - 更新 `tests/test_native_daemon_cli.py` 與 `tests/test_guards_and_bridge.py` 驗證專案自包含邊界、`permissions.allow` 必含 `mcp(social_browser/social_inspect_media)`、`<mcp_servers>` 截斷保留、`call_mcp_tool` `ServerName` 自動正規化、10 工具預算與個人 Chrome 隔離保護。

### 4. 七大類邊界條件 (`EC-01` ~ `EC-16`)

1. **空值／缺失**：`EC-01` 未設定 `LOCAL_AGENT_HOME` 時自動解析為專案根目錄 `$REPO_ROOT`（絕不回退建立 `~/.local-agent-up/`）；`EC-02` `.runtime/` 或 `.runtime/schedule_queue.json` 缺失時自動初始化並強制 `0600`。
2. **極大值／溢位**：`EC-03` 服務啟動逾時（`llama` 90s / `bridge`/`chrome` 15s / `scheduler` 10s）明確回非零碼與 `.runtime/logs/<svc>.log` 路徑；`EC-04` 截圖與日誌集中寫入 `<REPO_ROOT>/.runtime/` 且全數列於 `.gitignore` 不污染 Git。
3. **非法格式**：`EC-05` 非法 `agy-daemon` 子指令或服務目標回非零碼與 Usage；`EC-06` 傳入專案 `./media_inbox/` 以外路徑（含舊 `~/.local-agent-up/media_inbox/` 或 `..`）時 `MediaGuard` 明確拋 `GuardError`。
4. **逾時／斷線**：`EC-07` `llama` 回傳 `503` 時 `agy-local` 於 `<= 0.5s` 回報 `LOADING` 退出；`EC-08` `social` 未啟動時 `social_read` 提示執行 `./scripts/agy-daemon up social`，而 `social_inspect_media` 仍可純離線 0 Chrome 執行。
5. **資料遺失／損毀**：`EC-09` `.runtime/*.pid` 殘留 stale PID 自動清理；`EC-10` 重跑專案初始化腳本時 100% 保留既有 `chrome-profile/`、`media_inbox/`、`.runtime/schedule_queue.json` 與 `config/settings.yaml`。
6. **併發／冪等**：`EC-11` 重複執行 `./scripts/agy-daemon up` / `down` 100% 冪等；`EC-12` 專案 `.venv` MCP 與 `scheduler` 併發讀寫 `.runtime/schedule_queue.json` 維持 `fcntl.flock` 與 `0600`。
7. **權限／風控**：`EC-13` `down chrome` 嚴格比對 `--user-data-dir=<REPO_ROOT>/chrome-profile`，絕不誤殺個人 Chrome；`EC-14` `.runtime/agy-local-settings.json` 必將 5 個唯讀工具（含 `mcp(social_browser/social_inspect_media)`）列於 `permissions.allow`、5 個寫入／動作工具列於 `permissions.ask`，且維持 `10 <= 10` MCP 工具（單描述 `<= 320` 字）與兩階段 `confirm_token`；`EC-15` 系統提示詞超過 `max_system_chars` 截斷時仍 100% 保留 `<mcp_servers>` 區塊；`EC-16` 模型對已知 10 工具誤傳 `ServerName="social_tools"` 時 Bridge 自動修正為 `"social_browser"`，但對非本專案未知工具之 `ServerName` 保持原樣不誤改。

### 4. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：專案初始化後 **0 檔案**寫入 `~/.local-agent-up/` 或 `~/.local/bin/`，所有狀態嚴格自包含於 `<REPO_ROOT>`。
- `NFR-02`：`./scripts/agy-local` 唯讀健康預檢 `<= 0.5s` 且 0 非預期 Chrome 彈窗。
- `NFR-03`：全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、14 項邊界對應率 `100%`。
- `NFR-04`：Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、`0` 豁免。
- `NFR-05`：Stage 5 實測專案 `.venv` 連續 3 次 `8080`/`8090` HTTP `200 OK`、3 次 10 工具 MCP stdio 交握與 `social_inspect_media` 直接讀取 `./media_inbox/` 零權限阻擋通過。

### 5. 建議階段 2 平行 Worktree DAG (`T-611` ~ `T-615`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-611`** | Batch 1 | `W3_CODER` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | 預設邊界改為專案 `$REPO_ROOT`（`.venv/`、`.runtime/`、`chrome-profile/`、`config/settings.yaml`），保留個人 Chrome 隔離與冪等 |
| **`T-612`** | Batch 1 | `W3_CODER` | `scripts/install_global.sh`, `scripts/setup_mac.sh`, `config/settings.yaml`, `src/gemini_bridge.py` | 取消全域安裝改為專案內初始化，產生 `.runtime/agy-local-settings.json`（`permissions.allow` 補齊 `social_inspect_media`）；修復 `gemini_bridge.py` 保留 `<mcp_servers>` 與 `ServerName="social_browser"` 防呆正規化 |
| **`T-613`** | Batch 2 | `W3_CODER` | `AGENTS.md`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md` | 同步所有文件與 Prompt 為專案自包含路徑（`./scripts/agy-daemon`、`./media_inbox/`） |
| **`T-614`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |
| **`T-615`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_native_daemon_cli.py`, `tests/test_guards_and_bridge.py`, `docs/03_test_plan.md` | 更新專案自包含邊界、`permissions.allow` 含 `social_inspect_media`、`gemini_bridge` `<mcp_servers>` 保留與 `ServerName` 正規化測試（`EC-01`~`EC-16`） |

---

## `[v0.6.0]` EXIF/媒體檢視 MCP 工具（`social_inspect_media`）、子目錄找 Coser、孫目錄多批次佇列暨照片自動標記規劃（Completed @ `CP-5`）

本節為 `local-agent-up` **`v0.6.0`** 規劃基準：針對 [`templates/ig_cosplay_event_caption.yaml`](file:///Users/yaru/Desktop/side-project/local-agent-up/templates/ig_cosplay_event_caption.yaml) 補齊四大實戰能力——(1) **新增第 10 個本機唯讀 MCP 工具 `social_inspect_media`（免開 Chrome 毫秒讀取圖片 EXIF、解析拍攝日期／相機鏡頭／解析度、自動脫敏 GPS、反查 `events_calendar.yaml` 場次並掃描 `<子目錄>/<孫目錄>` 批次佇列）**、(2) **以 `media_inbox/<子目錄名稱>` 預設自動執行 IG 搜尋查找候選 Coser 人選**（搭配 `/grill-me` 人工確認，絕不盲猜誤標）、(3) **`photo_tag_handle` 照片內人像自動標記**、(4) **多張照片原生輪播（Carousel）10 張上限與直橫比例防錯**，嚴格守住 Gemma 4 E4B **`10 <= 10` 工具上限（單描述 `<= 320` 字）** 與 **`social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)`** 兩階段紅線。

### 1. EXIF MCP × 子目錄找人 × 孫目錄多批次 × 照片自動標記控制流圖 (ASCII)

```text
  ~/.local-agent-up/media_inbox/<子目錄 (Coser)>/   (例: FF47_D3_nozomi/ 或 希美/)
        │  ├─ 無孫目錄 ──► 單一批次貼文 (該子目錄內 1~10 張圖)
        │  └─ 有孫目錄 ──► 每個 <孫目錄> 判定為獨立貼文批次，依字典序進入批次佇列逐批處理
        │                  例: <子目錄>/set1_角色A/ (Batch #1) ➔ <子目錄>/set2_角色B/ (Batch #2)
        │
        ▼  [0] 本機離線 MCP 工具: social_inspect_media(target_path=None, include_camera_exif=True)
        │       ├─ 免開 Chrome！透過 Pillow 讀取每張圖 EXIF (DateTimeOriginal / 相機鏡頭 / 解析度 / 比例)
        │       ├─ 隱私保護：預設自動剝離 GPSInfo 經緯度，防私密座標外洩
        │       ├─ 自動反查 config/events_calendar.yaml ➔ 產出 year/month_abbr/day/event_code/day_num
        │       └─ 產出多批次佇列 (Batch #1, #2...)、直橫混圖警示與建議搜尋詞 coser_search_query
        │
        ▼  [1] 子目錄名稱 IG 搜尋候選 Coser (預設自動執行: social_read target="inbox_search:<子目錄>")
        │       ├─ 先查 config/known_handles.yaml 快取 + 再走 IG Web 搜尋欄 (EN/ZH/JA)
        │       └─ 回傳 Top-5 候選 (@handle / 顯示名稱 / 簡介) ──► /grill-me 交由人類擇定 coser_handle
        │
        ▼  [2] 逐批佇列處理 (Batch #1 ➔ Batch #2 ➔ ...)
        │       ├─ MediaGuard 驗證該批 1 <= N <= 10 張（嚴防 .. / symlink 逃逸，最大深度 2 層）
        │       ├─ 範本渲染 (ig_cosplay_event_v1) + 預設照片自動標記 (photo_tag_handle=coser_handle)
        │       └─ 該批獨立產出預覽截圖 + verification_report + 專屬 confirm_token ──► 人類逐批核可後才 publish
```

### 2. 功能需求 (`FR-01` ~ `FR-06`)

- **`FR-00` EXIF 讀取模組與第 10 個唯讀 MCP 工具 `social_inspect_media` (`src/social/exif_reader.py`, `src/mcp_social_server.py`)**：
  - **獨立 EXIF 讀取引擎（`src/social/exif_reader.py`）**：
    - 透過 `Pillow` 讀取 `media_inbox/` 內指定單檔、目錄或全部收件匣圖片之結構化中繼資料：
      - 拍攝時間：`datetime_original`（優先 `DateTimeOriginal` ➔ `DateTimeDigitized` ➔ `DateTime`），自動解析為 `year`、`month_abbr`（含句點）、`day` 與 `exif_status`（`"ok"` | `"missing"` | `"corrupted"`）。
      - 影像幾何：`width`、`height`、`aspect_ratio`、`orientation`（`"portrait"` | `"landscape"` | `"square"`，已考量 EXIF `Orientation` 旋轉標籤）。
      - 相機拍攝資訊（選配 `include_camera_exif=True`）：`camera_make`、`camera_model`、`lens_model`、`focal_length`、`f_number`、`exposure_time`、`iso`。
      - **隱私防洩漏紅線**：強制**預設剔除 `GPSInfo`（經緯度座標）**，回傳 `gps_stripped: true`，絕不將私密拍攝地點座標洩漏至 LLM 上下文或貼文文案。
    - 整合 `config/events_calendar.yaml` 自動反查，回傳 `matched_event`（`event_code`、`day_num`、`event_name`、`calendar_status`）。
  - **MCP 工具介面設計（`social_inspect_media`，第 10 個工具，總數 `10 <= 10`，描述 `<= 320` 字）**：
    - 簽名：`social_inspect_media(path: str | None = None, include_camera_exif: bool = True) -> str`（JSON 字串）。
    - 行為：純本機唯讀、**不需啟動 Chrome CDP**、嚴格經 `MediaGuard` 驗證路徑限於 `media_inbox/` 內（阻擋 `..` 與 symlink 逃逸）。
    - 傳入 `path=None` 或目錄時，同步呼叫 `inbox_discovery` 回傳完整 `<子目錄>` ➔ `<孫目錄>` 批次佇列、每張圖 EXIF、直橫比例警示與建議 Coser 搜尋詞；傳入單一檔名時回傳該圖詳細 EXIF 與場次反查結果。

- **`FR-01` 照片人像自動標記 — 預設啟用 (`src/platforms/instagram.py`, `src/platforms/base.py`)**：
  - `stage_post(...)` 新增選填參數 `photo_tag_handles: list[str] | None = None`（**預設啟用**：於 `ig_cosplay_event_v1` 範本發文流程中，若未顯式傳入 `photo_tag_handles=[]` 關閉，預設自動帶入已確認之 `coser_handle` 進行照片標記）與 `photo_tag_scope: "first" | "all" = "first"`（輪播預設標記第 1 張，可選切換輪播箭頭標記全部）。
  - 於 IG Web 發文 Modal 的「撰寫說明文字（Caption & Details）」畫面左側預覽圖點擊安全標記座標（預設圖片中心 `(50%, 50%)` 避開邊緣與輪播左右箭頭），支援 **EN / ZH-TW / JA** 三語系搜尋框（「Search / 搜尋 / 検索」），僅在**大小寫無關精確匹配** `@handle` 時點擊綁定；若搜尋逾時（`<= 2.0s`）或無精確匹配則按 `Escape` 收合並於結果回報 `photo_tag_status="manual_required"` 與詳細原因，絕不靜默失敗或誤標他人。
- **`FR-02` IG 原生多圖輪播（Carousel）防錯檢核 (`src/browser/guards.py`, `src/social/verifier.py`)**：
  - `MediaGuard.validate_media_paths()` 加入可組態單篇媒體上限（預設 `max_carousel_items = 10`），超過 10 張明確拋出 `GuardError`。
  - `src/social/verifier.py` 透過 `Pillow` 讀取全部圖片尺寸，若多圖輪播同時混用直式與橫式（或長寬比差異超過閾值），於 `verification_report` 寫入 `carousel_aspect_warning` 提醒人類檢視首張 `original` 統一裁切效果；同時支援對 `photo_tag_handles` 執行帳號存在性預檢。
- **`FR-03` 範本引擎銜接與 MCP 10 工具預算控制 (`src/social/template_engine.py`, `src/mcp_social_server.py`)**：
  - `RenderedCaption` 輸出結構補齊 `photo_tag_handle: str | None`（讀取自 `template_vars` 或範本預設值），並經 `validate_and_normalize_mention` 驗證格式。
  - 加上 `FR-00` 新增之 `social_inspect_media` 後，嚴格控制總工具數為 **`10 <= 10`**（絕不超過 10 個工具，單工具描述 `<= 320` 字元）；`social_stage_post` 支援由範本自動帶入 `photo_tag_handle`（或由呼叫端顯式覆寫），並於回傳結構附上 `photo_tag_status`、`tagged_handles` 與 `carousel_aspect_warning`。
- **`FR-04` 以 `media_inbox` 下一層子目錄名稱執行 IG 搜尋查找候選 Coser — 預設啟用 (`src/social/inbox_discovery.py`, `src/platforms/instagram.py`, `src/mcp_social_server.py`)**：
  - **預設自動執行策略**：每當偵測到待發照片位於 `media_inbox/<子目錄名稱>/` 且使用者尚未顯式指定 `coser_handle` 時，**預設自動執行**子目錄名稱解析與 IG 搜尋候選 Coser（若照片直接置於 `media_inbox/` 根目錄則略過搜尋改以 `/grill-me` 詢問；支援 `auto_search_coser: true` 預設組態開關）。
  - **子目錄掃描與查詢詞萃取（`src/social/inbox_discovery.py`）**：安全列舉 `media_inbox/` 下一層子目錄（僅一層、經 `MediaGuard` 阻擋 symlink 逃逸與 `..` 路徑穿越）；從子目錄名稱（如 `nozomi_cosp`、`FF47_D3_希美`、`20260823_FF47_nozomi`）自動剝離日期（`YYYYMMDD`/`YYYY-MM-DD`）與場次代號（`FF47`/`CWT73`/`Day3`/`D3`，並同步回傳推導的 `event_hint`/`day_hint`），保留核心 Coser 名稱作為搜尋關鍵字 `query`；若存在 `config/known_handles.yaml`，優先比對別名／角色並將命中項置頂。
  - **孫目錄多批次貼文佇列偵測（`src/social/inbox_discovery.py`）**：
    - 掃描 `media_inbox/<子目錄>/` 時，若偵測到其下存在**孫目錄（`<子目錄>/<孫目錄>/`）**，自動將每個含合法圖影之孫目錄判定為**獨立貼文批次（`PostBatch`）**並依字典序排入批次佇列（若子目錄根層同時有散落圖檔，亦獨立編為首筆批次避免遺漏）。
    - 同一個 `<子目錄>` 下所有孫目錄共享已由人類確認的 `coser_handle`，但**每個批次各自擁有獨立的 `media_paths`（`1~10` 張）、EXIF／場次日期反查、孫目錄名稱衍生之可選 `extra_hashtags` 提示、獨立排程時間（`schedule_at`）與獨立 `confirm_token`**；逐批暫存、逐批由人類核可，絕不整批跳過確認直接發佈。
    - 最大支援目錄深度為 2 層（`media_inbox/<子目錄>/<孫目錄>`），更深層（曾孫目錄）安全忽略並於掃描報告附警示；嚴格防範 symlink 與 `..` 逃逸。
  - **IG Web 搜尋候選帳號（`InstagramWebAdapter.search_accounts(query, limit=5)`）**：透過可見專用 Chrome CDP 開啟 IG 搜尋面板（支援 EN / ZH-TW / JA「Search / 搜尋 / 検索」），輸入 `query` 並於 `<= 4.0s` 擷取前 `limit`（預設 `5`、上限 `10`）筆候選帳號（含 `handle`、`display_name`、`subtitle`、`source`、`match_score`）；遇 `login_required` / 2FA 立即暫停交由人工處理。
  - **工具預算整合（`10 <= 10`）**：擴充既有 `social_read(target=..., limit=...)` 支援 `target="search:<query>"` 與 `target="inbox_search:<subdir_name>"`（搭配 `FR-00` 的 `social_inspect_media`，總工具數精準維持 **`10 <= 10`**，單工具描述皆 `<= 320` 字）。**嚴禁自動猜選單一帳號直接發文**——一律回傳候選清單由人類（或透過 `/grill-me`）親自點選確認 `coser_handle`。
- **`FR-05` 文件與測試同步 (`.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `tests/`)**：
  - 更新 `SKILL.md`、`templates/ig_cosplay_event_post_prompt.md` 與 `README.md` 補上 `media_inbox/<子目錄>` IG 搜尋找 Coser、照片自動標記、輪播 10 張上限與 `ig_native` 範本發文 SOP。
  - 新增離線確定性單元測試（Mock Playwright DOM 驗證子目錄詞彙萃取、symlink/路徑穿越阻擋、EN/ZH/JA 搜尋候選與照片標記成功／無精確匹配降級 `manual_required`、輪播超過 10 張擋下、直橫混圖軟性告警與 `confirm_token` 安全門鎖）。

### 3. 七大類邊界條件 (`EC-01` ~ `EC-18`)

1. **空值／缺失**：`EC-01` 未提供 `photo_tag_handle`（或顯式停用）時跳過照片標記；`EC-02` `media_paths` 為空陣列或孫目錄內無合法圖影檔時跳過空批次並於佇列摘要標記 `empty_batch_skipped`（全空則拋 `GuardError`）。
2. **極大值／溢位**：`EC-03` 任一批次 `media_paths` 超過 `10` 張時立即拋出 `GuardError`；`EC-04` 單張照片標記人數超過 IG 上限（`20` 人）時拋出 `GuardError`，`search` 查詢 `limit` 上限夾制於 `10`；`EC-17` 超過 2 層深度（曾孫目錄）不遞迴掃描並於報告輸出 `max_depth_exceeded_warning`。
3. **非法格式**：`EC-05` `photo_tag_handle` 不符 IG handle 規則（含非法字元、`..`、結尾 `.`）時於 staging 前拋 `GuardError`；`EC-06` `photo_tag_scope` 非 `first` / `all` 或 `inbox_search:<subdir>` / 孫目錄含路徑穿越（`..`、symlink 指向 `media_inbox` 外）拋 `GuardError`。
4. **逾時／斷線**：`EC-07` 點擊預覽圖後標記搜尋框逾時（`> 2.0s`）或無精確匹配時按 `Escape` 收合，回報 `photo_tag_status="manual_required"`；`EC-08` `verify_before_stage` 查詢 `photo_tag_handle` 或 `search_accounts` 逾時（`> 4.0s`）時標記 `timeout_unverified` / `search_status="timeout"`，不假報成功。
5. **資料遺失／損毀**：`EC-09` 輪播中任一圖片損毀無法讀取尺寸時記錄軟性告警不崩潰；`EC-10` 輪播圖片混用直式與橫式時於 `verification_report` 明確列出 `carousel_aspect_warning`；`EC-15` 子目錄名稱剝離日期與場次後為空字串（如目錄僅命名 `FF47_Day3`）時回報 `search_status="empty_query"` 提示透過 `/grill-me` 手動輸入 Coser 名稱。
6. **併發／冪等**：`EC-11` 重複傳入相同 `photo_tag_handle`（大小寫不同）自動去重僅標記一次；`EC-12` `local_queue` 排程存檔保留 `photo_tag_handles`、`photo_tag_scope` 與批次識別 `batch_id`（維持 `0600` + `flock`）；`EC-18` 多批次佇列中單一批次失敗或被人類略過時，不污染其餘批次狀態且可繼續處理下一批次。
7. **權限／風控**：`EC-13` 遇目標帳號設定「不允許他人標記」或介面無標記按鈕時安全降級回報 `photo_tag_status="manual_required"`，絕不硬點誤觸發布；`EC-14` 嚴格維持 **`10 <= 10`** 工具（單描述 `<= 320` 字）與每一批次皆獨立執行 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段門鎖；`EC-16` IG 搜尋候選帳號結果僅供人類於 `/grill-me` 確認選擇，嚴禁自動盲選第 1 筆即呼叫發文，且搜尋遇 `login_required`/2FA 立即暫停交由人類於可見 Chrome 處理；`EC-19` `social_inspect_media` 強制預設剝離圖片 `GPSInfo`（絕不外洩拍攝經緯度）且阻擋任何指向 `media_inbox/` 以外之路徑或 symlink。

### 4. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：MCP 總工具數維持 **`10 <= 10`**（新增 `social_inspect_media`），單工具描述 **`<= 320`** 字元。
- `NFR-02`：單次照片標記互動耗時 `<= 3.0s`，失敗皆優雅降級且不阻塞預覽截圖產出。
- `NFR-03`：全專案行覆蓋率 `>= 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>= 90%`、全數 14 項邊界條件對應率 `100%`。
- `NFR-04`：EN / ZH-TW / JA 三語系 IG Web 標記介面皆有離線確定性測試，Stage 3B R3 雙跑 0 Flaky。
- `NFR-05`：Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium 弱點、100% 向後相容既有測試套件。

### 5. 建議階段 2 平行 Worktree DAG (`T-601` ~ `T-606`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-601`** | Batch 1 | `W3_CODER` | `src/browser/guards.py`, `src/config.py`, `config/settings.yaml` | 新增 `max_carousel_items=10` 檢核與 `MediaGuard` 輪播張數保護 |
| **`T-602`** | Batch 1 | `W3_CODER` | `src/social/exif_reader.py`, `src/social/inbox_discovery.py`, `src/social/template_engine.py`, `src/social/verifier.py` | 實作獨立 EXIF 讀取引擎（含 GPS 脫敏與場次反查）、`<subdir>/<grandchild>` 多批次佇列掃描、輪播比例檢查與 `RenderedCaption.photo_tag_handle` |
| **`T-603`** | Batch 2 | `W3_CODER` | `src/platforms/base.py`, `src/platforms/instagram.py` | 實作 EN/ZH/JA 照片人像自動標記（`first`/`all` + `manual_required` 降級）與 `search_accounts(query, limit)` IG 搜尋候選帳號 |
| **`T-604`** | Batch 2 | `W3_CODER` | `src/scheduler/models.py`, `src/scheduler/worker.py`, `src/mcp_social_server.py` | 註冊第 10 個離線唯讀 MCP 工具 `social_inspect_media`、擴充 `social_read` 支援 `search:` / `inbox_search:`、串接 `photo_tag_handles`，維持 `10 <= 10` 工具與 `<= 320` 字預算 |
| **`T-605`** | Batch 3 | `W3_CODER` | `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `docs/06_deployment_guide.md` | 更新子目錄找 Coser、照片自動標記與多圖輪播操作文件 |
| **`T-606`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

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
