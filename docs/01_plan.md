# 本機輕量審閱 Web UI（`127.0.0.1:8095`）暨 SHA-256 防重發歷史帳本計畫 (`v0.7.0`)

## 1. 模組分層與平行 Worktree DAG (`T-701` ~ `T-705`)

```text
  [T-701] (Batch 1: SHA-256 Ledger + Discovery/Draft/MCP/Worker) \
                                                                   +--> [T-702] (Batch 2: FastAPI UI :8095 + Auth + HTML) --> [T-704] (Gate 2) --> [T-705] (Stage 3A Tests)
  [T-703] (Batch 1: agy-daemon up ui + Config + Docs/SKILL)       /
```

| Task ID | Batch | Role | Allowed Paths (嚴格互斥，共 `18` 檔) | `spec_refs`（與 `docs/00_task_dag.json` 逐字一致） | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`T-701`** | Batch 1 | `W3_CODER` | `src/social/publish_history.py`, `src/social/draft_builder.py`, `src/social/inbox_discovery.py`, `src/mcp_social_server.py`, `src/scheduler/worker.py` | FR `FR-01` \| AC `AC-01, AC-02` \| EC `EC-01, EC-09` \| NFR `—` | 新增 `publish_history.py`（只讀原檔 SHA-256、`flock`+`0600` 原子帳本）；整合掃描/草稿 `already_posted` 與 `include_already_posted`/`force_redraft`；`PUBLISHED`/`ig_native` 排程確認自動入帳；嚴守 `10` 工具 / 描述 `<=320` 字 |
| **`T-703`** | Batch 1 | `W3_CODER` | `scripts/agy-daemon`, `src/config.py`, `config/settings.yaml`, `README.md`, `docs/06_deployment_guide.md`, `.agents/skills/social-browser/SKILL.md` | FR `FR-05` \| AC `AC-08` \| EC `EC-06, EC-12` \| NFR `—` | 新增 `UIConfig`（loopback `127.0.0.1:8095`、`token_file`、`pid_file`）與 `SocialConfig.publish_history_file`；擴充 `agy-daemon up ui`/`status`/`down`（寫 PID/log、清 token，預設 `up` 維持零 Chrome/零 UI）；同步文件與 SKILL |
| **`T-702`** | Batch 2 | `W3_CODER` | `src/ui/__init__.py`, `src/ui/app.py`, `src/ui/templates/index.html` | FR `FR-03` \| AC `AC-05` \| EC `EC-13, EC-15` \| NFR `—` | 實作 FastAPI `create_app()`（`0600` 高熵 `ui.token`、`X-UI-Token` `hmac.compare_digest`、`Host`/`Origin` CSRF 白名單、`MediaGuard` 脫敏縮圖、編修回寫 `0600`、五態檢視、兩階段 `confirm_token` 發文）與純原生零 XSS `index.html` |
| **`T-704`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | FR `FR-01, FR-02, FR-03, FR-04, FR-05` \| AC `AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08` \| EC `EC-01, EC-02, EC-03, EC-04, EC-05, EC-06, EC-07, EC-08, EC-09, EC-10, EC-11, EC-12, EC-13, EC-14, EC-15, EC-16` \| NFR `NFR-01, NFR-02, NFR-03, NFR-04` | 乾淨上下文執行 `prepare-review --stage 2 --base-ref CP-1` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |
| **`T-705`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_v070_ui_and_publish_history.py`, `docs/03_test_plan.md` | FR `FR-01, FR-02, FR-03, FR-04, FR-05` \| AC `AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08` \| EC `EC-01, EC-02, EC-03, EC-04, EC-05, EC-06, EC-07, EC-08, EC-09, EC-10, EC-11, EC-12, EC-13, EC-14, EC-15, EC-16` \| NFR `NFR-01, NFR-02, NFR-03, NFR-04` | 新增全隔離 `tmp_path` 測試覆蓋 `EC-01`~`EC-16`（SHA-256、併發 `flock`、`0600`、原檔零異動、401/403 CSRF、`MediaGuard` 穿越攔截、EXIF 脫敏、兩階段 `confirm_token`、`agy-daemon up ui`/`down`、`10` 工具/描述 `<=320` 字）並更新 `docs/03_test_plan.md` |

## 2. 路徑互斥與追蹤統計

- 任務總數：`5` 項（Batch 1 平行 `2` 項、Batch 2 `1` 項、Gate 2 `1` 項、Stage 3A `1` 項）。
- 允許修改檔案總數：`5 + 6 + 3 + 2 + 2 = 18` 個唯一路徑，兩兩交集為 `0`。
- 需求追蹤總數：`FR-01..05`（`5`）、`AC-01..08`（`8`）、`EC-01..16`（`16`）、`NFR-01..04`（`4`），合計 **`33 / 33`（`100%` 覆蓋）**。

## 3. 關鍵安全與架構決策

1. **原檔唯讀與 SHA-256 防重發帳本**：`./media_inbox/` 永不搬移/修改/刪除；以排序後 SHA-256 集合計算批次指紋，`.runtime/publish_history.json` 以 `fcntl.flock` + `umask 077`（`0600`）原子寫入，損毀自動備份 `.corrupt.<ts>`。
2. **本機 Web UI 零信任防護**：僅允許綁定 loopback（預設 `127.0.0.1:8095`），啟動寫高熵 `0600` `.runtime/ui.token`、關閉即刪除；所有 `/api/*` 強制 `X-UI-Token` 常數時間比對 + `Host`/`Origin` CSRF 白名單；縮圖經 `MediaGuard` 並由 Pillow 重編脫敏 EXIF GPS。
3. **嚴守兩階段發文紅線**：Web UI 不提供單鍵直發；`POST /api/stage` 僅回預覽與單次 `confirm_token`，必須人工二次確認（`confirmed=true`）才呼叫 `POST /api/publish` 轉呼 `social_publish_staged(confirm_token)`。
4. **控制面隔離與工具預算**：預設 `./scripts/agy-daemon up` 維持 `llama bridge`（零 Chrome / 零 UI）；MCP 嚴守 `10` 工具 / 單描述 `<=320` 字。
