# IG 排程、Hashtag 與 `@` 標註規格 (`v0.2.0`)

## 1. 功能需求

### FR-01: Hashtag 正規化 (`src/social/caption_builder.py`)
- 支援 `hashtags` 與 `hashtag_placement: "block"|"inline"`（`"block"` 為 `\n\n` 附掛，`"inline"` 為空白連接）。
- 去多餘 `#`/空白、保留 Unicode `\w`、單 `#` 前綴、大小寫無關去重；總數 `<=30`、總長 `<=2200`（超限拋 `GuardError`）。

### FR-02: `@` 標註 (`caption_builder.py`, `instagram.py`)
- `mentions` + `mention_mode: "typeahead"|"plain"`；格式 `^[A-Za-z0-9._]{1,30}$`（禁 `@@`/`..`/尾`.`），上限 `<=20`。
- 分段輸入等選單 `<=1.5s`，僅精確匹配點擊；逾時/不符送 `Escape`，回 `resolved_mentions`/`unresolved_mentions`。

### FR-03: 雙引擎排程 (`src/scheduler/`, `instagram.py`)
- `local_queue`：`schedule_queue.json`（`0600`, `flock`, 原子寫）+ `worker.py`；`stage_post` 建 `PENDING_APPROVAL` + `confirm_token`；`publish_staged` 轉 `SCHEDULED`；到期複驗 `MediaGuard`/`check_session`（`PAUSED_AUTH_REQUIRED`），重試 `<=2` 次。
- `ig_native`：驗 `+20m~+75d`，開進階排程停於 Schedule 前截圖；個人帳回 `native_schedule_unavailable`。

### FR-04: 9 工具 MCP 與全域整合 (`mcp_social_server.py`, `install_global.sh`)
- 擴充 `social_stage_post` 並新增 `social_schedule_manage(action="list"|"status"|"cancel"|"retry", job_id=None)`；總數嚴格 `9` 工具且描述 `<=320` 字元；更新 `install_global.sh`（含 `start_scheduler.sh`）、`SKILL.md`、`README.md`。

## 2. 驗收準則 (Given / When / Then)

### AC-01
- Given `"早安"`, `hashtags=["##咖啡","Coffee","手沖_1"]`, `placement="block"` -> When `build_caption` -> Then `"早安\n\n#咖啡 #Coffee #手沖_1"`。

### AC-02
- Given `"今日"`, `hashtags=["coffee","COFFEE","tea"]`, `placement="inline"` -> When `build_caption` -> Then `"今日 #coffee #tea"`。

### AC-03
- Given `mentions=["alice.dev","@Bob_99"]` -> When `build_caption` & `segment_caption_for_mentions` -> Then 正規化並切分為 `text`/`mention` 片段。

### AC-04
- Given `mention_mode="typeahead"` 僅見 `@alice.dev_official` -> When 等 `<=1.5s` -> Then 送 `Escape`，計入 `unresolved_mentions`。

### AC-05
- Given `mention_mode="typeahead"` 出現 `@Alice.Dev` -> When 綁定 -> Then 點擊並計入 `resolved_mentions`。

### AC-06
- Given 未來 `schedule_at` (`local_queue`) -> When `social_stage_post` -> Then 建 `PENDING_APPROVAL` 並回 `confirm_token`, `job_id`, 預覽圖。

### AC-07
- Given `PENDING_APPROVAL` -> When `social_publish_staged(token)` -> Then 轉 `SCHEDULED`；重用拋 `GuardError`。

### AC-08
- Given 到期 `SCHEDULED` 且登入有效 -> When `process_due_jobs_once` -> Then 原子轉 `RUNNING`、發佈並標 `PUBLISHED`。

### AC-09
- Given 專業帳號 `+20m~+75d` `ig_native` -> When `stage_post` -> Then 停於 Schedule 前截圖；`publish_staged` 才點 Schedule。

### AC-10
- Given `social_browser` MCP -> When `list_tools` & `social_schedule_manage` -> Then 精確 `9` 工具（描述 `<=320` 字）且 `list/status/cancel/retry` 可用。

