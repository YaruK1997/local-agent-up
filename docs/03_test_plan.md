# 階段 3A 測試計畫 (`docs/03_test_plan.md`, `v0.5.0`)

## 1. 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集寫入 `.scratch/coverage.json`）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）。
- **邊界條件對應率**：`EC-01` ~ `EC-14` `100%`（所有 `EC-01` ~ `EC-14` 標記皆完整對應於 `tests/test_native_daemon_cli.py`）。
- **R3 雙跑防抖與乾淨審查**：`pytest` 連續雙跑 0 Flaky，並透過 `prepare-review --stage 3B` 由乾淨 `W4_REVIEWER_TESTER` 產出 `.scratch/review/review_result.json`（0 Critical / 0 Important）。
- **階段 4 資安檢查**：0 Secrets / SAST / SCA 弱點，且 `~/.local-agent-up/runtime/schedule_queue.json` 與 `~/.gemini/config/mcp_config.json` 權限嚴格為 `0600`。

## 2. `v0.5.0` 離線確定性測試策略
為確保測試套件在不碰觸使用者真實 `~/.local-agent-up`、不啟動實體 Chrome、無 GPU 與無外網環境下 100% 可重現且 0 Flaky：
1. **Docker 移除與歷史保護檢核 (`AC-01`)**：驗證 `Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.env.example` 已全數移除；驗證不可變標籤 `cp/CP-5-20261217_031133` 完好保留，且 `.gitignore` 保護規則完整。
2. **原生 PID 守護進程控制面測試 (`AC-02` ~ `AC-05`, `EC-01` ~ `EC-05`, `EC-09`, `EC-11`, `EC-13`, `NFR-02`)**：以 `tmp_path` 隔離 `HOME` 與 `LOCAL_AGENT_HOME`，使用本機 ephemeral port (`127.0.0.1:0`) 與可回應 `SIGTERM` 的模擬 HTTP 服務腳本，驗證預設 `agy-daemon up` 僅啟動 `llama` + `bridge`（0 Chrome、0 scheduler）、`runtime/{logs,screenshots}` 與 `schedule_queue.json` (`0600`) 自動初始化與工作目錄零污染、啟動逾時報錯含日誌路徑、非法參數/子指令回非零碼與 Usage、`status`/`restart`/`logs`/`mcp`（零 stdout 雜訊）、stale PID 自動清理、`up`/`down`/`start_chrome.sh` 100% 冪等，以及 `down chrome` 嚴格比對 `--user-data-dir=<CHROME_PROFILE_DIR>` 確保 0 誤殺個人 Chrome。
3. **`agy-local` 唯讀 Fail-Fast 測試 (`AC-06`, `EC-07`, `NFR-01`)**：以本機 `ThreadingHTTPServer` 綁定 `127.0.0.1:0` 與未監聽 loopback 埠模擬 `unreachable`、HTTP `503`、`llama_server="loading"`、`ok`，驗證 `<= 0.5s` Fail-Fast（0 Chrome 彈窗），以及 `--with-llm`、`--with-social`、`--sdk` 與完整參數透傳。
4. **組態、CDP 指引、`/health`、`flock` 並發、沙盒安裝與 9 工具契約 (`AC-07` ~ `AC-10`, `EC-06`, `EC-08`, `EC-10`, `EC-12`, `EC-14`)**：驗證 `load_config()` 環境變數覆寫與 `GuardError`、`ChromeCDPController` 不可達錯誤引導 `agy-daemon up social` 與本機可見 Chrome（不含 `127.0.0.1:6080` / `noVNC`）、`scripts/install_global.sh` 沙盒安裝 (`SKIP_VENV_INSTALL=1`) 與重跑不覆寫既有 `chrome-profile`/`schedule_queue.json`/`config.yaml`、`ScheduleStore` 多執行緒 `fcntl.flock` 互斥寫入 (`0600`)、9 MCP 工具 (`<= 320` 字描述) 與 `confirm_token` 門鎖，以及 `SKILL.md` / `README.md` / `docs/06_deployment_guide.md` 零 `noVNC` 殘留。

## 3. `v0.5.0` 完整需求與邊界條件追溯矩陣

