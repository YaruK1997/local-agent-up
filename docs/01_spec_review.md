# v0.6.0 Stage 1 R3 規格與任務 DAG 獨立冷讀審查報告

- **審查階段**：Stage 1 R3（Clean-Room Spec & DAG Cold-Read Review）
- **審查對象**：`v0.6.0`（僅讀取 `.scratch/payloads/REV-STAGE1_review_in.json` 與 `docs/00_task_dag.json`）
- **審查角色**：`W4_REVIEWER_TESTER`（`clean_room_bypass: true`）
- **Verdict**: `PASS`（Blocking: `0` / Non-Blocking 建議: `2`）

---

## 1. 審查摘要（Executive Summary）

本次冷讀審查依據 R1（需求明確性與可量化性）、R2（邊界條件七大分類完整性與具體性）、R3（DAG 無環性、路徑互斥性、需求追蹤覆蓋率與驗證指令有效性）逐項核對 `REV-STAGE1_review_in.json` 與 `docs/00_task_dag.json`：

| 審查維度 | 檢核結果 | Blocking 數 | 關鍵核對指標 |
| :--- | :---: | :---: | :--- |
| **R1：FR / AC / NFR 明確性與可量化性** | PASS | 0 | `FR-01..05`、`AC-01..09`、`NFR-01..05` 全數具備明確數值門檻與輸出狀態 |
| **R2：EC 七大邊界分類與具體性** | PASS | 0 | `EC-01..19` 完整涵蓋 7 大邊界分類，觸發條件與預期處置明確 |
| **R3：DAG 拓樸、路徑互斥與驗證指令** | PASS | 0 | 7 項任務無環、`23` 條 `allowed_paths` 兩兩互斥、`38/38` ID 全覆蓋 |

---

## 2. R1 檢核：FR-01..FR-05、AC-01..AC-09、NFR-01..NFR-05 可量化指標核對

所有關鍵量化規格皆已明確定義且前後一致：

1. **MCP 工具預算與描述上限**：嚴格維持 **`10 <= 10`** 個 MCP 工具（含第 10 個離線唯讀工具 `social_inspect_media`），單一工具描述 **`<= 320`** 字元（`FR-04`、`AC-08`、`EC-14`、`NFR-01`）。
2. **設定參數與安全護欄閾值**（`FR-01`、`AC-01`、`EC-03`、`EC-04`、`EC-17`）：
   - `max_carousel_items: int = 10`（單篇限制 `1 <= len(paths) <= 10`，超過 `10` 張或空陣列拋 `GuardError`）。
   - `max_photo_tags: int = 20`（單張照片標記上限 `20` 人，超過拋 `GuardError`；大小寫無關去重）。
   - `max_inbox_depth: int = 2`（僅掃描 `<子目錄>` 與 `<子目錄>/<孫目錄>`，曾孫目錄忽略並回報 `max_depth_exceeded_warning`）。
   - `auto_search_coser: bool = True`、`default_photo_tag_scope: str = "first"`（僅允許 `"first"` 或 `"all"`，非法值拋 `GuardError`）。
   - 嚴格阻擋 `..` 與指向 `media_inbox/` 外部之 symlink（拋 `GuardError`）。
3. **逾時與效能上限**（`FR-03`、`FR-04`、`AC-05`、`EC-07`、`EC-08`、`NFR-02`）：
   - `social_inspect_media`：純離線執行（`0` Chrome 啟動），耗時 **`<= 1.0s`**。
   - 照片自動標記搜尋逾時：**`2.0s`**（逾時或無精確匹配／無按鈕則按 `Escape` 收合並回報 `photo_tag_status="manual_required"`）。
   - IG 帳號搜尋（`search_accounts`）與帳號預檢逾時：**`4.0s`**（`limit` 夾制 `1..10`；逾時回報 `search_status="timeout"` / `timeout_unverified`）。
4. **隱私與安全強制要求**（`FR-02`、`AC-02`、`EC-19`）：
   - 強制預設剝離 `GPSInfo`（`gps_stripped: true`），確保不回傳任何 GPS 經緯度。
   - 維持 `social_stage_post` ➔ 人類核可 ➔ `social_publish_staged(confirm_token)` 兩階段門鎖與每批次獨立 `confirm_token`（`AC-08`、`EC-14`）。
5. **品質與測試覆蓋門檻**（`NFR-03`、`NFR-04`、`NFR-05`）：
   - 全專案行覆蓋率 **`>= 80%`**、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）**`>= 90%`**、19 項邊界條件對應率 **`100%`**。
   - EN / ZH-TW / JA 三語系皆具離線確定性 Mock 測試，Stage 3B R3 雙跑 `0` Flaky；Stage 4 資安掃描 `0` Secrets / `0` Critical-High-Medium / `0` 豁免。

---

## 3. R2 檢核：七大邊界分類（EC-01..EC-19）切片驗證

`EC-01` 至 `EC-19` 共 19 項邊界條件，均已清晰切分至 7 大邊界分類且具可測試之輸入與預期狀態：

