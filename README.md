# local-agent-up

輕量本地 AI Agent 專案：以 **`llama.cpp` (`Gemma 4 E4B` `Q8_0` + 視覺 `mmproj`)** 作為本地推論核心，預設串接 **`agy` CLI** 作為互動輸入介面，並結合持久化 **Google Chrome CDP** 瀏覽器控制層，實現社群媒體（預設 **Instagram**）的讀取、互動與安全圖影上傳。

所有本地模型權重、設定檔、虛擬環境、日誌與 Chrome Profile 皆安裝於**全域路徑**（不綁定、不存放在專案目錄內），安裝後可在電腦上任何目錄直接呼叫 `agy-local`。

## 全域路徑配置

| 用途 | 全域路徑 |
| :--- | :--- |
| **GGUF 模型與 `mmproj` 權重快取** | `~/.cache/huggingface/hub/models--ggml-org--gemma-4-E4B-it-GGUF/` |
| **全域執行環境與啟動腳本** | `~/.local-agent-up/`（含 `venv/`、`bin/`、`config.yaml`、`agy-local-settings.json`） |
| **模板與活動日曆（全域同步）** | `~/.local-agent-up/templates/`、`~/.local-agent-up/config/events_calendar.yaml` |
| **全域指令入口（已於 `$PATH`）** | `~/.local/bin/agy-local`、`~/.local/bin/llama-local` |
| **全域 MCP 與 Skill 註冊** | `~/.gemini/config/mcp_config.json`、`~/.gemini/config/skills/social-browser/SKILL.md` |
| **Chrome 持久化登入 Profile** | `~/.local-agent-up/chrome-profile` |
| **媒體上傳安全收件匣** | `~/.local-agent-up/media_inbox/` |
| **執行日誌與截圖** | `~/.local-agent-up/runtime/logs/`、`~/.local-agent-up/runtime/screenshots/` |
| **本地排程佇列（`0600`）** | `~/.local-agent-up/runtime/schedule_queue.json`（含 `flock` 鎖與 `scheduler.pid`） |

## 安裝與更新全域環境

1. **安裝系統依賴（首次）**
   ```bash
   ./scripts/setup_mac.sh
   ```
2. **安裝／更新本地模型與全域代理環境至 `~/.local-agent-up/` 與 `~/.local/bin/`**
   ```bash
   ./scripts/install_global.sh
   ```
   *(若修改過程式碼或想重設 `~/.local-agent-up/config.yaml`，可加上 `--force`：`./scripts/install_global.sh --force`。)*

## 全域使用方式

在**任何目錄**直接執行：

```bash
agy-local
```

- 首次使用時，會開啟專用持久化 Chrome 視窗（Profile 位於 `~/.local-agent-up/chrome-profile`）。請在該視窗手動完成一次 Instagram 登入，登入態會永久保存於本地。
- 也可單獨執行 `llama-local` 啟動 `llama-server`（Port `8080`），或在任何專案目錄執行原本雲端登入的 `agy`，透過全域註冊的 `social_browser` MCP 與 `social-browser` Skill 調度本地瀏覽器。
- 若需以 Antigravity SDK 本地模式執行，可使用 `agy-local --sdk`。

## v0.3 模板引擎、預檢驗證與日文 IG 支援

- **Caption 模板引擎與 SSOT（`templates/ig_cosplay_event_caption.yaml`、`src/social/template_engine.py`）**：`social_stage_post` 支援 `template_id`（例如 `ig_cosplay_event_v1`）與 `template_vars`，統一渲染活動日期、Cosplayer `@handle` 與同步活動 Hashtag（如 `FF47` → `#ff47`），嚴格驗證日曆日期合法性並阻擋未解析的 `{placeholder}`。
- **活動日曆 × 照片 EXIF 交叉驗證（`src/social/verifier.py`、`config/events_calendar.yaml`）**：預設啟用 `verify_before_stage=True`，自動核對 `event_code`、`Day{N}`、活動日期與活動 Hashtag 是否一致，並比對照片 EXIF `DateTimeOriginal`（允許 `±1` 天誤差；無 EXIF 時僅提示警告不阻擋）。
- **`@handle` 存在性預檢與 Collaborator 共同投稿**：自動預檢 `@mentions` 與 `collaborator` 帳號是否存在（遇未登入或 2FA 立即暫停交由人工處理），將結構化 `verification_report` 隨預覽截圖與 `confirm_token` 一併回傳，須經使用者明確確認後才可呼叫 `social_publish_staged`。支援 IG Collaborator 自動搜尋邀請（失敗時回報 `collaborator_status="manual_required"`）。
- **日文版 Instagram Web（`ja`）完整支援**：於既有英文／繁體中文介面外，新增日文 IG 標籤與提示偵測（作成／投稿／次へ／シェア／予約投稿／共同投稿者／キャプション／404 與登入提示）。
- **全域參考檔同步（`scripts/install_global.sh`）**：執行安裝或更新時會自動將 `templates/*.yaml` 與 `config/events_calendar.yaml` 同步至 `~/.local-agent-up/`，並於 `config.yaml` 範本預設寫入 `verification:` 設定區塊。

## v0.2 排程、Hashtag 與 @Mention 功能

- **9 工具 MCP (`social_browser`)**：維持精簡 9 個工具且描述皆 `<= 320` 字元，於既有 8 工具外新增 `social_schedule_manage`（支援 `list` / `status` / `cancel` / `retry`，並遮罩 `confirm_token`）。
- **Hashtag 正規化**：`social_stage_post` 支援 `hashtags` 與 `hashtag_placement`（`block` 換行區塊或 `inline` 行內接續），自動補 `#`、大小寫無關去重、上限 30 個，並驗證總文案長度 `<= 2200` 字元。
- **`@` Mention Typeahead 綁定**：支援 `mentions` 與 `mention_mode`（預設 `typeahead` 逐段輸入 `@handle` 並點選 Instagram 下拉選單完成真實標籤綁定，或使用 `plain` 純文字模式；上限 20 個）。
- **雙引擎排程發佈**：
  - **`local_queue`（預設）**：接受未來 ISO-8601 `schedule_at`（未含時區預設為 `Asia/Taipei`），建立 `PENDING_APPROVAL` 任務並產出預覽縮圖與單次 `confirm_token`；經使用者確認呼叫 `social_publish_staged` 後轉為 `SCHEDULED`，儲存於 `~/.local-agent-up/runtime/schedule_queue.json`（權限強制 `0600`）。
  - **`ig_native`（專業 / 創作者帳號）**：支援 Instagram 原生排程開關（`+20 分鐘` 至 `+75 天`），於發佈前暫停回傳預覽截圖待確認。
- **背景排程守護進程（`start_scheduler.sh`）**：執行 `agy-local` 時會自動檢查並背景啟動 `~/.local-agent-up/bin/start_scheduler.sh`；亦可手動執行查詢狀態：
  ```bash
  ~/.local-agent-up/bin/start_scheduler.sh --status
  ```

## 安全護欄

- **媒體上傳白名單**：預設僅允許上傳 `~/.local-agent-up/media_inbox/`（或設定檔核准的圖片/影片檔）。
- **兩階段發佈確認**：`social_stage_post` 僅會完成選圖、裁切比例與文案填入並回傳預覽截圖與 `confirm_token`；必須經使用者確認後呼叫 `social_publish_staged` 才會點擊最終「分享 / Share」。
- **人工接手驗證**：遇到登入頁、2FA 或平台安全驗證時自動暫停，交由使用者於可見 Chrome 視窗操作。