| 需求 / 邊界 ID | 測試函式 (`tests/test_native_daemon_cli.py`) | 驗證重點 |
| :--- | :--- | :--- |
| `AC-01` | `test_t_r1_ac01_docker_files_removed_git_tag_and_gitignore` | 移除 6 項 Docker 檔案、保留 `cp/CP-5-20261217_031133` 標籤、`.gitignore` 保護完整 |
| `AC-02`, `EC-01`, `EC-02`, `EC-04` | `test_t_r1_ac02_ec01_ec02_ec04_daemon_up_default_llm_and_runtime_isolation` | 無參數 `agy-daemon up` 僅啟動 `llama`+`bridge`（0 Chrome、0 scheduler）；初始化 `runtime/{logs,screenshots}` 與 `schedule_queue.json` (`0600`)；CWD 零污染 |
| `EC-03` | `test_t_r2_ec03_daemon_start_timeout_reports_error_and_log_path` | `BRIDGE_START_TIMEOUT=1` / `LLAMA_START_TIMEOUT=1` 逾時回傳非零碼與明確日誌路徑 |
| `AC-04`, `EC-05` | `test_t_r1_ac04_ec05_daemon_commands_invalid_args_and_mcp_stdio` | 非法子指令/目標回非零碼與 Usage；`status`、`restart`、`logs`、`mcp`（零 stdout 雜訊） |
| `AC-03`, `AC-05`, `EC-09`, `EC-11` | `test_t_r1_ac03_ac05_ec09_ec11_stale_pid_idempotency_and_start_chrome` | stale PID 自動清理；重複 `agy-daemon up`/`down` 與 `scripts/start_chrome.sh` 100% 冪等防重複彈窗 |
| `AC-03`, `EC-13`, `NFR-02` | `test_t_r2_ec13_nfr02_personal_chrome_isolation` | `down chrome` 拒絕終止不含 `chrome-profile` 之模擬個人 Chrome（100% 存活），正確終止專用 Chrome |
| `AC-06`, `EC-07`, `NFR-01` | `test_t_r1_ac06_ec07_nfr01_agy_local_fail_fast_and_modes` | `agy-local` `<= 0.5s` 唯讀 Fail-Fast（`unreachable`/`503`/`loading`）、0 Chrome 彈窗、`--with-llm`/`--with-social`/`--sdk`/參數透傳 |
| `AC-07`, `EC-08` | `test_t_r1_ac07_ec08_cdp_unreachable_guidance_and_bridge_health` | `ChromeCDPController` 不可達引導 `agy-daemon up social` 與可見本機 Chrome（無 `6080`/noVNC、不自動彈窗）；bridge `/health` 狀態映射 |
| `AC-08`, `EC-06` | `test_t_r1_ac08_ec06_config_env_overrides_and_guard_validation` | `load_config()` 原生 `127.0.0.1` 預設、環境變數覆寫與非法協定/帳密/埠號 `GuardError` |
| `AC-09`, `EC-10` | `test_t_r1_ac09_ec10_install_global_sandbox_and_non_destructive_rerun` | 沙盒 `install_global.sh` 建立 symlink、`bin/start_*.sh`、`mcp_config.json` (`0600` 合併並直連 venv)、同步 2026 場次表與 `SKILL.md`；重跑 100% 保留 `chrome-profile`/`schedule_queue.json`/`config.yaml` |
| `EC-12` | `test_t_r2_ec12_schedule_store_concurrent_flock_and_0600_mode` | `ScheduleStore` 多執行緒並發寫入維持 `fcntl.flock` 完整性與 `0600` 權限 |
| `AC-10`, `EC-14` | `test_t_r1_ac10_ec14_mcp_9_tool_budget_confirm_token_and_docs_no_novnc` | 9 MCP 工具（單描述 `<= 320` 字）、`confirm_token` 兩階段門鎖、`SKILL.md`/`README.md`/`06_deployment_guide.md` 零 `6080`/noVNC |
| `NFR-03`, `NFR-04`, `NFR-05` | Stage 3B (`tools/run_stage3b.py`) + Stage 4 實機檢核 | 本機 Metal `llama-server`/`bridge` 連續 3 次 `200 OK`、3 次 MCP 交握、覆蓋率 `>= 80%/90%`、資安 0 弱點與 `0600` 權限 |

## 4. 全專案測試套件分佈 (`v0.5.0` + `v0.3.0` + `v0.2.0`)

| 測試檔案 | 目標模組 / 標的 | 狀態 |
| :--- | :--- | :--- |
| `tests/test_native_daemon_cli.py` | `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh`, `scripts/install_global.sh`, `src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`, `src/scheduler/store.py`, `src/mcp_social_server.py`, 文件與 Git 標籤 | `v0.5.0` 新增（`AC-01`~`AC-10`, `EC-01`~`EC-14`, `NFR-01`~`NFR-05`） |
| `tests/test_template_engine.py` | `src/social/template_engine.py`, `src/social/__init__.py` | `v0.3.0` 既有回歸 |
| `tests/test_event_and_account_verifier.py` | `src/social/verifier.py`, `config/events_calendar.yaml` | `v0.3.0` 既有回歸 |
| `tests/test_ig_japanese_and_collab.py` | `src/platforms/instagram.py`, `src/platforms/base.py` | `v0.3.0` 既有回歸 |
| `tests/test_mcp_v03_template_verify.py` | `src/mcp_social_server.py`, `src/config.py`, `src/scheduler/` | `v0.3.0` 既有回歸 |
| `tests/test_caption_builder.py` | `src/social/caption_builder.py` | `v0.2.0` 既有回歸 |
| `tests/test_scheduler_store.py` | `src/scheduler/models.py`, `src/scheduler/store.py` | `v0.2.0` 既有回歸 |
| `tests/test_scheduler_worker.py` | `src/scheduler/worker.py` | `v0.2.0` 既有回歸 |
| `tests/test_ig_mentions_and_schedule.py` | `src/platforms/instagram.py` | `v0.2.0` 既有回歸 |
| `tests/test_mcp_schedule_tools.py` | `src/mcp_social_server.py` | `v0.2.0` 既有回歸 |
| `tests/test_guards_and_bridge.py` | `src/browser/guards.py`, `src/gemini_bridge.py`, `src/mcp_social_server.py` | 既有 7 項全過（含 9 工具契約） |
