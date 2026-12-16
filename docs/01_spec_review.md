# 階段 1 規格自測與審查紀錄 (`docs/01_spec_review.md`) — v0.4.0

## R1 歧義掃描結論
- **狀態**：`PASS`（0 模糊詞）
- **查核項目**：
  - `FR-01` 明確量化 `Dockerfile`（`python:3.12-slim` Multi-stage、`/opt/venv`、`USER appuser` UID `1000`）、`docker/Dockerfile.chrome`（`debian:trixie-slim` Multi-stage、`USER appuser`、`127.0.0.1:5900` x11vnc + `websockify :6080`、Chromium `--remote-debugging-port=9222`、非空 `VNC_PASSWORD` 檢查、繁中/日文字型）與 `.dockerignore` 排除清單。
  - `FR-02` 明確量化 `compose.yml` 私有網路 `local-agent-net`、3 組 Profiles（`llm` / `social` / `mcp`）、日誌上限（`json-file`, `max-size: 10m`, `max-file: 3`）、記憶體配額（`10g` / `1g` / `2g` / `512m`）、`chrome` `shm_size: 2gb`、`compose.gpu.yml`（`server-cuda`, `-ngl 99`）與 `.gitignore` 規則。
  - `FR-03` 明確量化 `scripts/agy-daemon` 子指令行為與預設目標（`up` 預設 `llm`、`down` 預設 `all`、`0600` 佇列權限、非空 `VNC_PASSWORD` 強制校驗、靜默 stdout `mcp`）、`scripts/agy-local` 唯讀 Fail-Fast（預檢 `<= 0.5s`、`0` 非預期瀏覽器彈窗）與 `scripts/start_chrome.sh` 委派。
  - `FR-04` 明確量化容器感知環境變數覆寫、`GuardError` 校驗規則、`_resolve_cdp_url()` 非本機主機 IPv4 解析與 `gemini_bridge` `/health` 狀態碼（`"ok"` / `"loading"` HTTP `503` / `"unreachable"`）。
  - `FR-05` 明確量化 `scripts/install_global.sh` 同步標的與 `~/.local/bin/`、`mcp_config.json`、`SKILL.md`、`README.md`、`docs/06_deployment_guide.md` 更新清單。
  - `AC-01` ~ `AC-10` 與 `NFR-01` ~ `NFR-05` 均具明確量化門檻（`<= 0.5s`、`0` 彈窗、`0` High/Critical、連續 `3` 次健康與 `3` 次 stdio 交握、全專案行覆蓋率 `>= 80%`、核心模組 `>= 90%`、`9` 工具單描述 `<= 320` 字）。

## R2 7 大類邊界覆蓋結論
- **狀態**：`PASS`（7 類 14 項 `EC-01` ~ `EC-14` 覆蓋率 100%）
  1. 空值/缺失：`EC-01`, `EC-02`
  2. 極大值/溢位：`EC-03`, `EC-04`
  3. 非法格式：`EC-05`, `EC-06`
  4. 逾時/斷線：`EC-07`, `EC-08`
  5. 資料遺失/損毀：`EC-09`, `EC-10`
  6. 併發/冪等：`EC-11`, `EC-12`
  7. 權限/風控：`EC-13`, `EC-14`

## R3 容器安全紅線與架構預設決策查核
1. **Multi-stage Non-root 容器**：`Dockerfile` 與 `docker/Dockerfile.chrome` 均採 Multi-stage build 並以 `USER appuser`（UID `1000`）執行，目標 `trivy image` `0` High/Critical 弱點。
2. **最小網路暴露面**：`compose.yml` 所有宿主機埠嚴格綁定 `127.0.0.1:`（`bridge:8090`、`noVNC:6080`）；`llama:8080` 與 Chromium CDP `9222` 僅 `expose` 於私有橋接網路 `local-agent-net`，嚴禁映射至宿主機或 `0.0.0.0`。
3. **noVNC 禁空密碼**：`agy-daemon up social/chrome/all` 與 `chrome` entrypoint 皆強制驗證非空 `VNC_PASSWORD`，空值或缺失 `.env` 立即拒絕啟動。
4. **狀態持久化與併發互斥**：持久化資料統一置於 `./data/{models,media_inbox,runtime,chrome-profile}` 相對路徑（排除於 Git 與 Docker build context 外），`schedule_queue.json` 強制 `0600` 權限並由 `mcp` / `scheduler` 透過 `fcntl.flock` 互斥存取。
5. **MCP 預算與人工核可**：維持 `9` 工具（單描述 `<= 320` 字）與 `confirm_token` 兩階段人工確認，2FA 僅能透過 `127.0.0.1:6080` noVNC 由人類親自完成；`agy-local` 嚴守唯讀 Fail-Fast 不得自啟容器或瀏覽器。

## R3 Clean-Room 冷讀審查紀錄
- **審查 ID**：`REV-STAGE1`（`REV-STAGE1_review_in.json`，由乾淨上下文 `W4_REVIEWER_TESTER` 執行）
- **判定**：`PASS`（`blocking_count: 0`）
- **查核摘要**：
  - 規格切片 `34` 項條文（`FR-01`~`FR-05`、`AC-01`~`AC-10`、`EC-01`~`EC-14`、`NFR-01`~`NFR-05`）全數具備量化標準且無歧義，`traceability_index.missing_ids` 為空。
  - `docs/00_task_dag.json`（`T-401`~`T-407`）拓撲無環：Batch 1（`T-401`, `T-402`, `T-403`）→ `T-404` → `T-405` → `T-406` → `T-407`；同批平行任務 `T-401` / `T-402` / `T-403` 之 `allowed_paths` 嚴格互斥無交集，且未觸及任何受保護治理路徑。
