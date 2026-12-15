# local-agent-up

輕量本地 AI Agent 專案：以 **`llama.cpp` (`Gemma 4 E4B` `Q8_0` + 視覺 `mmproj`)** 作為本地推論核心，預設串接 **`agy` CLI** 作為互動輸入介面，並結合持久化 **Google Chrome CDP** 瀏覽器控制層，實現社群媒體（預設 **Instagram**）的讀取、互動與安全圖影上傳。

所有本地模型權重、設定檔、虛擬環境、日誌與 Chrome Profile 皆安裝於**全域路徑**（不綁定、不存放在專案目錄內），安裝後可在電腦上任何目錄直接呼叫 `agy-local`。

## 全域路徑配置

| 用途 | 全域路徑 |
| :--- | :--- |
| **GGUF 模型與 `mmproj` 權重快取** | `~/.cache/huggingface/hub/models--ggml-org--gemma-4-E4B-it-GGUF/` |
| **全域執行環境與啟動腳本** | `~/.local-agent-up/`（含 `venv/`、`bin/`、`config.yaml`、`agy-local-settings.json`） |
| **全域指令入口（已於 `$PATH`）** | `~/.local/bin/agy-local`、`~/.local/bin/llama-local` |
| **全域 MCP 與 Skill 註冊** | `~/.gemini/config/mcp_config.json`、`~/.gemini/config/skills/social-browser/SKILL.md` |
| **Chrome 持久化登入 Profile** | `~/.local-agent-up/chrome-profile` |
| **媒體上傳安全收件匣** | `~/.local-agent-up/media_inbox/` |
| **執行日誌與截圖** | `~/.local-agent-up/runtime/logs/`、`~/.local-agent-up/runtime/screenshots/` |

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

## 安全護欄

- **媒體上傳白名單**：預設僅允許上傳 `~/.local-agent-up/media_inbox/`（或設定檔核准的圖片/影片檔）。
- **兩階段發佈確認**：`social_stage_post` 僅會完成選圖、裁切比例與文案填入並回傳預覽截圖與 `confirm_token`；必須經使用者確認後呼叫 `social_publish_staged` 才會點擊最終「分享 / Share」。
- **人工接手驗證**：遇到登入頁、2FA 或平台安全驗證時自動暫停，交由使用者於可見 Chrome 視窗操作。
