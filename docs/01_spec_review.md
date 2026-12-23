# Stage 1 R3 冷讀審查報告 (`v0.7.0`)

- **審查角色**：`W4_REVIEWER_TESTER`（Clean Context）
- **審查對象**：
  - [01_spec.md](file:///Users/yaru/Desktop/side-project/local-agent-up/docs/01_spec.md)
  - [01_plan.md](file:///Users/yaru/Desktop/side-project/local-agent-up/docs/01_plan.md)
  - [00_task_dag.json](file:///Users/yaru/Desktop/side-project/local-agent-up/docs/00_task_dag.json)
- **Blocking Count**：`0`
- **Verdict**：**`PASS`**

---

## 1. 總覽與 DAG 檢查

```text
  Batch 1 (CP-1)                Batch 2 (CP-1)     Gate 2 (CP-1)     Stage 3A (CP-2)
  [T-701] (5 檔, 7 spec_refs) \
                               +-> [T-702] (3 檔) -> [T-704] (2 檔) -> [T-705] (2 檔)
  [T-703] (6 檔, 4 spec_refs) /      (6 spec_refs)     (33/33 refs)      (33/33 refs)
```

| 檢查維度 | 結果 | 關鍵證據 |
| :--- | :---: | :--- |
| **R1 歧義檢查** (`FR-01..05`, `AC-01..08`, `NFR-01..04`) | PASS | 無模糊形容詞（無「快速／足夠安全／適當」）；端點、HTTP 狀態碼、`0600` 權限、`64KB` 分塊、`<=65536B`、`<=10` 工具、`<=320` 字、覆蓋率 `>=80%/90%`、3x smoke 皆已量化。 |
| **R2 7 類 EC 完整性** (`EC-01..16`) | PASS | 7 類全覆蓋：空值/缺漏 (`EC-01,02`)、極大值/溢位 (`EC-03,04`)、非法格式 (`EC-05,06`)、逾時/斷線 (`EC-07,08`)、資料遺失/損毀 (`EC-09,10`)、併發/冪等 (`EC-11,12`)、權限/風控 (`EC-13..16`)。 |
| **DAG 無環與檢查點** | PASS | 拓撲序 `{T-701, T-703} → T-702 → T-704 → T-705`，嚴格無環；`T-701..T-704` 依賴 `CP-1`、`T-705` 依賴 `CP-2`。 |
| **`allowed_paths` 嚴格互斥** | PASS | `5 + 6 + 3 + 2 + 2 = 18` 個唯一路徑，任務兩兩交集為 `0`，且 `01_plan.md` 與 `00_task_dag.json` 完全一致。 |
| **`spec_refs` 逐字一致與 33/33 覆蓋** | PASS | `T-701..T-705` 的 `fr_ids`/`ac_ids`/`ec_ids`/`nfr_ids` 於 `01_plan.md` 與 `00_task_dag.json` 逐字相符；`T-704`、`T-705` 均完整覆蓋 `5 FR + 8 AC + 16 EC + 4 NFR = 33/33`。 |
| **實作任務 `spec_refs` 精簡度** | PASS | `T-701`（7 IDs）、`T-702`（6 IDs）、`T-703`（4 IDs）皆精簡不膨脹。 |

---

## 2. 安全不變量檢核

| 不變量 | 結果 | 依據條款 |
| :--- | :---: | :--- |
| `./media_inbox/` 原檔絕不搬移/修改/刪除 | PASS | `FR-01`, `AC-01`, `AC-06`, `EC-16`, `NFR-04` |
| `.runtime/publish_history.json` 使用 `fcntl.flock` + `0600` 原子寫入 | PASS | `FR-01`, `AC-02`, `EC-11`, `EC-16` |
| Web UI 僅綁定 loopback `127.0.0.1:8095`、`0600` `.runtime/ui.token`、`hmac.compare_digest`、`Host`/`Origin` CSRF、`MediaGuard`、EXIF GPS 脫敏 | PASS | `FR-03`, `FR-05`, `AC-05`, `AC-06`, `EC-06`, `EC-13`, `EC-14`, `EC-16` |
| 嚴守兩階段發文（`confirm_token` + `confirmed=true`，無單鍵直發） | PASS | `FR-04`, `AC-07`, `EC-15` |
| 預設 `agy-daemon up` 維持 0 Chrome / 0 UI | PASS | `FR-05`, `AC-08` |
| MCP 預算維持 `10 <= 10` 工具與單描述 `<= 320` 字 | PASS | `FR-02`, `AC-04`, `EC-16`, `NFR-01`, `NFR-04` |

---

## 3. 非阻塞建議（Non-Blocking Notes, `0` Blocking）

1. **派工引用提醒**：`T-701`（`FR-01`）與 `T-702`（`FR-03`）為控制上下文而精簡了 `spec_refs`，但其實作範圍仍涵蓋 `FR-02`/`AC-03`（`T-701`）與 `FR-04`/`AC-07`（`T-702`）；派工時仍應完整附上 `docs/01_spec.md` 供實作者核對 `EC-02~05`、`EC-07~08`、`EC-10`、`EC-16`。
2. **數值細節可於實作/測試固化**：`FR-01` 的 `.corrupt.<ts>` 時間戳格式與 `FR-03` 縮圖最大邊長/JPEG 品質未在規格書明定數值；建議於實作時採固定常數並在 `T-705` 驗證。
3. **覆蓋率門檻範圍**：`NFR-02` 規定核心模組（`src/social/`, `src/scheduler/`, `src/browser/guards.py`）`>=90%`、全專案 `>=80%`，未將新模組 `src/ui/` 列入 `>=90%` 核心清單（維持全專案 `>=80%`）。
4. **`T-702` 驗證指令與隔離標記**：`T-702` 的 `verification_cmd` 僅做 `py_compile`（未含 `index.html` 靜態 XSS 檢查，留待 `T-704`/`T-705` 補齊）；另 `T-704`/`T-705` 的 `isolation.mode` 為 `MAIN_READ_ONLY` 但具 `allowed_paths`（寫入報告與測試檔），沿用專案既有慣例，無阻塞影響。
