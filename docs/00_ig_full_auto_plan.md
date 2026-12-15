# Instagram 排程發文、Hashtag 與內文 `@` 標註 — Full Auto 規劃基準

本文件記錄 Pre-Stage 0 確認之設計基準，供全新 `/goal` 會話啟動 Full Auto Workflow（`CP-0` ~ `CP-5`）時直接銜接 Stage 1 規格制定與 DAG 拆解。

## 1. 功能需求 (`FR-01` ~ `FR-04`)

- **`FR-01` Hashtag 格式化與防呆 (`src/social/caption_builder.py`)**
  - 支援 `hashtags: list[str]` 與 `hashtag_placement: "block" | "inline"`（預設 `"block"`：正文後空兩行附掛）。
  - 自動補齊單一 `#` 前綴、去除多餘 `#` 與空白、保留合法 Unicode（中/英/日/韓/數字/`_`）、大小寫無關去重。
  - 合併正文後強制檢查：總 Hashtag 數 **`≤ 30`**、總 Caption 長度 **`≤ 2,200`** 字元；超限拋出 `GuardError`。

- **`FR-02` 內文 `@` 標註提及 (`caption_builder.py` + `src/platforms/instagram.py`)**
  - 支援 `mentions: list[str]`（正規化為 `@handle` 並去重）與 `mention_mode: "typeahead" | "plain"`（預設 `"typeahead"`）。
  - 格式校驗 `^[A-Za-z0-9._]{1,30}$`（禁止連續 `..` 或結尾 `.`）、單篇上限 **`≤ 20`** 個。
  - 在 Meta Lexical 編輯器分段輸入 `@handle`：等待建議選單 `≤ 1.5s`，**僅於找到大小寫無關精確帳號匹配時點擊綁定**；若無精確匹配或逾時，按 `Escape` 關閉浮層並保留純文字（絕不誤點第一位推薦帳號），並回傳 `resolved_mentions` 與 `unresolved_mentions`。

- **`FR-03` IG 雙引擎排程發文 (`src/scheduler/` + `src/platforms/instagram.py`)**
  - **`local_queue`（預設，個人與專業帳號通用）**：
    - 持久化佇列 `~/.local-agent-up/runtime/schedule_queue.json`（權限 `0600` + `fcntl.flock` 排他鎖 + `tmp` + `os.replace` 原子寫入）與背景守護行程 `src/scheduler/worker.py`。
    - 嚴格維持兩階段人工確認：`social_stage_post(..., schedule_at=ISO8601)` 僅建立 `PENDING_APPROVAL` 並回傳預覽與 `confirm_token`；呼叫 `social_publish_staged(confirm_token)` 確認後才轉為 `SCHEDULED`。
    - 到期執行前重新檢查 IG Session（遇未登入或 2FA 轉為 `PAUSED_AUTH_REQUIRED` 停下通知，絕不嘗試繞過），失敗最多重試 `2` 次。
  - **`ig_native`（選配，IG 專業/創作者帳號）**：
    - 於發文 Modal 展開「進階設定 / Advanced settings」➔ 開啟「排程這則貼文 / Schedule this post」➔ 驗證目標時間介於 **`+20 分鐘 ~ +75 天`** ➔ 填入時間後停在「排程 / Schedule」按鈕前截圖並回傳 `confirm_token`。
    - 若個人帳號無原生排程開關，明確回傳 `status="native_schedule_unavailable"` 並引導改用 `local_queue`（絕不誤按立即分享）。

- **`FR-04` 精簡 9 工具 MCP 與全域部署整合 (`src/mcp_social_server.py`)**
  - 擴充 `social_stage_post` 支援 `hashtags`, `mentions`, `mention_mode`, `schedule_at`, `schedule_mode`。
  - 新增第 9 個工具 `social_schedule_manage(action="list" | "cancel" | "status" | "retry", job_id=None)`（總工具數嚴格為 `9` 個，符合 4B 模型預算 `≤ 10`）。
  - 更新 `scripts/install_global.sh`（加入 `start_scheduler.sh`）、`.agents/skills/social-browser/SKILL.md` 與 `README.md`。

