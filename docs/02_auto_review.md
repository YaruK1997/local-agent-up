# Stage 2 Gate 2 自動化對齊審查報告 (`v0.6.2` / `REV-S2-R2-v062` 重審)

- **Review ID**：`REV-S2-R2-v062`（前次：`REV-S2-v062`）
- **Stage**：`STAGE_2`（Retry Round 2 — 僅稽核前次未通過項與增量修復 diff）
- **Base Ref → HEAD**：`cd34655` → `4dc75dcfc9b1a36f2e14d9e681b446ec62b97223`（`a2d29a4` / `wt/T-624-fix`）
- **審查者**：`W4_REVIEWER_TESTER`（100% 乾淨上下文唯讀稽核）
- **審查結論 (`verdict`)**：**`PASS`**（前次 `IMP-01`、`IMP-02` 與 `MIN-01..07` 共 **9/9 項全數關閉**，零回歸；另記 `3` 項非阻擋 `Minor` 殘餘邊界條件）
- **問題統計**：`Critical: 0`｜`Important: 0`｜`Minor: 3`｜`Info: 2`

```text
  [Gate 2 Round 2 重審總覽]
  ┌─────────────────────────┬──────┬──────────────────────────────────────────┐
  │ 審查維度                │ 狀態 │ 關鍵摘要                                 │
  ├─────────────────────────┼──────┼──────────────────────────────────────────┤
  │ 1. AC Alignment (AC1-8) │ PASS │ IMP-01/02 修復通過；AC-04/06 實測正常    │
  │ 2. EC Coverage (EC1-16) │ PASS │ MIN-01..07 全數關閉；無回歸              │
  │ 3. NFR & Architecture   │ PASS │ 10 tools / max 191 字 / 0 Chrome 離線    │
  │ 4. Plan Traceability    │ PASS │ 僅改修復範圍 7 檔；無越界異動            │
  └─────────────────────────┴──────┴──────────────────────────────────────────┘
                                   │
                                   ▼
                 verdict = "PASS" (Critical=0, Important=0, Minor=3)
                 Round 1: IMP-01/02 + MIN-01..07 ──► 9/9 CLOSED
                 Round 2: 新發現 3 項非阻擋 Minor（跨時區同瞬鍵/深層截斷/純掃描懸空檔）
```

> **回歸測試與工具預算實測**：
> - `.venv/bin/python -m pytest -q` → **`202 passed, 10 subtests passed in 43.87s`**
> - MCP 工具數：`TOOL_COUNT = 10`（嚴守 `== 10`），描述長度上限 `max = 191`（嚴守 `<= 320`）：`browser_open=61`, `browser_snapshot=83`, `browser_act=79`, `browser_upload=79`, `browser_screenshot=111`, `social_inspect_media=191`, `social_read=122`, `social_stage_post=172`, `social_publish_staged=97`, `social_schedule_manage=119`。
> - 既有 `AC-06` 真實 `./media_inbox/` 離線驗證（Mock `is_cdp_reachable` / `connect` 拋例外）：回 `status="ok"`, `batch_count=3`，`乙醚/{1,2,3}` 皆判 `CWT74 Day1`、`missing_fields=["coser_handle"]`、無 `confirm_token`、`.runtime/drafts` 不存在。

---

## 1. 審查範圍與輸入

- 前次結果：`.scratch/review/stage2_gate_result.json`（`REV-S2-v062`：`IMP-01`, `IMP-02`, `MIN-01..07`）
- 增量修復 diff Payload：
  - `.scratch/payloads/REV-S2-R2-A_review_in.json`（`src/mcp_social_server.py`, `src/platforms/instagram.py`）
  - `.scratch/payloads/REV-S2-R2-B_review_in.json`（`src/social/draft_builder.py`, `src/social/inbox_discovery.py`）
- 文件 diff：`git diff cd34655..HEAD -- README.md .agents/skills/social-browser/SKILL.md templates/ig_cosplay_event_post_prompt.md`

---

## 2. Round 1 → Round 2 結案對照表（`9/9 CLOSED`）

