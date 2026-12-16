# 全域部署與維運指南 (`docs/06_deployment_guide.md`)

## 1. 全域執行環境架構
本專案於執行 `./scripts/install_global.sh` 後，將所有運行組件安裝至 `~/.local-agent-up/` 與 `~/.local/bin/`，不依賴任何專案目錄：

| 組件 | 全域路徑 | 預設埠號 / 權限 |
| :--- | :--- | :--- |
| Python 虛擬環境 | `~/.local-agent-up/venv/` | Python 3.12 (non-editable) |
| 全域設定檔 | `~/.local-agent-up/config.yaml` | `scheduler.poll_interval_sec: 15`, `Asia/Taipei`, `verification.*` |
| 文案範本與場次行事曆 | `~/.local-agent-up/templates/`、`~/.local-agent-up/config/events_calendar.yaml` | `ig_cosplay_event_v1`、`FF46`–`FF48` / `CWT68`–`CWT69` / `PF41`–`PF42` |
| `llama-server` 啟動腳本 | `~/.local-agent-up/bin/start_llama.sh` (`~/.local/bin/llama-local`) | `127.0.0.1:8080` |
| `gemini_bridge` 啟動腳本 | `~/.local-agent-up/bin/start_bridge.sh` | `127.0.0.1:8090` |
| 專用 Chrome CDP 啟動腳本 | `~/.local-agent-up/bin/start_chrome.sh` | `127.0.0.1:9222` |
| 排程器背景守護行程 | `~/.local-agent-up/bin/start_scheduler.sh` | PID 鎖控 + 日誌 `runtime/logs/scheduler.log` |
| 排程佇列持久化檔案 | `~/.local-agent-up/runtime/schedule_queue.json` | 強制 POSIX `0600` + `fcntl.flock` |
| 全域 Skill 與設定 | `~/.gemini/config/skills/social-browser/SKILL.md`、`~/.local-agent-up/agy-local-settings.json` | 註冊 `social_browser` 9 工具 |

## 2. 安裝與更新指令
```bash
# 更新全域 venv、啟動腳本、agy-local-settings.json 與 SKILL.md（保留既有用戶 config.yaml）
./scripts/install_global.sh

# 若需強制重寫 ~/.local-agent-up/config.yaml
./scripts/install_global.sh --force
```

## 3. 排程守護行程與服務健康驗證
```bash
# 啟動背景排程器（冪等，已啟動則不重複啟動）
~/.local-agent-up/bin/start_scheduler.sh

# 檢視排程器存活與佇列權限/統計
~/.local-agent-up/venv/bin/python -m src.scheduler.worker --status

# 單次觸發到期排程測試
~/.local-agent-up/venv/bin/python -m src.scheduler.worker --once

# 各核心端點健康檢查
curl -sf http://127.0.0.1:8080/health
curl -sf http://127.0.0.1:8090/health
curl -sf http://127.0.0.1:9222/json/version
```

## 4. 安全護欄與人工接手原則
- **兩階段確認與預檢報告 (`verification_report`)**：無論立即發文、`local_queue` 排程或 `ig_native` 排程，皆必須先呼叫 `social_stage_post`（可選傳 `template_id`、`template_vars`、`collaborator`、`verify_before_stage`）取得結構化場次／EXIF／`@handle` 預檢報告、預覽截圖與 `confirm_token`，經人類明確確認後方可呼叫 `social_publish_staged(confirm_token)`。
- **日文／英文／繁體中文 IG Web 介面支援**：`InstagramWebAdapter` 完整支援 `ja` / `en` / `zh-TW` 按鈕與登入偵測，遇登入頁、2FA 或安全驗證時一律暫停並交由人工於可見 Chrome 視窗完成驗證（排程任務轉為 `PAUSED_AUTH_REQUIRED`，完成後透過 `social_schedule_manage(action="retry", job_id="...")` 恢復）。
