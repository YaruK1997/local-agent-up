# IG Cosplay 場次標準化發文 Prompt 範本 (`ig_cosplay_event_v1`)

> 本範本對應 [`templates/ig_cosplay_event_caption.yaml`](./ig_cosplay_event_caption.yaml)（`template_id: ig_cosplay_event_v1`）與 [`config/events_calendar.yaml`](../config/events_calendar.yaml)。
> 核心原則：**先自動查找（圖片 EXIF、檔名、場次日曆表與預設值），只針對缺漏或衝突變數以 `/grill-me` 逐題釐清；文案嚴格鎖定範本格式、排程預設 `ig_native`、一律停在預覽截圖與 `confirm_token` 等人工核可。**
> 呼叫 `call_mcp_tool` 執行任何 `social_browser` 工具（含 `social_inspect_media`、`social_read`、`social_stage_post`、`social_publish_staged`）時，務必指定 `ServerName="social_browser"`。

---

## 執行流程圖 (ASCII)

```text
  [Step 0] 預設自動查找、雙層 batch_meta.yaml 與離線草稿預覽 (零打擾・免開 Chrome・不寫檔)
     ├─ 呼叫本機唯讀 MCP 工具 social_inspect_media(include_draft_preview=True, auto_search_ig=False)（ServerName="social_browser"）：
     │    ├─ 掃描 ./media_inbox/<子目錄>/（無孫目錄=單批；有孫目錄=Batch #1, #2...）
     │    ├─ 讀取每張圖 EXIF (DateTimeOriginal / 相機鏡頭 / 解析度與比例，自動脫敏 GPS)
     │    ├─ 反查 config/events_calendar.yaml 推導每批 year, month_abbr, day, event_code, day_num
     │    └─ 合併雙層 batch_meta.yaml（<subdir>/ 共享 + <subdir>/<grandchild>/ 覆寫）與 known_handles 候選提示（不盲選）
     ├─ 若未指定 coser_handle 且未命中 known_handles：可用 auto_search_ig=True（僅連既有 CDP）或 social_read(target="inbox_search:<子目錄>", limit=5) 找 Top-5 候選 Coser
     └─ 套用預設值: collaborator="yaru_tsukumo", photo_tag_handle=coser_handle, aspect_ratio="original", schedule_mode="ig_native"
           │
           ▼ (選用：離線保存 0600 草稿)
  [Step 0.5] social_stage_post(..., dry_run=True)
           │  └─ 0 Chrome、0 上傳、零 confirm_token；驗證並以 0600 寫入 ./.runtime/drafts/<slug>.{json,md}
           ▼
  [Step 1] 缺漏與衝突檢查 ──► 凡有缺漏 / EXIF與場次不符 / 建議 handle / 多筆候選
           │                    └──► 啟動 /grill-me 逐題釐清 (列出已自動偵測值供確認，只問缺漏項)
           ▼ (所有變數皆已鎖定且通過校驗)
  [Step 2] social_read(target="session") ──► 若需登入 / 2FA ➔ 暫停交由人類於可見 Chrome 完成
           │
           ▼ (已登入)
  [Step 3] social_stage_post(template_id="ig_cosplay_event_v1", verify_before_stage=True, ...)
           │  └─ 嚴格依範本渲染 (禁改字/增刪換行/加 emoji) + 帳號預檢 + ig_native 排程設定
           ▼
  [Step 4] 停於預覽截圖 + verification_report + 單次 confirm_token ──► 人類回覆「確認排程」才 publish
```

---

## 標準化參數規格表

