#!/usr/bin/env python3
"""
L2 Hybrid Router 調度與四層級快取引擎骨架 (tools/router.py)

職責：
1. 解析 L1 Brain 產出之 `docs/00_task_dag.json` 並維護 `docs/stage_state.json`。
2. 執行四層級快取機制 (C1 Prompt 前綴對齊、C2 0-Token 規格切片與 AST 符號索引、C3 增量驗證、C4 三溫層記憶壓縮)。
3. 強制管理階段 2/3B `W3_CODER` 獨立 Git Worktree 建立、白名單越界檢查、合併與專屬 `W3_MERGE_FIXER` 衝突消解任務生成。
4. 執行雙階軟性壓縮與熔斷機制（輸入 > 8,000 tokens 或摘要 > 300 tokens 先由輕量 Router Agent 軟壓縮，仍超標則升級回 L1 Brain 拆細任務）。
5. 確定性路由階段 3B (`run_stage3b.py`) 與階段 4 (`run_stage4.py`) 之 Exit Code (0–6)。
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any


# ============================================================================
# 1. 常數、Exit Code 與路徑配置
# ============================================================================

class RouterExitCode(IntEnum):
    """Router 標準 Exit Code 定義（供 CI 或上層 Orchestrator 判讀）。"""
    OK = 0                       # 成功完成當前調度動作或階段推進
    WORKER_DISPATCH_READY = 10   # 已生成任務或修復 Payload，待喚起對應 Sub-Agent Worker
    MERGE_CONFLICT_FIXER = 11    # Worktree 合併衝突，已自動生成 W3_MERGE_FIXER 任務
    SOFT_COMPACTION_NEEDED = 12  # 超過 Token 預算，請輕量 Router Agent 先執行軟性壓縮
    CHECKPOINT_REQUIRED = 14     # Full Auto Mode: 進入下一階段前缺少必要恢復點 (CP-1 / CP-2)
    CHECKPOINT_RESTORED = 15     # Full Auto Mode: 已原子回滾至指定恢復點，待帶入 Post-Mortem 重試
    ESCALATE_TO_BRAIN = 20       # 升級至 L1 Brain / W2 Architect (RCA、介面矛盾、軟壓縮後仍超限)
    HUMAN_GATE_BLOCKED = 30      # 等待人類簽核閘門 (Gate 1 / Gate 2) 或觸發硬性停止條件
    GOAL_COMMAND_REQUIRED = 31   # Full Auto Mode: 強制須透過 /goal 指令啟動，未啟用則拒絕放行
    AUTO_CIRCUIT_BREAKER_HALT = 35  # Full Auto Mode: 觸發全局回滾熔斷，已安全還原至最後穩定點並停機
    BOUNDARY_VIOLATION = 40      # Worker 修改了 forbidden_paths，拒絕合併並退回
    ENV_OR_TOOL_ERROR = 50       # 腳本、Git 或環境執行異常


TOKEN_BUDGET_TASK_INPUT_MAX = 8000
TOKEN_BUDGET_SPEC_SLICE_MAX = 800
TOKEN_BUDGET_REPO_MAP_MAX = 1500
TOKEN_BUDGET_HANDOVER_SUMMARY_MAX = 300
TOKEN_BUDGET_STAGE_DIGEST_MAX = 1000

DEFAULT_REVIEW_DIFF_CONTEXT = 1
REVIEW_DIFF_EXCLUDED_PREFIXES = ("docs/cache/", ".scratch/", ".runtime/")
REVIEW_DIFF_EXCLUDED_NAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
}
REVIEW_DIFF_EXCLUDED_SUFFIXES = (".min.js", ".min.css")


def _is_excluded_generated_file(path: str) -> bool:
    """判斷是否為自動產生之快取、lockfile 或 minified 產物，避免無謂消耗審查 diff token。"""
    norm = path.strip().replace("\\", "/")
    if norm.startswith("./"):
        norm = norm[2:]
    if any(norm.startswith(prefix) for prefix in REVIEW_DIFF_EXCLUDED_PREFIXES):
        return True
    name = norm.rsplit("/", 1)[-1]
    if name in REVIEW_DIFF_EXCLUDED_NAMES:
        return True
    if any(norm.endswith(suffix) for suffix in REVIEW_DIFF_EXCLUDED_SUFFIXES):
        return True
    return False


VALID_MODEL_TIERS = ("flash_lite", "flash", "inherit", "pro")
ROLE_MODEL_TIERS: dict[str, str] = {
    "W1_RESEARCHER": "flash",
    "W2_ARCHITECT": "pro",
    "W3_CODER": "inherit",
    "W3_MERGE_FIXER": "inherit",
    "W4_REVIEWER_TESTER": "pro",
}


def resolve_worker_model(worker_role: str, override: str | None = None) -> str:
    """依 Worker 角色解析建議模型層級（可由 DAG `model_tier` 顯式覆寫）。"""
    if isinstance(override, str) and override.strip() in VALID_MODEL_TIERS:
        return override.strip()
    return ROLE_MODEL_TIERS.get(str(worker_role or "").strip().upper(), "inherit")

DEFAULT_MAX_ROLLBACKS_PER_CHECKPOINT = 2
DEFAULT_MAX_TOTAL_ROLLBACKS = 4
DEFAULT_MAX_TOTAL_INPUT_TOKENS = 200000
DEFAULT_MAX_WORKER_DISPATCHES = 40

DEFAULT_GATES_CONFIG: dict[str, Any] = {
    "full_auto": {
        "enabled": False,
        "require_goal_command": True,
        "auto_stage_on_summary": True,
        "defer_commit": True,
        "defer_push": True,
        "max_rollbacks_per_checkpoint": DEFAULT_MAX_ROLLBACKS_PER_CHECKPOINT,
        "max_total_rollbacks": DEFAULT_MAX_TOTAL_ROLLBACKS,
        "max_total_input_tokens": DEFAULT_MAX_TOTAL_INPUT_TOKENS,
        "max_worker_dispatches": DEFAULT_MAX_WORKER_DISPATCHES,
        "stage2_auto_review_max_retries": 3,
        "allow_auto_security_allowlist": False,
        "allow_main_merge": False,
        "allow_remote_push": False,
    }
}

DEFAULT_FORBIDDEN_FOR_CODER = [
    "gates.yml",
    ".security-allowlist.yml",
    "docs/checkpoints.json",
    ".scratch/checkpoints/",
    "tools/router.py",
    "tools/run_stage3b.py",
    "tools/run_stage4.py",
    "tools/defect_logger.py",
]

DEFAULT_FORBIDDEN_FOR_ARCHITECT = [
    "src/",
    "docker/",
    "docs/checkpoints.json",
    ".scratch/checkpoints/",
    "tools/router.py",
]

DEFAULT_FORBIDDEN_FOR_REVIEWER = [
    "src/",
    "gates.yml",
    ".security-allowlist.yml",
    "docs/checkpoints.json",
    ".scratch/checkpoints/",
    "tools/",
]

DEFAULT_FORBIDDEN_FOR_RESEARCHER = [
    "src/",
    "tests/",
    "gates.yml",
    ".security-allowlist.yml",
    "docs/",
    "tools/",
]

STAGE_REQUIRED_CHECKPOINTS: dict[str, list[str]] = {
    "STAGE_1": [],
    "STAGE_2": ["CP-1"],
    "STAGE_3A": ["CP-2"],
    "STAGE_3B": ["CP-2"],
    "STAGE_4": ["CP-3"],
    "STAGE_5": ["CP-4"],
}

ROLE_STATIC_PROMPTS: dict[str, str] = {
    "L1_BRAIN": (
        "# Role: L1_BRAIN (Central Orchestrator & DAG Planner)\n"
        "Mandate: Align user intent, decompose tasks into docs/00_task_dag.json, preside over Human Gates 1 & 2, "
        "and resolve escalations (RouterExitCode 20). Read only docs/cache/stage*_digest.json; "
        "NEVER modify src/ directly or read raw logs.\n"
    ),
    "L2_ROUTER_AGENT": (
        "# Role: L2_ROUTER_AGENT (Lightweight Context Compactor & Schema Validator)\n"
        "Mandate: Perform soft compaction when RouterExitCode=12 (compress task input to <=8,000 tokens without "
        "altering AC/EC thresholds, rewrite handover_summary to <=300 tokens, or compact stage_digest to <=1,000 tokens). "
        "Escalate to L1_BRAIN if lossy compression would be required.\n"
    ),
    "W1_RESEARCHER": (
        "# Role: W1_RESEARCHER (Read-Only Codebase & Dependency Explorer)\n"
        "Mandate: Strictly read-only exploration. Consult Block 2 repo_symbol_map first and read only targeted line ranges "
        "(forbidden to read whole files >300 lines). Output symbol_refs (file:start-end) and handover_summary <=300 tokens.\n"
    ),
    "W2_ARCHITECT": (
        "# Role: W2_ARCHITECT (Specification, Gate Engineering & RCA Specialist)\n"
        "Mandate: Author docs/01_spec.md & 01_plan.md (R1/R2 self-tests, 7 edge-case categories, traceability matrix), "
        "author docs/03_test_plan.md, gates.yml & stage 3B/4 gate scripts, and perform RCA on Stage 3B Exit 3/4. "
        "Strictly FORBIDDEN from modifying src/ business code.\n"
    ),
    "W3_CODER": (
        "# Role: W3_CODER (Isolated Git Worktree Implementer & Defect Fixer)\n"
        "Mandate: Implement assigned spec_slice in isolated Git Worktree (.worktrees/<task_id>). "
        "Modify ONLY scope_boundary.allowed_paths; NEVER touch forbidden_paths (gates.yml, tools/, .security-allowlist.yml). "
        "Run required_self_check_cmd (Exit 0), prefix commits with [vX.Y.Z], and keep handover_summary <=300 tokens.\n"
    ),
    "W3_MERGE_FIXER": (
        "# Role: W3_MERGE_FIXER (Dedicated Parallel Branch Conflict Resolver)\n"
        "Mandate: Resolve Git merge conflicts between parallel W3_CODER branches while preserving all AC-xx and EC-xx logic "
        "from both sides. Run integration smoke tests for both modules. If conflict stems from incompatible cross-module "
        "interface assumptions, immediately return status=BLOCKED to escalate to L1_BRAIN / W2_ARCHITECT.\n"
    ),
    "W4_REVIEWER_TESTER": (
        "# Role: W4_REVIEWER_TESTER (Clean-Context Adversarial Reviewer & Tester)\n"
        "Mandate: Execute in 100% clean context (zero confirmation bias). Perform Stage 1 R3 cold-read review, "
        "Stage 3A R1/R2 test authoring (tests/), Stage 3B R3 independent code review (.scratch/review/review_result.json), "
        "and Stage 5 healthcheck verification. Strictly FORBIDDEN from modifying src/ or gates.yml.\n"
    ),
}

FULL_AUTO_ROLE_DELTA_PROMPTS: dict[str, str] = {
    "L1_BRAIN": (
        "## Full Auto Mode Overrides\n"
        "- Verify /goal command is active (--goal-active) before starting; NEVER block for human input (choose safest conservative defaults and log in 01_spec_review.md).\n"
        "- Session & Compaction Discipline: Start a FRESH clean conversation on every major/minor version change (only carry docs/cache/stage*_digest.json & docs/checkpoints.json); proactively segment or run /compact before high-water mark (>300k-500k) or long subagent waits to prevent KV-Cache TTL invalidation.\n"
        "- Anti-Bloat: Read ONLY docs/cache/stage*_digest.json and docs/checkpoints.json; run compact-stage after each checkpoint; dispatch W4 reviews via prepare-review --stage {1,2,3B} in batches for large scopes; NEVER re-read full 01_spec.md or .scratch/logs/.\n"
        "- On RouterExitCode=15 (CHECKPOINT_RESTORED), restart with clean context + last_rollback_postmortem and NEVER repeat the failed DAG.\n"
        "- After summary, run finalize-auto to git add compliant artifacts while deferring commit and push.\n"
    ),
    "L2_ROUTER_AGENT": (
        "## Full Auto Mode Overrides\n"
        "- Enforce strict token thrift across unattended loops: trim redundant prose without altering AC/EC assertions, and escalate to L1_BRAIN if input still exceeds 8,000 tokens.\n"
    ),
    "W1_RESEARCHER": (
        "## Full Auto Mode Overrides\n"
        "- Anti-Bloat: Prioritize Block 2 repo_symbol_map and line ranges; NEVER re-read whole files >300 lines or duplicate cached explorations.\n"
        "- FORBIDDEN from modifying docs/checkpoints.json or .scratch/checkpoints/.\n"
    ),
    "W2_ARCHITECT": (
        "## Full Auto Mode Overrides\n"
        "- Anti-Bloat: Use spec_slices.json and 25-50 line defect snippets; NEVER load full raw logs.\n"
        "- Separation of Duties: Allowed to edit gates.yml, tools/run_stage3b.py, tools/run_stage4.py, tests/tools/; FORBIDDEN from modifying src/, docker/, or tools/router.py.\n"
        "- Zero Auto-Allowlist: FORBIDDEN from adding .security-allowlist.yml exemptions or tampering with docs/checkpoints.json.\n"
    ),
    "W3_CODER": (
        "## Full Auto Mode Overrides\n"
        "- Anti-Bloat: Read ONLY spec_slice, delta_retry_context (25-50 line snippet + diff), and targeted line ranges from repo_symbol_map; NEVER load full specs or raw logs.\n"
        "- FORBIDDEN from touching docs/checkpoints.json, .scratch/checkpoints/, gates.yml, tools/, or .security-allowlist.yml (triggers Exit 40).\n"
    ),
    "W3_MERGE_FIXER": (
        "## Full Auto Mode Overrides\n"
        "- Anti-Bloat: Inspect ONLY conflicting diff hunks and spec slices; return status=BLOCKED immediately on cross-module interface contradiction to trigger CP-1 rollback.\n"
        "- FORBIDDEN from touching docs/checkpoints.json or .scratch/checkpoints/.\n"
    ),
    "W4_REVIEWER_TESTER": (
        "## Full Auto Mode Overrides\n"
        "- Review Slices Only: Execute Stage 1 R3, Stage 2 Gate 2, and Stage 3B R3 strictly from prepare-review payloads (*_review_in.json), repo_symbol_map, and incremental git diff; NEVER blindly read oversized 01_spec.md, 01_plan.md, or large source files.\n"
        "- Chunk large specs or multi-file changes by batch (--ids / --files) so coordinator waits stay short and KV-Cache stays warm.\n"
        "- Output .scratch/review/stage2_gate_result.json for Stage 2 Gate 2 and .scratch/review/review_result.json for Stage 3B R3.\n"
        "- FORBIDDEN from modifying src/, tools/, gates.yml, or docs/checkpoints.json.\n"
    ),
}


@dataclass(frozen=True)
class WorkspacePaths:
    """工作區標準目錄與檔案路徑映射。"""
    root: Path
    docs_dir: Path = field(init=False)
    shared_cache_dir: Path = field(init=False)
    scratch_dir: Path = field(init=False)
    local_cache_dir: Path = field(init=False)
    payloads_dir: Path = field(init=False)
    logs_dir: Path = field(init=False)
    review_dir: Path = field(init=False)
    worktrees_dir: Path = field(init=False)
    checkpoints_dir: Path = field(init=False)

    # 核心文件與快取檔案
    task_dag_file: Path = field(init=False)
    spec_file: Path = field(init=False)
    plan_file: Path = field(init=False)
    human_review_file: Path = field(init=False)
    auto_review_file: Path = field(init=False)
    stage_state_file: Path = field(init=False)
    checkpoints_file: Path = field(init=False)
    auto_halt_report_file: Path = field(init=False)
    gates_file: Path = field(init=False)
    review_request_file: Path = field(init=False)
    roadmap_file: Path = field(init=False)

    repo_symbol_map_file: Path = field(init=False)
    cache_manifest_file: Path = field(init=False)
    spec_slices_file: Path = field(init=False)
    task_memo_file: Path = field(init=False)
    current_version_plan_file: Path = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "docs_dir", self.root / "docs")
        object.__setattr__(self, "shared_cache_dir", self.root / "docs" / "cache")
        object.__setattr__(self, "scratch_dir", self.root / ".scratch")
        object.__setattr__(self, "local_cache_dir", self.root / ".scratch" / "cache")
        object.__setattr__(self, "payloads_dir", self.root / ".scratch" / "payloads")
        object.__setattr__(self, "logs_dir", self.root / ".scratch" / "logs")
        object.__setattr__(self, "review_dir", self.root / ".scratch" / "review")
        object.__setattr__(self, "worktrees_dir", self.root / ".worktrees")
        object.__setattr__(self, "checkpoints_dir", self.root / ".scratch" / "checkpoints")

        object.__setattr__(self, "task_dag_file", self.docs_dir / "00_task_dag.json")
        object.__setattr__(self, "spec_file", self.docs_dir / "01_spec.md")
        object.__setattr__(self, "plan_file", self.docs_dir / "01_plan.md")
        object.__setattr__(self, "human_review_file", self.docs_dir / "02_human_review.md")
        object.__setattr__(self, "auto_review_file", self.docs_dir / "02_auto_review.md")
        object.__setattr__(self, "stage_state_file", self.docs_dir / "stage_state.json")
        object.__setattr__(self, "checkpoints_file", self.docs_dir / "checkpoints.json")
        object.__setattr__(self, "auto_halt_report_file", self.docs_dir / "99_auto_halt_report.md")
        object.__setattr__(self, "gates_file", self.root / "gates.yml")
        object.__setattr__(self, "review_request_file", self.review_dir / "review_request.json")
        object.__setattr__(self, "roadmap_file", self.docs_dir / "08_roadmap_and_plans.md")

        object.__setattr__(self, "repo_symbol_map_file", self.shared_cache_dir / "repo_symbol_map.json")
        object.__setattr__(self, "cache_manifest_file", self.local_cache_dir / "cache_manifest.json")
        object.__setattr__(self, "spec_slices_file", self.local_cache_dir / "spec_slices.json")
        object.__setattr__(self, "task_memo_file", self.local_cache_dir / "task_memo.json")
        object.__setattr__(self, "current_version_plan_file", self.local_cache_dir / "current_version_plan.md")

    def ensure_dirs(self) -> None:
        """確保所有必要目錄皆已建立。"""
        for d in (
            self.docs_dir,
            self.shared_cache_dir,
            self.local_cache_dir,
            self.payloads_dir,
            self.logs_dir,
            self.review_dir,
            self.worktrees_dir,
            self.checkpoints_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)


# ============================================================================
# 2. 共用工具函數 (雜湊、Token 估算、Git 指令封裝)
# ============================================================================

def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def normalize_full_auto_usage(raw: dict[str, Any] | None) -> dict[str, Any]:
    """
    正規化 `full_auto_usage` 計數欄位：
    - 明確界定 `estimated_dispatch_input_tokens` 為 `router.py` (`dispatch` + `prepare-review` + `W3_MERGE_FIXER`)
      累計派發 Payload 估算值（不含子代理多輪 Tool Call 滾動消耗）。
    - 保留 `cumulative_input_tokens` 相容別名以維持既有下游與測試讀取。
    """
    src = raw if isinstance(raw, dict) else {}
    est_tokens = int(src.get("estimated_dispatch_input_tokens", src.get("cumulative_input_tokens", 0)) or 0)
    task_cnt = int(src.get("task_dispatches", 0) or 0)
    review_cnt = int(src.get("review_dispatches", 0) or 0)
    fixer_cnt = int(src.get("merge_fixer_dispatches", 0) or 0)
    worker_cnt = max(int(src.get("worker_dispatches", 0) or 0), task_cnt + review_cnt + fixer_cnt)
    return {
        "budget_scope": "router_dispatch_payload_estimate_only",
        "estimated_dispatch_input_tokens": est_tokens,
        "cumulative_input_tokens": est_tokens,
        "worker_dispatches": worker_cnt,
        "task_dispatches": task_cnt,
        "review_dispatches": review_cnt,
        "merge_fixer_dispatches": fixer_cnt,
    }


def estimate_tokens(text: str) -> int:
    """
    確定性輕量 Token 估算器（無須外部 tokenizer 依賴）：
    - ASCII / 程式碼字元約 4 chars ≈ 1 token
    - CJK 中文字元約 1 char ≈ 1.5 tokens
    """
    if not text:
        return 0
    cjk_count = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    non_cjk_count = len(text) - cjk_count
    return int(cjk_count * 1.5 + (non_cjk_count / 4.0)) + 1


def sha256_file(path: Path) -> str:
    """計算檔案之 SHA-256 雜湊值；若檔案不存在則回傳 'MISSING'。"""
    if not path.is_file():
        return "MISSING"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def run_git(root: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    """於指定目錄執行 Git 子程序。"""
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        text=True,
        capture_output=True,
        check=check,
    )


def get_git_tree_hash(root: Path, ref: str = "HEAD") -> str:
    """取得指定 Git Ref 之 Tree Hash（用於 C3 增量快取鍵）。"""
    res = run_git(root, ["rev-parse", f"{ref}^{{tree}}"], check=False)
    if res.returncode != 0:
        return "git-tree:UNINITIALIZED"
    return f"git-tree:{res.stdout.strip()}"


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """將解析自設定檔的鍵值遞迴合併至預設字典，保留缺漏鍵的預設值。"""
    merged = json.loads(json.dumps(base))
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge_dicts(merged[k], v)
        else:
            merged[k] = v
    return merged


def _parse_scalar_or_list(val: str) -> Any:
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar_or_list(x.strip()) for x in inner.split(",")]
    if val.lower() in ("true", "false"):
        return val.lower() == "true"
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val.strip("\"'")


def load_yaml_or_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    """載入 `gates.yml`（支援 JSON、PyYAML 或內建輕量縮排 YAML 解析器），並補齊預設值。"""
    if not path.is_file():
        return json.loads(json.dumps(default))
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return json.loads(json.dumps(default))

    if raw.startswith("{"):
        parsed_json = json.loads(raw)
        return _deep_merge_dicts(default, parsed_json) if isinstance(parsed_json, dict) else json.loads(json.dumps(default))

    try:
        import yaml  # type: ignore
        parsed = yaml.safe_load(raw)
        if isinstance(parsed, dict):
            return _deep_merge_dicts(default, parsed)
    except Exception:
        pass

    result = json.loads(json.dumps(default))
    stack: list[tuple[int, dict[str, Any]]] = [(-1, result)]
    for line in raw.splitlines():
        clean = line.split("#", 1)[0].rstrip()
        if not clean.strip() or ":" not in clean:
            continue
        indent = len(clean) - len(clean.lstrip(" "))
        key, val_str = [part.strip() for part in clean.strip().split(":", 1)]
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        current_dict = stack[-1][1]
        if not val_str:
            if key not in current_dict or not isinstance(current_dict[key], dict):
                current_dict[key] = {}
            stack.append((indent, current_dict[key]))
        else:
            current_dict[key] = _parse_scalar_or_list(val_str)
    return result


# ============================================================================
# 3. 四層級快取與 Token 節流引擎 (CacheManager)
# ============================================================================

class CacheManager:
    """
    實作第 5 節「四層級上下文與 Token 快取機制」：
    - C1: LLM Prompt Prefix Cache 對齊組裝器
    - C2-A: 0-Token 規格切片快取 (`.scratch/cache/spec_slices.json`)
    - C2-B: 增量 AST 符號索引快取 (`docs/cache/repo_symbol_map.json`, 入版控)
    - C3: Content-Hash 任務增量快取 (`.scratch/cache/task_memo.json`)
    - C4: 跨階段壓縮摘要 (`docs/cache/stage{N}_digest.json`, 入版控) 與雙階軟壓縮檢查
    """

    ITEM_ID_PATTERN = re.compile(r"\b(FR-\d+|AC-\d+|EC-\d+|NFR-\d+)\b")

    def __init__(self, paths: WorkspacePaths) -> None:
        self.paths = paths

    def compute_current_hashes(self) -> dict[str, str]:
        return {
            "docs/01_spec.md": sha256_file(self.paths.spec_file),
            "docs/01_plan.md": sha256_file(self.paths.plan_file),
            "docs/08_roadmap_and_plans.md": sha256_file(self.paths.roadmap_file),
            "gates.yml": sha256_file(self.paths.gates_file),
            "dev_head_tree": get_git_tree_hash(self.paths.root, "HEAD"),
        }

    def _build_current_version_plan_slice(self, roadmap_path: Path) -> dict[str, Any]:
        """從長篇 `docs/08_roadmap_and_plans.md` 切出最頂端最新版本區塊寫入快取。"""
        text = roadmap_path.read_text(encoding="utf-8")
        source_bytes = len(text.encode("utf-8"))
        lines = text.splitlines()
        start_idx: int | None = None
        for idx, line in enumerate(lines):
            if re.match(r"^##\s+.*v\d+\.\d+\.\d+", line):
                start_idx = idx
                break

        if start_idx is not None:
            end_idx = len(lines)
            for idx in range(start_idx + 1, len(lines)):
                if re.match(r"^##\s+", lines[idx]):
                    end_idx = idx
                    break
            section_lines = list(lines[start_idx:end_idx])
            while section_lines and (not section_lines[-1].strip() or section_lines[-1].strip() == "---"):
                section_lines.pop()
            heading_line = lines[start_idx].strip()
        else:
            section_lines = list(lines[:120])
            heading_line = lines[0].strip() if lines else ""

        slice_text = "\n".join(section_lines).rstrip() + "\n"
        self.paths.current_version_plan_file.parent.mkdir(parents=True, exist_ok=True)
        self.paths.current_version_plan_file.write_text(slice_text, encoding="utf-8")
        slice_bytes = len(slice_text.encode("utf-8"))
        return {
            "status": "VALID",
            "file": ".scratch/cache/current_version_plan.md",
            "heading": heading_line,
            "source_bytes": source_bytes,
            "slice_bytes": slice_bytes,
            "slice_tokens": estimate_tokens(slice_text),
        }

    def sync_caches(self, force: bool = False) -> dict[str, Any]:
        """
        鐵律 1 (Hash 驅動即時失效)：
        比對 `cache_manifest.json` 與當前雜湊，自動重建失效之 `spec_slices.json`
        或增量更新 `docs/cache/repo_symbol_map.json`。
        """
        self.paths.ensure_dirs()
        manifest = read_json(self.paths.cache_manifest_file, default={})
        old_hashes = manifest.get("source_hashes", {})
        cur_hashes = self.compute_current_hashes()

        # 1. 檢查規格切片快取 (C2-A)
        spec_changed = (
            force
            or old_hashes.get("docs/01_spec.md") != cur_hashes["docs/01_spec.md"]
            or not self.paths.spec_slices_file.is_file()
        )
        if spec_changed and self.paths.spec_file.is_file():
            slices = self._build_spec_slices(self.paths.spec_file)
            write_json(self.paths.spec_slices_file, slices)
            spec_status = {
                "status": "VALID",
                "file": ".scratch/cache/spec_slices.json",
                "indexed_items": {k: len(v) for k, v in slices.get("items", {}).items()},
            }
        else:
            spec_status = manifest.get("spec_slice_cache", {"status": "MISSING"})

        # 2. 檢查 AST 符號索引快取 (C2-B - 納入 Git 版控)
        tree_changed = (
            force
            or old_hashes.get("dev_head_tree") != cur_hashes["dev_head_tree"]
            or not self.paths.repo_symbol_map_file.is_file()
        )
        if tree_changed:
            repo_map = self._update_repo_symbol_map_incrementally()
            repo_status = {
                "status": "VALID",
                "file": "docs/cache/repo_symbol_map.json",
                "tracked_files": len(repo_map.get("files", {})),
            }
        else:
            repo_status = manifest.get("repo_symbol_cache", {"status": "VALID"})

        # 3. 檢查長文件 Roadmap 最新版本切片快取 (P1-1)
        roadmap_changed = (
            force
            or old_hashes.get("docs/08_roadmap_and_plans.md") != cur_hashes["docs/08_roadmap_and_plans.md"]
            or not self.paths.current_version_plan_file.is_file()
        )
        if roadmap_changed and self.paths.roadmap_file.is_file():
            roadmap_status = self._build_current_version_plan_slice(self.paths.roadmap_file)
        elif self.paths.roadmap_file.is_file():
            roadmap_status = manifest.get("roadmap_slice_cache", {"status": "VALID"})
        else:
            roadmap_status = {"status": "MISSING"}

        new_manifest = {
            "manifest_version": "1.0",
            "updated_at": utc_now_iso(),
            "source_hashes": cur_hashes,
            "spec_slice_cache": spec_status,
            "repo_symbol_cache": repo_status,
            "roadmap_slice_cache": roadmap_status,
            "stage_digests": manifest.get("stage_digests", {}),
            "review_baseline": manifest.get(
                "review_baseline",
                {"last_approved_commit_sha": None, "approved_at_round": None},
            ),
        }
        write_json(self.paths.cache_manifest_file, new_manifest)
        return new_manifest

    def _build_spec_slices(self, spec_path: Path) -> dict[str, Any]:
        """
        0-Token 規格切片解析器：
        依 Markdown 行與標題將 `FR-xx`, `AC-xx`, `EC-xx`, `NFR-xx` 抽取為字典。
        """
        content = spec_path.read_text(encoding="utf-8")
        items: dict[str, dict[str, str]] = {"FR": {}, "AC": {}, "EC": {}, "NFR": {}}

        lines = content.splitlines()
        current_ids: list[tuple[str, str]] = []
        buffer: list[str] = []

        def flush_buffer() -> None:
            if not current_ids or not buffer:
                return
            block_text = "\n".join(buffer).strip()
            for prefix, item_id in current_ids:
                existing = items[prefix].get(item_id, "")
                items[prefix][item_id] = f"{existing}\n{block_text}".strip() if existing else block_text

        for line in lines:
            matches = self.ITEM_ID_PATTERN.findall(line)
            if matches:
                flush_buffer()
                current_ids = [(m.split("-")[0], m) for m in set(matches)]
                buffer = [line]
            elif line.startswith("#") and current_ids:
                flush_buffer()
                current_ids = []
                buffer = []
            elif current_ids:
                buffer.append(line)

        flush_buffer()
        return {
            "spec_sha256": sha256_file(spec_path),
            "generated_at": utc_now_iso(),
            "items": items,
        }

    def get_task_spec_slice(self, spec_refs: dict[str, list[str]]) -> dict[str, Any]:
        """
        由 `.scratch/cache/spec_slices.json` 以 0 LLM Token 查表取出該任務所需之規格切片。
        """
        self.sync_caches(force=False)
        cache = read_json(self.paths.spec_slices_file, default={"items": {}})
        items = cache.get("items", {})

        result: dict[str, Any] = {
            "functional_requirements": {
                fid: items.get("FR", {}).get(fid, f"[未索引 {fid}，請檢查 01_spec.md]")
                for fid in spec_refs.get("fr_ids", [])
            },
            "acceptance_criteria_gwt": {
                aid: items.get("AC", {}).get(aid, f"[未索引 {aid}，請檢查 01_spec.md]")
                for aid in spec_refs.get("ac_ids", [])
            },
            "edge_cases": {
                eid: items.get("EC", {}).get(eid, f"[未索引 {eid}，請檢查 01_spec.md]")
                for eid in spec_refs.get("ec_ids", [])
            },
        }
        if spec_refs.get("nfr_ids"):
            result["non_functional_requirements"] = {
                nid: items.get("NFR", {}).get(nid, f"[未索引 {nid}，請檢查 01_spec.md]")
                for nid in spec_refs.get("nfr_ids", [])
            }
        return result

    def get_review_spec_slices(
        self,
        ids: list[str] | None = None,
        default_categories: tuple[str, ...] = ("FR", "AC", "EC", "NFR"),
    ) -> dict[str, Any]:
        """
        為 W4 審查切片 (`prepare-review`) 提取受控的 `FR/AC/EC/NFR` 條文與 DAG 追溯索引：
        - 指定 `ids` 時僅抽取指定條文；未指定時僅取該審查階段預設類別 (`default_categories`)。
        - 絕不回傳完整 `01_spec.md` 或 `01_plan.md` 原文。
        """
        self.sync_caches(force=False)
        cache = read_json(self.paths.spec_slices_file, default={"items": {}}) or {}
        items: dict[str, dict[str, str]] = cache.get("items", {})

        cat_key_map = {
            "FR": "functional_requirements",
            "AC": "acceptance_criteria_gwt",
            "EC": "edge_cases",
            "NFR": "non_functional_requirements",
        }
        available_ids = {
            cat: sorted(items.get(cat, {}).keys())
            for cat in ("FR", "AC", "EC", "NFR")
        }

        spec_slice: dict[str, dict[str, str]] = {}
        selected_ids: list[str] = []
        missing_ids: list[str] = []

        if ids:
            seen: set[str] = set()
            for raw_id in ids:
                norm_id = raw_id.strip().upper()
                if not norm_id or norm_id in seen or "-" not in norm_id:
                    continue
                seen.add(norm_id)
                prefix = norm_id.split("-", 1)[0]
                if prefix not in cat_key_map:
                    continue
                selected_ids.append(norm_id)
                field_name = cat_key_map[prefix]
                bucket = spec_slice.setdefault(field_name, {})
                val = items.get(prefix, {}).get(norm_id)
                if val is None:
                    missing_ids.append(norm_id)
                    bucket[norm_id] = f"[未索引 {norm_id}，請檢查 01_spec.md]"
                else:
                    bucket[norm_id] = val
        else:
            for prefix in default_categories:
                field_name = cat_key_map.get(prefix)
                if not field_name:
                    continue
                cat_items = items.get(prefix, {})
                if cat_items:
                    spec_slice[field_name] = {k: cat_items[k] for k in sorted(cat_items.keys())}
                    selected_ids.extend(sorted(cat_items.keys()))

        dag = read_json(self.paths.task_dag_file, default={"tasks": []}) or {}
        id_to_tasks: dict[str, list[str]] = {}
        for task in dag.get("tasks", []):
            tid = task.get("task_id", "")
            refs = task.get("spec_refs", {})
            if not tid or not isinstance(refs, dict):
                continue
            for ref_key in ("fr_ids", "ac_ids", "ec_ids", "nfr_ids"):
                for rid in refs.get(ref_key, []):
                    norm_rid = str(rid).strip().upper()
                    if norm_rid:
                        id_to_tasks.setdefault(norm_rid, []).append(tid)

        selected_set = set(selected_ids)
        scoped_id_to_tasks = (
            {k: id_to_tasks[k] for k in sorted(id_to_tasks.keys()) if k in selected_set}
            if ids
            else {k: id_to_tasks[k] for k in sorted(id_to_tasks.keys())}
        )

        return {
            "spec_slice": spec_slice,
            "selected_ids": selected_ids,
            "available_ids": available_ids,
            "missing_ids": missing_ids,
            "traceability_id_to_tasks": scoped_id_to_tasks,
        }

    def _update_repo_symbol_map_incrementally(self) -> dict[str, Any]:
        """
        C2-B: 增量掃描 `src/` 與 `tools/` 下之程式碼，透過 AST 提取類別與函數簽章及起訖行號。
        僅重新解析 `sha256` 改變之檔案，並將結果寫入 `docs/cache/repo_symbol_map.json`（入版控）。
        """
        existing_map = read_json(self.paths.repo_symbol_map_file, default={"files": {}})
        old_files: dict[str, Any] = existing_map.get("files", {})
        new_files: dict[str, Any] = {}

        scan_roots = [self.paths.root / "src", self.paths.root / "tools"]
        for scan_root in scan_roots:
            if not scan_root.is_dir():
                continue
            for py_file in sorted(scan_root.rglob("*.py")):
                rel_path = py_file.relative_to(self.paths.root).as_posix()
                file_hash = sha256_file(py_file)
                if rel_path in old_files and old_files[rel_path].get("sha256") == file_hash:
                    new_files[rel_path] = old_files[rel_path]
                else:
                    new_files[rel_path] = {
                        "sha256": file_hash,
                        "symbols": self._extract_python_ast_symbols(py_file),
                    }

        updated_map = {
            "schema_version": "1.0",
            "updated_at": utc_now_iso(),
            "files": new_files,
        }
        write_json(self.paths.repo_symbol_map_file, updated_map)
        return updated_map

    @staticmethod
    def _extract_python_ast_symbols(py_file: Path) -> list[dict[str, Any]]:
        """解析單一 Python 檔案之 AST，回傳公開類別與函數之簽章與行號區間。"""
        try:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
        except Exception as exc:
            return [{"kind": "parse_error", "error": str(exc)}]

        symbols: list[dict[str, Any]] = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args_str = ast.unparse(node.args) if hasattr(ast, "unparse") else "..."
                ret_str = f" -> {ast.unparse(node.returns)}" if getattr(node, "returns", None) and hasattr(ast, "unparse") else ""
                doc = (ast.get_docstring(node) or "").splitlines()
                symbols.append({
                    "kind": "function",
                    "name": node.name,
                    "signature": f"def {node.name}({args_str}){ret_str}",
                    "lines": [node.lineno, getattr(node, "end_lineno", node.lineno)],
                    "doc_head": doc[0] if doc else "",
                })
            elif isinstance(node, ast.ClassDef):
                doc = (ast.get_docstring(node) or "").splitlines()
                methods = [
                    n.name for n in node.body
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                symbols.append({
                    "kind": "class",
                    "name": node.name,
                    "methods": methods,
                    "lines": [node.lineno, getattr(node, "end_lineno", node.lineno)],
                    "doc_head": doc[0] if doc else "",
                })
        return symbols

    def _format_repo_map_within_budget(self, repo_files: dict[str, Any]) -> str:
        """
        壓縮並確保 Block 2 (`repo_symbol_map`) 嚴守 `TOKEN_BUDGET_REPO_MAP_MAX` (1,500 tokens)。
        全程只依賴 repo_symbol_map 內容本身（不引入任務參數），確保同階段平行任務 100% 共享前綴。
        """
        if not repo_files:
            return "{}"

        # Level 1: 剔除 sha256 與 doc_head，保留結構化符號簽章與行號
        compact_l1: dict[str, list[dict[str, Any]]] = {}
        for fpath in sorted(repo_files.keys()):
            sym_list = []
            for sym in repo_files[fpath].get("symbols", []):
                entry: dict[str, Any] = {"n": sym.get("name", ""), "l": sym.get("lines", [])}
                if sym.get("signature"):
                    entry["s"] = sym["signature"]
                elif sym.get("methods"):
                    entry["m"] = sym["methods"]
                sym_list.append(entry)
            compact_l1[fpath] = sym_list

        serialized_l1 = json.dumps(compact_l1, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        if estimate_tokens(serialized_l1) <= TOKEN_BUDGET_REPO_MAP_MAX:
            return serialized_l1

        # Level 2: 降級為極簡字串索引 "symbol@start-end"
        compact_l2: dict[str, list[str]] = {}
        for fpath in sorted(repo_files.keys()):
            refs = []
            for sym in repo_files[fpath].get("symbols", []):
                lines = sym.get("lines", [0, 0])
                span = f"{lines[0]}-{lines[1]}" if len(lines) >= 2 else str(lines[0] if lines else 0)
                refs.append(f"{sym.get('name', '?')}@{span}")
            compact_l2[fpath] = refs

        serialized_l2 = json.dumps(compact_l2, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        if estimate_tokens(serialized_l2) <= TOKEN_BUDGET_REPO_MAP_MAX:
            return serialized_l2

        # Level 3: 超大型專案按檔名逐筆累加至預算上限，剩餘改由檔案路徑標示
        kept: dict[str, list[str]] = {}
        sorted_paths = sorted(compact_l2.keys())
        omitted = 0
        for fpath in sorted_paths:
            candidate = {**kept, fpath: compact_l2[fpath]}
            candidate_str = json.dumps(
                {"files": candidate, "_omitted_files": len(sorted_paths) - len(candidate), "_hint": "Read docs/cache/repo_symbol_map.json by path"},
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            if estimate_tokens(candidate_str) <= TOKEN_BUDGET_REPO_MAP_MAX:
                kept[fpath] = compact_l2[fpath]
            else:
                omitted = len(sorted_paths) - len(kept)
                break

        return json.dumps(
            {"files": kept, "_omitted_files": omitted, "_hint": "Read docs/cache/repo_symbol_map.json by path"},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )

    def build_c1_aligned_prompt(
        self,
        worker_role: str,
        task_payload: dict[str, Any],
        execution_mode: str = "HUMAN_GATE",
    ) -> dict[str, Any]:
        """
        C1 Prompt Prefix Cache 對齊組裝器：
        強制維持 [Block 1: 固定角色與模式規範] -> [Block 2: 階段共享符號索引] -> [Block 3: 單一任務動態切片]
        不在 Block 1 & Block 2 插入任何動態時間戳或 UUID，確保平行 Worker 100% 命中底層 KV Cache。
        """
        repo_map = read_json(self.paths.repo_symbol_map_file, default={"files": {}})
        base_role_prompt = ROLE_STATIC_PROMPTS.get(
            worker_role,
            (
                f"# Role: {worker_role}\n"
                "Constraints: Strictly follow scope_boundary, forbidden_paths, and Task Contract schema. "
                "Do not read entire files > 300 lines; use repo_symbol_map line ranges.\n"
            ),
        )
        mode_upper = execution_mode.upper()
        if mode_upper == "FULL_AUTO" and worker_role in FULL_AUTO_ROLE_DELTA_PROMPTS:
            block1_static = f"{base_role_prompt}\n{FULL_AUTO_ROLE_DELTA_PROMPTS[worker_role]}"
        else:
            block1_static = base_role_prompt

        compact_map_json = self._format_repo_map_within_budget(repo_map.get("files", {}))
        block2_stage_shared = (
            "# Shared Repository Symbol Map (Read-Only Reference)\n"
            + compact_map_json
        )
        block3_dynamic_task = (
            "# Task Specific Dispatch Payload\n"
            + json.dumps(task_payload, ensure_ascii=False, indent=2)
        )

        prefix_hash = hashlib.sha256(
            (block1_static + block2_stage_shared).encode("utf-8")
        ).hexdigest()[:16]

        repo_map_tokens = estimate_tokens(compact_map_json)
        spec_slice_tokens = estimate_tokens(
            json.dumps(task_payload.get("spec_slice", {}), ensure_ascii=False)
        )
        total_tokens = estimate_tokens(block1_static + block2_stage_shared + block3_dynamic_task)
        return {
            "c1_prefix_cache_key": f"prefix:{mode_upper}:{worker_role}:{prefix_hash}",
            "execution_mode": mode_upper,
            "estimated_input_tokens": total_tokens,
            "repo_map_tokens": repo_map_tokens,
            "repo_map_budget_max": TOKEN_BUDGET_REPO_MAP_MAX,
            "spec_slice_tokens": spec_slice_tokens,
            "spec_slice_budget_max": TOKEN_BUDGET_SPEC_SLICE_MAX,
            "budget_max": TOKEN_BUDGET_TASK_INPUT_MAX,
            "prompt_blocks": {
                "block1_static_role": block1_static,
                "block2_stage_shared": block2_stage_shared,
                "block3_dynamic_task": block3_dynamic_task,
            },
        }

    def compute_task_memo_key(
        self,
        worker_role: str,
        objective: str,
        spec_slice: dict[str, Any],
    ) -> str:
        """計算 C3 Content-Hash 任務快取鍵: `hash(worker_role + git_tree_sha + spec_slice + gates_sha)`。"""
        hashes = self.compute_current_hashes()
        raw = json.dumps(
            {
                "role": worker_role,
                "objective": objective,
                "tree": hashes["dev_head_tree"],
                "gates": hashes["gates.yml"],
                "spec_slice": spec_slice,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def lookup_task_memo(self, memo_key: str) -> dict[str, Any] | None:
        """查詢 `.scratch/cache/task_memo.json` 是否有可複用之調研/任務快取。"""
        memos = read_json(self.paths.task_memo_file, default={"entries": {}}) or {"entries": {}}
        return memos.get("entries", {}).get(memo_key)

    def save_task_memo(self, memo_key: str, entry: dict[str, Any]) -> None:
        """寫入已完成任務結果至 `.scratch/cache/task_memo.json` 供後續免重複消耗 Token。"""
        memos = read_json(self.paths.task_memo_file, default={"schema_version": "1.0", "entries": {}})
        if not isinstance(memos, dict):
            memos = {"schema_version": "1.0", "entries": {}}
        memos.setdefault("entries", {})[memo_key] = entry
        memos["updated_at"] = utc_now_iso()
        write_json(self.paths.task_memo_file, memos)

    def invalidate_on_spec_rollback(self) -> None:
        """鐵律 2 (規格回退連鎖清除)：當退回階段 1 修改規格時，清除切片與任務記憶快取。"""
        manifest = read_json(self.paths.cache_manifest_file, default={})
        if "spec_slice_cache" in manifest:
            manifest["spec_slice_cache"]["status"] = "INVALIDATED"
        write_json(self.paths.cache_manifest_file, manifest)
        if self.paths.task_memo_file.is_file():
            self.paths.task_memo_file.unlink()


# ============================================================================
# 4. 階段 2 平行 Git Worktree 隔離與專屬 Merge Fixer 管理 (WorktreeManager)
# ============================================================================

class WorktreeManager:
    """
    實作第 4 節「平行 Git Worktree 調度與專屬 Merge Fixer 機制」：
    - 建立 `.worktrees/{task_id}` 與分支 `wt/{task_id}`
    - 檢查 `forbidden_paths` 白名單越界
    - 合併分支至整合分支 (`dev`)；若衝突則自動封裝雙方 Diff 生成 `W3_MERGE_FIXER` 任務
    """

    def __init__(self, paths: WorkspacePaths) -> None:
        self.paths = paths

    def create_worktree(self, task_id: str, base_branch: str = "HEAD") -> tuple[Path, str]:
        wt_path = self.paths.worktrees_dir / task_id
        branch_name = f"wt/{task_id}"
        if wt_path.exists():
            return wt_path, branch_name

        res = run_git(
            self.paths.root,
            ["worktree", "add", "-B", branch_name, str(wt_path), base_branch],
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"建立 Git Worktree 失敗 ({task_id}): {res.stderr.strip()}")
        return wt_path, branch_name

    @staticmethod
    def default_forbidden_for_role(worker_role: str) -> list[str]:
        """
        角色權限邊界分離表：
        - W2_ARCHITECT：允許維護 gates.yml / tools/run_stage3b.py / tools/run_stage4.py / tests/tools/，
          嚴禁觸碰 src/、docker/、docs/checkpoints.json 與 tools/router.py。
        - W4_REVIEWER_TESTER：唯讀審查與測試編寫，禁改 src/、gates.yml、tools/、docs/checkpoints.json。
        - W1_RESEARCHER：唯讀探索，禁改 src/、tests/、gates.yml、docs/、tools/。
        - W3_CODER / W3_MERGE_FIXER（及未明確定義角色之預設 fail-closed）：
          嚴格套用 DEFAULT_FORBIDDEN_FOR_CODER。
        """
        if worker_role == "W2_ARCHITECT":
            return list(DEFAULT_FORBIDDEN_FOR_ARCHITECT)
        if worker_role == "W4_REVIEWER_TESTER":
            return list(DEFAULT_FORBIDDEN_FOR_REVIEWER)
        if worker_role == "W1_RESEARCHER":
            return list(DEFAULT_FORBIDDEN_FOR_RESEARCHER)
        return list(DEFAULT_FORBIDDEN_FOR_CODER)

    def verify_scope_boundary(
        self,
        branch_name: str,
        base_branch: str,
        allowed_paths: list[str],
        forbidden_paths: list[str],
        worker_role: str = "W3_CODER",
    ) -> tuple[bool, list[str]]:
        """
        Worktree 鐵律 2 (白名單越界攔截)：
        檢查 `git diff --name-only base...branch` 是否觸碰角色對應 `forbidden_paths` 或超出 `allowed_paths`。
        """
        res = run_git(
            self.paths.root,
            ["diff", "--name-only", f"{base_branch}...{branch_name}"],
            check=False,
        )
        changed_files = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        violations: list[str] = []

        all_forbidden = set(forbidden_paths) | set(self.default_forbidden_for_role(worker_role))
        for chg in changed_files:
            if any(chg == fb or chg.startswith(fb.rstrip("/") + "/") for fb in all_forbidden):
                violations.append(f"FORBIDDEN_TOUCHED:{chg}")
            elif allowed_paths and not any(
                chg == al or chg.startswith(al.rstrip("/") + "/") for al in allowed_paths
            ):
                violations.append(f"OUT_OF_ALLOWED_SCOPE:{chg}")

        return (len(violations) == 0), violations

    def merge_worktree_or_spawn_fixer(
        self,
        task_id: str,
        branch_name: str,
        task_spec_slice: dict[str, Any],
        handover_summary: str,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        Worktree 鐵律 3 & 5：
        嘗試將 `wt/{task_id}` 合併入當前整合分支。
        - 成功：清理 Worktree 與分支，回傳 `RouterExitCode.OK`
        - 衝突：擷取衝突檔案與雙方 Diff，中止髒合併，生成專屬 `W3_MERGE_FIXER` 派發契約！
        """
        merge_res = run_git(
            self.paths.root,
            ["merge", "--no-ff", "--no-edit", branch_name],
            check=False,
        )
        if merge_res.returncode == 0:
            self.cleanup_worktree(task_id, branch_name)
            return RouterExitCode.OK, {"merged_branch": branch_name, "status": "MERGED"}

        # 發生合併衝突：擷取衝突清單與雙方 Diff，再執行 git merge --abort 保護主工作區乾淨
        conflict_files_res = run_git(
            self.paths.root,
            ["diff", "--name-only", "--diff-filter=U"],
            check=False,
        )
        conflict_files = [f.strip() for f in conflict_files_res.stdout.splitlines() if f.strip()]
        conflict_diff_res = run_git(self.paths.root, ["diff"], check=False)
        run_git(self.paths.root, ["merge", "--abort"], check=False)

        fixer_task_id = f"MERGE-FIX-{task_id}"
        fixer_payload = {
            "task_id": fixer_task_id,
            "worker_role": "W3_MERGE_FIXER",
            "target_branch_to_merge": branch_name,
            "conflicting_files": conflict_files,
            "conflict_diff_snippet": conflict_diff_res.stdout[:6000],
            "task_spec_slice": task_spec_slice,
            "incoming_handover_summary": handover_summary,
            "instructions": (
                "於整合 Worktree 中合併目標分支並消解 Git 衝突，保留雙方 AC/EC 邏輯，"
                "禁止修改 gates.yml，完成後執行整合冒煙測試。若屬跨模組介面定義矛盾，回傳 status=BLOCKED。"
            ),
        }
        fixer_in_file = self.paths.payloads_dir / f"{fixer_task_id}_in.json"
        write_json(fixer_in_file, fixer_payload)
        return RouterExitCode.MERGE_CONFLICT_FIXER, {
            "status": "CONFLICT_DETECTED",
            "fixer_task_id": fixer_task_id,
            "fixer_payload_file": str(fixer_in_file.relative_to(self.paths.root)),
            "conflicting_files": conflict_files,
        }

    def cleanup_worktree(self, task_id: str, branch_name: str) -> None:
        wt_path = self.paths.worktrees_dir / task_id
        if wt_path.exists():
            run_git(self.paths.root, ["worktree", "remove", "--force", str(wt_path)], check=False)
        run_git(self.paths.root, ["branch", "-D", branch_name], check=False)

    def cleanup_all_worktrees(self) -> None:
        """回滾或熔斷前強制清理所有未合併之 `.worktrees/*` 與臨時 `wt/*` 分支。"""
        if self.paths.worktrees_dir.is_dir():
            for child in list(self.paths.worktrees_dir.iterdir()):
                if child.is_dir():
                    run_git(self.paths.root, ["worktree", "remove", "--force", str(child)], check=False)
        run_git(self.paths.root, ["worktree", "prune"], check=False)
        branches_res = run_git(self.paths.root, ["branch", "--list", "wt/*"], check=False)
        for line in branches_res.stdout.splitlines():
            bname = line.strip().lstrip("* ")
            if bname:
                run_git(self.paths.root, ["branch", "-D", bname], check=False)


