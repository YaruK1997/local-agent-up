# `v0.6.1` Stage 1 規格審查報告（R1 / R2 與 R3 Round 1 修正紀錄） (`docs/01_spec_review.md`)

- **審查階段**：Stage 1（R1 明確性自檢 + R2 七大類邊界條件自檢 + R3 Round 1 修正）
- **審查對象**：[01_spec.md](file:///Users/yaru/Desktop/side-project/local-agent-up/docs/01_spec.md)、[01_plan.md](file:///Users/yaru/Desktop/side-project/local-agent-up/docs/01_plan.md)
- **審查角色**：`W2_ARCHITECT`
- **R1 結果**：`PASS`（Blocking: `0`）
- **R2 結果**：`PASS`（Blocking: `0`）
- **R3 結果**：**`PASS`**（Round 2 乾淨上下文 `W4_REVIEWER_TESTER` 雙批複檢 `REV-S1R2-B1` & `REV-S1R2-B2` 均 `0` Critical / `0` Important）

---

## 1. R3 Round 1 審查意見修復清單（`5` Important + Minor）

| 編號 | 級別 | 修復檔案與條文 | 修復內容摘要 |
| :--- | :---: | :--- | :--- |
| **I-1** | Important | `01_spec.md` `AC-04` | 補齊全部 `7` 個 `resolved_*` 屬性／方法名稱，並明定 `LOCAL_AGENT_RUNTIME_DIR`（`3` 項執行期路徑）與 `LOCAL_AGENT_DATA_DIR`（`5` 項路徑向後相容、並存時前 `3` 項以 `LOCAL_AGENT_RUNTIME_DIR` 優先） |
| **I-2** | Important | `01_spec.md` `AC-09` | 改為 `5` 份文件／Prompt 各自之客觀斷言（排除明確棄用／遷移說明；`templates/ig_cosplay_event_post_prompt.md` 不要求出現 `setup_mac.sh` 或 `.agents/mcp_config.json`） |
| **I-3** | Important | `01_spec.md` `EC-14` | 明確列出全部 `5` 個 `permissions.allow` 工具與 `5` 個 `permissions.ask` 工具完整字串、`10 <= 10` 工具（單描述 `<= 320` 字元）與拒絕無效／重用 `confirm_token` |
| **I-4** | Important | `01_spec.md` `FR-02` | 統一三支腳本全部 `7` 項預設變數公式（含 `SETTINGS_FILE="${LOCAL_AGENT_SETTINGS:-$RUNTIME_DIR/agy-local-settings.json}"`），並明確定義 `agy-local` `/health` 探測 `4` 種回傳狀態與結束碼（相容既有 `gemini_bridge` `llama_server` 欄位與 `status` 欄位） |
| **I-5** | Important | `01_plan.md` 第 1 節 | `T-611` ~ `T-615` 之 `spec_refs` 欄位逐字對齊 `docs/00_task_dag.json` |
| **M-1..M-6** | Minor | `01_spec.md` `FR-01`, `FR-03`, `FR-04`, `AC-02`, `AC-03`, `AC-07`, `AC-08`, `EC-03`, `EC-07`, `EC-12`, `NFR-02` | `FR-01` 標題移除 `AGENTS.md`、補 `--skip-venv`/缺 `uv`/重用 `.venv/`/`0644 -> 0600` 收緊/缺 `LOCAL_BIN_DIR` 與 dangling symlink；`FR-03` 防呆非 `dict` `args` 與 unhashable `ToolName`；`FR-04` 明確 `LOCAL_AGENT_CONFIG` 缺檔回退 `DEFAULT_CONFIG_PATH`；`AC-02` 補結束碼 `0` 與保留提示；統一 `llama`/`llm` 用語並標註 loopback/離線條件；`AC-07` 明確 `../outside.jpg` 相對 `<REPO_ROOT>/media_inbox/`；`AC-08`/`EC-12` 補 `>= 2` 寫入端併發與無效／重用 `confirm_token` 負面測試 |

---

## 2. R1 / R2 自檢摘要

- **禁用模糊詞**：`01_spec.md` 與 `01_plan.md` 命中 `0` 次。
- **七大類邊界覆蓋**：`空值／缺失`（`EC-01..02`）、`極大值／溢位`（`EC-03..04`）、`非法格式`（`EC-05..06`）、`逾時／斷線`（`EC-07..08`）、`資料遺失／損毀`（`EC-09..10`）、`併發／冪等`（`EC-11..12`）、`權限／風控`（`EC-13..16`），共 `16` 項無缺號。
- **切片與 DAG**：`FR=5`、`AC=9`、`EC=16`、`NFR=5`（`35/35` 獨立條文）；`18` 個唯一檔案兩兩互斥，嚴格單向無環。
- **R3 狀態**：**`PASS`**（0 Blocking，核准進入 `CP-1`）

---

## 3. R3 Round 2 乾淨上下文複檢結果 (`REV-S1R2-B1` & `REV-S1R2-B2`)

| 審查包 | 涵蓋範圍 | 判定 | Critical | Important | Minor | 備註 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`REV-S1R2-B1`** | `FR-01..FR-05`, `AC-01..AC-05`, `01_plan.md`, `00_task_dag.json` | **`PASS`** | `0` | `0` | `3` | Round 1 I-1/I-4/I-5 全數關閉；3 項非阻擋 Minor（未知 `/health` status 走 `unhealthy (1)`、`--cleanup-global` stdout 註明保留 `~/.cache/huggingface`、`args: Any` 型別標註）轉入 Stage 2 實作提醒 |
| **`REV-S1R2-B2`** | `AC-06..AC-09`, `EC-01..EC-16`, `NFR-01..NFR-05`, `Log_premission_denied_20261218.log` | **`PASS`** | `0` | `0` | `3` | Round 1 I-2/I-3 全數關閉；根因 100% 閉環；3 項非阻擋 Minor（`.runtime/` 目錄維持 `0700`/`0755` 僅 `schedule_queue.json` 設 `0600`、`alt != "sse"` fallback 用語統一）轉入 Stage 2 實作提醒 |
