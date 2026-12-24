# Gemma 4 E4B Prompt 範本集（`templates/prompts/`）

> 本目錄提供專為本專案本機模型（`ggml-org/gemma-4-E4B-it-GGUF:Q8_0` / `llama-server`）調校的全場景 Prompt 範本集。
> **設計原則：英文結構化規則骨幹（確保 4B 模型最高 Tool-Calling 與 JSON 穩定度）＋ 強制台灣繁體中文輸出（`繁體中文（台灣）`）。**
> 本版採**方案 A（純範本檔，零程式碼改動）**，不會自動覆寫 `src/agent_core.py` 或 `src/gemini_bridge.py`。

---

## 範本索引與工作流對照

```text
templates/prompts/
  │
  ├─ 01_system_core.md ───────────► 系統提示詞骨幹（<= 2200 字元）+ Bridge 精簡指引
  │                                  │  (鎖定 10 工具、ServerName、離線優先、安全紅線)
  │                                  ▼
  ├─ 02_task_ig_workflow.md ──────► 任務 A：離線掃描 & 草稿預覽 (0 Chrome / v0.7.0 防重發)
  │                                 任務 B：Coser Top-5 候選搜尋 (禁盲選)
  │                                 任務 C：兩階段安全暫存 & 人工核可發文
  │
  ├─ 03_task_schedule_ops.md ─────► 任務 A：排程佇列管理 (list / status / cancel / retry)
  │                                 任務 B：IG 唯讀瀏覽與摘要 (禁任何寫入動作)
  │
  └─ 04_vision_v080_assistant.md ─► 視覺 A：單圖描述與構圖檢查 (browser_screenshot)
                                    視覺 B：批次品質評分與首圖排序 (v0.8.0 嚴格 JSON)
                                    視覺 C：角色 / 作品 / 場景 Hashtag 建議 (v0.8.0 嚴格 JSON)
```

| 檔案 | 適用場景 | 寫入／Chrome 風險 | 建議搭配 |
| :--- | :--- | :--- | :--- |
| [`01_system_core.md`](./01_system_core.md) | 系統提示詞與 `gemini_bridge` 精簡尾註參考 | 無（純文字） | `src/agent_core.py` / `src/gemini_bridge.py` 人工檢視 |
| [`02_task_ig_workflow.md`](./02_task_ig_workflow.md) | 離線草稿、找 Coser 帳號、兩階段暫存發文 | A 離線；B 唯讀；C 暫存（需人工確認才發佈） | `./scripts/agy-local` |
| [`03_task_schedule_ops.md`](./03_task_schedule_ops.md) | 管理本機排程佇列、唯讀瀏覽 IG 首頁／帳號／貼文 | A 取消/重試前確認；B 純唯讀 | `./scripts/agy-local` |
| [`04_vision_v080_assistant.md`](./04_vision_v080_assistant.md) | 本機 Metal 視覺描述、選圖排序、`extra_hashtags` 建議 | 無（純本機 `127.0.0.1` 推論，零雲端上傳） | `browser_screenshot` / 未來 `v0.8.0` 審閱流程 |

---

## 與既有範本的分工關係

| 檔案 | 角色定位 |
| :--- | :--- |
| [`templates/ig_cosplay_event_caption.yaml`](../ig_cosplay_event_caption.yaml) | **文案格式 SSOT**（`template_id: ig_cosplay_event_v1`），定義欄位、正則與驗證規則；程式實際渲染來源 |
| [`templates/ig_cosplay_event_post_prompt.md`](../ig_cosplay_event_post_prompt.md) | **互動式完整 SOP**，專攻 Cosplay 場次貼文的「自動查找 ＋ `/grill-me` 逐題釐清 ＋ `ig_native` 排程」長版引導 |
| `templates/prompts/*.md`（本目錄） | **Gemma 4 E4B 全場景模組化 Prompt**，以精簡英文骨幹涵蓋系統指令、短任務、排程維運與 `v0.8.0` 視覺 JSON |

---

## Gemma 4 E4B 執行環境約束（對齊 `config/settings.yaml`）

| 參數 | 設定值 | 對 Prompt 撰寫的影響 |
| :--- | :--- | :--- |
| `llama.hf_repo` | `ggml-org/gemma-4-E4B-it-GGUF:Q8_0` | 4B 級別模型對短句、編號規則、單一 JSON Schema 遵循度最佳 |
| `llama.ctx_size` | `32768` | 仍應避免塞入冗長背景敘述或重複規則 |
| `llama.temperature` | `0.2` | 低溫度適合確定性 Tool-Calling 與結構化 JSON 輸出 |
| `llama.enable_vision` | `true` | 支援多模態視覺推論（僅限 `127.0.0.1` 本機 Metal） |
| `llama.image_max_tokens` | `1120` | 視覺 Prompt 應保持精短，減少每張圖的文字輸出負擔 |
| `bridge.max_system_chars` | `3200` | `01_system_core.md` 核心區塊控制在 `<= 2200` 字元，預留 `<mcp_servers>` 空間 |
| `bridge.max_tools` | `12` | `social_browser` 固定嚴守 **`10 <= 10` 個工具**（5 allow / 5 ask） |

---

## 快速使用方式（`./scripts/agy-local`）

1. 先確認本機 LLM 服務就緒（若未啟動，執行 `./scripts/agy-daemon up llm`；需連 IG 時再執行 `./scripts/agy-daemon up social`）。
2. 從 `02`、`03` 或 `04` 複製需要的 Prompt 區塊，替換 `[...]` 佔位參數。
3. 啟動互動對話或直接帶入 Prompt 執行：

```bash
./scripts/agy-local
# 貼上複製好的 Prompt 區塊並送出
```

> 安全提醒：所有對外發佈動作均須經過 `social_stage_post(...)` 產生預覽截圖與單次 `confirm_token`，經人類明確確認後才可呼叫 `social_publish_staged(confirm_token)`。