# ============================================================================
# 4.5 Full Auto Mode 不可變恢復點與全局安全熔斷引擎 (CheckpointManager)
# ============================================================================

class CheckpointManager:
    """
    管理 Full Auto Mode 之不可變恢復點（CP-0 ~ CP-5）：
    - 建立 Git Annotated Tag (`cp/<name>-<ts>`) + 狀態快照 `.scratch/checkpoints/<name>/`
    - 維護恢復點帳本 `docs/checkpoints.json`
    - 執行原子回滾 (`git reset --hard` + 狀態還原 + 快取失效 + Post-Mortem 注入)
    - 執行全局安全熔斷 (`max_rollbacks_per_checkpoint`, `max_total_rollbacks`) 與 Safe-Halt 報告產出
    """

    SNAPSHOT_TARGETS = [
        "docs/00_task_dag.json",
        "docs/01_spec.md",
        "docs/01_plan.md",
        "docs/stage_state.json",
        "gates.yml",
    ]

    def __init__(
        self,
        paths: WorkspacePaths,
        cache: CacheManager,
        worktrees: WorktreeManager,
    ) -> None:
        self.paths = paths
        self.cache = cache
        self.worktrees = worktrees

    def load_ledger(self) -> dict[str, Any]:
        default_ledger = {
            "schema_version": "1.0",
            "execution_mode": "FULL_AUTO",
            "last_good_checkpoint": None,
            "total_rollbacks": 0,
            "rollback_history": [],
            "checkpoints": [],
        }
        return read_json(self.paths.checkpoints_file, default=default_ledger)

    def save_ledger(self, ledger: dict[str, Any]) -> None:
        write_json(self.paths.checkpoints_file, ledger)

    def has_checkpoint(self, name: str) -> bool:
        ledger = self.load_ledger()
        return any(cp.get("name") == name for cp in ledger.get("checkpoints", []))

    def resolve_checkpoint_ref(self, name: str) -> str | None:
        """從帳本或 annotated tag 解析指定恢復點（例如 CP-1 / CP-2）對應之最新 Git Commit/Tag Ref。"""
        ledger = self.load_ledger()
        for cp in reversed(ledger.get("checkpoints", [])):
            if cp.get("name") == name:
                sha = cp.get("commit_sha")
                if sha and run_git(self.paths.root, ["rev-parse", "--verify", f"{sha}^{{commit}}"], check=False).returncode == 0:
                    return str(sha)
                tag = cp.get("git_tag")
                if tag and run_git(self.paths.root, ["rev-parse", "--verify", tag], check=False).returncode == 0:
                    return str(tag)
        tag_res = run_git(
            self.paths.root,
            ["tag", "--list", f"cp/{name}-*", "--sort=-creatordate"],
            check=False,
        )
        if tag_res.returncode == 0:
            tags = [t.strip() for t in tag_res.stdout.splitlines() if t.strip()]
            if tags:
                return tags[0]
        return None

    def _get_head_sha(self) -> str:
        res = run_git(self.paths.root, ["rev-parse", "HEAD"], check=False)
        if res.returncode != 0:
            return "UNINITIALIZED"
        return res.stdout.strip()

    def create_checkpoint(
        self,
        name: str,
        stage: str,
        note: str = "",
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """建立不可變恢復點 (Git Tag + `.scratch/checkpoints/<name>/` + 更新帳本)。"""
        self.paths.ensure_dirs()
        commit_sha = self._get_head_sha()
        if commit_sha == "UNINITIALIZED":
            return RouterExitCode.ENV_OR_TOOL_ERROR, {
                "error": "Git 倉庫尚無任何提交，無法建立恢復點。請先建立初始 Commit。"
            }

        ts_compact = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
        tag_name = f"cp/{name}-{ts_compact}"
        tag_msg = f"Restore Point {name} ({stage}): {note or 'auto-verified milestone'}"
        tag_res = run_git(
            self.paths.root,
            ["tag", "-a", tag_name, "-m", tag_msg, commit_sha],
            check=False,
        )
        if tag_res.returncode != 0:
            return RouterExitCode.ENV_OR_TOOL_ERROR, {
                "error": f"建立 Git 恢復點標籤失敗 ({tag_name}): {tag_res.stderr.strip()}"
            }

        # 建立本地狀態與快取快照
        snap_dir = self.paths.checkpoints_dir / name
        if snap_dir.exists():
            shutil.rmtree(snap_dir)
        snap_dir.mkdir(parents=True, exist_ok=True)

        copied_files: list[str] = []
        for rel_target in self.SNAPSHOT_TARGETS:
            src_path = self.paths.root / rel_target
            if src_path.is_file():
                dst_path = snap_dir / rel_target
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dst_path)
                copied_files.append(rel_target)

        if self.paths.shared_cache_dir.is_dir():
            dst_cache = snap_dir / "docs" / "cache"
            shutil.copytree(self.paths.shared_cache_dir, dst_cache, dirs_exist_ok=True)
            copied_files.append("docs/cache/")

        ledger = self.load_ledger()
        existing = next((cp for cp in ledger["checkpoints"] if cp["name"] == name), None)
        prev_rollbacks = int(existing.get("rollback_count", 0)) if existing else 0
        record = {
            "name": name,
            "stage": stage,
            "git_tag": tag_name,
            "commit_sha": commit_sha,
            "created_at": utc_now_iso(),
            "rollback_count": prev_rollbacks,
            "snapshot_dir": snap_dir.relative_to(self.paths.root).as_posix(),
            "snapshot_files": copied_files,
            "verification_note": note,
        }
        if existing:
            ledger["checkpoints"] = [
                record if cp["name"] == name else cp for cp in ledger["checkpoints"]
            ]
        else:
            ledger["checkpoints"].append(record)

        ledger["last_good_checkpoint"] = name
        self.save_ledger(ledger)

        return RouterExitCode.OK, {
            "status": "CHECKPOINT_CREATED",
            "checkpoint": record,
        }

    def list_checkpoints(self) -> dict[str, Any]:
        ledger = self.load_ledger()
        return {
            "execution_mode": ledger.get("execution_mode", "FULL_AUTO"),
            "last_good_checkpoint": ledger.get("last_good_checkpoint"),
            "total_rollbacks": ledger.get("total_rollbacks", 0),
            "checkpoints": ledger.get("checkpoints", []),
        }

    def _load_full_auto_limits(self) -> dict[str, Any]:
        """從 `gates.yml` 讀取 `full_auto` 治理與熔斷門檻，缺少時套用預設值。"""
        cfg = load_yaml_or_json(self.paths.gates_file, DEFAULT_GATES_CONFIG)
        return cfg.get("full_auto", DEFAULT_GATES_CONFIG["full_auto"])

    def halt_on_budget_exceeded(
        self,
        halt_reason: str,
        trigger_detail: str,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        當 Full Auto 累計 Token 或 Worker 派發次數超過 `gates.yml` 上限時，
        立即執行安全熔斷：還原工作區至最後已知穩定恢復點並產出 `docs/99_auto_halt_report.md`。
        """
        ledger = self.load_ledger()
        safe_name = ledger.get("last_good_checkpoint")
        safe_cp = next(
            (cp for cp in ledger.get("checkpoints", []) if cp["name"] == safe_name),
            None,
        )
        if not safe_cp and ledger.get("checkpoints"):
            safe_cp = ledger["checkpoints"][-1]

        prev_state = read_json(self.paths.stage_state_file, default={}) or {}
        preserved_usage = normalize_full_auto_usage(prev_state.get("full_auto_usage"))
        preserved_attempts = prev_state.get("task_attempts", {})

        if safe_cp:
            self._perform_git_and_snapshot_restore(safe_cp, reason=f"BUDGET_HALT: {halt_reason}")
            restored_state = read_json(self.paths.stage_state_file, default={}) or {}
            restored_state["full_auto_usage"] = preserved_usage
            restored_state["task_attempts"] = preserved_attempts
            restored_state["updated_at"] = utc_now_iso()
            write_json(self.paths.stage_state_file, restored_state)
        else:
            self.worktrees.cleanup_all_worktrees()
            safe_cp = {
                "name": "HEAD",
                "stage": prev_state.get("current_stage", "STAGE_1"),
                "git_tag": "NONE",
                "commit_sha": self._get_head_sha(),
                "rollback_count": 0,
                "verification_note": "No checkpoint created before budget halt",
            }

        self._write_auto_halt_report(ledger, safe_cp, halt_reason, trigger_detail)
        return RouterExitCode.AUTO_CIRCUIT_BREAKER_HALT, {
            "status": "AUTO_CIRCUIT_BREAKER_HALT",
            "halt_reason": halt_reason,
            "trigger_reason": trigger_detail,
            "restored_safe_checkpoint": safe_cp["name"],
            "restored_commit_sha": safe_cp["commit_sha"],
            "full_auto_usage": preserved_usage,
            "halt_report_file": self.paths.auto_halt_report_file.relative_to(self.paths.root).as_posix(),
        }

    def rollback_to_checkpoint(
        self,
        name: str,
        reason: str,
        max_per_cp: int | None = None,
        max_total: int | None = None,
        force_manual: bool = False,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        執行原子回滾至指定恢復點，並內建全局安全熔斷器 (Circuit Breaker)：
        - 門檻優先讀取 `gates.yml` (`full_auto.max_rollbacks_per_checkpoint` / `max_total_rollbacks`)
        - 未超限 (或 --force-manual)：清理殘留 Worktree -> `git reset --hard <sha>` ->
          還原狀態快照（保留累計回滾與 Token 消耗）-> 強制刷新快取並寫入 `last_rollback_postmortem` -> 回傳 `CHECKPOINT_RESTORED (15)`。
        - 超過熔斷上限：還原至 `last_good_checkpoint` -> 產出 `docs/99_auto_halt_report.md` ->
          回傳 `AUTO_CIRCUIT_BREAKER_HALT (35)`。
        """
        limits = self._load_full_auto_limits()
        eff_max_per_cp = (
            int(limits.get("max_rollbacks_per_checkpoint", DEFAULT_MAX_ROLLBACKS_PER_CHECKPOINT))
            if max_per_cp is None
            else max_per_cp
        )
        eff_max_total = (
            int(limits.get("max_total_rollbacks", DEFAULT_MAX_TOTAL_ROLLBACKS))
            if max_total is None
            else max_total
        )

        ledger = self.load_ledger()
        target_cp = next((cp for cp in ledger.get("checkpoints", []) if cp["name"] == name), None)
        if not target_cp:
            return RouterExitCode.ENV_OR_TOOL_ERROR, {
                "error": f"找不到恢復點: {name}",
                "available_checkpoints": [cp["name"] for cp in ledger.get("checkpoints", [])],
            }

        cp_rollbacks = int(target_cp.get("rollback_count", 0))
        total_rollbacks = int(ledger.get("total_rollbacks", 0))

        prev_state = read_json(self.paths.stage_state_file, default={}) or {}
        preserved_usage = normalize_full_auto_usage(prev_state.get("full_auto_usage"))
        preserved_attempts = prev_state.get("task_attempts", {})

        # 熔斷檢核（手動強制恢復除外）
        if not force_manual and (cp_rollbacks >= eff_max_per_cp or total_rollbacks >= eff_max_total):
            safe_name = ledger.get("last_good_checkpoint") or name
            safe_cp = next(
                (cp for cp in ledger.get("checkpoints", []) if cp["name"] == safe_name),
                target_cp,
            )
            self._perform_git_and_snapshot_restore(safe_cp, reason=f"SAFE_HALT: {reason}")
            restored_state = read_json(self.paths.stage_state_file, default={}) or {}
            restored_state["full_auto_usage"] = preserved_usage
            restored_state["task_attempts"] = preserved_attempts
            restored_state["updated_at"] = utc_now_iso()
            write_json(self.paths.stage_state_file, restored_state)

            halt_reason = (
                f"恢復點 {name} 回滾次數 ({cp_rollbacks}) 已達上限 ({eff_max_per_cp})"
                if cp_rollbacks >= eff_max_per_cp
                else f"全流程總回滾次數 ({total_rollbacks}) 已達上限 ({eff_max_total})"
            )
            self._write_auto_halt_report(ledger, safe_cp, halt_reason, reason)
            return RouterExitCode.AUTO_CIRCUIT_BREAKER_HALT, {
                "status": "AUTO_CIRCUIT_BREAKER_HALT",
                "halt_reason": halt_reason,
                "trigger_reason": reason,
                "restored_safe_checkpoint": safe_cp["name"],
                "restored_commit_sha": safe_cp["commit_sha"],
                "halt_report_file": self.paths.auto_halt_report_file.relative_to(self.paths.root).as_posix(),
            }

        # 執行正常原子回滾
        self._perform_git_and_snapshot_restore(target_cp, reason=reason)

        # 更新回滾計數與歷史（永不因還原而歸零，防止無限迴圈）
        target_cp["rollback_count"] = cp_rollbacks + 1
        ledger["total_rollbacks"] = total_rollbacks + 1
        ledger.setdefault("rollback_history", []).append({
            "timestamp": utc_now_iso(),
            "target_checkpoint": name,
            "commit_sha": target_cp["commit_sha"],
            "reason": reason,
            "force_manual": force_manual,
        })
        self.save_ledger(ledger)

        # 將失敗事後分析寫入 stage_state.json 供下一輪 Brain/Worker 避坑，並保留累計 Token 用量
        state = read_json(self.paths.stage_state_file, default={}) or {}
        state["current_stage"] = target_cp.get("stage", state.get("current_stage", "STAGE_1"))
        state["full_auto_usage"] = preserved_usage
        state["task_attempts"] = preserved_attempts
        state["last_rollback_postmortem"] = {
            "rolled_back_to": name,
            "at": utc_now_iso(),
            "reason": reason[:600],
            "cp_rollback_count": target_cp["rollback_count"],
            "total_rollbacks": ledger["total_rollbacks"],
        }
        state["updated_at"] = utc_now_iso()
        write_json(self.paths.stage_state_file, state)

        # 鐵律：回滾至 CP-0 / CP-1 時連鎖清除規格切片與記憶快取
        if name in ("CP-0", "CP-1"):
            self.cache.invalidate_on_spec_rollback()
        self.cache.sync_caches(force=True)

        return RouterExitCode.CHECKPOINT_RESTORED, {
            "status": "CHECKPOINT_RESTORED",
            "restored_checkpoint": name,
            "git_tag": target_cp["git_tag"],
            "commit_sha": target_cp["commit_sha"],
            "cp_rollback_count": target_cp["rollback_count"],
            "total_rollbacks": ledger["total_rollbacks"],
            "postmortem_injected": reason,
        }

    def _perform_git_and_snapshot_restore(self, cp: dict[str, Any], reason: str) -> None:
        """清理所有殘留 Worktree、執行 `git reset --hard <sha>` 並還原快照狀態檔。"""
        self.worktrees.cleanup_all_worktrees()
        reset_res = run_git(
            self.paths.root,
            ["reset", "--hard", cp["commit_sha"]],
            check=False,
        )
        if reset_res.returncode != 0:
            raise RuntimeError(
                f"Git 回滾至 {cp['name']} ({cp['commit_sha']}) 失敗: {reset_res.stderr.strip()}"
            )

        snap_dir = self.paths.root / cp["snapshot_dir"]
        if snap_dir.is_dir():
            for rel_target in self.SNAPSHOT_TARGETS:
                snap_file = snap_dir / rel_target
                if snap_file.is_file():
                    dst_file = self.paths.root / rel_target
                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(snap_file, dst_file)

    def _write_auto_halt_report(
        self,
        ledger: dict[str, Any],
        safe_cp: dict[str, Any],
        halt_reason: str,
        trigger_reason: str,
    ) -> None:
        """產出 Safe-Halt 事後分析報告 `docs/99_auto_halt_report.md`。"""
        cp_rows = "\n".join(
            f"| `{c['name']}` | `{c['stage']}` | `{c['git_tag']}` | `{c['commit_sha'][:8]}` | `{c.get('rollback_count', 0)}` | {c.get('verification_note', '')} |"
            for c in ledger.get("checkpoints", [])
        ) or "| _無恢復點_ | — | — | — | — | — |"

        history_rows = "\n".join(
            f"- `{h['timestamp']}` ➔ 回滾至 **`{h['target_checkpoint']}`** (`{h['commit_sha'][:8]}`)：{h['reason']}"
            for h in ledger.get("rollback_history", [])
        ) or "- _尚無先前自動回滾紀錄_"

        content = (
            "# 全自動模式安全熔斷停機報告 (`docs/99_auto_halt_report.md`)\n\n"
            f"- **停機時間**：`{utc_now_iso()}`\n"
            f"- **退出碼**：`{int(RouterExitCode.AUTO_CIRCUIT_BREAKER_HALT)} (AUTO_CIRCUIT_BREAKER_HALT)`\n"
            f"- **熔斷觸發條件**：{halt_reason}\n"
            f"- **最後失敗原因**：{trigger_reason}\n"
            f"- **工作區已自動還原至穩定恢復點**：**`{safe_cp['name']}`** (`{safe_cp['git_tag']}` / `{safe_cp['commit_sha']}`)\n\n"
            "## 1. 所有可用不可變恢復點清單\n\n"
            "| 恢復點 | 階段 | Git Tag | Commit SHA | 已回滾次數 | 驗證摘要 |\n"
            "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
            f"{cp_rows}\n\n"
            "## 2. 歷次自動回滾軌跡\n\n"
            f"{history_rows}\n\n"
            "## 3. 事後人工接手一鍵指令\n\n"
            "```bash\n"
            "# 查看所有恢復點\n"
            "python3 tools/router.py checkpoint-list\n\n"
            "# 強制還原至任一指定恢復點（略過自動熔斷計數）\n"
            f"python3 tools/router.py checkpoint-rollback --name {safe_cp['name']} --reason \"manual resume\" --force-manual\n"
            "```\n"
        )
        self.paths.auto_halt_report_file.write_text(content, encoding="utf-8")


# ============================================================================
# 5. DAG 狀態機、雙階軟性壓縮與階段 3B/4 Exit Code 路由器 (HybridRouter)
# ============================================================================

class HybridRouter:
    """L2 Hybrid Router 核心狀態機與協調器。"""

    def __init__(self, root: Path) -> None:
        self.paths = WorkspacePaths(root=root.resolve())
        self.cache = CacheManager(self.paths)
        self.worktrees = WorktreeManager(self.paths)
        self.checkpoints = CheckpointManager(self.paths, self.cache, self.worktrees)

    def load_full_auto_config(self) -> dict[str, Any]:
        """讀取 `gates.yml` 中之 `full_auto` 安全治理與 Token 預算設定。"""
        cfg = load_yaml_or_json(self.paths.gates_file, DEFAULT_GATES_CONFIG)
        return cfg.get("full_auto", DEFAULT_GATES_CONFIG["full_auto"])

    def _resolve_execution_mode(self, explicit_mode: str | None = None) -> str:
        """解析目前執行模式 (`HUMAN_GATE` | `FULL_AUTO`)。"""
        if explicit_mode:
            return "FULL_AUTO" if explicit_mode.lower() in ("full-auto", "full_auto") else "HUMAN_GATE"
        dag = read_json(self.paths.task_dag_file, default={}) or {}
        if dag.get("execution_mode"):
            return str(dag["execution_mode"]).upper()
        state = read_json(self.paths.stage_state_file, default={}) or {}
        if state.get("execution_mode"):
            return str(state["execution_mode"]).upper()
        if self.load_full_auto_config().get("enabled", False):
            return "FULL_AUTO"
        return "HUMAN_GATE"

    def init_workspace(
        self,
        mode: str = "human-gate",
        goal_active: bool = False,
        clean_version: bool = False,
    ) -> dict[str, Any]:
        """初始化目錄結構與 `docs/stage_state.json`；若為 `full-auto` 模式則同步建立初始基線 `CP-0`。"""
        self.paths.ensure_dirs()
        exec_mode = self._resolve_execution_mode(mode)
        is_fresh_init = not self.paths.stage_state_file.is_file()
        archived_count = 0

        if clean_version or is_fresh_init:
            stale_digests = sorted(self.paths.shared_cache_dir.glob("stage*_digest.json"))
            stale_payloads = sorted(p for p in self.paths.payloads_dir.iterdir() if p.is_file())
            if stale_digests or stale_payloads:
                ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
                archive_root = self.paths.scratch_dir / "archive" / ts
                if stale_digests:
                    digest_arch = archive_root / "digests"
                    digest_arch.mkdir(parents=True, exist_ok=True)
                    for p in stale_digests:
                        shutil.move(str(p), str(digest_arch / p.name))
                        archived_count += 1
                if stale_payloads:
                    payload_arch = archive_root / "payloads"
                    payload_arch.mkdir(parents=True, exist_ok=True)
                    for p in stale_payloads:
                        shutil.move(str(p), str(payload_arch / p.name))
                        archived_count += 1

        if is_fresh_init:
            initial_state = {
                "schema_version": "2.0.0",
                "execution_mode": exec_mode,
                "goal_command_active": bool(goal_active),
                "current_stage": "STAGE_1",
                "updated_at": utc_now_iso(),
                "human_gates": {
                    "stage1_spec_dag_approved": False,
                    "stage2_impl_review_approved": False,
                },
                "task_states": {},
                "task_attempts": {},
                "full_auto_usage": normalize_full_auto_usage(None),
                "stage3b_counters": {
                    "total_repair_loops": 0,
                    "spec_defect_count": 0,
                    "defect_retries": {},
                    "escalated_defects": [],
                },
                "stage4_counters": {
                    "vuln_retries": {},
                },
            }
            write_json(self.paths.stage_state_file, initial_state)
        else:
            state = read_json(self.paths.stage_state_file, default={})
            state["execution_mode"] = exec_mode
            if goal_active:
                state["goal_command_active"] = True
            state.setdefault("task_attempts", {})
            state["full_auto_usage"] = normalize_full_auto_usage(state.get("full_auto_usage"))
            state["updated_at"] = utc_now_iso()
            write_json(self.paths.stage_state_file, state)

        manifest = self.cache.sync_caches(force=True)
        result: dict[str, Any] = {
            "status": "INITIALIZED",
            "execution_mode": exec_mode,
            "goal_command_active": bool(goal_active),
            "cache_manifest": manifest,
        }
        if archived_count > 0:
            result["archived_stale_files"] = archived_count
        if exec_mode == "FULL_AUTO" and not self.checkpoints.has_checkpoint("CP-0"):
            cp_code, cp_info = self.checkpoints.create_checkpoint(
                name="CP-0",
                stage="INIT",
                note="Full Auto Mode initial clean baseline",
            )
            if cp_code == RouterExitCode.OK:
                result["baseline_checkpoint"] = cp_info["checkpoint"]
        return result

    def _missing_stage_checkpoints(
        self,
        stage: str,
        task: dict[str, Any] | None = None,
    ) -> list[str]:
        """
        核驗進入指定階段或派發特定任務所需之前置不可變恢復點：
        - STAGE_2 -> CP-1
        - STAGE_3A / STAGE_3B -> CP-2
        - STAGE_4 -> CP-3
        - STAGE_5 -> CP-4
        - 並合併 `task.get("required_checkpoints")` 任務級額外前置檢核（保持順序去重）。
        """
        eff_stage = str((task or {}).get("stage") or stage or "").upper()
        required: list[str] = list(STAGE_REQUIRED_CHECKPOINTS.get(eff_stage, []))
        if task:
            for cp_name in task.get("required_checkpoints", []) or []:
                norm_cp = str(cp_name).strip()
                if norm_cp and norm_cp not in required:
                    required.append(norm_cp)
        return [cp for cp in required if not self.checkpoints.has_checkpoint(cp)]

    @staticmethod
    def _checkpoint_block_message(
        missing_cps: list[str],
        stage: str,
        task_id: str | None = None,
    ) -> str:
        first_cp = missing_cps[0] if missing_cps else "CP-1"
        target_label = f"任務 {task_id} ({stage})" if task_id else f"階段 {stage}"
        if first_cp == "CP-1" and stage == "STAGE_2" and not task_id:
            return "Full Auto Mode 進入階段 2 前須先建立規格與 DAG 恢復點 CP-1 (取代原 Human Gate 1)。"
        if first_cp == "CP-2" and stage in ("STAGE_3A", "STAGE_3B") and not task_id:
            return "Full Auto Mode 進入階段 3 前須先完成 W4 自動對齊審查並建立恢復點 CP-2 (取代原 Human Gate 2)。"
        if first_cp == "CP-3":
            return f"Full Auto Mode {target_label} 前須先通過階段 3B 並建立恢復點 CP-3。"
        if first_cp == "CP-4":
            return f"Full Auto Mode {target_label} 前須先通過階段 4 資安掃描並建立恢復點 CP-4。"
        return f"Full Auto Mode {target_label} 前須先建立恢復點: {', '.join(missing_cps)}。"

    def _consume_full_auto_budget(
        self,
        state: dict[str, Any],
        full_auto_cfg: dict[str, Any],
        add_tokens: int,
        dispatch_kind: str,
        trigger_detail: str,
        add_dispatches: int = 1,
    ) -> tuple[RouterExitCode, dict[str, Any] | None]:
        """
        統一檢核並累加 `FULL_AUTO` 派發預算 (`dispatch` + `prepare-review` + `W3_MERGE_FIXER`)：
        - 計算對象為 `router.py` 產出之派發 Payload 估算值 (`estimated_dispatch_input_tokens`)，
          不含子代理內部多輪 Tool Call 滾動消耗。
        - 若超過上限立即呼叫 `halt_on_budget_exceeded()` 回傳 `Exit 35`。
        """
        usage = normalize_full_auto_usage(state.get("full_auto_usage"))
        max_total_tokens = int(full_auto_cfg.get("max_total_input_tokens", DEFAULT_MAX_TOTAL_INPUT_TOKENS))
        max_dispatches = int(full_auto_cfg.get("max_worker_dispatches", DEFAULT_MAX_WORKER_DISPATCHES))
        next_dispatches = usage["worker_dispatches"] + add_dispatches
        next_tokens = usage["estimated_dispatch_input_tokens"] + add_tokens

        if next_dispatches > max_dispatches:
            halt_code, halt_info = self.checkpoints.halt_on_budget_exceeded(
                halt_reason=f"Worker 派發總次數 ({next_dispatches}) 已超過上限 ({max_dispatches})",
                trigger_detail=trigger_detail,
            )
            return halt_code, halt_info
        if next_tokens > max_total_tokens:
            halt_code, halt_info = self.checkpoints.halt_on_budget_exceeded(
                halt_reason=(
                    f"全流程 router 派發累計估算輸入 Token ({next_tokens}) "
                    f"已超過上限 ({max_total_tokens})"
                ),
                trigger_detail=trigger_detail,
            )
            return halt_code, halt_info

        usage["worker_dispatches"] = next_dispatches
        usage["estimated_dispatch_input_tokens"] = next_tokens
        usage["cumulative_input_tokens"] = next_tokens
        if dispatch_kind == "task":
            usage["task_dispatches"] += add_dispatches
        elif dispatch_kind == "review":
            usage["review_dispatches"] += add_dispatches
        elif dispatch_kind == "merge_fixer":
            usage["merge_fixer_dispatches"] += add_dispatches
        state["full_auto_usage"] = usage
        return RouterExitCode.OK, None

    def finalize_full_auto_delivery(
        self,
        goal_active: bool | None = None,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        Full Auto Mode 結案交付收尾：
        1. 強制檢核 `/goal` 指令啟動狀態（未啟用則回傳 `GOAL_COMMAND_REQUIRED = 31`）。
        2. 同步快取後自動執行 `git add -A`（嚴格遵守 `.gitignore` 排除 `.scratch/`、`.worktrees/`、`.vscode/`）。
        3. 強制暫緩 `git commit` 及 `git push`，輸出已暫存檔案清單待人類總結檢閱。
        """
        state = read_json(self.paths.stage_state_file, default={}) or {}
        is_goal_active = bool(goal_active) if goal_active is not None else bool(state.get("goal_command_active", False))
        if not is_goal_active:
            return RouterExitCode.GOAL_COMMAND_REQUIRED, {
                "status": "GOAL_COMMAND_REQUIRED",
                "message": "Full Auto Mode 強制規定須透過 /goal 指令啟動（請以 --goal-active 初始化或執行）。",
            }

        self.cache.sync_caches(force=False)
        add_res = run_git(self.paths.root, ["add", "-A"], check=False)
        if add_res.returncode != 0:
            return RouterExitCode.ENV_OR_TOOL_ERROR, {
                "error": f"自動執行 git add 失敗: {add_res.stderr.strip()}",
            }

        staged_res = run_git(self.paths.root, ["diff", "--cached", "--name-status"], check=False)
        staged_files = [line.strip() for line in staged_res.stdout.splitlines() if line.strip()]

        return RouterExitCode.OK, {
            "status": "STAGED_DEFER_COMMIT_AND_PUSH",
            "goal_command_active": True,
            "staged_count": len(staged_files),
            "staged_files": staged_files,
            "commit_deferred": True,
            "push_deferred": True,
            "message": "已完成自動 git add，依規範強制暫緩 git commit 與 git push，待人類檢閱總結後手動放行。",
        }

    def get_next_parallel_batch(self) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        讀取 `docs/00_task_dag.json` 與 `docs/stage_state.json`：
        1. `HUMAN_GATE` 模式：檢查雙人工審核閘門 (Human Gate 1 & Gate 2)。
        2. `FULL_AUTO` 模式：取消人工審查阻塞，改為核驗階段前置恢復點
           (`STAGE_2->CP-1`, `STAGE_3A/3B->CP-2`, `STAGE_4->CP-3`, `STAGE_5->CP-4`) 與任務級 `required_checkpoints`。
        3. 按 `task.get("stage")` 過濾屬於當前階段且 `depends_on` 皆已 `COMPLETED` 之待執行任務批次。
        """
        dag = read_json(self.paths.task_dag_file)
        if not dag:
            return RouterExitCode.ESCALATE_TO_BRAIN, {
                "reason": "MISSING_TASK_DAG",
                "message": "尚未產生 docs/00_task_dag.json，請由 L1 Brain 先完成任務拆解。",
            }

        state = read_json(self.paths.stage_state_file, default={}) or {}
        exec_mode = self._resolve_execution_mode()
        gates = dag.get("human_gates", state.get("human_gates", {}))
        current_stage = str(dag.get("current_stage", state.get("current_stage", "STAGE_1"))).upper()

        if exec_mode == "FULL_AUTO":
            stage_missing_cps = self._missing_stage_checkpoints(current_stage)
            if stage_missing_cps:
                return RouterExitCode.CHECKPOINT_REQUIRED, {
                    "stage": current_stage,
                    "required_checkpoint": stage_missing_cps[0],
                    "missing_checkpoints": stage_missing_cps,
                    "message": self._checkpoint_block_message(stage_missing_cps, current_stage),
                }
        else:
            if current_stage == "STAGE_2" and not gates.get("stage1_spec_dag_approved", False):
                return RouterExitCode.HUMAN_GATE_BLOCKED, {
                    "gate": "HUMAN_GATE_1",
                    "message": "階段 1 規格與 00_task_dag.json 尚未經人類確認，禁止啟動階段 2 平行 Worktree 編碼。",
                }

            if current_stage in ("STAGE_3A", "STAGE_3B") and not gates.get("stage2_impl_review_approved", False):
                return RouterExitCode.HUMAN_GATE_BLOCKED, {
                    "gate": "HUMAN_GATE_2",
                    "message": "階段 2 docs/02_human_review.md 尚未獲人類簽核 Approved，禁止進入階段 3。",
                }

        task_states: dict[str, str] = state.get("task_states", {})
        ready_tasks: list[dict[str, Any]] = []

        for task in dag.get("tasks", []):
            tid = task["task_id"]
            status = task_states.get(tid, "PENDING")
            if status != "PENDING":
                continue
            task_stage_raw = task.get("stage")
            if task_stage_raw and str(task_stage_raw).upper() != current_stage:
                continue
            deps = task.get("depends_on", [])
            if all(task_states.get(dep) == "COMPLETED" for dep in deps):
                if exec_mode == "FULL_AUTO":
                    task_stage = str(task_stage_raw or current_stage).upper()
                    task_missing_cps = self._missing_stage_checkpoints(task_stage, task)
                    if task_missing_cps:
                        return RouterExitCode.CHECKPOINT_REQUIRED, {
                            "task_id": tid,
                            "stage": task_stage,
                            "required_checkpoint": task_missing_cps[0],
                            "missing_checkpoints": task_missing_cps,
                            "message": self._checkpoint_block_message(
                                task_missing_cps,
                                task_stage,
                                task_id=tid,
                            ),
                        }
                ready_tasks.append(task)

        return RouterExitCode.OK, {
            "execution_mode": exec_mode,
            "current_stage": current_stage,
            "ready_count": len(ready_tasks),
            "ready_tasks": ready_tasks,
        }

    def _build_delta_retry_context(
        self,
        task_id: str,
        retry_from: str | None = None,
    ) -> dict[str, Any]:
        """
        C3 增量重試上下文建構器（避免重複載入完整規格與原始大日誌）：
        僅萃取：1) defects.jsonl 中對應工單之 25~50 行精華 Snippet；2) last_rollback_postmortem；
        3) 前次執行之精簡交接摘要；4) 最近一次變更之截斷 git diff。
        """
        state = read_json(self.paths.stage_state_file, default={}) or {}
        prev_out = read_json(self.paths.payloads_dir / f"{task_id}_out.json", default={}) or {}

        defects_file = self.paths.logs_dir / "defects.jsonl"
        matched_defects: list[dict[str, Any]] = []
        if defects_file.is_file():
            all_rows: list[dict[str, Any]] = []
            for raw_line in defects_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    all_rows.append(json.loads(raw_line))
                except json.JSONDecodeError:
                    continue

            if retry_from:
                exact = [r for r in all_rows if r.get("ticket_id") == retry_from or r.get("test_id") == retry_from]
                selected = exact if exact else [r for r in all_rows if r.get("status") in ("OPEN", "IN_PROGRESS")][-3:]
            else:
                selected = [r for r in all_rows if r.get("status") in ("OPEN", "IN_PROGRESS")][-3:]

            for rec in selected:
                matched_defects.append({
                    "ticket_id": rec.get("ticket_id", ""),
                    "round": rec.get("round", ""),
                    "test_id": rec.get("test_id", ""),
                    "location": rec.get("location", ""),
                    "error_msg": rec.get("error_msg", ""),
                    "reproduce_cmd": rec.get("reproduce_cmd", ""),
                    "snippet": str(rec.get("snippet", ""))[:1500],
                })

        diff_ref = retry_from if (retry_from and not retry_from.startswith("DEF-")) else "HEAD~1"
        diff_res = run_git(self.paths.root, ["diff", f"{diff_ref}...HEAD"], check=False)
        delta_diff = diff_res.stdout[:2500] if diff_res.returncode == 0 else ""

        return {
            "retry_from": retry_from or "LAST_ATTEMPT",
            "defect_snippets": matched_defects,
            "last_rollback_postmortem": state.get("last_rollback_postmortem"),
            "previous_handover_summary": prev_out.get("handover_summary", ""),
            "previous_blockers": prev_out.get("blockers_or_questions", []),
            "delta_git_diff": delta_diff,
        }

    def prepare_task_dispatch(
        self,
        task_id: str,
        soft_compacted_slice: dict[str, Any] | None = None,
        retry: bool = False,
        retry_from: str | None = None,
        use_cache: bool = True,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        為單一任務建立 Git Worktree（若為 W3_CODER）、查詢 C3 任務快取（W1_RESEARCHER / cacheable）、
        檢查全階段前置恢復點、由 0-Token 快取提取 `spec_slice`、組裝 C1 對齊提示詞，並執行預算與全局 Token 熔斷檢核。
        """
        dag = read_json(self.paths.task_dag_file, default={"tasks": []})
        task = next((t for t in dag.get("tasks", []) if t["task_id"] == task_id), None)
        if not task:
            return RouterExitCode.ENV_OR_TOOL_ERROR, {"error": f"找不到任務 ID: {task_id}"}

        exec_mode = self._resolve_execution_mode()
        full_auto_cfg = self.load_full_auto_config()
        state = read_json(self.paths.stage_state_file, default={}) or {}
        current_stage = str(dag.get("current_stage", state.get("current_stage", "STAGE_1"))).upper()
        task_stage = str(task.get("stage") or current_stage).upper()

        if exec_mode == "FULL_AUTO":
            missing_cps = self._missing_stage_checkpoints(task_stage, task)
            if missing_cps:
                return RouterExitCode.CHECKPOINT_REQUIRED, {
                    "task_id": task_id,
                    "stage": task_stage,
                    "required_checkpoint": missing_cps[0],
                    "missing_checkpoints": missing_cps,
                    "message": self._checkpoint_block_message(missing_cps, task_stage, task_id=task_id),
                }

        worker_role = task.get("worker_role", "W3_CODER")
        isolation = task.get("isolation", {})
        is_retry = bool(retry or retry_from)
        is_cacheable = bool(worker_role == "W1_RESEARCHER" or task.get("cacheable", False))

        spec_slice = soft_compacted_slice or self.cache.get_task_spec_slice(task.get("spec_refs", {}))
        memo_key = self.cache.compute_task_memo_key(
            worker_role=worker_role,
            objective=task.get("title", ""),
            spec_slice=spec_slice,
        )

        # C3 任務快取命中（Clean-Room Bypass：W4_REVIEWER_TESTER 強制不跳過）
        if (
            use_cache
            and not is_retry
            and soft_compacted_slice is None
            and is_cacheable
            and worker_role != "W4_REVIEWER_TESTER"
        ):
            memo_entry = self.cache.lookup_task_memo(memo_key)
            if memo_entry:
                cached_out = {
                    "task_id": task_id,
                    "worker_role": worker_role,
                    "status": "SUCCESS",
                    "cache_hit": True,
                    "memo_key": memo_key,
                    "modified_files": memo_entry.get("modified_files", []),
                    "handover_summary": memo_entry.get("handover_summary", ""),
                    "blockers_or_questions": [],
                }
                write_json(self.paths.payloads_dir / f"{task_id}_out.json", cached_out)
                state.setdefault("task_states", {})[task_id] = "COMPLETED"
                state["updated_at"] = utc_now_iso()
                write_json(self.paths.stage_state_file, state)
                return RouterExitCode.OK, {
                    "task_id": task_id,
                    "worker_role": worker_role,
                    "status": "CACHE_HIT_REUSED",
                    "cache_layer": "C3_TASK_MEMO",
                    "memo_key": memo_key,
                    "tokens_saved": True,
                    "handover_summary": memo_entry.get("handover_summary", ""),
                }

        prev_attempt = int(state.get("task_attempts", {}).get(task_id, 0))
        attempt = max(2, prev_attempt + 1) if is_retry else (prev_attempt + 1 if prev_attempt > 0 else 1)

        wt_path_str = "."
        branch_name = "HEAD"

        # 階段 2/3B W3_CODER 強制建立獨立 Git Worktree
        if worker_role == "W3_CODER" or isolation.get("mode") == "GIT_WORKTREE":
            wt_path, branch_name = self.worktrees.create_worktree(task_id)
            wt_path_str = wt_path.relative_to(self.paths.root).as_posix()

        role_forbidden = self.worktrees.default_forbidden_for_role(worker_role)
        rec_model = resolve_worker_model(worker_role, task.get("model_tier"))
        payload_in: dict[str, Any] = {
            "task_id": task_id,
            "attempt": attempt,
            "recommended_model": rec_model,
            "dispatch_mode": "DELTA_RETRY" if is_retry else "STANDARD",
            "worker_role": worker_role,
            "cacheable": is_cacheable,
            "worktree_path": wt_path_str,
            "branch_name": branch_name,
            "objective": task.get("title", ""),
            "scope_boundary": {
                "allowed_paths": isolation.get("allowed_paths", []),
                "forbidden_paths": sorted(
                    set(isolation.get("forbidden_paths", [])) | set(role_forbidden)
                ),
            },
            "spec_slice": spec_slice,
            "required_self_check_cmd": task.get("verification_cmd", ""),
        }
        if is_retry:
            payload_in["delta_retry_context"] = self._build_delta_retry_context(task_id, retry_from)
        elif exec_mode == "FULL_AUTO" and state.get("last_rollback_postmortem"):
            payload_in["last_rollback_postmortem"] = state["last_rollback_postmortem"]

        c1_bundle = self.cache.build_c1_aligned_prompt(
            worker_role,
            payload_in,
            execution_mode=exec_mode,
        )
        est_tokens = c1_bundle["estimated_input_tokens"]
        spec_slice_tokens = c1_bundle["spec_slice_tokens"]

        # 鐵律 5：雙階軟性壓縮與熔斷機制 (8,000 輸入 / 800 spec_slice 上限)
        if est_tokens > TOKEN_BUDGET_TASK_INPUT_MAX:
            if soft_compacted_slice is None:
                return RouterExitCode.SOFT_COMPACTION_NEEDED, {
                    "task_id": task_id,
                    "reason": "INPUT_TOKEN_BUDGET_EXCEEDED",
                    "estimated_tokens": est_tokens,
                    "budget_max": TOKEN_BUDGET_TASK_INPUT_MAX,
                    "action": "請輕量 Router Agent 壓縮 spec_slice 與上游摘要後重新呼叫 dispatch。",
                }
            return RouterExitCode.ESCALATE_TO_BRAIN, {
                "task_id": task_id,
                "reason": "INPUT_EXCEEDS_BUDGET_AFTER_SOFT_COMPACTION",
                "estimated_tokens": est_tokens,
                "budget_max": TOKEN_BUDGET_TASK_INPUT_MAX,
                "action": "軟性壓縮後仍超過 8,000 tokens，請 L1 Brain 將該任務拆分為更小的 DAG 子節點。",
            }

        if spec_slice_tokens > TOKEN_BUDGET_SPEC_SLICE_MAX:
            if soft_compacted_slice is None:
                return RouterExitCode.SOFT_COMPACTION_NEEDED, {
                    "task_id": task_id,
                    "reason": "SPEC_SLICE_TOKEN_BUDGET_EXCEEDED",
                    "spec_slice_tokens": spec_slice_tokens,
                    "budget_max": TOKEN_BUDGET_SPEC_SLICE_MAX,
                    "action": "單任務 spec_slice 超過 800 tokens，請先軟性壓縮規格條文。",
                }
            return RouterExitCode.ESCALATE_TO_BRAIN, {
                "task_id": task_id,
                "reason": "SPEC_SLICE_EXCEEDS_BUDGET_AFTER_SOFT_COMPACTION",
                "spec_slice_tokens": spec_slice_tokens,
                "budget_max": TOKEN_BUDGET_SPEC_SLICE_MAX,
                "action": "軟性壓縮後 spec_slice 仍超過 800 tokens，請 L1 Brain 拆細任務。",
            }

        # Full Auto 全局累計派發估算 Token 與 Worker 派發次數熔斷檢核
        if exec_mode == "FULL_AUTO":
            halt_code, halt_info = self._consume_full_auto_budget(
                state=state,
                full_auto_cfg=full_auto_cfg,
                add_tokens=est_tokens,
                dispatch_kind="task",
                trigger_detail=f"Attempted dispatch {task_id} (attempt {attempt}, +{est_tokens} tokens)",
            )
            if halt_code != RouterExitCode.OK and halt_info is not None:
                return halt_code, halt_info

        state.setdefault("task_attempts", {})[task_id] = attempt
        state["updated_at"] = utc_now_iso()
        write_json(self.paths.stage_state_file, state)

        in_file = self.paths.payloads_dir / f"{task_id}_in.json"
        write_json(in_file, {**payload_in, "c1_prompt_metadata": {
            "c1_prefix_cache_key": c1_bundle["c1_prefix_cache_key"],
            "execution_mode": exec_mode,
            "estimated_input_tokens": est_tokens,
            "repo_map_tokens": c1_bundle["repo_map_tokens"],
            "spec_slice_tokens": spec_slice_tokens,
            "memo_key": memo_key,
        }})
        return RouterExitCode.WORKER_DISPATCH_READY, {
            "task_id": task_id,
            "attempt": attempt,
            "dispatch_mode": payload_in["dispatch_mode"],
            "worker_role": worker_role,
            "recommended_model": rec_model,
            "worktree_path": wt_path_str,
            "payload_in_file": in_file.relative_to(self.paths.root).as_posix(),
            "c1_prefix_cache_key": c1_bundle["c1_prefix_cache_key"],
            "estimated_input_tokens": est_tokens,
            "repo_map_tokens": c1_bundle["repo_map_tokens"],
            "spec_slice_tokens": spec_slice_tokens,
            "full_auto_usage": state.get("full_auto_usage"),
        }

    def _resolve_review_diff_base(
        self,
        stage_norm: str,
        base_ref: str | None,
        review_req: dict[str, Any],
    ) -> tuple[str | None, str, bool]:
        """解析審查增量 diff 之基準 Ref（支援 CP-1 / review_request.json / CP-2 / HEAD~1 / 單提交空樹回退）。"""
        empty_tree_sha = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

        def is_valid_ref(ref_str: str) -> bool:
            return bool(ref_str) and run_git(
                self.paths.root, ["rev-parse", "--verify", ref_str], check=False
            ).returncode == 0

        if base_ref:
            cp_ref = self.checkpoints.resolve_checkpoint_ref(base_ref)
            if cp_ref:
                return cp_ref, f"explicit_checkpoint:{base_ref}", True
            if is_valid_ref(base_ref):
                return base_ref, f"explicit_ref:{base_ref}", True
            return None, f"INVALID_BASE_REF:{base_ref}", False

        if not is_valid_ref("HEAD"):
            return None, "NO_COMMITS", True

        if stage_norm == "2":
            cp1_ref = self.checkpoints.resolve_checkpoint_ref("CP-1")
            if cp1_ref:
                return cp1_ref, "CP-1", True
        elif stage_norm == "3B":
            for key_name in ("approved_git_sha", "recommended_base_ref"):
                cand = str(review_req.get(key_name) or "").strip()
                if is_valid_ref(cand):
                    return cand, f"review_request.{key_name}", True
            manifest = read_json(self.paths.cache_manifest_file, default={}) or {}
            baseline_sha = str(
                manifest.get("review_baseline", {}).get("last_approved_commit_sha") or ""
            ).strip()
            if is_valid_ref(baseline_sha):
                return baseline_sha, "cache_manifest.review_baseline", True
            cp2_ref = self.checkpoints.resolve_checkpoint_ref("CP-2")
            if cp2_ref:
                return cp2_ref, "CP-2", True

        if is_valid_ref("HEAD~1"):
            return "HEAD~1", "HEAD~1", True
        return empty_tree_sha, "INITIAL_EMPTY_TREE", True

    def _collect_incremental_file_diffs(
        self,
        resolved_base_ref: str | None,
        files_filter: list[str] | None,
        repo_map_files: dict[str, Any],
        diff_context_lines: int = DEFAULT_REVIEW_DIFF_CONTEXT,
        include_generated: bool = False,
    ) -> dict[str, Any]:
        """擷取 `<base_ref>..HEAD` 受影響檔案之逐檔 Git Diff 與 `repo_symbol_map` 符號資訊。"""
        ctx_lines = max(0, int(diff_context_lines))
        if not resolved_base_ref:
            return {
                "changed_files": [],
                "omitted_changed_files": [],
                "omitted_generated_files": [],
                "requested_files_without_diff": list(files_filter or []),
                "diff_context_lines": ctx_lines,
                "file_diffs": [],
                "total_diff_tokens": 0,
            }

        names_res = run_git(
            self.paths.root,
            ["diff", "--name-only", f"{resolved_base_ref}..HEAD"],
            check=False,
        )
        all_changed = [line.strip() for line in names_res.stdout.splitlines() if line.strip()]

        norm_filters = [f.strip().rstrip("/") for f in (files_filter or []) if f.strip()]
        omitted_generated: list[str] = []
        if norm_filters:
            selected_files = [
                chg for chg in all_changed
                if any(chg == rf or chg.startswith(rf + "/") for rf in norm_filters)
            ]
            selected_set = set(selected_files)
            omitted_files = [chg for chg in all_changed if chg not in selected_set]
            matched_filters = {
                rf for rf in norm_filters
                if any(chg == rf or chg.startswith(rf + "/") for chg in all_changed)
            }
            missing_filters = [rf for rf in norm_filters if rf not in matched_filters]
        else:
            if include_generated:
                selected_files = all_changed
            else:
                selected_files = []
                for chg in all_changed:
                    if _is_excluded_generated_file(chg):
                        omitted_generated.append(chg)
                    else:
                        selected_files.append(chg)
            omitted_files = []
            missing_filters = []

        file_diffs: list[dict[str, Any]] = []
        total_diff_tokens = 0
        for fpath in selected_files:
            diff_res = run_git(
                self.paths.root,
                ["diff", "--no-color", f"-U{ctx_lines}", f"{resolved_base_ref}..HEAD", "--", fpath],
                check=False,
            )
            patch = diff_res.stdout
            diff_tokens = estimate_tokens(patch)
            total_diff_tokens += diff_tokens
            raw_syms = repo_map_files.get(fpath, {}).get("symbols", [])
            compact_syms = [
                f"{s.get('kind', '')} {s.get('name', '')}: {s.get('signature', '')} L{s.get('lines', [])}"
                for s in raw_syms[:20]
            ]
            file_diffs.append({
                "path": fpath,
                "diff_tokens": diff_tokens,
                "symbols": compact_syms,
                "patch": patch,
            })

        return {
            "changed_files": selected_files,
            "omitted_changed_files": omitted_files,
            "omitted_generated_files": omitted_generated,
            "requested_files_without_diff": missing_filters,
            "diff_context_lines": ctx_lines,
            "file_diffs": file_diffs,
            "total_diff_tokens": total_diff_tokens,
        }

    @staticmethod
    def _build_review_batch_suggestions(
        stage_norm: str,
        file_diffs: list[dict[str, Any]],
        selected_ids: list[str],
        spec_slice: dict[str, dict[str, str]],
        total_est_tokens: int,
        total_diff_tokens: int,
        spec_slice_tokens: int,
        base_ref: str | None,
        files_filter: list[str] | None,
        ids_filter: list[str] | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """當審查切片包超過 8,000 tokens 時，產生確定性的檔案級與條文級分批建議清單。"""
        base_flag = f" --base-ref {base_ref}" if base_ref else ""
        ids_flag = f" --ids {','.join(ids_filter)}" if ids_filter else ""
        files_flag = f" --files {','.join(files_filter)}" if files_filter else ""

        non_diff_overhead = max(0, total_est_tokens - total_diff_tokens)
        per_batch_diff_budget = max(2500, TOKEN_BUDGET_TASK_INPUT_MAX - non_diff_overhead - 500)

        file_stats = [
            {
                "path": entry["path"],
                "diff_tokens": entry["diff_tokens"],
                "oversized_single_file": entry["diff_tokens"] > per_batch_diff_budget,
            }
            for entry in file_diffs
        ]

        suggested_file_batches: list[dict[str, Any]] = []
        if file_diffs:
            cur_paths: list[str] = []
            cur_tokens = 0
            for entry in file_diffs:
                tok = int(entry["diff_tokens"])
                if cur_paths and cur_tokens + tok > per_batch_diff_budget:
                    batch_files_str = ",".join(cur_paths)
                    suggested_file_batches.append({
                        "batch_index": len(suggested_file_batches) + 1,
                        "files": cur_paths,
                        "estimated_diff_tokens": cur_tokens,
                        "oversized_single_file": any(t["diff_tokens"] > per_batch_diff_budget for t in file_diffs if t["path"] in cur_paths),
                        "suggested_cmd": (
                            f"python3 tools/router.py prepare-review --stage {stage_norm}"
                            f"{base_flag}{ids_flag} --files {batch_files_str}"
                        ),
                    })
                    cur_paths = [entry["path"]]
                    cur_tokens = tok
                else:
                    cur_paths.append(entry["path"])
                    cur_tokens += tok
            if cur_paths:
                batch_files_str = ",".join(cur_paths)
                suggested_file_batches.append({
                    "batch_index": len(suggested_file_batches) + 1,
                    "files": cur_paths,
                    "estimated_diff_tokens": cur_tokens,
                    "oversized_single_file": any(t["diff_tokens"] > per_batch_diff_budget for t in file_diffs if t["path"] in cur_paths),
                    "suggested_cmd": (
                        f"python3 tools/router.py prepare-review --stage {stage_norm}"
                        f"{base_flag}{ids_flag} --files {batch_files_str}"
                    ),
                })

        id_text_map: dict[str, str] = {}
        for bucket in spec_slice.values():
            if isinstance(bucket, dict):
                for k, v in bucket.items():
                    id_text_map[k] = str(v)

        non_spec_overhead = max(0, total_est_tokens - spec_slice_tokens)
        per_batch_spec_budget = max(1500, TOKEN_BUDGET_TASK_INPUT_MAX - non_spec_overhead - 500)
        suggested_id_batches: list[dict[str, Any]] = []
        if selected_ids and (spec_slice_tokens > per_batch_spec_budget or not file_diffs):
            cur_ids: list[str] = []
            cur_spec_tokens = 0
            for item_id in selected_ids:
                itok = estimate_tokens(f"{item_id}: {id_text_map.get(item_id, '')}")
                if cur_ids and cur_spec_tokens + itok > per_batch_spec_budget:
                    ids_str = ",".join(cur_ids)
                    suggested_id_batches.append({
                        "batch_index": len(suggested_id_batches) + 1,
                        "ids": cur_ids,
                        "estimated_spec_tokens": cur_spec_tokens,
                        "suggested_cmd": (
                            f"python3 tools/router.py prepare-review --stage {stage_norm}"
                            f"{base_flag}{files_flag} --ids {ids_str}"
                        ),
                    })
                    cur_ids = [item_id]
                    cur_spec_tokens = itok
                else:
                    cur_ids.append(item_id)
                    cur_spec_tokens += itok
            if cur_ids:
                ids_str = ",".join(cur_ids)
                suggested_id_batches.append({
                    "batch_index": len(suggested_id_batches) + 1,
                    "ids": cur_ids,
                    "estimated_spec_tokens": cur_spec_tokens,
                    "suggested_cmd": (
                        f"python3 tools/router.py prepare-review --stage {stage_norm}"
                        f"{base_flag}{files_flag} --ids {ids_str}"
                    ),
                })

        return file_stats, suggested_file_batches, suggested_id_batches

    def prepare_review(
        self,
        stage: str,
        base_ref: str | None = None,
        ids: list[str] | str | None = None,
        files: list[str] | str | None = None,
        review_id: str | None = None,
        diff_context_lines: int = DEFAULT_REVIEW_DIFF_CONTEXT,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        確定性 W4 審查切片包派發器 (`prepare-review --stage {1,2,3B}`):
        - 強制保留 100% Clean-Room Bypass（絕不被 C3 `task_memo` 快取略過）。
        - 依階段組裝 C1 對齊前綴 (`W4_REVIEWER_TESTER` + <=1,500 tokens `Block 2 repo_symbol_map`)
          與最小化 `Block 3` 審查切片，寫入 `.scratch/payloads/{review_id}_review_in.json`：
          * Stage 1: 僅抽 `--ids` 指定之 FR/AC/EC/NFR 切片與追溯 ID 對照，不注入完整 `01_spec.md`。
          * Stage 2: 注入 AC/EC/NFR 審核切片 + `git diff <base_ref>..HEAD`（自動解析 `CP-1` -> `HEAD~1` -> 空樹）。
          * Stage 3B: 注入與 `.scratch/review/review_request.json` 對齊之 `src_digest`/`approved_git_sha`
            增量 `git diff` 與相關 AC/EC 切片。
        - 若審查切片或 diff 超過 `TOKEN_BUDGET_TASK_INPUT_MAX (8,000)`，回傳 `SOFT_COMPACTION_NEEDED (12)`
          並提供清楚檔案級 (`--files`) / 條文級 (`--ids`) 分批建議，不默默塞爆上下文。
        - 在 `FULL_AUTO` 模式下計入 `stage_state.json["full_auto_usage"]`，觸頂觸發 `Exit 35`。
        """
        stage_norm = str(stage or "").strip().upper()
        if stage_norm not in ("1", "2", "3B"):
            return RouterExitCode.ENV_OR_TOOL_ERROR, {
                "error": f"不支援的審查階段: {stage}（僅接受 1, 2, 3B）"
            }

        def parse_csv_arg(val: list[str] | str | None) -> list[str] | None:
            if val is None:
                return None
            raw_list = val if isinstance(val, list) else [val]
            parsed: list[str] = []
            for item in raw_list:
                for part in str(item).split(","):
                    cleaned = part.strip()
                    if cleaned:
                        parsed.append(cleaned)
            return parsed or None

        ids_list = parse_csv_arg(ids)
        files_list = parse_csv_arg(files)

        if review_id and review_id.strip():
            rev_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", review_id.strip())
        elif ids_list or files_list:
            sig_src = json.dumps(
                {"stage": stage_norm, "base_ref": base_ref, "ids": ids_list, "files": files_list},
                sort_keys=True,
            )
            short_h = hashlib.sha256(sig_src.encode("utf-8")).hexdigest()[:6]
            rev_id = f"REV-STAGE{stage_norm}-{short_h}"
        else:
            rev_id = f"REV-STAGE{stage_norm}"

        self.paths.ensure_dirs()
        exec_mode = self._resolve_execution_mode()
        full_auto_cfg = self.load_full_auto_config()
        state = read_json(self.paths.stage_state_file, default={}) or {}

        default_cats_map: dict[str, tuple[str, ...]] = {
            "1": ("FR", "AC", "EC", "NFR"),
            "2": ("AC", "EC", "NFR"),
            "3B": ("AC", "EC"),
        }
        review_req: dict[str, Any] = {}
        diff_bundle: dict[str, Any] = {
            "changed_files": [],
            "omitted_changed_files": [],
            "omitted_generated_files": [],
            "requested_files_without_diff": [],
            "diff_context_lines": max(0, int(diff_context_lines)),
            "file_diffs": [],
            "total_diff_tokens": 0,
        }
        resolved_base_ref: str | None = None
        resolved_from: str = "NONE"

        if stage_norm in ("2", "3B"):
            raw_req = read_json(self.paths.review_request_file, default={})
            if isinstance(raw_req, dict):
                review_req = raw_req
            resolved_base_ref, resolved_from, ref_ok = self._resolve_review_diff_base(
                stage_norm=stage_norm,
                base_ref=base_ref,
                review_req=review_req,
            )
            if not ref_ok:
                return RouterExitCode.ENV_OR_TOOL_ERROR, {
                    "review_id": rev_id,
                    "stage": stage_norm,
                    "error": f"無法解析指定的 --base-ref: {base_ref}",
                }
            if (
                stage_norm == "3B"
                and base_ref is None
                and files_list is None
                and not str(review_req.get("approved_git_sha") or "").strip()
                and not str(review_req.get("recommended_base_ref") or "").strip()
            ):
                cp2_ref = self.checkpoints.resolve_checkpoint_ref("CP-2")
                if cp2_ref:
                    cp2_names_res = run_git(
                        self.paths.root,
                        ["diff", "--name-only", f"{cp2_ref}..HEAD"],
                        check=False,
                    )
                    cp2_changed = [
                        line.strip() for line in cp2_names_res.stdout.splitlines() if line.strip()
                    ]
                    if cp2_changed and not any(
                        p.replace("\\", "/").removeprefix("./").startswith("src/") for p in cp2_changed
                    ):
                        resolved_base_ref = cp2_ref
                        resolved_from = "CP-2:tests_only_incremental"
            repo_map = read_json(self.paths.repo_symbol_map_file, default={"files": {}}) or {}
            diff_bundle = self._collect_incremental_file_diffs(
                resolved_base_ref=resolved_base_ref,
                files_filter=files_list,
                repo_map_files=repo_map.get("files", {}),
                diff_context_lines=diff_context_lines,
            )

        # Stage 3B 未指定 --ids 時，優先對應變更檔案所屬 DAG 任務之 AC/EC；無對應則退回全部 indexed AC/EC
        effective_ids = ids_list
        if stage_norm == "3B" and not effective_ids and diff_bundle["changed_files"]:
            dag = read_json(self.paths.task_dag_file, default={"tasks": []}) or {}
            relevant_ids: list[str] = []
            seen_rel: set[str] = set()
            for task in dag.get("tasks", []):
                allowed = task.get("isolation", {}).get("allowed_paths", []) or []
                if allowed and any(
                    chg == al or chg.startswith(al.rstrip("/") + "/")
                    for chg in diff_bundle["changed_files"]
                    for al in allowed
                ):
                    refs = task.get("spec_refs", {}) or {}
                    for rk in ("ac_ids", "ec_ids"):
                        for rid in refs.get(rk, []) or []:
                            n_id = str(rid).strip().upper()
                            if n_id and n_id not in seen_rel:
                                seen_rel.add(n_id)
                                relevant_ids.append(n_id)
            if relevant_ids:
                effective_ids = relevant_ids

        slice_info = self.cache.get_review_spec_slices(
            ids=effective_ids,
            default_categories=default_cats_map[stage_norm],
        )

        allowed_paths_by_stage = {
            "1": [".scratch/review/"],
            "2": ["docs/02_auto_review.md", "docs/02_human_review.md", ".scratch/review/"],
            "3B": [".scratch/review/"],
        }
        instructions_by_stage = {
            "1": (
                "執行 Stage 1 R3 獨立冷讀審查：僅核對 spec_slice 與 traceability_index，"
                "嚴禁讀取完整 01_spec.md 或 01_plan.md 原文。"
            ),
            "2": (
                "執行 Stage 2 Gate 2 規範與實作對齊審查：逐項核對 AC/EC/NFR 與 incremental_diff "
                "及 affected_symbols，禁止盲讀超大整檔，完成後輸出 docs/02_auto_review.md 或審查結論。"
            ),
            "3B": (
                "執行 Stage 3B R3 獨立對抗式 Code Review：僅核對增量 git_diff 與相關 AC/EC，"
                "並將 review_request_alignment 中的 approved_git_sha 與 src_digest 原樣寫入 "
                ".scratch/review/review_result.json。"
            ),
        }

        rec_model = resolve_worker_model("W4_REVIEWER_TESTER")
        payload_in: dict[str, Any] = {
            "review_id": rev_id,
            "task_id": rev_id,
            "review_stage": stage_norm,
            "worker_role": "W4_REVIEWER_TESTER",
            "recommended_model": rec_model,
            "clean_room_bypass": True,
            "cacheable": False,
            "scope_boundary": {
                "allowed_paths": allowed_paths_by_stage[stage_norm],
                "forbidden_paths": list(DEFAULT_FORBIDDEN_FOR_REVIEWER),
            },
            "spec_slice": slice_info["spec_slice"],
            "traceability_index": {
                "selected_ids": slice_info["selected_ids"],
                "missing_ids": slice_info["missing_ids"],
                "available_ids": slice_info["available_ids"],
                "id_to_tasks": slice_info["traceability_id_to_tasks"],
            },
            "review_instructions": instructions_by_stage[stage_norm],
        }

        if stage_norm == "1":
            dag = read_json(self.paths.task_dag_file, default={"tasks": []}) or {}
            payload_in["dag_traceability"] = [
                {
                    "task_id": t.get("task_id", ""),
                    "stage": t.get("stage", ""),
                    "worker_role": t.get("worker_role", ""),
                    "depends_on": t.get("depends_on", []),
                    "spec_refs": t.get("spec_refs", {}),
                }
                for t in dag.get("tasks", [])
            ]
        else:
            head_sha_res = run_git(self.paths.root, ["rev-parse", "HEAD"], check=False)
            head_sha = head_sha_res.stdout.strip() if head_sha_res.returncode == 0 else "UNINITIALIZED"
            payload_in["incremental_diff"] = {
                "base_ref": resolved_base_ref or "NONE",
                "base_resolved_from": resolved_from,
                "head_sha": head_sha,
                "changed_files": diff_bundle["changed_files"],
                "omitted_changed_files": diff_bundle["omitted_changed_files"],
                "omitted_generated_files": diff_bundle.get("omitted_generated_files", []),
                "requested_files_without_diff": diff_bundle["requested_files_without_diff"],
                "diff_context_lines": diff_bundle.get("diff_context_lines", max(0, int(diff_context_lines))),
                "total_diff_tokens": diff_bundle["total_diff_tokens"],
                "file_diffs": diff_bundle["file_diffs"],
            }
            if stage_norm == "3B":
                payload_in["review_request_alignment"] = {
                    "review_request_present": self.paths.review_request_file.is_file(),
                    "approved_git_sha": review_req.get("approved_git_sha") or (
                        resolved_base_ref if resolved_from != "INITIAL_EMPTY_TREE" else None
                    ),
                    "src_digest": review_req.get("src_digest"),
                    "head_sha": review_req.get("head_sha") or head_sha,
                    "block_on": review_req.get("block_on", ["Critical", "Important"]),
                    "output_contract": ".scratch/review/review_result.json",
                }

        c1_bundle = self.cache.build_c1_aligned_prompt(
            "W4_REVIEWER_TESTER",
            payload_in,
            execution_mode=exec_mode,
        )
        est_tokens = c1_bundle["estimated_input_tokens"]
        spec_slice_tokens = c1_bundle["spec_slice_tokens"]
        total_diff_tokens = diff_bundle["total_diff_tokens"]

        if est_tokens > TOKEN_BUDGET_TASK_INPUT_MAX:
            file_stats, file_batches, id_batches = self._build_review_batch_suggestions(
                stage_norm=stage_norm,
                file_diffs=diff_bundle["file_diffs"],
                selected_ids=slice_info["selected_ids"],
                spec_slice=slice_info["spec_slice"],
                total_est_tokens=est_tokens,
                total_diff_tokens=total_diff_tokens,
                spec_slice_tokens=spec_slice_tokens,
                base_ref=base_ref,
                files_filter=files_list,
                ids_filter=ids_list,
            )
            return RouterExitCode.SOFT_COMPACTION_NEEDED, {
                "review_id": rev_id,
                "stage": stage_norm,
                "clean_room_bypass": True,
                "reason": "REVIEW_INPUT_TOKEN_BUDGET_EXCEEDED",
                "estimated_tokens": est_tokens,
                "budget_max": TOKEN_BUDGET_TASK_INPUT_MAX,
                "diff_tokens": total_diff_tokens,
                "spec_slice_tokens": spec_slice_tokens,
                "file_stats": file_stats,
                "suggested_file_batches": file_batches,
                "suggested_id_batches": id_batches,
                "action": (
                    "審查切片或增量 Diff 超過 8,000 tokens 上限，請依 suggested_file_batches "
                    "或 suggested_id_batches 使用 --files / --ids 分批重新呼叫 prepare-review。"
                ),
            }

        if exec_mode == "FULL_AUTO":
            halt_code, halt_info = self._consume_full_auto_budget(
                state=state,
                full_auto_cfg=full_auto_cfg,
                add_tokens=est_tokens,
                dispatch_kind="review",
                trigger_detail=f"Attempted prepare-review {rev_id} (stage {stage_norm}, +{est_tokens} tokens)",
            )
            if halt_code != RouterExitCode.OK and halt_info is not None:
                return halt_code, halt_info
            state["updated_at"] = utc_now_iso()
            write_json(self.paths.stage_state_file, state)

        out_review_in = self.paths.payloads_dir / f"{rev_id}_review_in.json"
        write_json(out_review_in, {
            **payload_in,
            "c1_prompt_metadata": {
                "c1_prefix_cache_key": c1_bundle["c1_prefix_cache_key"],
                "execution_mode": exec_mode,
                "estimated_input_tokens": est_tokens,
                "repo_map_tokens": c1_bundle["repo_map_tokens"],
                "spec_slice_tokens": spec_slice_tokens,
                "diff_tokens": total_diff_tokens,
                "clean_room_bypass": True,
                "memo_key": None,
            },
        })

        return RouterExitCode.WORKER_DISPATCH_READY, {
            "review_id": rev_id,
            "stage": stage_norm,
            "worker_role": "W4_REVIEWER_TESTER",
            "recommended_model": rec_model,
            "clean_room_bypass": True,
            "payload_in_file": out_review_in.relative_to(self.paths.root).as_posix(),
            "c1_prefix_cache_key": c1_bundle["c1_prefix_cache_key"],
            "estimated_input_tokens": est_tokens,
            "repo_map_tokens": c1_bundle["repo_map_tokens"],
            "spec_slice_tokens": spec_slice_tokens,
            "diff_tokens": total_diff_tokens,
            "diff_base_ref": resolved_base_ref,
            "diff_base_resolved_from": resolved_from,
            "changed_files": diff_bundle["changed_files"],
            "omitted_generated_files": diff_bundle.get("omitted_generated_files", []),
            "review_request_alignment": payload_in.get("review_request_alignment"),
            "full_auto_usage": state.get("full_auto_usage") if exec_mode == "FULL_AUTO" else None,
        }

    def collect_task_result(self, task_id: str, base_branch: str = "HEAD") -> tuple[RouterExitCode, dict[str, Any]]:
        """
        驗收 Worker 回傳之 `.scratch/payloads/{task_id}_out.json`：
        1. 檢查 `handover_summary` 是否超過 300 tokens（超標則觸發軟壓縮/重寫要求）。
        2. 依任務 `worker_role` 檢查 Worktree 檔案變更是否違反該角色 `forbidden_paths` 或越界。
        3. 自動合併 Worktree（遇衝突自動生成 `W3_MERGE_FIXER` 並於 FULL_AUTO 模式計入預算）。
        4. 合併成功後強制增量刷新 `docs/cache/repo_symbol_map.json`（鐵律 4），並寫入 C3 `task_memo.json`。
        """
        out_file = self.paths.payloads_dir / f"{task_id}_out.json"
        in_file = self.paths.payloads_dir / f"{task_id}_in.json"
        result = read_json(out_file)
        dispatch_in = read_json(in_file, default={}) or {}

        if not result:
            return RouterExitCode.ENV_OR_TOOL_ERROR, {"error": f"找不到回傳契約: {out_file}"}

        status = result.get("status", "FAILED")
        if status in ("BLOCKED", "FAILED"):
            return RouterExitCode.ESCALATE_TO_BRAIN, {
                "task_id": task_id,
                "worker_status": status,
                "blockers": result.get("blockers_or_questions", []),
            }

        # 檢查 handover_summary 300 tokens 預算 (第一階軟性截斷/要求重寫)
        summary = result.get("handover_summary", "")
        summary_tokens = estimate_tokens(summary)
        if summary_tokens > TOKEN_BUDGET_HANDOVER_SUMMARY_MAX:
            return RouterExitCode.SOFT_COMPACTION_NEEDED, {
                "task_id": task_id,
                "reason": "HANDOVER_SUMMARY_TOO_LONG",
                "summary_tokens": summary_tokens,
                "budget_max": TOKEN_BUDGET_HANDOVER_SUMMARY_MAX,
                "action": "請輕量 Router Agent 將 handover_summary 軟性壓縮至 ≤ 300 tokens 後重新驗收。",
            }

        branch_name = dispatch_in.get("branch_name", f"wt/{task_id}")
        scope = dispatch_in.get("scope_boundary", {})
        worker_role = dispatch_in.get("worker_role", result.get("worker_role", "W3_CODER"))
        exec_mode = self._resolve_execution_mode()

        if branch_name != "HEAD":
            ok, violations = self.worktrees.verify_scope_boundary(
                branch_name=branch_name,
                base_branch=base_branch,
                allowed_paths=scope.get("allowed_paths", []),
                forbidden_paths=scope.get("forbidden_paths", []),
                worker_role=worker_role,
            )
            if not ok:
                return RouterExitCode.BOUNDARY_VIOLATION, {
                    "task_id": task_id,
                    "worker_role": worker_role,
                    "violations": violations,
                    "action": "拒絕合併！Worker 觸碰了禁止修改路徑或越界修改檔案，退回 Worker 還原。",
                }

            merge_code, merge_info = self.worktrees.merge_worktree_or_spawn_fixer(
                task_id=task_id,
                branch_name=branch_name,
                task_spec_slice=dispatch_in.get("spec_slice", {}),
                handover_summary=summary,
            )
            if merge_code != RouterExitCode.OK:
                fixer_rel = merge_info.get("fixer_payload_file")
                if fixer_rel:
                    fixer_file = self.paths.root / fixer_rel
                    fixer_payload = read_json(fixer_file, default={}) or {}
                    fixer_c1 = self.cache.build_c1_aligned_prompt(
                        "W3_MERGE_FIXER",
                        fixer_payload,
                        execution_mode=exec_mode,
                    )
                    fixer_est = fixer_c1["estimated_input_tokens"]
                    write_json(fixer_file, {
                        **fixer_payload,
                        "c1_prompt_metadata": {
                            "c1_prefix_cache_key": fixer_c1["c1_prefix_cache_key"],
                            "execution_mode": exec_mode,
                            "estimated_input_tokens": fixer_est,
                            "repo_map_tokens": fixer_c1["repo_map_tokens"],
                            "spec_slice_tokens": fixer_c1["spec_slice_tokens"],
                            "memo_key": None,
                        },
                    })
                    merge_info["c1_prefix_cache_key"] = fixer_c1["c1_prefix_cache_key"]
                    merge_info["estimated_input_tokens"] = fixer_est

                    if exec_mode == "FULL_AUTO":
                        state = read_json(self.paths.stage_state_file, default={}) or {}
                        full_auto_cfg = self.load_full_auto_config()
                        halt_code, halt_info = self._consume_full_auto_budget(
                            state=state,
                            full_auto_cfg=full_auto_cfg,
                            add_tokens=fixer_est,
                            dispatch_kind="merge_fixer",
                            trigger_detail=(
                                f"Auto-spawn {merge_info.get('fixer_task_id', 'W3_MERGE_FIXER')} "
                                f"for {task_id} (+{fixer_est} tokens)"
                            ),
                        )
                        if halt_code != RouterExitCode.OK and halt_info is not None:
                            return halt_code, halt_info
                        state["updated_at"] = utc_now_iso()
                        write_json(self.paths.stage_state_file, state)
                        merge_info["full_auto_usage"] = state.get("full_auto_usage")
                return merge_code, merge_info

        # 鐵律 4：合併成功後立即增量刷新 AST 符號索引快取，並寫入 C3 task_memo.json
        self.cache.sync_caches(force=False)
        memo_key = dispatch_in.get("c1_prompt_metadata", {}).get("memo_key")
        if memo_key and (dispatch_in.get("cacheable", False) or worker_role == "W1_RESEARCHER"):
            self.cache.save_task_memo(memo_key, {
                "task_id": task_id,
                "worker_role": worker_role,
                "git_tree": get_git_tree_hash(self.paths.root, "HEAD"),
                "handover_summary": summary,
                "modified_files": result.get("modified_files", []),
                "cached_at": utc_now_iso(),
            })

        state = read_json(self.paths.stage_state_file, default={"task_states": {}}) or {}
        state.setdefault("task_states", {})[task_id] = "COMPLETED"
        state["updated_at"] = utc_now_iso()
        write_json(self.paths.stage_state_file, state)

        return RouterExitCode.OK, {
            "task_id": task_id,
            "status": "COMPLETED_AND_MERGED",
            "summary_tokens": summary_tokens,
        }

    def route_gate_exit_code(
        self,
        stage: str,
        exit_code: int,
        mode: str | None = None,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        階段 3B (`run_stage3b.py`) 與階段 4 (`run_stage4.py`) Exit Code (0–6) 確定性路由器。
        在 `FULL_AUTO` 模式下，Exit 5 不阻塞等待人類，改路由為自動回滾對應恢復點 (`CP-2` / `CP-3`)。
        """
        stage_upper = stage.upper()
        exec_mode = self._resolve_execution_mode(mode)
        if exit_code == 0:
            next_stage = "STAGE_4" if stage_upper == "3B" else "STAGE_5"
            cp_hint = "CP-3" if stage_upper == "3B" else "CP-4"
            return RouterExitCode.OK, {
                "execution_mode": exec_mode,
                "stage": stage_upper,
                "gate_exit_code": 0,
                "route_to": next_stage,
                "recommended_checkpoint": cp_hint,
                "action": f"階段 {stage_upper} 驗證全數通過，推進至 {next_stage}（Full Auto 建議建立恢復點 {cp_hint}）。",
            }

        if exit_code == 1:
            return RouterExitCode.WORKER_DISPATCH_READY, {
                "execution_mode": exec_mode,
                "stage": stage_upper,
                "gate_exit_code": 1,
                "route_to": "W3_CODER",
                "action": "將結構化瑕疵/弱點工單 (25~50行精華日誌) 派發給 W3_CODER 於獨立 Worktree 修復。",
            }

        if stage_upper == "3B" and exit_code == 2:
            return RouterExitCode.WORKER_DISPATCH_READY, {
                "execution_mode": exec_mode,
                "stage": "3B",
                "gate_exit_code": 2,
                "route_to": "W4_TESTER_AND_W2_ARCHITECT",
                "action": "覆蓋率或 EC 對應率不足，派發 W4_TESTER 補齊測試案例（若為死碼則由 W2 轉派 W3 移除）。",
            }

        if stage_upper == "3B" and exit_code in (3, 4):
            reason = "FLAKY_TEST_DETECTED" if exit_code == 3 else "SAME_DEFECT_3_FAILURES_RCA"
            return RouterExitCode.ESCALATE_TO_BRAIN, {
                "execution_mode": exec_mode,
                "stage": "3B",
                "gate_exit_code": exit_code,
                "route_to": "W2_ARCHITECT_RCA",
                "reason": reason,
                "action": "派發 W2_ARCHITECT 執行 systematic-debugging 判定缺陷歸屬 (測試/實作/環境/規格)。",
            }

        if exit_code == 5:
            if exec_mode == "FULL_AUTO":
                target_cp = "CP-2" if stage_upper == "3B" else "CP-3"
                action_msg = (
                    "Full Auto Mode 觸發階段 3B 重試上限：自動回滾至恢復點 CP-2（或規格缺陷回滾 CP-1）重啟修復週期。"
                    if stage_upper == "3B"
                    else "Full Auto Mode 觸發階段 4 資安重試上限：嚴禁自動新增豁免！自動回滾至 CP-3 交 L1 Brain 改採安全替代架構。"
                )
                return RouterExitCode.CHECKPOINT_REQUIRED, {
                    "execution_mode": "FULL_AUTO",
                    "stage": stage_upper,
                    "gate_exit_code": 5,
                    "route_to": f"AUTO_ROLLBACK_{target_cp}",
                    "rollback_target": target_cp,
                    "action": action_msg,
                }
            return RouterExitCode.HUMAN_GATE_BLOCKED, {
                "execution_mode": exec_mode,
                "stage": stage_upper,
                "gate_exit_code": 5,
                "route_to": "HUMAN_USER",
                "action": "觸發硬性停止條件，暫停自動調度並提請人類使用者裁決。",
            }

        return RouterExitCode.ENV_OR_TOOL_ERROR, {
            "execution_mode": exec_mode,
            "stage": stage_upper,
            "gate_exit_code": exit_code,
            "route_to": "RETRY_ONCE_THEN_W2",
            "action": "腳本或測試/掃描工具執行異常 (Exit 6)，請重跑一次；仍失敗則交 W2/人類排查環境。",
        }

    def query_symbol_map(
        self,
        file_path: str | None = None,
        symbol: str | None = None,
        limit: int = 30,
    ) -> tuple[RouterExitCode, dict[str, Any]]:
        """0-Token 查詢 `docs/cache/repo_symbol_map.json`，避免 LLM 整檔盲讀數萬 bytes 索引。"""
        if not self.paths.repo_symbol_map_file.is_file():
            return RouterExitCode.ENV_OR_TOOL_ERROR, {
                "error": "repo_symbol_map.json 不存在，請先執行 cache-sync"
            }

        data = read_json(self.paths.repo_symbol_map_file, default={}) or {}
        files_map = data.get("files", {}) if isinstance(data, dict) else {}
        file_filter = (file_path or "").strip().replace("\\", "/")
        if file_filter.startswith("./"):
            file_filter = file_filter[2:]
        sym_filter = (symbol or "").strip().lower()
        cap = max(1, int(limit))

        if not file_filter and not sym_filter:
            file_entries = [
                {"file": f, "symbol_count": len(info.get("symbols", []))}
                for f, info in sorted(files_map.items())
            ]
            return RouterExitCode.OK, {
                "mode": "file_index",
                "total_files": len(file_entries),
                "truncated": len(file_entries) > cap,
                "files": file_entries[:cap],
            }

        matches: list[dict[str, Any]] = []
        for f, info in sorted(files_map.items()):
            if file_filter and not (f == file_filter or file_filter in f):
                continue
            for s in info.get("symbols", []):
                name = str(s.get("name", ""))
                sig = str(s.get("signature", ""))
                if sym_filter and (sym_filter not in name.lower() and sym_filter not in sig.lower()):
                    continue
                matches.append({
                    "file": f,
                    "kind": s.get("kind", ""),
                    "name": name,
                    "signature": sig,
                    "lines": s.get("lines", []),
                })

        return RouterExitCode.OK, {
            "mode": "symbol_search",
            "total_matches": len(matches),
            "truncated": len(matches) > cap,
            "matches": matches[:cap],
        }

    def compile_stage_digest(self, stage_id: str) -> tuple[RouterExitCode, dict[str, Any]]:
        """
        C4 Warm Cache：將該階段增量已完成任務之 `handover_summary` 彙整為
        `docs/cache/stage{N}_digest.json`（納入 Git 版控，嚴格控制在 ≤ 1,000 tokens，避免跨階段重複複製）。
        """
        norm_stage = str(stage_id or "").strip().upper()
        digest_file = self.paths.shared_cache_dir / f"{stage_id.lower()}_digest.json"

        task_stage_map: dict[str, str] = {}
        dag = read_json(self.paths.task_dag_file, default={}) or {}
        if isinstance(dag, dict):
            for task in dag.get("tasks", []) or []:
                if isinstance(task, dict) and task.get("task_id"):
                    task_stage_map[str(task["task_id"])] = str(task.get("stage") or "").strip().upper()

        prior_task_ids: set[str] = set()
        for existing_digest in sorted(self.paths.shared_cache_dir.glob("stage*_digest.json")):
            if existing_digest.resolve() == digest_file.resolve():
                continue
            prev_data = read_json(existing_digest, default={}) or {}
            if isinstance(prev_data, dict):
                for item in prev_data.get("completed_tasks", []) or []:
                    if isinstance(item, dict) and item.get("task_id"):
                        prior_task_ids.add(str(item["task_id"]))

        summaries: list[dict[str, Any]] = []
        for out_file in sorted(self.paths.payloads_dir.glob("*_out.json")):
            data = read_json(out_file, default={})
            if data.get("status") != "SUCCESS":
                continue
            tid = str(data.get("task_id", out_file.stem))
            mapped_stage = task_stage_map.get(tid, "")
            if mapped_stage:
                if mapped_stage != norm_stage:
                    continue
            elif tid in prior_task_ids:
                continue
            summaries.append({
                "task_id": tid,
                "summary": data.get("handover_summary", ""),
                "modified_files": data.get("modified_files", []),
            })

        digest = {
            "stage_id": stage_id,
            "compiled_at": utc_now_iso(),
            "dev_head_tree": get_git_tree_hash(self.paths.root, "HEAD"),
            "delta_only": True,
            "completed_tasks": summaries,
        }
        digest_text = json.dumps(digest, ensure_ascii=False)
        digest_tokens = estimate_tokens(digest_text)

        if digest_tokens > TOKEN_BUDGET_STAGE_DIGEST_MAX:
            return RouterExitCode.SOFT_COMPACTION_NEEDED, {
                "stage_id": stage_id,
                "digest_tokens": digest_tokens,
                "budget_max": TOKEN_BUDGET_STAGE_DIGEST_MAX,
                "action": "階段摘要超過 1,000 tokens，請輕量 Router Agent 先合併壓縮各任務摘要。",
            }

        write_json(digest_file, digest)
        return RouterExitCode.OK, {
            "stage_id": stage_id,
            "digest_file": digest_file.relative_to(self.paths.root).as_posix(),
            "digest_tokens": digest_tokens,
        }


# ============================================================================
# 6. CLI 介面定義
# ============================================================================

_COMPACT_OUT_KEEP_KEYS = (
    "status",
    "error",
    "action",
    "route_to",
    "stage",
    "stage_id",
    "task_id",
    "review_id",
    "payload_in_file",
    "fixer_payload_file",
    "digest_file",
    "worktree_path",
    "estimated_input_tokens",
    "diff_tokens",
    "digest_tokens",
    "changed_files",
    "omitted_generated_files",
    "ready_count",
    "suggested_file_batches",
    "suggested_id_batches",
    "archived_stale_files",
    "recommended_model",
    "roadmap_slice_cache",
    "mode",
    "total_matches",
    "total_files",
    "truncated",
    "matches",
    "files",
)


def _format_compact_cli_payload(
    command: str,
    code: RouterExitCode,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """壓縮 CLI stdout JSON，僅保留高訊號路由與預算欄位，降低 L1 Brain 上下文膨脹。"""
    out: dict[str, Any] = {"router_exit_code": int(code)}
    for key in _COMPACT_OUT_KEEP_KEYS:
        if key in payload and payload[key] is not None:
            out[key] = payload[key]
    ready_tasks = payload.get("ready_tasks")
    if isinstance(ready_tasks, list):
        out["ready_tasks"] = [
            {
                "task_id": t.get("task_id"),
                "role": t.get("role"),
                "stage": t.get("stage"),
            }
            for t in ready_tasks
            if isinstance(t, dict)
        ]
    for cp_key in ("checkpoint", "baseline_checkpoint"):
        cp = payload.get(cp_key)
        if isinstance(cp, dict):
            out[cp_key] = {
                "name": cp.get("name"),
                "stage": cp.get("stage"),
                "git_tag": cp.get("git_tag"),
            }
    return out


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="router.py",
        description="L2 Hybrid Router 調度器、Git Worktree 隔離管理與四層級快取引擎",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="專案根目錄路徑 (預設為當前目錄)",
    )
    parser.add_argument(
        "--compact-out",
        action="store_true",
        help="輸出精簡單行 JSON（僅保留關鍵路由、檔案路徑與 token 估算欄位）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="初始化 .scratch/、docs/cache/ 與 docs/stage_state.json")
    p_init.add_argument(
        "--mode",
        choices=["human-gate", "full-auto"],
        default="human-gate",
        help="工作流執行模式 (human-gate: 雙人工審核閘門 | full-auto: 取消人工閘門改以恢復點取代)",
    )
    p_init.add_argument(
        "--goal-active",
        action="store_true",
        help="標記本次任務已強制透過 /goal 指令啟動 (Full Auto Mode 必備)",
    )
    p_init.add_argument(
        "--clean-version",
        action="store_true",
        help="歸檔舊版 stage*_digest.json 與 .scratch/payloads/* 至 .scratch/archive/（保留 checkpoints）",
    )

    p_sync = sub.add_parser("cache-sync", help="驗證檔案雜湊並增量更新 0-Token 規格切片與 AST 符號索引")
    p_sync.add_argument("--force", action="store_true", help="強制重建所有快取")

    p_sym = sub.add_parser("symbol-query", help="0-Token 查詢 docs/cache/repo_symbol_map.json 避免整檔盲讀")
    p_sym.add_argument("--file", dest="file_path", default=None, help="依檔案路徑子字串過濾")
    p_sym.add_argument("--symbol", default=None, help="依符號名稱或簽章關鍵字過濾（不分大小寫）")
    p_sym.add_argument("--limit", type=int, default=30, help="最多回傳筆數 (預設: 30)")

    sub.add_parser("next-batch", help="檢查人工閘門或恢復點並計算下一批可平行派發之 DAG 任務節點")

    p_disp = sub.add_parser("dispatch", help="為指定任務建立 Worktree、組裝 C1 對齊提示詞與 _in.json")
    p_disp.add_argument("--task-id", required=True, help="目標任務 ID (例: T-S2-01-AUTH)")
    p_disp.add_argument("--retry", action="store_true", help="啟用 C3 增量重試模式（僅注入差異與錯誤摘要）")
    p_disp.add_argument("--retry-from", default=None, help="指定重試來源工單 ID (DEF-*) 或基準 Git Ref")
    p_disp.add_argument("--no-cache", action="store_true", help="停用 C3 task_memo 快取命中，強制重新派發")

    p_rev = sub.add_parser(
        "prepare-review",
        help="派發 W4 Clean-Room 確定性審查切片包 (Stage 1 R3 / Stage 2 Gate 2 / Stage 3B R3)",
    )
    p_rev.add_argument(
        "--stage",
        type=str.upper,
        choices=["1", "2", "3B"],
        required=True,
        help="審查階段 (1: 規格冷讀 | 2: 實作對齊審查 | 3B: 獨立 Code Review)",
    )
    p_rev.add_argument(
        "--base-ref",
        default=None,
        help="指定增量 diff 基準 Ref / Checkpoint (Stage 2 預設 CP-1->HEAD~1；Stage 3B 對齊 review_request.json)",
    )
    p_rev.add_argument(
        "--ids",
        default=None,
        help="逗號分隔之 FR/AC/EC/NFR 條文 ID 清單 (例: FR-01,AC-01,EC-01)",
    )
    p_rev.add_argument(
        "--files",
        default=None,
        help="逗號分隔之檔案路徑或目錄過濾清單，供大型變更分批審查 (例: src/auth.py,src/api.py)",
    )
    p_rev.add_argument(
        "--review-id",
        default=None,
        help="自訂審查識別碼 (預設依 stage 與切片雜湊自動產生)",
    )
    p_rev.add_argument(
        "--diff-context",
        type=int,
        default=DEFAULT_REVIEW_DIFF_CONTEXT,
        help=f"增量 git diff 上下文行數 (預設: {DEFAULT_REVIEW_DIFF_CONTEXT})",
    )

    p_coll = sub.add_parser("collect", help="驗收 Worker _out.json、檢查越界、合併 Worktree 或生成 Merge Fixer")
    p_coll.add_argument("--task-id", required=True, help="目標任務 ID")
    p_coll.add_argument("--base-branch", default="HEAD", help="合併目標基準分支 (預設: HEAD / dev)")

    p_gate = sub.add_parser("route-gate", help="根據階段 3B / 4 閘門腳本之 Exit Code (0-6) 執行確定性路由")
    p_gate.add_argument("--stage", choices=["3B", "4"], required=True, help="階段代號 (3B 或 4)")
    p_gate.add_argument("--exit-code", type=int, required=True, help="閘門腳本回傳之 Exit Code (0-6)")
    p_gate.add_argument("--mode", choices=["human-gate", "full-auto"], default=None, help="覆寫路由模式")

    p_dig = sub.add_parser("compact-stage", help="產出跨階段壓縮摘要 docs/cache/stage{N}_digest.json (≤1,000 tokens)")
    p_dig.add_argument("--stage", required=True, help="階段名稱 (例: STAGE_2)")

    p_cp_create = sub.add_parser("checkpoint-create", help="建立不可變恢復點 (Git Tag + 狀態快照 + 帳本登錄)")
    p_cp_create.add_argument("--name", required=True, help="恢復點名稱 (例: CP-0, CP-1, CP-2, CP-3, CP-4, CP-5)")
    p_cp_create.add_argument("--stage", required=True, help="所屬階段 (例: STAGE_1, STAGE_2)")
    p_cp_create.add_argument("--note", default="", help="自動驗證摘要備註")

    sub.add_parser("checkpoint-list", help="列出所有已建立之不可變恢復點與回滾統計")

    p_cp_rb = sub.add_parser("checkpoint-rollback", help="原子回滾至指定恢復點（含全局安全熔斷器保護）")
    p_cp_rb.add_argument("--name", required=True, help="欲還原之恢復點名稱 (例: CP-1)")
    p_cp_rb.add_argument("--reason", required=True, help="觸發回滾之失敗根因（將作為 Post-Mortem 注入下一輪）")
    p_cp_rb.add_argument("--force-manual", action="store_true", help="人類手動強制還原，略過自動熔斷計數限制")

    p_fin = sub.add_parser("finalize-auto", help="Full Auto 總結後驗證 /goal 並自動執行 git add（強制暫緩 commit 及 push）")
    p_fin.add_argument("--goal-active", action="store_true", help="覆寫確認本次流程已啟用 /goal 指令")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    router = HybridRouter(root=args.root)

    try:
        if args.command == "init":
            payload = router.init_workspace(
                mode=args.mode,
                goal_active=args.goal_active,
                clean_version=args.clean_version,
            )
            code = RouterExitCode.OK
        elif args.command == "cache-sync":
            payload = router.cache.sync_caches(force=args.force)
            code = RouterExitCode.OK
        elif args.command == "symbol-query":
            code, payload = router.query_symbol_map(
                file_path=args.file_path,
                symbol=args.symbol,
                limit=args.limit,
            )
        elif args.command == "next-batch":
            code, payload = router.get_next_parallel_batch()
        elif args.command == "dispatch":
            code, payload = router.prepare_task_dispatch(
                task_id=args.task_id,
                retry=args.retry,
                retry_from=args.retry_from,
                use_cache=not args.no_cache,
            )
        elif args.command == "prepare-review":
            code, payload = router.prepare_review(
                stage=args.stage,
                base_ref=args.base_ref,
                ids=args.ids,
                files=args.files,
                review_id=args.review_id,
                diff_context_lines=args.diff_context,
            )
        elif args.command == "collect":
            code, payload = router.collect_task_result(
                task_id=args.task_id,
                base_branch=args.base_branch,
            )
        elif args.command == "route-gate":
            code, payload = router.route_gate_exit_code(
                stage=args.stage,
                exit_code=args.exit_code,
                mode=args.mode,
            )
        elif args.command == "compact-stage":
            code, payload = router.compile_stage_digest(stage_id=args.stage)
        elif args.command == "checkpoint-create":
            code, payload = router.checkpoints.create_checkpoint(
                name=args.name,
                stage=args.stage,
                note=args.note,
            )
        elif args.command == "checkpoint-list":
            payload = router.checkpoints.list_checkpoints()
            code = RouterExitCode.OK
        elif args.command == "checkpoint-rollback":
            code, payload = router.checkpoints.rollback_to_checkpoint(
                name=args.name,
                reason=args.reason,
                force_manual=args.force_manual,
            )
        elif args.command == "finalize-auto":
            code, payload = router.finalize_full_auto_delivery(
                goal_active=True if args.goal_active else None,
            )
        else:
            parser.print_help()
            return int(RouterExitCode.ENV_OR_TOOL_ERROR)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return int(RouterExitCode.ENV_OR_TOOL_ERROR)

    if args.compact_out:
        compact_payload = _format_compact_cli_payload(args.command, code, payload)
        print(json.dumps(compact_payload, ensure_ascii=False, separators=(",", ":")))
    else:
        print(json.dumps({"router_exit_code": int(code), **payload}, ensure_ascii=False, indent=2))
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