## 3. 七大類邊界條件

### EC-01
- [空值/缺失] 空/空白/`###` Hashtag 靜默忽略。

### EC-02
- [空值/缺失] 無時區 `schedule_at` 套用 `Asia/Taipei`。

### EC-03
- [極大值/溢位] 合併 Hashtag `>30` 拋 `GuardError`。

### EC-04
- [極大值/溢位] Caption `>2200` 字或 `@mentions` `>20` 拋 `GuardError`。

### EC-05
- [非法格式] 不符 `^[A-Za-z0-9._]{1,30}$`、`@@`、`..`、結尾 `.` 拋 `GuardError`。

### EC-06
- [非法格式] 非法 ISO-8601、過去時間或 `ig_native` 超出 `+20m~+75d` 拋 `GuardError`。

### EC-07
- [逾時/斷線] typeahead `>1.5s` 或無精確匹配送 `Escape` 留純文字。

### EC-08
- [逾時/斷線] Worker CDP/網路失敗退避重試上限 `2` 次後標 `FAILED`。

### EC-09
- [資料遺失/損毀] 到期前媒體遺失或違反 `MediaGuard` 標 `FAILED_MEDIA_MISSING`。

### EC-10
- [資料遺失/損毀] 原子寫入 `0600`；損毀備份 `*.corrupt.{ts}`。

### EC-11
- [併發/冪等] `flock` 原子轉態 `SCHEDULED->RUNNING`。

### EC-12
- [併發/冪等] 重用 token 或取消終態/執行中任務拋 `GuardError`。

### EC-13
- [權限/風控] 未登入/2FA 轉 `PAUSED_AUTH_REQUIRED`，絕不繞過。

### EC-14
- [權限/風控] 個人帳號用 `ig_native` 回 `native_schedule_unavailable`。

## 4. 非功能需求

### NFR-01
- Worker 輪詢 `<=15s`，觸發延遲 `<=30s`。

### NFR-02
- MCP 總工具 `9` 個（`<=10`），描述 `<=320` 字元。

### NFR-03
- 全專案覆蓋 `>=80%`、核心模組 `>=90%`、EC `100%`、R3 0 Flaky。

### NFR-04
- `0600` 佇列、`MediaGuard` 複驗、0 密鑰/危險呼叫。

### NFR-05
- 未傳新參數相容；`test_guards_and_bridge.py` 7 項全過（9 工具）。

## 5. `FR × NFR` 衝突決策

- 9 工具 vs 8 工具舊測：維持 `9` 工具，第 7 項斷言同步為 9 工具，其餘 6 項與相容性不變。
- 佇列持久化 vs 最小權限：強制 `0600`、`flock`、原子寫入與 Stage 4 權限檢查。
- 建議等待 vs 時效：每筆上限 `1.5s`，逾時即 `Escape` 降級。

## 6. 追溯矩陣 (`T-R{1|2}-{AC|EC}`)

- `test_caption_builder.py` -> `T-R1-AC-01`, `T-R1-AC-02`, `T-R1-AC-03`, `T-R2-EC-01`, `T-R2-EC-03`, `T-R2-EC-04`, `T-R2-EC-05`
- `test_scheduler_store.py` -> `T-R1-AC-06`, `T-R1-AC-07`, `T-R2-EC-02`, `T-R2-EC-06`, `T-R2-EC-10`, `T-R2-EC-11`, `T-R2-EC-12`
- `test_scheduler_worker.py` -> `T-R1-AC-08`, `T-R2-EC-08`, `T-R2-EC-09`, `T-R2-EC-11`, `T-R2-EC-13`
- `test_ig_mentions_and_schedule.py` -> `T-R1-AC-04`, `T-R1-AC-05`, `T-R1-AC-09`, `T-R2-EC-06`, `T-R2-EC-07`, `T-R2-EC-14`
- `test_mcp_schedule_tools.py` -> `T-R1-AC-06`, `T-R1-AC-07`, `T-R1-AC-10`, `T-R2-EC-12`
- `test_guards_and_bridge.py` -> 既有 7 項全過（含 9 工具契約）
