# IG 日文新版側欄相容修復、離線貼文草稿引擎與多批次預覽計畫 (`v0.6.2`)

## 1. 模組分層與平行 Worktree DAG (`T-621` ~ `T-625`)

```text
  [T-621] (Batch 1: JA IG Sidebar Selectors) \
                                              +--> [T-623] (Batch 2: MCP 10-tool & Docs) --> [T-624] (Gate 2 Review) --> [T-625] (Stage 3A Tests)
  [T-622] (Batch 1: Draft Builder & Agent)   /
```

| Task ID | Batch | Role | Allowed Paths (嚴格互斥，共 `13` 檔) | `spec_refs`（與 `docs/00_task_dag.json` 逐字一致） | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`T-621`** | Batch 1 | `W3_CODER` | `src/platforms/instagram.py` | FR `FR-01` \| AC `AC-01, AC-02` \| EC `EC-08, EC-13` \| NFR `NFR-02` | 新增精確 `JA_CREATE_SELECTORS` (`svg[aria-label="投稿"]` 等，禁 `button:has-text("投稿")`)，支援直開 Modal 與 scoped 子選單雙分支；確認 JA `svg[aria-label="検索"]` 與 login/2FA 暫停 |
| **`T-622`** | Batch 1 | `W3_CODER` | `src/social/draft_builder.py`, `src/social/inbox_discovery.py`, `config/known_handles.yaml.example`, `src/agent_core.py` | FR `FR-02, FR-04` \| AC `AC-03, AC-04, AC-05, AC-08` \| EC `EC-01, EC-02, EC-03, EC-04, EC-05, EC-06, EC-09, EC-10, EC-11, EC-14, EC-15, EC-16` \| NFR `—` | 實作 `load_batch_meta()`、`build_batch_draft()`、`save_draft_bundle()`（雙層繼承、`<=64KB`、16 白名單、三層優先序、衝突 `warnings`、`schedule_start` 錯開、`0600` 原子寫入、零 `confirm_token`）；補 `known_handles.yaml.example` 與更新 `LOCAL_SYSTEM_INSTRUCTIONS` |
| **`T-623`** | Batch 2 | `W3_CODER` | `src/mcp_social_server.py`, `README.md`, `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md` | FR `FR-03, FR-05` \| AC `AC-06, AC-07, AC-08` \| EC `EC-03, EC-04, EC-05, EC-06, EC-07, EC-12, EC-13, EC-14, EC-16` \| NFR `NFR-01` | 嚴守 `10` 工具 / 描述 `<=320` 字；擴充 `social_inspect_media`（`include_draft_preview`, `template_id`, `auto_search_ig`, `schedule_start`, `schedule_interval_hours`）與 `social_stage_post(dry_run)`；同步 README/SKILL/Prompt 範本 |
| **`T-624`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | FR `FR-01, FR-02, FR-03, FR-04, FR-05` \| AC `AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08` \| EC `EC-01, EC-02, EC-03, EC-04, EC-05, EC-06, EC-07, EC-08, EC-09, EC-10, EC-11, EC-12, EC-13, EC-14, EC-15, EC-16` \| NFR `NFR-01, NFR-02, NFR-03, NFR-04` | 乾淨上下文執行 `prepare-review --stage 2 --base-ref CP-1` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |
| **`T-625`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_v062_draft_and_ja_nav.py`, `docs/03_test_plan.md` | FR `FR-01, FR-02, FR-03, FR-04, FR-05` \| AC `AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08` \| EC `EC-01, EC-02, EC-03, EC-04, EC-05, EC-06, EC-07, EC-08, EC-09, EC-10, EC-11, EC-12, EC-13, EC-14, EC-15, EC-16` \| NFR `NFR-01, NFR-02, NFR-03, NFR-04` | 新增全隔離 `tmp_path` 測試覆蓋 `EC-01`~`EC-16`（JA 精確選擇器與負面防誤撞、雙層 `batch_meta.yaml`、三層優先序、衝突、錯開、離線零 Chrome、`0600` 防逃逸、`10` 工具 / `<=320` 字）並更新 `docs/03_test_plan.md` |

## 2. 路徑互斥與追蹤統計

- 任務總數：`5` 項（Batch 1 平行 `2` 項、Batch 2 `1` 項、Gate 2 `1` 項、Stage 3A `1` 項）。
- 允許修改檔案總數：`1 + 4 + 4 + 2 + 2 = 13` 個唯一檔案，兩兩交集為 `0`。
- 需求追蹤總數：`FR-01..05`（`5`）、`AC-01..08`（`8`）、`EC-01..16`（`16`）、`NFR-01..04`（`4`），合計 **`33 / 33`（`100%` 覆蓋）**。

## 3. 關鍵安全與架構決策

1. **JA 精確選擇器隔離**：保留 `CREATE_LABELS` 與 `POST_SUBMENU_LABELS` 向下相容，獨立定義 `JA_CREATE_SELECTORS` 嚴格比對 `aria-label="投稿"`，子選單限定 `[role="menu"]`/`[role="menuitem"]`/非側欄容器，杜絕誤觸動態牆「再投稿」/「投稿をシェア」或重擊側欄。
2. **離線草稿安全邊界**：`batch_meta.yaml` 嚴守 `<=64KB`、`yaml.safe_load`、16 欄白名單與 `inbox_root` symlink 邊界；`.runtime/drafts/*.{json,md}` 原子寫入 `0600` 且絕對不產生 `confirm_token`。
3. **零工具擴張與預設離線**：維持 `10` MCP 工具、`<=320` 字描述；`VerificationConfig.known_handles_path` 預設維持 `None`；`auto_search_ig=False` 時 `0` Chrome 連線。
4. **多批 `batch_id` 安全映射**：對合法相對 `<subdir>/<grandchild>` 轉為 `<subdir>__<grandchild>` 作為扁平草稿檔名；對含 `..`、`\`、絕對路徑或顯式含 `/` 之 `slug` 立即拋 `GuardError`。
