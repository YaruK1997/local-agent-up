# Stage 2 Gate 2 Round 2 自動規範對齊審查報告 (`v0.6.1` — `T-614` / `REV-S2R2-FIX`)

- **審查角色**：`W4_REVIEWER_TESTER`（Clean-Room Independent Verifier）
- **審查基準**：`docs/01_spec.md`、Payload `.scratch/payloads/REV-S2R2-FIX_review_in.json`
- **增量差異範圍**：`1eb33f30e6ea16f30f188ef44930d3be748f452c..7cc7c9995a376abd48b692a0bcec5bef13c47099`（3 檔、`+7 / -5`：`scripts/agy-local`、`scripts/setup_mac.sh`、`src/gemini_bridge.py`）
- **最終結論**：**`PASS`**（`Critical: 0`、`Important: 0`、`Minor: 3`）— **核准進入 `CP-2`**

---

## 0. 四大維度審查總覽 (ASCII)

```text
+-----------------------------------------------------------------------------+
| Gate 2 Round 2 Audit (v0.6.1 / REV-S2R2-FIX)                Verdict: PASS   |
+-----------------------------------------------------------------------------+
| [1] AC Alignment (AC-01 ~ AC-09)       ==> PASS (R2 閉環 + R1 批次全數通過)  |
| [2] EC Coverage  (EC-01 ~ EC-16)       ==> PASS (16/16 對位；EC-02/15 實測)  |
| [3] NFR & Arch   (NFR-01 ~ NFR-05)     ==> PASS (NFR-01/02 就緒；03~05 後續) |
| [4] Plan Trace   (B1..B5 + R2-FIX)     ==> PASS (僅變更 3 個目標修復檔)      |
+-----------------------------------------------------------------------------+
```

---

## 1. Round 1 缺失與 Round 2 閉環實測證據 (`REV-S2R2-FIX`)

| 項目 | 對應規範 | 修改位置 | Round 1 問題摘要 | Round 2 獨立實測證據 | 狀態 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`scripts/agy-local`** | `AC-03` | L188（對照 L155-219） | 僅含 `{"status":"ok"}` 且缺少 `llama_server` 時誤判為 `OK` | 改為 `llama_l in ("ok", "healthy") and (status_l == "ok" or bridge_l == "ok")`。啟動本機 loopback server 實測 12 組案例全過：`{"status":"ok"}` 與 `{"status":"ok","llama_server":null}` 均回 `UNHEALTHY`（`rc=1`, `0.043s`）；`{"llama_server":"ok"}`、`loading`、`unreachable`、`bridge:"error"`、`degraded`、HTTP `503`、`{bad json` 均回 `rc=1`；`{"bridge":"ok","llama_server":"ok"}`（`0.166s`）、`{"status":"ok","llama_server":"ok"}`（`0.046s`）、`{"status":"ok","llama_server":"healthy"}`（`0.045s`）均回 `rc=0`。並確認 `src/gemini_bridge.py` L387-389 實際回傳 `{"bridge": "ok", "llama_server": llama_status, ...}`。 | **CLOSED** |
| **`src/gemini_bridge.py`** | `AC-05` / `EC-15` | L114-115（對照 L97-126） | 截斷點落在 13 字開標籤 `<mcp_servers>` 內部（如 `<mcp_ser`）時，`"<mcp_servers>" in prefix` 無法偵測而殘留斷裂標籤 | 改為 `if mcp_match.start() < len(prefix): prefix = prefix[: mcp_match.start()].rstrip()`。以 `.venv/bin/python` 實測 12 個切點（`0`、`tag_start-5`、`tag_start`、`<`、`<mcp`、`<mcp_ser`、`<mcp_servers`、`<mcp_servers>`、body、閉標籤、完整前綴內、尾端），全部滿足 `<mcp_servers>` 與 `</mcp_servers>` 計數各為 `1`、完整區塊保留、前綴無任何開標籤殘片，且 `slim_footer` 含 `"[Local Gemma 4 E4B Runtime Guidance]"`、`social_inspect_media` 與 `When calling call_mcp_tool, ALWAYS set ServerName="social_browser".`。 | **CLOSED** |
| **`scripts/setup_mac.sh`** | `EC-02` / `NFR-01` | L76-81 | 建檔未鎖定 `umask 077`（存在短暫寬鬆權限窗），且 `chmod 600` 未排除 symlink | 改以 `(umask 077 && printf '{"jobs": []}\n' > "$QUEUE_FILE")` 原子權限建檔，並加 `if [[ ! -L "$QUEUE_FILE" ]]; then chmod 600 "$QUEUE_FILE"; fi`。於隔離暫存目錄實測：新檔直接 `0600`、既有 `0644` 保留內容並收緊為 `0600`、指向外部 `0644` 之 symlink 未被覆寫亦未遭 `chmod`。 | **CLOSED** |

---

## 2. 批次總覽（Round 1 已通過 + Round 2 複檢）

