# 階段 3A 測試計畫 (`docs/03_test_plan.md`, `v0.3.0`)

## 1. 確定性閘門門檻（`gates.yml` 維持不變）
- **全域行覆蓋率**：`>= 80%`（由 `tools/run_stage3b.py` R1 透過 Python 3.12 `sys.monitoring` 收集寫入 `.scratch/coverage.json`）。
- **核心模組覆蓋率**：`>= 90%`（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）。
- **邊界條件對應率**：`EC-01` ~ `EC-14` `100%`（所有 `T-R2-EC-xx` 標記必須存在於 `tests/`）。
- **R3 雙跑防抖與乾淨審查**：`pytest` 連續雙跑 0 Flaky，並透過 `prepare-review --stage 3B` 由乾淨 `W4_REVIEWER_TESTER` 產出 `.scratch/review/review_result.json`（0 Critical / 0 Important）。
- **階段 4 資安檢查**：0 Secrets / SAST / SCA 弱點，且檢核 `~/.local-agent-up/runtime/schedule_queue.json` 權限為 `0600`。

## 2. 測試套件分佈與追溯 (`v0.3.0` + `v0.2.0`)

| 測試檔案 | 目標模組 | 追溯測試 ID (`T-R1-*` / `T-R2-*`) |
| :--- | :--- | :--- |
| `tests/test_template_engine.py` | `src/social/template_engine.py`, `src/social/__init__.py` | `T-R1-AC-01`, `T-R1-AC-02`, `T-R2-EC-01`, `T-R2-EC-03`, `T-R2-EC-04`, `T-R2-EC-05`, `T-R2-EC-06`, `T-R2-EC-09` |
| `tests/test_event_and_account_verifier.py` | `src/social/verifier.py`, `config/events_calendar.yaml` | `T-R1-AC-03`, `T-R1-AC-04`, `T-R1-AC-05`, `T-R2-EC-02`, `T-R2-EC-07`, `T-R2-EC-09`, `T-R2-EC-10`, `T-R2-EC-13`, `T-R2-EC-14` |
| `tests/test_ig_japanese_and_collab.py` | `src/platforms/instagram.py`, `src/platforms/base.py` | `T-R1-AC-06`, `T-R1-AC-07`, `T-R2-EC-08` |
| `tests/test_mcp_v03_template_verify.py` | `src/mcp_social_server.py`, `src/config.py`, `src/scheduler/` | `T-R1-AC-08`, `T-R1-AC-09`, `T-R1-AC-10`, `T-R2-EC-11`, `T-R2-EC-12`, `T-R2-EC-13`, `T-R2-EC-14` |
| `tests/test_caption_builder.py` | `src/social/caption_builder.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_scheduler_store.py` | `src/scheduler/models.py`, `src/scheduler/store.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_scheduler_worker.py` | `src/scheduler/worker.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_ig_mentions_and_schedule.py` | `src/platforms/instagram.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_mcp_schedule_tools.py` | `src/mcp_social_server.py` | `v0.2.0` 既有回歸全過 |
| `tests/test_guards_and_bridge.py` | `src/browser/guards.py`, `src/gemini_bridge.py`, `src/mcp_social_server.py` | 既有 7 項全過（含 9 工具契約） |
