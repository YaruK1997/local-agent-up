# 階段 1 規格自測與審查紀錄 (`docs/01_spec_review.md`)

## R1 歧義掃描結論
- **狀態**：`PASS`（0 模糊詞）
- **查核項目**：
  - `FR-01` 明確量化 `<= 30` Hashtags、`<= 20` `@mentions`、`<= 2,200` 字元、`^[A-Za-z]{1,8}[0-9]{1,4}$` 與 `{`/`}` 殘留檢核。
  - `FR-02` 明確量化 `exif_max_day_diff` 預設 `1` 天、無 EXIF 標註 `exif_status="missing"`、`strict_verify=true` 阻擋門檻。
  - `FR-03` 明確量化帳號預檢逾時 `<= 5.0s`、協作者 typeahead 等候 `<= 1.5s`（逾時按 `Escape` 收合並回報 `manual_required`）、日文 IG Web 介面選擇器清單。
  - `FR-04` 明確量化 MCP 工具數維持 `9` 個（`<= 10`）、單工具描述 `<= 320` 字元。

## R2 7 大類邊界覆蓋結論
- **狀態**：`PASS`（7 類 14 項 `EC-01` ~ `EC-14` 覆蓋率 100%）
  1. 空值/缺失：`EC-01`, `EC-02`
  2. 極大值/溢位：`EC-03`, `EC-04`
  3. 非法格式：`EC-05`, `EC-06`
  4. 逾時/斷線：`EC-07`, `EC-08`
  5. 資料遺失/損毀：`EC-09`, `EC-10`
  6. 併發/冪等：`EC-11`, `EC-12`
  7. 權限/風控：`EC-13`, `EC-14`

## L1 Brain 保守預設決策紀錄
1. **軟性校驗預設不無故阻擋發文**：無 EXIF（`exif_status="missing"`）或行事曆查無場次（`calendar_status="unknown_event"`）或帳號查核超時（`timeout_unverified`）於 `strict_verify=false` 預設模式下均產生結構化 `verification_report` 警示供兩階段人工確認；格式錯誤與 YAML 損毀則強制拋 `GuardError`。
2. **`social_stage_post` 參數向後相容**：新增 `template_id`、`template_vars`、`collaborator`、`verify_before_stage=True` 四項選填參數，未傳 `template_id` 時與 `v0.2.0` 完全相容。
3. **排程佇列不重渲染**：`ScheduleStore` 保存已渲染 `caption`、`collaborator` 與 `verification_summary`，`ScheduleWorker` 到期僅轉傳 `collaborator` 而不重跑範本渲染。

## R3 Clean-Room 冷讀審查紀錄
- **審查 ID**：`REV-STAGE1-R3`（透過 `prepare-review --stage 1` 派發乾淨上下文 `W4_REVIEWER_TESTER`）
- **判定**：`PASS`（`blocking_count: 0`）
- **查核摘要**：33 項條文（`FR-01`~`FR-04`、`AC-01`~`AC-10`、`EC-01`~`EC-14`、`NFR-01`~`NFR-05`）全數量化無歧義、`00_task_dag.json`（`T-301`~`T-307`）無環相依且同批互斥、9 工具 MCP（`<= 320` 字元）與兩階段確認完整保留。