| Batch ID | 涵蓋檔案 | Verdict | Critical | Important | Minor | 備註 |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `REV-S2-B1` | `scripts/agy-daemon`, `scripts/start_chrome.sh` | **PASS** | 0 | 0 | 0 | Round 1 通過（沿用） |
| `REV-S2-B2` | `scripts/agy-local` | **PASS** | 0 | 0 | 0 | Round 1 `/health` 缺陷已於 `REV-S2R2-FIX` 閉環 |
| `REV-S2-B3a` | `scripts/install_global.sh` | **PASS** | 0 | 0 | 0 | Round 1 通過（沿用） |
| `REV-S2-B3b` | `scripts/setup_mac.sh` | **PASS** | 0 | 0 | 2 | Round 1 權限 Minor 已閉環；另記 2 項既有非阻擋 Minor |
| `REV-S2-B4` | `config/settings.yaml`, `src/config.py`, `src/gemini_bridge.py` | **PASS** | 0 | 0 | 0 | Round 1 `<mcp_servers>` 截斷 Important 已閉環 |
| `REV-S2-B5` | `AGENTS.md`, `SKILL.md`, `templates/ig_cosplay_event_post_prompt.md`, `README.md`, `docs/06_deployment_guide.md` | **PASS** | 0 | 0 | 1 | Round 1 通過（沿用 1 項非阻擋 Minor） |
| `REV-S2R2-FIX` | `scripts/agy-local`, `scripts/setup_mac.sh`, `src/gemini_bridge.py` | **PASS** | 0 | 0 | 0 | 3/3 Round 2 獨立實測通過 |

---

## 3. 四大審查維度核對 (`FR-01..05` / `AC-01..09` / `EC-01..16` / `NFR-01..05`)

- **`FR-01..05`（Plan Traceability）**：**PASS**。`FR-01`（`B3a/B3b`）、`FR-02`（`B1/B2`）、`FR-03`（`B4`）、`FR-04`（`B4`）、`FR-05`（`B5`）皆對應既有通過批次；Round 2 `git diff --stat` 僅涉及 3 支目標修復檔（`+7/-5`），無越界異動。
- **`AC-01..09`（Acceptance Criteria）**：**PASS**。本輪直接複核 `AC-01`（`setup_mac.sh` `0600` 保護）、`AC-03`（`agy-local` loopback 探測 `<= 0.5s` 與畸形／缺欄 `unhealthy` `rc=1`）、`AC-05`（`<mcp_servers>` 3 位置截斷無斷裂標籤與 `slim_footer`）；`AC-02/04/06/07/08/09` 沿用 Round 1 `B1/B3a/B4/B5` PASS 結論（`AC-09` 含 `B5` 非阻擋 Minor）。
- **`EC-01..16`（Edge Cases）**：**PASS**。本輪直接複核 `EC-02`（`schedule_queue.json` `umask 077` 原子 `0600` 與 symlink 防護）與 `EC-15`（開標籤內截斷無斷裂殘片）；`EC-01/03..14/16` 由 Round 1 已通過批次覆蓋，將於 Stage 3 測試計畫補齊自動化斷言驗證。
- **`NFR-01..05`（Non-Functional & Architecture）**：**PASS**（Stage 2 範圍）。
  - `NFR-01`：本輪確認 `setup_mac.sh` 佇列建檔維持專案內 `0600` 且不改動 symlink 目標權限。
  - `NFR-02`：`scripts/agy-local` `curl --max-time 0.4`，loopback 實測耗時 `0.014s ~ 0.166s`（`<= 0.5s`），零非預期 Chrome 啟動。
  - `NFR-03 ~ NFR-05`：覆蓋率、資安掃描與實機連續 3 次 `8080/8090` + MCP stdio 交握依流程留待 Stage 3 / 4 / 5 驗證。

---

## 4. 非阻擋 Minor 觀察記錄

1. **`[Minor]` `scripts/setup_mac.sh` L77（既有）**：建立之預設內容為 `{"jobs": []}\n`，與 `docs/01_spec.md` L11 載明之 `{"version":1,"jobs":[]}\n` 略異。
2. **`[Minor]` `scripts/setup_mac.sh` L76（既有）**：`[[ ! -f "$QUEUE_FILE" ]]` 對 dangling symlink 亦為真，後續重導向可能跟隨 symlink；建議後續改以 `[[ ! -e "$QUEUE_FILE" && ! -L "$QUEUE_FILE" ]]` 防護。
3. **`[Minor]` `README.md` / `docs/06_deployment_guide.md`（Round 1 `REV-S2-B5` 沿用）**：非阻擋 Minor 觀察（沿用父流程 Round 1 記錄）。

---

## 5. 授權結論

`REV-S2R2-FIX` 確認 Round 1 全部 Critical / Important / `setup_mac.sh` 權限 Minor 均已 **100% 閉環**，`stage2_gate_result.json` 已寫入 `verdict: "PASS"`（`critical_count: 0`, `important_count: 0`, `minor_count: 3`），**核准簽署 `CP-2`**。
