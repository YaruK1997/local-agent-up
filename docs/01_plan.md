# 回歸本機原生 Metal 與 `agy-daemon` PID 脫鉤控制面 — 技術架構與實作計畫 (`v0.5.0`)

## 1. 模組分層與平行 Worktree DAG (`T-501` ~ `T-507`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-501`** | Batch 1 | `W3_CODER` | `Dockerfile`, `docker/Dockerfile.chrome`, `.dockerignore`, `compose.yml`, `compose.gpu.yml`, `.env.example` | 移除根目錄 Docker 容器檔案（保留不可變 Git 歷史與 `cp/CP-5-20261217_031133` 標籤） |
| **`T-502`** | Batch 1 | `W3_CODER` | `src/browser/cdp_controller.py`, `src/config.py`, `config/settings.yaml` | 更新 CDP 不可達指引為本機 `agy-daemon up social` 與可見 Chrome 視窗（移除 noVNC `127.0.0.1:6080` 引用），保留環境變數覆寫與 `GuardError` 校驗 |
| **`T-503`** | Batch 2 | `W3_CODER` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh` | 實作本機原生 PID 版 `agy-daemon`（含 `--user-data-dir` `chrome-profile` 隔離防誤殺個人 Chrome、stale PID 清理、冪等 `up`/`down`、健康等待逾時與 `mcp` 向下相容入口）、脫鉤唯讀 Fail-Fast `agy-local`（`<= 0.5s`）與防重複彈窗 `start_chrome.sh` |
| **`T-504`** | Batch 2 | `W3_CODER` | `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md` | 回歸本機 `~/.local-agent-up/venv`（non-editable Python 3.12）全域安裝、`bin/start_*.sh`、`~/.local/bin/{agy-daemon,agy-local,llama-local}` symlink、`mcp_config.json`（`0600`）直連本機 venv `src.mcp_social_server`、2026 `events_calendar.yaml` 同步與本機可見 Chrome 2FA SOP |
| **`T-505`** | Batch 3 | `W3_CODER` | `README.md`, `docs/06_deployment_guide.md` | 同步本機原生 Metal + `agy-daemon` 高易用性操作手冊（速查卡、四大情境、排錯表）與維運部署指南 |
| **`T-507`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |

> 注：`T-506`（移除 `tests/test_daemon_and_container.py` 並建立 `tests/test_native_daemon_cli.py`、更新 `docs/03_test_plan.md`）於 `CP-2` 之後之 Stage 3A 執行，接續 Stage 3B 確定性驗證。

## 2. 關鍵安全與相容架構決策

1. **個人 Chrome 100% 隔離防護**：
   - `scripts/agy-daemon` 終止 `chrome` 時，先由 `chrome.pid`（或掃描 `ps`）取得 PID，再以 `ps -p <pid> -o command=` 嚴格比對指令列同時包含專用 `chrome-profile` 路徑（`$CHROME_PROFILE_DIR`），未命中則拒絕送出任何訊號，徹底杜絕誤殺使用者個人 Chrome。
2. **零彈窗脫鉤與本地回環隔離**：
   - `agy-daemon up` 無參數僅啟動 `llm`（Metal `llama-server` `127.0.0.1:8080` + `gemini_bridge` `127.0.0.1:8090`），0 Chrome 彈窗。
   - `agy-local` 預設唯讀 Fail-Fast（`<= 0.5s`），不擅自起守護程式或 Chrome；所有服務僅綁 `127.0.0.1`。
3. **本機高速 MCP 與兩階段安全紅線**：
   - `~/.gemini/config/mcp_config.json`（`0600`）的 `social_browser` 直連 `~/.local-agent-up/venv/bin/python -m src.mcp_social_server`，毫秒啟動；維持 `9` 工具（單描述 `<= 320` 字）、`schedule_queue.json`（`0600` + `fcntl.flock`）與 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段門鎖。