| 參數名稱 | 層級 | 型別 / 格式 | 自動查找來源 | 缺漏時 `/grill-me` 處理方式 |
| :--- | :--- | :--- | :--- | :--- |
| `media_paths` | 必填 | `list[str]`（1~10 張，支援原生輪播） | 掃描 `./media_inbox/` | 列出收件匣檔案請使用者選取與確認排序 |
| `year` | 必填 | `int`（4 位數西元年，如 `2026`） | 圖片 EXIF `DateTimeOriginal` ➔ `events_calendar.yaml` | 若無 EXIF 或檔名無年份，詢問拍攝年份 |
| `month_abbr` | 必填 | `str`（含句點英文縮寫，如 `Aug.`） | 由 EXIF 日期或 `events_calendar.yaml` 自動轉換 | 隨日期自動推導（`Jan.` ~ `Dec.`，不可漏句點） |
| `day` | 必填 | `int`（`1`–`31`） | 圖片 EXIF `DateTimeOriginal` ➔ `events_calendar.yaml` | 若無 EXIF 或與場次跨日，詢問實際活動日 |
| `event_code` | 必填 | `str`（`^[A-Za-z]{1,8}[0-9]{1,4}$`，如 `FF47`） | 依日期反查 `events_calendar.yaml` 或檔名比對 | 列出該月份／年度候選場次請使用者選擇 |
| `day_num` | 必填 | `int`（`1`/`2`/`3`...） | 依 `(event_code, date)` 對照 `events_calendar.yaml` | 若日期不在場次表內，詢問對應 `DayN` |
| `coser_handle` | 必填 | `str`（**不含前導 `@`**，`^[A-Za-z0-9._]{1,30}$`） | **預設自動以 `media_inbox/<子目錄名稱>` 搜尋 IG Top-5 候選**（並優先比對 `config/known_handles.local.yaml`，複製自 `config/known_handles.yaml.example`） | 列出 Top-5 候選由 `/grill-me` 人工擇定（嚴禁盲選），並驗真 |
| `extra_hashtags` | 選填 | `list[str]`（預設 `[]`，總標籤 `<= 30`） | 預設 `[]` | 詢問是否追加角色／作品標籤（無則略過） |
| `collaborator` | 選填 | `str`（預設 `"yaru_tsukumo"`） | 範本預設 `"yaru_tsukumo"` | 僅於使用者欲更改或關閉協作者時修改 |
| `photo_tag_handle` | 選填 | `str \| null`（**預設對齊 `coser_handle`**） | **預設自動帶入已確認的 `coser_handle`**（除非顯式關閉） | 僅於欲停用或改標其他帳號時覆寫（自動標記於照片上，失敗時降級回報 `manual_required`） |
| `aspect_ratio` | 選填 | `"original"`（範本固定預設） | 範本 `render_settings.aspect_ratio` | 輪播混用直／橫圖時提醒確認裁切 |
| `schedule_mode` | 選填 | `"ig_native"`（預設）\| `"local_queue"` | 預設 `"ig_native"` | 若帳號不支援 IG 原生排程，詢問是否改 `local_queue` |
| `schedule_at` | 選填 | ISO 8601（`+20m` ~ `+75d`，如 `2026-08-24T20:00:00+08:00`） | 使用者輸入 | 未指定時詢問目標排程日期時間（或改立即發文） |

---

## 📋 可直接複製使用的標準 Prompt（自動查找 ＋ `/grill-me` 釐清版）

