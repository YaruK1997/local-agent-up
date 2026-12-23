# Stage 1 規格自測與冷讀審查紀錄 (`v0.6.2`)

- **Review ID**: `REV-S1-v062`（Clean-Room `W4_REVIEWER_TESTER`）
- **Verdict**: **`PASS`（0 Blocking, 9 Non-Blocking）**
- **Slice Alignment**: `FR-01..05` (5/5), `AC-01..08` (8/8), `EC-01..16` (16/16), `NFR-01..04` (4/4) = `33/33`；`docs/01_plan.md` 與 `docs/00_task_dag.json` `spec_refs` 逐字一致，13 檔嚴格互斥，無環。

## 1. R1 / R2 / R3 摘要

- **R1（歧義與量化）**: PASS — 全數含確定性閾值（`<=65536B`、`16` 白名單、`1..10` 輪播、`<=30` tags、`<=2200` 字、`0600`、`==10` 工具、`<=320` 字、`>=80%/90%`、`0` Flaky、`0` Secrets/C-H-M）。
- **R2（七大類邊界）**: PASS — 空值 (`EC-01,02`)、溢位 (`EC-03,04`)、非法格式 (`EC-05,06`)、逾時斷線 (`EC-07,08`)、資料遺失損毀 (`EC-09,10`)、併發冪等 (`EC-11,12`)、權限風控 (`EC-13..16`)。
- **R3（冷讀契約核對）**: PASS — 保留 `CREATE_LABELS`/`POST_SUBMENU_LABELS` 與 `VerificationConfig.known_handles_path=None`，獨立 `JA_CREATE_SELECTORS` 禁寬鬆 `button:has-text("投稿")`，既有 `10` 工具合約相容。

## 2. Non-Blocking 收斂紀錄（交由 Stage 2 實作吸收）

- `NB-01`（`T-623`）：`social_stage_post` 之 `schedule_mode` / `aspect_ratio` / `hashtag_placement` / `mention_mode` 須避免預設值覆蓋 Layer 2 `batch_meta.yaml` 與草稿預設 `ig_native`（`schedule_mode: str | None = None`，live fallback `"local_queue"`）；`collaborator=""` 視為停用；`dry_run=True` 略過線上 adapter 驗證。
- `NB-02`（已修正）：`docs/01_spec.md` `EC-11` `采` → `採`。
- `NB-03`（已補強 `EC-15`）：單獨傳入 `schedule_start` 或 `schedule_interval_hours`、`bool`/`NaN`/`inf` 拋 `GuardError`；naive ISO-8601 預設 `Asia/Taipei`。
- `NB-04`（已補強 `EC-05`）：顯式 `slug` 禁 `/`、`..`、`\`；合法 `<subdir>/<grandchild>` 映射為 `<subdir>__<grandchild>`。
- `NB-05`（`T-622`）：捕捉 `caption_builder` `GuardError` 轉為 `status="invalid"` + `validation_errors`。
- `NB-06`（統一基準）：`MAX_BATCH_META_BYTES = 65536`。
- `NB-07`（`T-621`）：子選單限定 `[role="menu"]`/`[role="menuitem"]`/彈出容器排除側欄 `nav`；`search_accounts()` 核對 `svg[aria-label="検索"]` 安全選擇器。
