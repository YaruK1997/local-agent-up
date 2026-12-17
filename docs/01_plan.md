# EXIF/媒體檢視 MCP、子目錄找 Coser、孫目錄多批次佇列暨照片自動標記計畫 (`v0.6.0`)

## 1. 模組分層與平行 Worktree DAG (`T-601` ~ `T-607`)

| Task ID | Batch | Role | Allowed Paths (嚴格互斥) | 核心介面與職責 |
| :--- | :--- | :--- | :--- | :--- |
| **`T-601`** | Batch 1 | `W3_CODER` | `src/browser/guards.py`, `src/config.py`, `config/settings.yaml` | `SocialConfig` 新增 `max_carousel_items=10`、`max_photo_tags=20`、`max_inbox_depth=2`、`auto_search_coser=True`、`default_photo_tag_scope="first"`；`MediaGuard` 強化 1~10 張與子／孫目錄防逃逸驗證 |
| **`T-602`** | Batch 1 | `W3_CODER` | `src/social/exif_reader.py`, `src/social/inbox_discovery.py`, `src/social/template_engine.py`, `src/social/verifier.py` | 實作獨立 EXIF 引擎（GPS 脫敏 + 場次反查）、`<subdir>/<grandchild>` 多批次佇列掃描與查詢詞萃取、`RenderedCaption.photo_tag_handle`、輪播直橫比例警示 |
| **`T-603`** | Batch 2 | `W3_CODER` | `src/platforms/base.py`, `src/platforms/instagram.py` | 實作 EN/ZH/JA 照片人像自動標記（`first`/`all` + `manual_required` 安全降級）與 `search_accounts(query, limit)` IG 搜尋候選帳號 |
| **`T-604`** | Batch 2 | `W3_CODER` | `src/scheduler/models.py`, `src/scheduler/worker.py`, `src/mcp_social_server.py` | 註冊第 10 個離線唯讀 MCP 工具 `social_inspect_media`、擴充 `social_read` 支援 `search:` / `inbox_search:`、串接 `photo_tag_handles` / `batch_id`，維持 `10 <= 10` 工具與 `<= 320` 字預算 |
| **`T-605`** | Batch 3 | `W3_CODER` | `.agents/skills/social-browser/SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `docs/06_deployment_guide.md` | 同步 10 工具 MCP、EXIF 檢視、子目錄找人、孫目錄多批次佇列與照片自動標記文件 |
| **`T-606`** | Gate 2 | `W4_REVIEWER_TESTER` | `docs/02_auto_review.md`, `.scratch/review/stage2_gate_result.json` | 乾淨上下文執行 `prepare-review --stage 2` 自動對齊審查（0 Critical / 0 Important ➔ `CP-2`） |
| **`T-607`** | Stage 3A | `W4_REVIEWER_TESTER` | `tests/test_v06_exif_inbox_autotag.py`, `tests/test_mcp_schedule_tools.py`, `tests/test_mcp_v03_template_verify.py`, `tests/test_native_daemon_cli.py`, `docs/03_test_plan.md` | 撰寫 `v0.6.0` 全套離線確定性測試（涵蓋全部 19 項邊界條件）並同步既有測試 10 工具斷言 |

## 2. 關鍵安全與架構決策

1. **精準守住 10 工具預算與零 Chrome 啟動**：
   - `social_inspect_media` 為第 10 個工具（`10 <= 10`），純本地唯讀透過 `Pillow` 與 `events_calendar.yaml` 運作，不觸發任何 Chrome CDP 連線；IG 搜尋複用既有 `social_read(target="search:..." | "inbox_search:...")`。
2. **隱私與路徑防線**：
   - `exif_reader.py` 強制預設剝離 `GPSInfo`（`gps_stripped=True`），並透過 `MediaGuard` 阻擋任何 `..` 或 symlink 逃逸。
3. **逐批人工核可紅線**：
   - 孫目錄多批次佇列每批皆獨立產出截圖與專屬 `confirm_token`；IG 搜尋候選帳號嚴禁盲選直接發文。