| 邊界分類 | 對應編號 | 數量 | 關鍵驗證行為摘要 |
| :--- | :--- | :---: | :--- |
| **空值／缺失** | `EC-01`, `EC-02` | 2 | `photo_tag_handle` 為 `""`/`[]` 向後相容跳過；空 `media_paths` 拋 `GuardError`；空孫目錄標 `empty_batch_skipped` |
| **極大值／溢位** | `EC-03`, `EC-04`, `EC-17` | 3 | 輪播 `> 10` 張或標記 `> 20` 人拋 `GuardError`；`limit` 夾制 `1..10`；深度 `> 2` 層報 `max_depth_exceeded_warning` |
| **非法格式** | `EC-05`, `EC-06` | 2 | 非法 IG handle、`photo_tag_scope` 非 `first`/`all`、`..` 或外部 symlink 逃逸一律拋 `GuardError` |
| **逾時／斷線** | `EC-07`, `EC-08` | 2 | 標記搜尋 `> 2.0s` 按 `Escape` 回 `manual_required`；IG 搜尋／預檢 `> 4.0s` 回 `timeout` / `timeout_unverified` |
| **資料遺失／損毀** | `EC-09`, `EC-10`, `EC-15` | 3 | 毀損或無 EXIF 標 `corrupted`/`missing`；直橫混用報 `carousel_aspect_warning`；剝離後空查詢報 `empty_query` |
| **併發／冪等** | `EC-11`, `EC-12`, `EC-18` | 3 | 大小寫無關 handle 去重；`local_queue` 維持 `0600` + `fcntl.flock`；多批次單批失敗不污染其餘批次 |
| **權限／風控** | `EC-13`, `EC-14`, `EC-16`, `EC-19` | 4 | 禁標記降級 `manual_required` 不誤發；`10 <= 10` 工具與獨立 `confirm_token`；`login_required`/2FA 暫停；強制 `gps_stripped=True` |

---

## 4. R3 檢核：DAG 拓樸、路徑互斥、追蹤覆蓋與驗證指令

### 4.1 DAG 拓樸與無環性（Acyclicity）

`docs/00_task_dag.json` 與 `REV-STAGE1_review_in.json` 之 `dag_traceability` 完全一致，拓樸呈現嚴格單向無環結構：

```text
  [T-601] (STAGE_2: Guards & Config)  \
                                       +--> [T-603] (STAGE_2: IG Tag & Search) --> [T-604] (STAGE_2: MCP & Queue)
  [T-602] (STAGE_2: EXIF & Inbox)     /                                                |
                                                                                       v
  [T-607] (STAGE_3A: Test Suite) <-- [T-606] (STAGE_2: Gate 2 Review) <-- [T-605] (STAGE_2: Docs & Prompt Sync)
```

### 4.2 `allowed_paths` 兩兩互斥性（Pairwise Disjointness）

全數 7 個任務共配置 23 個檔案路徑，經比對皆為具體檔案路徑且**零重複、零目錄前綴重疊（100% Pairwise Disjoint）**：

- `T-601` (`GIT_WORKTREE`): `src/browser/guards.py`, `src/config.py`, `config/settings.yaml`
- `T-602` (`GIT_WORKTREE`): `src/social/exif_reader.py`, `src/social/inbox_discovery.py`, `src/social/template_engine.py`, `src/social/verifier.py`
- `T-603` (`GIT_WORKTREE`): `src/platforms/base.py`, `src/platforms/instagram.py`
- `T-604` (`GIT_WORKTREE`): `src/scheduler/models.py`, `src/scheduler/worker.py`, `src/mcp_social_server.py`
- `T-605` (`GIT_WORKTREE`): `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `docs/06_deployment_guide.md`
- `T-606` (`MAIN_READ_ONLY`): `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json`
- `T-607` (`MAIN_READ_ONLY`): `tests/test_v06_exif_inbox_autotag.py`, `tests/test_mcp_schedule_tools.py`, `tests/test_mcp_v03_template_verify.py`, `tests/test_native_daemon_cli.py`, `docs/03_test_plan.md`

### 4.3 需求追蹤覆蓋率（Traceability Coverage）

- `traceability_index.missing_ids` 為 `[]`。
- 全數 **38 項規格 ID**（`FR-01..05`、`AC-01..09`、`EC-01..19`、`NFR-01..05`）皆已納入 DAG 任務追蹤並由 `T-606`（Gate 2 Review）與 `T-607`（Stage 3A Test Suite）完整覆蓋；`FR-01..05` 亦分別 1-to-1 指派予 `T-601..T-605`。

### 4.4 `verification_cmd` 有效性檢查

- `T-601` ~ `T-604`：皆使用 `.venv/bin/python -m py_compile` 對齊各自 `allowed_paths` 內的 Python 檔案，並接續執行對應單元測試模組，語法與路徑皆正確。
- `T-605`：使用 `grep -q 'social_inspect_media'` 檢查文件同步，指令格式正確。
- `T-606`：以 Python 單行指令驗證 `.scratch/review/stage2_gate_result.json` 之 `verdict == 'PASS'`，指令格式正確。
- `T-607`：使用 `.venv/bin/python -m pytest` 執行 `allowed_paths` 內四個確定性測試檔案，語法與路徑皆正確。

---

## 5. 非阻斷性建議（Non-Blocking Advisory Notes）

以下僅供後續實作與自動審查參考，不構成 Stage 1 阻斷項（`0 Blocking`）：

1. **`W3_CODER` 細項標籤追蹤可更細緻**：目前 `AC-06` 與多數 `EC-*`（如 `EC-01`, `EC-02`, `EC-04`, `EC-05`, `EC-07..19`）在 `dag_traceability` 中僅列於 `T-606` 與 `T-607`，尚未標註於對應實作任務（如 `T-602` / `T-603` / `T-604`）的 `spec_refs`。因總體覆蓋率為 100% 且 `FR-01..05` 已明確對齊，故不阻斷；派發 `W3_CODER` 任務時建議於 payload 附上對應 `EC-*` 與 `AC-06`。
2. **`T-605` 驗證指令覆蓋檔數**：`T-605` 的 `verification_cmd` 檢查了 `SKILL.md`、`README.md` 與 `docs/06_deployment_guide.md`，未額外 `grep` `templates/ig_cosplay_event_post_prompt.md`，將於 `T-606`（Gate 2）補齊完整檢核。

---

**最終結論**：`Verdict: PASS`（Blocking: `0`）