## 2. 七大類邊界條件基準 (`EC-01` ~ `EC-14`)

1. **空值/缺失**：`EC-01` 空/純空白 Hashtag 靜默忽略；`EC-02` 無時區 `schedule_at` 自動套用 `default_timezone`（預設 `Asia/Taipei`）。
2. **極大值/溢位**：`EC-03` 合併 Hashtag > 30 拋 `GuardError`；`EC-04` 總長 > 2,200 字元或 `@mentions` > 20 拋 `GuardError`。
3. **非法格式**：`EC-05` 非法 `@handle` 拒絕；`EC-06` 過去時間 / 非法 ISO-8601 / `ig_native` 超出 `+20m ~ +75d` 拒絕。
4. **逾時/斷線**：`EC-07` typeahead 超時 `> 1.5s` 送 `Escape` 保留純文字；`EC-08` 到期 CDP/網路失敗退避重試上限 2 次後標記 `FAILED`。
5. **資料遺失/損毀**：`EC-09` 到期前 `media_inbox` 檔案遺失標記 `FAILED_MEDIA_MISSING`；`EC-10` `schedule_queue.json` 原子寫入，損毀自動備份 `.corrupt.{ts}`。
6. **併發/冪等**：`EC-11` `fcntl.flock` 原子轉態 `SCHEDULED -> RUNNING` 防重複發文；`EC-12` 重複使用 `confirm_token` 或取消已執行任務明確拒絕。
7. **權限/風控**：`EC-13` 到期遇未登入或 2FA 轉 `PAUSED_AUTH_REQUIRED` 嚴禁繞過；`EC-14` 個人帳號誤用 `ig_native` 回傳 `native_schedule_unavailable`。

## 3. 非功能需求 (`NFR-01` ~ `NFR-05`)

- `NFR-01`：排程輪詢間隔 ≤ 15s，觸發偏移 ≤ 30s。
- `NFR-02`：MCP 總工具數 `9 ≤ 10`，單工具描述 `≤ 320` 字元。
- `NFR-03`：全專案行覆蓋率 `≥ 80%`、核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`≥ 90%`、`EC-01`~`EC-14` 對應率 `100%`。
- `NFR-04`：`schedule_queue.json` 權限 `0600`、所有媒體路徑再經 `MediaGuard` 檢查、0 硬編碼密鑰。
- `NFR-05`：既有 `tests/test_guards_and_bridge.py` 7 項測試維持 100% 通過，未傳新參數時完全向後相容。

## 4. 階段 2 平行 Worktree DAG 基準 (`T-201` ~ `T-207`)

- `T-201` (Batch 1, `W3`): `src/social/__init__.py`, `src/social/caption_builder.py` (`depends_on: []`)
- `T-202` (Batch 1, `W3`): `src/scheduler/__init__.py`, `src/scheduler/models.py`, `src/scheduler/store.py` (`depends_on: []`)
- `T-203` (Batch 1, `W3`): `src/config.py`, `config/settings.yaml` (`depends_on: []`)
- `T-204` (Batch 2, `W3`): `src/platforms/base.py`, `src/platforms/instagram.py` (`depends_on: ["T-201", "T-203"]`)
- `T-205` (Batch 2, `W3`): `src/scheduler/worker.py` (`depends_on: ["T-202", "T-203"]`)
- `T-206` (Batch 3, `W3`): `src/mcp_social_server.py`, `scripts/install_global.sh`, `.agents/skills/social-browser/SKILL.md`, `README.md` (`depends_on: ["T-204", "T-205"]`)
- `T-207` (Gate 2, `W4`): `prepare-review --stage 2`（乾淨上下文，0 Critical / 0 Important ➔ `CP-2`）