| 編號 | 原嚴重度 | 修復檔案 / 位置 | Round 2 狀態 | 實測證據與結論 |
| :--- | :--- | :--- | :--- | :--- |
| **`IMP-01`** | Important | `src/mcp_social_server.py:110-117, 379, 412-424` | **CLOSED** | 改以 `(str(subdir_name or ""), str(eff_start))` 分組並存各批 `eff_interval`，依 `batch_id` 字典序累進計算（`curr_dt + timedelta(hours=grp_intervals[ordered_ids[idx - 1]])`）。實測 `parent=24, child1=12, child2=24, child3=24` → `coser/1=2026-12-25T18:00:00+08:00`, `coser/2=2026-12-26T06:00:00+08:00`, `coser/3=2026-12-27T06:00:00+08:00`；`child1` 覆寫不同 `schedule_start`（`2026-12-27`）正確拆組不干擾 `coser/2`（`2026-12-25`）；無效顯式 `schedule_start="not-a-date"` 仍由 `compute_staggered_schedule()` 攔截回 `status="error"`。（跨時區同瞬間字串差異另記 `MIN-R2-01`。） |
| **`IMP-02`** | Important | `src/social/inbox_discovery.py:247-303, 480-523`、`src/mcp_social_server.py:384-392` | **CLOSED** | 抽離 `_scan_grandchild_dir()`；當 `discover_inbox_batches()` 收到 `len(rel.parts) >= 2` 之目錄時，改用 `rel.parts[0]` / `rel.parts[1]` 推導 `subdir_name`、`grandchild_name`、`parent_has_meta`、`coser_search_query` 與 `candidates`，`social_inspect_media()` 亦由 `media_paths[0]` 反查雙層目錄。實測同時存在毒化頂層 `media_inbox/1/batch_meta.yaml`（`poisoned_handle` / `#poison`）時，`social_inspect_media(path="coser/1", include_draft_preview=True)` 正確回傳 `batch_id='coser/1', subdir_name='coser', grandchild_name='1', coser_search_query='coser', coser_handle='parent_coser', hashtags=['#cosplay', '#cwt74', '#コスプレ', '#child1'], schedule_at='2026-12-25T18:00:00+08:00'`；空查詢目錄 `20261225_FF47/1` 正常回 `status='ok', coser_search_query='', search_status='empty_query', known_handle_candidates=[]`。（3 層深與純掃描懸空 symlink 另記 `MIN-R2-02`、`MIN-R2-03`。） |
| **`MIN-01`** | Minor | `src/social/draft_builder.py:461-471` | **CLOSED** | `_values_conflict("month_abbr", ...)` 改用 `parse_english_month_abbr()`（例外退回字串比對）。實測：`Jun/June=False`、`Jul/July=False`、`Sep/Sept.=False`、`Dec/Dec.=False`、`Aug/Jul=True`、`Foo./foo=False`、`Foo/Bar=True`。 |
| **`MIN-02`** | Minor | `src/social/draft_builder.py:104-112` | **CLOSED** | `_resolve_inbox_dir()` 改比對 `base.relative_to(inbox_root).parts` 前綴。實測 `load_batch_meta("foo/coser", "coser/sub", inbox) → 'RIGHT_REL'`、`load_batch_meta("foo/coser", "foo/coser/sub", inbox) → 'RIGHT_FULL'`，不再誤讀 `inbox/coser/sub`（`WRONG_PATH`）。 |
| **`MIN-03`** | Minor | `src/mcp_social_server.py:120-132, 616-696, 734-735` | **CLOSED** | `dry_run=True` 拒收未知 `template_vars` 鍵、非 dict `template_vars`、非法 `hashtag_placement`/`mention_mode`、`caption > 2200` 字與非法 `photo_tag_handles`（實測皆回 `status="error"`）；`photo_tag_handles=["alice","bob"]` 取 `'alice'` 並於 `warnings` 說明忽略 `['bob']`；`photo_tag_handles=[]` 正確清空為 `None` 無誤警；`["Alice","@alice"]` 正確去重無誤警；`caption`/`mentions`/`alt_text`/`location` 寫入 `live-only parameter(s) not applied` 警示且零 `confirm_token`。 |
| **`MIN-04`** | Minor | `src/social/draft_builder.py:286-287` | **CLOSED** | 補檢查 `meta_path.is_symlink() and not resolved_meta.exists()`。實測指向 `inbox_root` 內部（`dang_in`）與外部（`dang_out`）之懸空 symlink 皆拋 `GuardError`。 |
| **`MIN-05`** | Minor | `src/social/draft_builder.py:842-849, 872` | **CLOSED** | 新增遞迴 `_strip_confirm_tokens()`（涵蓋 `dict` / `list` / `tuple`）。實測巢狀 `confirm_token` 經 `save_draft_bundle()` 寫入後 `token_in_saved_json=False`、`mode_json='0o600'`。 |
| **`MIN-06`** | Minor | `src/platforms/instagram.py:29-34, 94-99` | **CLOSED** | `JA_CREATE_SELECTORS` 與 `JA_SEARCH_NAV_SELECTORS` 皆將 `a[aria-label=...]`、`[role="link"][aria-label=...]`、`[role="link"]:has(svg[aria-label=...])` 排在裸 `svg[aria-label=...]` 之前。 |
| **`MIN-07`** | Minor | `README.md:301`、`.agents/skills/social-browser/SKILL.md:23`、`templates/ig_cosplay_event_post_prompt.md:49, 78` | **CLOSED** | `git diff` 與 `grep -n "known_handles"` 確認 3 檔舊敘述皆已統一為 `config/known_handles.local.yaml`（複製自 `config/known_handles.yaml.example`）。 |