```text
請使用 IG 發文範本 `ig_cosplay_event_v1`（`templates/ig_cosplay_event_caption.yaml`）幫我準備一篇 Instagram 貼文（支援單張或多張原生輪播，排程模式預設 `ig_native`）。

【已知線索（未填的項目請你先自動查找）】
- 圖片檔名（位於 ./media_inbox/）：[可留空，或填入例如 ff47_d3_01.jpg, ff47_d3_02.jpg]
- coser_handle（不含 @）：[可留空，缺漏請用 /grill-me 問我]
- 活動／日期備註：[可留空，請先讀圖片 EXIF 與 config/events_calendar.yaml 自動推導]
- extra_hashtags：[預設 []]
- collaborator：[預設 yaru_tsukumo]
- schedule_mode：[預設 ig_native]
- schedule_at（ISO 8601，+20m ~ +75d）：[可留空，缺漏請用 /grill-me 問我]

【強制執行流程】
1. **預設自動查找、離線草稿預覽與孫目錄多批次佇列階段（先查再問，`v0.6.2`）**：
   - 先呼叫本機唯讀 MCP 工具 `social_inspect_media(path=None, include_camera_exif=True, include_draft_preview=True, auto_search_ig=False)`（`ServerName="social_browser"`）離線掃描 `./media_inbox/` 及其 `<子目錄>/<孫目錄>`，讀取 EXIF 拍攝時間／相機鏡頭／解析度／直橫比例（自動脫敏 GPS）、反查 `config/events_calendar.yaml`、並合併雙層 `batch_meta.yaml`（`<subdir>/` 共享欄位 + `<subdir>/<grandchild>/` 單批覆寫；已知帳號可參考 `config/known_handles.yaml.example` 複製為 gitignored `config/known_handles.local.yaml`）。
   - **可選離線落地草稿**：需先檢視可審閱草稿檔時，呼叫 `social_stage_post(..., dry_run=True)`（免開 Chrome、免上傳、零 `confirm_token`，驗證通過後以 `0600` 原子寫入 `./.runtime/drafts/<slug>.{json,md}`）。
   - **孫目錄多批次判定**：若 `<子目錄名稱>/` 內包含**孫目錄（`<子目錄>/<孫目錄>/`）**，請將每個孫目錄判定為**獨立貼文批次（Batch #1, #2, ...）**並依名稱排序建立處理佇列（同子目錄下的批次共享確認後的 `coser_handle`，但各自擁有獨立圖片清單 1~10 張、獨立 EXIF/場次檢查、獨立 `extra_hashtags` 與錯開的 `schedule_at`）。
   - **預設以 `<子目錄名稱>` 查詢候選 Coser**：若未顯式指定 `coser_handle` 且照片位於子目錄中，呼叫 `social_read(target="inbox_search:<子目錄>", limit=5)`（自動剝離日期與場次字樣並優先比對 `config/known_handles.local.yaml`，複製自 `config/known_handles.yaml.example`）取得 Top-5 候選帳號清單（嚴禁自行盲選）。
   - 預設啟用 `photo_tag_handle`（自動對齊確認後的 `coser_handle`，預設 `photo_tag_scope="first"`，失敗時回報 `manual_required`）、`collaborator="yaru_tsukumo"`、`aspect_ratio="original"` 與 `schedule_mode="ig_native"`。
   - 彙整一張「批次佇列清單 ＋ EXIF 與已自動查得參數 vs 缺漏／待確認參數（含 Top-5 候選 Coser）」對照表。

2. **`/grill-me` 缺漏變數釐清階段**：
   - 只要有任何必填變數缺漏（特別是 `coser_handle`、`schedule_at`、多圖排序、或 EXIF 與場次日曆不符／查無場次），請比照 `/grill-me` 模式**逐項明確向我確認**（已自動查到的值直接列成建議選項讓我一鍵確認，不要一次問漏或自行猜測）。

3. **嚴格範本渲染與安全暫存階段（所有變數確認後才執行）**：
   - 先呼叫 `social_read(target="session")` 確認 IG 登入狀態（若需登入／2FA 立即暫停讓我於可見 Chrome 視窗完成）。
   - **嚴格完全按照 `templates/ig_cosplay_event_caption.yaml` 格式**呼叫 `social_stage_post`（`template_id="ig_cosplay_event_v1"`、`aspect_ratio="original"`、`verify_before_stage=True`），嚴禁擅自改寫、增刪正文結構、標點、換行或加入額外文字／emoji：
     ```text
     {year} {month_abbr} {day} {event_code} Day{day_num}

     In Frame: @{coser_handle}

     #cosplay #{event_code_lower} #コスプレ
     ```
   - 排程模式預設 `ig_native`；若遇帳號未開通原生排程（`ig_native_unavailable`），請回報並等我決定是否改用 `local_queue`，不可擅自切換。
   - **逐批安全門鎖**：若為多批次佇列，請**逐批依序處理**（完成 Batch #1 暫存與核可後再進入 Batch #2）；每一批次都必須停在暫存預覽階段，回傳該批完整文案、`verification_report`（含 `resolved_mentions` / `unresolved_mentions` / `collaborator_status`）、預覽截圖路徑與專屬 `confirm_token`。**絕對不可自動呼叫 `social_publish_staged` 或整批跳過核可**，等我逐批檢查確認回覆「確認排程」後才執行。
```

---

## ⚡ 極簡啟動版（只放圖片，全部交給自動查找 ＋ `/grill-me`）

```text
我剛把照片放進 `./media_inbox/` 了。請依 `templates/ig_cosplay_event_post_prompt.md` 規範：先呼叫 `social_inspect_media(include_draft_preview=True, auto_search_ig=False)`（`ServerName="social_browser"`）離線讀取照片 EXIF、雙層 `batch_meta.yaml` 與 `config/events_calendar.yaml` 產出草稿預覽（必要時先執行 `social_stage_post(..., dry_run=True)` 寫入 `0600` 草稿，不開 Chrome 也不產 `confirm_token`）；缺漏或衝突的參數（如 `coser_handle`、`schedule_at`、`extra_hashtags`）請用 `/grill-me` 逐項跟我確認；全部定案後嚴格依 `ig_cosplay_event_v1` 範本與預設 `ig_native` 排程呼叫 `social_stage_post` 暫存預覽（先停在截圖與 `confirm_token`，不要自動發佈）。
```
