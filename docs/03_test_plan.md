# 階段 3A 測試計畫 (`docs/03_test_plan.md`, `v0.4.0`)

## 1. 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集寫入 `.scratch/coverage.json`）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）。
- **邊界條件對應率**：`EC-01` ~ `EC-14` `100%`（所有 `T-R2-EC*` / `T-R2-EC-xx` 標記必須存在於 `tests/`）。
- **R3 雙跑防抖與乾淨審查**：`pytest` 連續雙跑 0 Flaky，並透過 `prepare-review --stage 3B` 由乾淨 `W4_REVIEWER_TESTER` 產出 `.scratch/review/review_result.json`（0 Critical / 0 Important）。
- **階段 4 資安檢查**：0 Secrets / SAST / SCA 弱點，且檢核 `./data/runtime/schedule_queue.json`（與 `~/.local-agent-up/runtime/schedule_queue.json`）權限為 `0600`。

## 2. `v0.4.0` 離線確定性測試策略
為確保測試套件在無 Docker daemon、無實體 Chrome、無 GPU 與無外網環境下 100% 可重現且 0 Flaky：
1. **靜態容器與 Compose 安全檢核**：直接解析 `Dockerfile`、`docker/Dockerfile.chrome`、`.dockerignore`、`compose.yml`、`compose.gpu.yml`、`.gitignore` 與 `.env.example`，驗證 Multi-stage Non-root `USER appuser`、`VNC_PASSWORD` 強制檢核、`127.0.0.1:` 埠綁定、CDP `9222` 僅內網 `expose`、`shm_size: 2gb`、`mem_limit` 與 `json-file` 日誌輪替。
2. **`agy-daemon` 控制面隔離測試**：透過 `LOCAL_AGENT_PROJECT_DIR` 指向 `tmp_path` 隔離專案目錄，並以 `DOCKER_COMPOSE_CMD` 指向可執行 stub 腳本記錄呼叫參數與模擬 `ps --status running --services`，離線驗證 `up`/`down`/`restart`/`status`/`logs`/`mcp`、`VNC_PASSWORD` 守門、`0600` 權限修正、冪等性與 `scripts/start_chrome.sh` 委派。
3. **`agy-local` 唯讀 Fail-Fast 測試**：以本機 `ThreadingHTTPServer` 綁定 `127.0.0.1:0`（ephemeral port）及未監聽 loopback 埠模擬橋接與 `llama-server` 狀態（`ok` / `503` / `loading` / `unreachable`），驗證 `< 1.0s` Fail-Fast（實測毫秒級）、0 Chrome 彈窗、參數透傳、`--sdk` 與 `--with-llm`/`--with-social`。
4. **`install_global.sh` 沙盒安裝測試**：於 `tmp_path` 沙盒覆寫 `LOCAL_AGENT_HOME`、`LOCAL_BIN`、`GEMINI_CONFIG_DIR` 執行，驗證 symlink、`mcp_config.json` 安全合併（保留既有 server、`0600`）、`SKILL.md` / `agy-local-settings.json` 同步及預設不建 host venv。
5. **組態、CDP 解析、`/health`、`flock` 並發與 9 工具預算**：使用 `monkeypatch` 驗證 `src/config.py` 環境變數覆寫與 `GuardError`、`ChromeCDPController._resolve_cdp_url()` IPv4 解析與斷線指引、`TestClient(create_app(cfg))` `/health` 狀態映射、`ScheduleStore` 多執行緒 `fcntl.flock` 互斥寫入與 `0o600` 權限，以及 `src.mcp_social_server.mcp.list_tools()` 精確 9 工具與 `<= 320` 字描述預算。

## 3. 測試套件分佈與追溯 (`v0.4.0` + `v0.3.0` + `v0.2.0`)

| 測試檔案 | 目標模組 / 標的 | 追溯測試 ID (`T-R1-*` / `T-R2-*`) |
| :--- | :--- | :--- |
| `tests/test_daemon_and_container.py` | `Dockerfile`, `docker/Dockerfile.chrome`, `compose.yml`, `compose.gpu.yml`, `scripts/agy-daemon`, `scripts/agy-local`, `scripts/start_chrome.sh`, `scripts/install_global.sh`, `src/config.py`, `src/browser/cdp_controller.py`, `src/gemini_bridge.py`, `src/scheduler/store.py`, `src/mcp_social_server.py` | `T-R1-AC01` ~ `T-R1-AC10`, `T-R2-EC01` ~ `T-R2-EC14` (`T-R1-AC-01` ~ `T-R1-AC-10`, `T-R2-EC-01` ~ `T-R2-EC-14`) |
| `tests/test_template_engine.py` | `src/social/template_engine.py`, `src/social/__init__.py` | `v0.3.0` 既有回歸全過（`T-R1-AC-01`, `T-R1-AC-02`, `T-R2-EC-01`, `T-R2-EC-03`, `T-R2-EC-04`, `T-R2-EC-05`, `T-R2-EC-06`, `T-R2-EC-09`） |
| `tests/test_event_and_account_verifier.py` | `src/social/verifier.py`, `config/events_calendar.yaml` | `v0.3.0` 既有回歸全過（`T-R1-AC-03`, `T-R1-AC-04`, `T-R1-AC-05`, `T-R2-EC-02`, `T-R2-EC-07`, `T-R2-EC-09`, `T-R2-EC-10`, `T-R2-EC-13`, `T-R2-EC-14`） |
| `tests/test_ig_japanese_and_collab.py` | `src/platforms/instagram.py`, `src/platforms/base.py` | `v0.3.0` 既有回歸全過（`T-R1-AC-06`, `T-R1-AC-07`, `T-R2-EC-08`） |
| `tests/test_mcp_v03_template_verify.py` | `src/mcp_social_server.py`, `src/config.py`, `src/scheduler/` | `v0.3.0` 既有回歸全過（`T-R1-AC-08`, `T-R1-AC-09`, `T-R1-AC-10`, `T-R2-EC-11`, `T-R2-EC-12`, `T-R2-EC-13`, `T-R2-EC-14`） |
| `tests/test_caption_builder.py` | `src/social/caption_builder.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_scheduler_store.py` | `src/scheduler/models.py`, `src/scheduler/store.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_scheduler_worker.py` | `src/scheduler/worker.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_ig_mentions_and_schedule.py` | `src/platforms/instagram.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_mcp_schedule_tools.py` | `src/mcp_social_server.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_guards_and_bridge.py` | `src/browser/guards.py`, `src/gemini_bridge.py`, `src/mcp_social_server.py` | 既有 7 項全過（含 9 工具契約） |