---

## 3. Round 2 新增發現（非阻擋：`Critical: 0` / `Important: 0` / `Minor: 3`）

1. **`MIN-R2-01` — `src/mcp_social_server.py:412`**：`stagger_groups` 以原始字串 `str(eff_start)` 作為分組鍵，未正規化至解析後的 UTC 時間點。實測父層 `2026-12-25T18:00:00+08:00` 與子層覆寫 `2026-12-25T10:00:00Z`（同一瞬間、不同偏移格式）會拆為兩個群組並產出等值時間戳。建議以 `_parse_stagger_start(str(eff_start), tz).astimezone(timezone.utc).isoformat()` 作為群組鍵（輸出仍保留原群組時區格式）。
2. **`MIN-R2-02` — `src/social/inbox_discovery.py:481-509`**：`discover_inbox_batches()` 以 `if len(rel.parts) >= 2:` 截斷 3 層以上目標路徑（實測 `social_inspect_media(path="a/b/c", include_draft_preview=True)` 未掃描 `a/b/c` 也未讀取 `media_inbox/c/`，深度與毒化邊界皆安全，但仍掃描了父層 `a/b` 並回傳兄弟檔 `a/b/shallow.png` 與 `max_depth_exceeded_warnings: ['a/b/c']`）。建議改為 `if len(rel.parts) == 2:`，並在 `len(rel.parts) > max_depth` 時僅記錄 `max_depth_exceeded_warnings` 回空批次（或拋 `GuardError`）。
3. **`MIN-R2-03` — `src/social/inbox_discovery.py:486-489`**：當 `<subdir>/batch_meta.yaml` 為指向 `media_inbox` 內部之懸空 symlink 時，純掃描（`include_draft_preview=False`）以 `parent_meta.is_file()` 回傳 `status="ok", has_batch_meta=False`，與 `include_draft_preview=True` 呼叫 `load_batch_meta()` 拋 `GuardError` 略不一致（非阻擋，預覽與 `dry_run` 階段皆會正確攔截）。

### Info / Observations（不計入失敗）

- **`INFO-R2-01`**：`social_stage_post(dry_run=True)` 以 `if mentions is not None:` 判定未套用參數，傳入空清單 `mentions=[]` 仍會附加 `"live-only parameter(s) not applied: mentions."` 警示（可改判 `if mentions:`）；合法 `hashtag_placement`/`mention_mode` 僅驗枚舉未另警示草稿範本不變動排版。
- **`INFO-R2-02`**：`README.md:299` 文案摘要仍寫 ``svg[aria-label="投稿"]``，實作已依 `MIN-06` 將可點擊容器選擇器置頂（不影響執行期行為）。
