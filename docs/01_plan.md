# 取消全域安裝收斂專案邊界、`gemini_bridge` MCP ServerName 防呆與 `social_inspect_media` 權限白名單修復計畫 (`v0.6.1`)

## 1. 模組分層與平行 Worktree DAG (`T-611` ~ `T-615`)

```text
  [T-611] (Batch 1: CLI & Chrome Scripts)  \
                                            +--> [T-613] (Batch 2: Docs & Prompts) --> [T-614] (Gate 2 Review) --> [T-615] (Stage 3A Tests)
  [T-612] (Batch 1: Init, Config & Bridge) /
```

| Task ID | Batch | Role | Allowed Paths (嚴格互斥，共 `18` 檔) | `spec_refs`（完全對齊 `docs/00_task_dag.json`） | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`T-611`** | Batch 1 | `W3_CODER` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | FR `FR-02` \| AC `AC-03, AC-07, AC-08` \| EC `EC-01, EC-02, EC-03, EC-04, EC-05, EC-07, EC-08, EC-09, EC-11, EC-13` \| NFR `NFR-02` | 統一 7 項環境變數預設（含 `SETTINGS_FILE`）改指 `$REPO_ROOT`；匯出環境變數與 `cd "$REPO_ROOT"`；`0.5s` 四態唯讀健康探測、`0` Chrome 預設啟動、嚴格 `--user-data-dir` 隔離、Usage 保留 `"agy-daemon up"` |
| **`T-612`** | Batch 1 | `W3_CODER` | `scripts/install_global.sh`, `scripts/setup_mac.sh`, `config/settings.yaml`, `src/config.py`, `src/gemini_bridge.py` | FR `FR-01, FR-03, FR-04` \| AC `AC-01, AC-02, AC-04, AC-05, AC-06` \| EC `EC-06, EC-10, EC-12, EC-14, EC-15, EC-16` \| NFR `NFR-01` | 取消全域安裝收斂至 `setup_mac.sh`（`--skip-venv`、`--cleanup-global`、`0600` 收緊、`5` allow / `5` ask）；`install_global.sh` 改 deprecated 轉發；`settings.yaml` 與 `src/config.py` 移除全域劫持、修正 `BrowserConfig.resolved_profile_dir` 並支援 `LOCAL_AGENT_RUNTIME_DIR`；`gemini_bridge.py` 實作 `<mcp_servers>` 三態保留與 `normalize_mcp_tool_args()` 雙路徑正規化 |
| **`T-613`** | Batch 2 | `W3_CODER` | `AGENTS.md`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md` | FR `FR-05` \| AC `AC-09` \| EC `—` \| NFR `—` | 依各檔專屬準則同步為專案作用域指令與路徑（`./scripts/agy-daemon`、`./scripts/agy-local`、`./scripts/setup_mac.sh --cleanup-global`、`./media_inbox/`、`.agents/mcp_config.json`、`5` allow / `5` ask 含 `social_inspect_media`、`ServerName="social_browser"`）；保留 `AGENTS.md` 路線圖紀律規範 |
| **`T-614`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | FR `FR-01..FR-05` \| AC `AC-01..AC-09` \| EC `EC-01..EC-16` \| NFR `NFR-01..NFR-05` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（目標 `0` Critical / `0` Important ➔ `CP-2`） |
| **`T-615`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_native_daemon_cli.py`, `tests/test_guards_and_bridge.py`, `docs/03_test_plan.md` | FR `FR-01..FR-05` \| AC `AC-01..AC-09` \| EC `EC-01..EC-16` \| NFR `NFR-01..NFR-05` | 撰寫專案邊界、`--skip-venv`、`--cleanup-global`、`0600` 收緊、`5` allow / `5` ask、全部 `7` 個 `resolved_*`、`LOCAL_AGENT_RUNTIME_DIR` / `LOCAL_AGENT_DATA_DIR`、`gemini_bridge` `<mcp_servers>` 與雙路徑 `ServerName`（含非 `dict` / unhashable 防呆）、`>= 2` 併發寫入與負面 `confirm_token` 測試（覆蓋 `EC-01` ~ `EC-16`） |

## 2. 路徑互斥與追蹤統計

- 任務總數：`5` 項（Batch 1 平行 `2` 項、Batch 2 `1` 項、Gate 2 `1` 項、Stage 3A `1` 項）。
- 允許修改檔案總數：`3 + 5 + 5 + 2 + 3 = 18` 個唯一檔案，兩兩交集為 `0`。
- 需求追蹤總數：`FR-01..05`（`5`）、`AC-01..09`（`9`）、`EC-01..16`（`16`）、`NFR-01..05`（`5`），合計 **`35 / 35`（`100%` 覆蓋）**。

## 3. 關鍵安全與架構決策

1. **單一專案邊界與零破壞清理**：`setup_mac.sh` 對全域路徑寫入 `0` 檔；`--cleanup-global` 僅刪目標指向 `<REPO_ROOT>/` 或 `~/.local-agent-up/` 之 `3` 個 symlink，絕不刪 `chrome-profile`、`schedule_queue.json` 或 `~/.cache/huggingface`。
2. **雙層 MCP ServerName 防呆**：Prompt 層完整保留 `<mcp_servers>...</mcp_servers>` 與 `slim_footer`；Protocol 層於非串流與串流（含 `alt != "sse"` fallback）正規化 `10` 個已知工具且防呆異常型別參數。
3. **組態單一來源與 `MediaGuard` 一致性**：移除 `GLOBAL_CONFIG_PATH` 自動探索並修正 `BrowserConfig.resolved_profile_dir` 依 `PROJECT_ROOT` 解析，消除舊版 `~/.local-agent-up/config.yaml` 劫持與跨目錄衝突。
4. **最小權限與個人 Chrome 隔離**：`.runtime/agy-local-settings.json`（`0600`）嚴格區分 `5` allow 與 `5` ask；`down chrome` 與 `start_chrome.sh` 嚴格比對 `--user-data-dir=<resolved CHROME_PROFILE_DIR>`。
