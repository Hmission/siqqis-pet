# --- ADR-0230 P10+12: body from pre_commit_check.py (模式A) ---
"""
pre-commit 治理脚本。

gate 分层（与 GIT_MULTIDIMENSIONAL_GOVERNANCE_SOP 对齐）：
- hard_gate：互斥/跨层/运行时、主权与引擎契约、设计先行、自描述对账等，失败则 exit 1
- auto_fix：索引陈旧时 integrator 可重建 + git add（受 INTEGRATOR_STAGE_INDEX_ARTIFACTS 约束）
- advisory：可维护性债务，只记录/警告，不阻断；文件行数任意长度均只记 advisory+JSONL

2. 索引陈旧检测：暂存区含 .py/.js/.md → 比对索引 mtime → 自动重建 + git add

修改前置条件:
  - 理解 scripts/search/build_all_indexes.py 的索引产物清单
  - 理解 scripts/search/project_search.py 的搜索专项验收命令
修改约束:
  - 新索引必须纳入 INDEX_FILES，避免提交后索引陈旧
  - 新搜索模式上线时必须补专项验收，不能只靠人工试跑
  - 索引入库边界与克隆机守门：docs/platform/LOCAL_SEARCH_INDEX_GOVERNANCE_SSOT.md
  - 代码级711试点轻量提示：docs/platform/CODE_LEVEL_711_MINIMUM_SSOT.md §四
  - 太极设计先行 SOP：docs/engine/SOP_DESIGN_FIRST.md + scripts/governance/design_first_gates.py
"""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from fnmatch import fnmatch

# ADR-0230 模式A 拆分后多了一层 _impl/：_body.py → _impl → governance → scripts → 仓根 = 4 级。
# 旧写 3 级落在 <母仓>\scripts，使 PRE_COMMIT_AUDIT_DIR 变成 scripts/data/_governance/pre_commit_audit/，
# 即每次提交的决策留痕都写在幻影面，治理侧真正读的 data/_governance/ 里永远是空的。
BASE_DIR = Path(__file__).resolve().parents[3]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.governance.design_first_gates import run_both_for_precommit
from scripts.governance.git_advisory_log import record_advisory
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
POLICY_PATH = BASE_DIR / "config" / "governance_policy.json"

# 索引文件及其对应的源文件后缀
INDEX_FILES = {
    "data/doc_index.json": {".md", ".mdc"},
    "data/code_index.json": {".py"},
    "data/call_graph.json": {".py"},
    "data/hotspot_index.json": {".py"},
    "data/block_index.json": {".py", ".js", ".css", ".html"},
    "data/chain_map.json": {".md"},
    "data/knowledge_graph.json": {".py", ".md"},
}

# integrator 重建后允许 git add 的路径（多数 INDEX_FILES 目标在 .gitignore，不可入库）
INTEGRATOR_STAGE_INDEX_ARTIFACTS = (
    "data/chain_map.json",
    "docs/workflow_studio/NODE_REGISTRY.md",
)

# 手编 9D 平台 SSOT：`docs/platform/*9D*.md` 宽匹配会误伤，与 git_governance_async RUNTIME 对账
PLATFORM_9D_DOC_ALLOWLIST = frozenset(
    {
        "docs/platform/SIQQIS_9D_MEMORY_BUS_PLANNING.md",
        "docs/platform/SIQQIS_9D_MEMORY_BUS_CONFLICT_AND_FRESHNESS_EXECUTION_PLAN.md",
        "docs/platform/waves/WAVE_69_9D_MEMORY_ARBITRATION.md",
        "docs/platform/待规划_9D与短记忆.md",
    }
)

# 手编周度/专题复盘（非 retro_runs 投影、非会话短记忆）：须显式登记后方可 worker 入库
RETRO_HAND_DOC_ALLOWLIST = frozenset(
    {
        "docs/platform/RETRO_2026_04_GOVERNANCE_SKILLTREE_EVALUATION.md",
        "docs/platform/RETRO_2026_04_SCROLLBAR_DEBUG_CAPABILITY_REVIEW.md",
        "docs/platform/RETRO_2026_04_WEEKLY_REAL_LOG_REVIEW.md",
        "docs/platform/RETRO_2026_04_PSEUDO_STABILITY_EMERGENCE.md",
    }
)

RUNTIME_ARTIFACT_PATTERNS = (
    ".worktrees/*",
    "docs/INDEX.md",
    "docs/_cursor_session/*",
    "docs/platform/retro_runs/*",
    "docs/platform/RETRO_*.md",
    "docs/platform/*9D*.md",
    "data/chain_logs/*",
    "data/session/*",
    "data/session_memory/*",
    "data/checkpoints/*",
    "data/agent_inbox/*",
    "data/king_evolution/*",
    "data/governance/*",
    "data/_governance/pre_commit_audit/*",
    "data/_governance/agent_claim_audit/*",
    "data/_governance/git_advisory/*",
    "data/context_cache/*",
    "data/debug_snapshots/*",
    "data/doc_index.json",
    "data/code_index.json",
    "data/block_index.json",
    "data/call_graph.json",
    "data/hotspot_index.json",
    "data/knowledge_graph.json",
    "data/knowledge_graph.meta.json",
    "data/code_dependency_graph.json",
    "data/log_index.json",
    "data/log_index.meta.json",
    "data/node_registry.json",
    "data/state_topology_index.json",
    "data/business_capabilities/observability.json",
    "data/vectors/*",
    "data/browser_sessions/*",
    "data/cognitive_distill/*",
    "data/dazhi/*",
    "data/assets/review_editing/projects/*",
    "data/model_usage.jsonl",
    "data/model_usage_unified.jsonl",
    "data/pending_plans.json",
    "data/siqqis_core/feedback_aggregation.json",
    "data/execution/*",
    "data/execution/history/*",
    "data/cost/dispatch/costs/*.jsonl",
    "data/confirm_dialog_*",
    "data/after_pause_msg",
    "creative_storage/tasks_metadata.json",
    "review_data/history.json",
    "review_data/tasks.json",
    "coverage.json",
    "api_gateway_data/configs.json",
)

SOVEREIGNTY_GUARD_PATHS = {
    "scripts/agent/agent_router_state.py",
    "scripts/agent/agent_router_commands.py",
    "scripts/agent/agent_router.py",
    "database/storage_bridge.py",
    "scripts/search/build_all_indexes.py",
    "scripts/search/project_search.py",
    "tests/platform/test_agent_router_ownership.py",
    "tests/platform/test_pitfall_storage.py",
}

SEARCH_GUARD_PATHS = {
    "scripts/search/build_all_indexes.py",
    "scripts/search/project_search.py",
    "tests/search/test_calls_edge.py",
    "tests/search/test_code_symbol_search.py",
    "tests/platform/test_pre_commit_check.py",
}

# 端口一致性门禁：重定向表/端口映射 SSOT 暂存时强制对账
# v0.9.3 2026-05-20 · 复盘: creative-server 端口 8020→8040 漂移导致智能体调试中心上传失败
PORT_GUARD_PATHS = {
    "human_review/api/_phase1_redirect_middleware.py",
    "data/port_service_map.json",
}

# 代码级 711 试点：暂存变更时仅告警核对文件头，不阻塞提交（SSOT §四）
CODE_LEVEL_711_GUARD_PATHS = frozenset(
    {
        "services/workflow_engine.py",
        "schemas/port_registry.py",
        "services/workflow_engine_node_handlers.py",
        "editing_center/src/core/components/canvas/FlowCanvas.tsx",
        "services/workflow_flatten_execution_impl/_execution_body.py",
        "services/workflow_flatten_resume_impl/_resume_body.py",
        "services/workflow_flatten_fanout.py",
        "services/review_decision_wakeup.py",
        "services/workflow_review_session_bridge.py",
        "services/review_awakeable_registry.py",
        "services/execution_runtime_ssot.py",
        "api/human_qc_endpoints.py",
    }
)
CODE_LEVEL_711_ANCHOR = "docs/platform/CODE_LEVEL_711_MINIMUM_SSOT.md"
_CODE711_HEAD_BYTES = 12000

# LC-TOKEN-COST-01：仅 services/model_router.py 可 append 写入 unified 用量日志
MODEL_USAGE_UNIFIED_APPEND_ALLOWLIST = frozenset({"services/model_router.py"})
_MODEL_USAGE_UNIFIED_NEEDLE = "model_usage_unified.jsonl"
_RE_UNIFIED_OPEN_APPEND = re.compile(
    r'open\s*\(\s*[^)#]*?model_usage_unified\.jsonl[^)#]*?,\s*["\']a["\']',
)
_RE_UNIFIED_PATH_OPEN_APPEND = re.compile(
    r'Path\s*\(\s*["\'][^"\']*model_usage_unified\.jsonl["\']\s*\)\s*\.open\s*\(\s*["\']a["\']',
)


def load_policy():
    if not POLICY_PATH.exists():
        return None
    with open(POLICY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def get_staged_files():
    """获取暂存区的文件列表"""
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        capture_output=True,
        text=True,
        cwd=str(BASE_DIR),
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        return []
    return [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]


def get_current_branch() -> str | None:
    result = subprocess.run(
        ["git", "branch", "--show-current"],
        capture_output=True,
        text=True,
        cwd=str(BASE_DIR),
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        return None
    return (result.stdout or "").strip() or None


def get_worktree_root() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        cwd=str(BASE_DIR),
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        return str(BASE_DIR)
    return (result.stdout or "").strip() or str(BASE_DIR)


def count_lines(filepath: Path) -> int:
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            return sum(1 for _ in f)
    except Exception:
        return 0


def matches_exclude(filepath: str, patterns: list) -> bool:
    for pat in patterns:
        if fnmatch(filepath, pat):
            return True
    return False


def is_runtime_artifact(filepath: str) -> bool:
    rel = filepath.replace("\\", "/")
    if rel in PLATFORM_9D_DOC_ALLOWLIST:
        return False
    if rel in RETRO_HAND_DOC_ALLOWLIST:
        return False
    return any(fnmatch(rel, pat) for pat in RUNTIME_ARTIFACT_PATTERNS)


def check_index_staleness(staged_files: list[str], mode: str = "worker") -> bool:
    """检查暂存区文件是否触发索引陈旧。
    worker 模式只告警不重建；integrator 模式才自动重建。"""
    # 收集暂存区文件的后缀集合
    staged_exts = {Path(f).suffix.lower() for f in staged_files}

    # 判断哪些索引可能过时
    stale_indexes = []
    for idx_rel, trigger_exts in INDEX_FILES.items():
        idx_path = BASE_DIR / idx_rel
        if not idx_path.exists():
            stale_indexes.append(idx_rel)
            continue
        # 有匹配后缀的暂存文件 → 该索引可能过时
        if staged_exts & trigger_exts:
            stale_indexes.append(idx_rel)

    if not stale_indexes:
        return False

    print(f"\n[索引治理] 检测到 {len(stale_indexes)} 个索引可能过时：")
    for idx in stale_indexes:
        print(f"  → {idx}")

    if mode != "integrator":
        print("[索引治理] worker 模式仅告警，不在 pre-commit 中重建共享索引")
        print("[索引治理] 克隆或大改后请运行: python scripts/governance/ensure_local_indexes.py")
        print("[索引治理] SSOT: docs/platform/LOCAL_SEARCH_INDEX_GOVERNANCE_SSOT.md")
        return False

    # 全量重建（冷启动常 >30s，与 ensure_local_indexes / SSOT 对齐）
    print("[索引治理] integrator 模式：自动重建索引…")
    result = subprocess.run(
        [sys.executable, "scripts/search/build_all_indexes.py"],
        capture_output=True,
        text=True,
        cwd=str(BASE_DIR),
        timeout=180,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    if result.returncode == 0:
        stage_paths = [rel for rel in INTEGRATOR_STAGE_INDEX_ARTIFACTS if (BASE_DIR / rel).is_file()]
        if stage_paths:
            subprocess.run(
                ["git", "add"] + stage_paths,
                capture_output=True,
                text=True,
                cwd=str(BASE_DIR),
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            )
            print(f"[索引治理] ✅ 已重建；已尝试暂存: {', '.join(stage_paths)}")
        else:
            print("[索引治理] ✅ 已重建；无可暂存的可跟踪产物（见 LOCAL_SEARCH_INDEX_GOVERNANCE_SSOT）")
        return True
    else:
        err = (result.stderr or result.stdout or "")[:400]
        print(f"[索引治理] ⚠️ 重建失败（不阻塞提交）: {err}")
        return False


def iter_model_usage_unified_append_violations() -> list[str]:
    """扫描仓库：除白名单外，禁止对 model_usage_unified.jsonl 使用追加写（与 SSOT 波次 1 一致）。"""
    violations: list[str] = []
    skip_dirs = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
    for path in BASE_DIR.rglob("*.py"):
        if any(part in skip_dirs for part in path.parts):
            continue
        rel = path.relative_to(BASE_DIR).as_posix()
        if rel.startswith("tests/"):
            continue
        if rel in MODEL_USAGE_UNIFIED_APPEND_ALLOWLIST:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if _MODEL_USAGE_UNIFIED_NEEDLE not in text:
            continue
        if _RE_UNIFIED_OPEN_APPEND.search(text) or _RE_UNIFIED_PATH_OPEN_APPEND.search(text):
            violations.append(rel)
    return violations


def check_model_usage_unified_append_guard() -> bool:
    bad = iter_model_usage_unified_append_violations()
    if not bad:
        return True
    print("\n[用量日志门禁] ❌ 检测到非白名单路径对 model_usage_unified.jsonl 追加写入：")
    for rel in bad:
        print(f"  → {rel}")
    print("  追加写必须仅经 services/model_router.py（见 SIQQIS_TOKEN_COST_CHAIN_SSOT §8 波次 1）。")
    return False


# ── 跨层杂吃门禁(2026-04 漏洞修复 · v0.8.2 强拦) ──
# 防止 session_closure / auto_git_commit / 人手 `git add -A` 误把多个 agent 的
# 不同层产物混进同一条 commit · 破坏作者归属。
#
# v0.8.1 原规则: 跨 ≥ 3 个宽层 + 泛 message → 拒（弱模式）
# v0.8.2 新增 §J: code.business + code.governance 同 staged → **硬拦**（不看 message）
#        ↑ 本轮事故 621dd335 模式: scope 具体但 staged 跨业务+治理 · 原规则漏放
#
# SOP: docs/sop/SYSTEM_SELF_HEAL_SOP.md §J · 跨层 salad 强拦
CROSS_LAYER_PREFIXES = {
    "code": (
        "scripts/",
        "api/",
        "services/",
        "agents/",
        "siqqis_core/",
        "auth/",
        "human_review/",
        "daemon/",
        "king_console/",
        "tests/",
    ),
    "rules": (".cursor/rules/",),
    "config": ("config/",),
    "docs": ("docs/",),
}

# v0.8.2 · code 细分子层（顺序敏感 · 先匹配更具体的 governance/tests · 最后 business 兜底）
CODE_SUBLAYER_PREFIXES = (
    (
        "code.governance",
        (
            "scripts/governance/",
            "scripts/guardian/",
            "scripts/agent/",
            "scripts/ops/",
            "scripts/maintenance/",
            "scripts/survival/",
            "siqqis_core/collectors/",
            "api/governance_",
            "api/siqqis_core_endpoints",
            "api/system_management",
            "api/siqqis",
            "api/agent_",
        ),
    ),
    ("code.tests", ("tests/",)),
    (
        "code.business",
        (
            "api/",
            "services/",
            "siqqis_core/",
            "auth/",
            "human_review/",
            "daemon/",
            "king_console/",
            "agents/",
        ),
    ),
)

# v0.8.2 · commit message trailer 显式声明"我知道跨业务+治理"
MIXED_LAYERS_OK_TRAILER = re.compile(r"^\s*Mixed-Layers-OK:\s*(.+)$", re.MULTILINE | re.IGNORECASE)

VAGUE_COMMIT_PATTERNS = (
    r"全量",
    r"session closure",
    r"自动治理",
    r"snapshot state",
    r"minor updates",
    r"^chore:\s*(misc|updates?|changes?)\s*$",
    r"^chore\(chore\)",
    # ── RCA-019: 英文泛 message 补充 ──
    r"^(fix|update|wip|misc)\s*$",
    r"^misc(ellaneous)?\s*(changes?|updates?)?\s*$",
    r"^(temp|tmp)\s*(fix|commit)?\s*$",
    r"^snapshot\s*(state)?\s*$",
)


def _classify_layer(path: str) -> str | None:
    norm = path.replace("\\", "/")
    for layer, prefixes in CROSS_LAYER_PREFIXES.items():
        if any(norm.startswith(p) for p in prefixes):
            return layer
    return None


def _classify_code_sublayer(path: str) -> str | None:
    """v0.8.2: code 细分 → business / governance / tests · 顺序敏感"""
    norm = path.replace("\\", "/")
    for sublayer, prefixes in CODE_SUBLAYER_PREFIXES:
        if any(norm.startswith(p) for p in prefixes):
            return sublayer
    return None


def _read_commit_message() -> str:
    """读 .git/COMMIT_EDITMSG(pre-commit 阶段 git 已写入)。"""
    msg_path = BASE_DIR / ".git" / "COMMIT_EDITMSG"
    if not msg_path.exists():
        return ""
    try:
        text = msg_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    lines = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    return "\n".join(lines).strip()


# ──────────────────────────────────────────────────────────────
# v0.9.2 K.9.P (SOP SYSTEM_SELF_HEAL §K.9.P) · 三层护栏 helpers
#   P1: audit log · 每次 staged mutex 决策写 jsonl (含 self_id/git_author/staged/conflicts/decision)
#   P2: git author 绑定 · self_id ↔ git config user.name 一致性校验 · 不一致 warning
#   P3: STRICT 模式 · SIQQIS_K_MUTEX_STRICT=1 时 self_id=None 硬拦 (治 "无主 commit 绕 mutex" 漏洞)
# ──────────────────────────────────────────────────────────────
PRE_COMMIT_AUDIT_DIR = BASE_DIR / "data" / "_governance" / "pre_commit_audit"


def _resolve_self_id() -> str | None:
    """从 env 解析当前 session 的 agent_id · 统一解析链（v2 · P1 对齐 safe_stage / registry）。

    语义 (v0.9.2 K.9.P3):
      - SIQQIS_AGENT_ID · KAL_AGENT_ID · DWS_SESSION · AGENT_SESSION_ID 任一非空即视为 "有主"
      - 都为空 → None · STRICT 模式下会被硬拦
    """
    for key in ("SIQQIS_AGENT_ID", "KAL_AGENT_ID", "DWS_SESSION", "AGENT_SESSION_ID"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    return None


def _resolve_git_author() -> tuple[str, str]:
    """读 git config user.name / user.email · 失败返回 ("unknown","unknown")。"""
    try:
        name = (
            subprocess.run(
                ["git", "config", "--get", "user.name"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            ).stdout.strip()
            or "unknown"
        )
    except Exception:
        name = "unknown"
    try:
        email = (
            subprocess.run(
                ["git", "config", "--get", "user.email"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            ).stdout.strip()
            or "unknown"
        )
    except Exception:
        email = "unknown"
    return name, email


def _write_pre_commit_audit(record: dict) -> None:
    """追加一条 pre_commit 决策到按天分文件的 jsonl · 失败静默 (治理日志不能反噬 commit)。"""
    try:
        PRE_COMMIT_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        fname = datetime.now(timezone.utc).strftime("%Y%m%d") + ".jsonl"
        p = PRE_COMMIT_AUDIT_DIR / fname
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass  # 审计日志落盘失败不影响 commit 决策


def _check_git_author_binding(
    self_agent_id: str | None,
    git_author_name: str,
) -> tuple[bool, str]:
    """v0.9.2 K.9.P2 · 检查 self_agent_id 与 git author 的绑定一致性。

    返回 (passed, reason)
      - passed=True: 一致 / 无 expected 登记 / self_id 为 None (交给 P3 处理)
      - passed=False: 登记的 expected_git_author 与 current git author 不一致 (warning · 不硬拦)
    """
    if not self_agent_id:
        return True, "no_self_id"
    try:
        from scripts.agent.agent_router_registry import AGENT_REGISTRY
    except Exception:
        return True, "registry_import_failed"
    cfg = AGENT_REGISTRY.get(self_agent_id) or {}
    expected = cfg.get("expected_git_author")
    if not expected:
        return True, "no_expected_author"
    if git_author_name == expected:
        return True, "matched"
    return False, f"expected={expected!r} actual={git_author_name!r}"


def check_staged_ownership_conflict(
    staged_files: list[str],
    self_agent_id: str | None = None,
    *,
    audit_ctx: dict | None = None,
) -> bool:
    """v0.8.3 git commit mutex (SOP SYSTEM_SELF_HEAL §K · 治抢占根因):

    扫 staged 路径 · 若任一路径被其他 agent 通过 `agent_owner_registry` 认领
    (未过期) → **硬拦** · 不让当前 agent 把别人的工作吞入自己的 commit。

    与 v0.8.2 §J (business∩governance salad) 的区别:
      · §J 是"按 staged 路径分层语义"做下游防御 (commit 已经成型再拦)
      · §K 是"按 agent_owner_registry claim 做上游 mutex" (抢占发生前拦)
      · §K 先跑 · 能在出现 salad 前就阻止

    v0.9.2 K.9.P 新增护栏:
      · P1 audit log: 每次决策写 data/_governance/pre_commit_audit/YYYYMMDD.jsonl
      · P2 git author 绑定: self_id 与 git config user.name 对账 (不一致 warning)
      · P3 STRICT 模式: env SIQQIS_K_MUTEX_STRICT=1 · self_id=None 硬拦
      · P4 身份统一: _resolve_self_id 与 safe_stage/registry 三条解析链统一为
        SIQQIS_AGENT_ID > KAL_AGENT_ID > DWS_SESSION > AGENT_SESSION_ID (治自称冲突)

    逃生口 (同 §J):
      · env SIQQIS_ALLOW_CROSS_LAYER=1
      · commit message trailer: Mixed-Layers-OK: <reason>

    容错:
      · agent_owner_registry import 失败 → 视为不阻塞 (pre_commit 不应因治理可选模块崩)
      · self_agent_id 为 None · 非 STRICT → 仍检查 claims (非 agent 上下文不该动 agent claim 过的路径)
    """
    audit = dict(audit_ctx or {})
    audit.setdefault("ts", datetime.now(timezone.utc).isoformat())
    audit.setdefault("self_id", self_agent_id)
    audit.setdefault("staged_count", len(staged_files))
    audit.setdefault("staged_sample", list(staged_files[:20]))

    strict = os.environ.get("SIQQIS_K_MUTEX_STRICT") == "1"
    audit["mutex_strict"] = strict

    # v0.9.2 K.9.P3 STRICT: self_id 为空 → 硬拦 (治 "无主 commit" 绕 mutex 漏洞)
    if strict and not self_agent_id:
        print("\n[治理强拦 v0.9.2 K.9.P3] SIQQIS_K_MUTEX_STRICT=1 · self_id 为空 · 拒绝无主 commit")
        print("  (SOP §K.9.P3 · 治 v0.9.1 双抢占漏洞 · 无身份 commit 不得入库)")
        print("  修法:")
        print("    1) 在当前 shell 设置 $env:DWS_SESSION / SIQQIS_AGENT_ID 后重试")
        print("    2) 应急: SIQQIS_K_MUTEX_STRICT=0 (临时降级) · 记得回改")
        audit["decision"] = "blocked"
        audit["reason"] = "strict_mode_no_self_id"
        _write_pre_commit_audit(audit)
        return False

    if os.environ.get("SIQQIS_ALLOW_CROSS_LAYER") == "1":
        audit["decision"] = "pass_escape"
        audit["reason"] = "SIQQIS_ALLOW_CROSS_LAYER=1"
        _write_pre_commit_audit(audit)
        try:
            from scripts.governance.escape_hatch_auditor import log_escape_hatch
            log_escape_hatch("SIQQIS_ALLOW_CROSS_LAYER", reason="§K mutex bypass", context={"self_id": self_agent_id, "staged_count": len(staged_files)}, source="pre_commit_check:602")
        except Exception:
            pass
        return True

    try:
        from scripts.governance import agent_owner_registry as _owner
    except Exception:
        audit["decision"] = "pass_import_failed"
        audit["reason"] = "agent_owner_registry_import_failed"
        _write_pre_commit_audit(audit)
        return True

    try:
        claims = _owner.get_claimed_paths_by_others(self_agent_id=self_agent_id)
    except Exception:
        audit["decision"] = "pass_claims_query_failed"
        audit["reason"] = "get_claimed_paths_by_others_raised"
        _write_pre_commit_audit(audit)
        return True
    if not claims:
        audit["decision"] = "pass_no_claims"
        audit["reason"] = "no_active_claims_by_others"
        _write_pre_commit_audit(audit)
        return True

    conflicts: list[tuple[str, str, str]] = []
    for path in staged_files:
        try:
            hit, holder, label = _owner.is_claimed_by_other(path, self_agent_id=self_agent_id, claims=claims)
        except Exception:
            continue
        if hit:
            conflicts.append((path, holder or "?", label or ""))
    audit["conflicts_count"] = len(conflicts)
    audit["conflicts_sample"] = [{"path": p, "holder": h, "label": (l or "")[:80]} for p, h, l in conflicts[:10]]
    if not conflicts:
        audit["decision"] = "pass_no_conflict"
        audit["reason"] = "no_staged_path_claimed_by_others"
        _write_pre_commit_audit(audit)
        return True

    msg = _read_commit_message()
    m = MIXED_LAYERS_OK_TRAILER.search(msg)
    if m and m.group(1).strip():
        print(f"[治理] Mixed-Layers-OK trailer 已声明 · reason='{m.group(1).strip()[:80]}' · 放行 (SOP §K)")
        audit["decision"] = "pass_trailer_escape"
        audit["reason"] = f"mixed_layers_ok_trailer: {m.group(1).strip()[:80]}"
        _write_pre_commit_audit(audit)
        return True

    print("\n[治理强拦 v0.8.3] git commit mutex · staged 包含其他 agent 认领路径 · 拒绝提交")
    print("  (SOP SYSTEM_SELF_HEAL §K · 治抢占根因 · 不靠下游 salad 兜底)")
    for path, holder, label in conflicts[:5]:
        print(f"    - {path}")
        print(f"      holder={holder}  label={label[:60] if label else ''}")
    if len(conflicts) > 5:
        print(f"    ... 共 {len(conflicts)} 条")
    print("")
    print("  修法 (三选一):")
    print("    1) 等持有方 agent 先 commit / release · 再自己提")
    print("       查询: python scripts/governance/agent_owner_registry.py list")
    print("       主动释放: python scripts/governance/agent_owner_registry.py release --agent-id <holder>")
    print("    2) 确认 holder 不再活跃 · 手工 release 后重试")
    print("    3) 应急逃生: 环境变量 SIQQIS_ALLOW_CROSS_LAYER=1 或 Mixed-Layers-OK: <reason> trailer")
    print("")
    audit["decision"] = "blocked"
    audit["reason"] = f"{len(conflicts)}_conflicts_with_other_agents"
    _write_pre_commit_audit(audit)
    return False


def check_business_governance_salad(staged_files: list[str]) -> bool:
    """v0.8.2 强拦门禁 (SOP SYSTEM_SELF_HEAL §J):
    staged 同时出现 code.business (api/services/siqqis_core/human_review/...) +
    code.governance (scripts/governance/guardian/agent · api/governance_* 等)
    -> 硬拦 · 不看 commit message 泛不泛

    背景: 本轮事故 commit 621dd335 · message 具体 scope 但 staged 跨业务+治理
          原 check_cross_layer_salad 只拦"跨 3 层 + vague message"漏放

    逃生口:
      - 环境变量 SIQQIS_ALLOW_CROSS_LAYER=1
      - commit message 含 trailer: `Mixed-Layers-OK: <reason>`
    """
    if os.environ.get("SIQQIS_ALLOW_CROSS_LAYER") == "1":
        try:
            from scripts.governance.escape_hatch_auditor import log_escape_hatch
            log_escape_hatch("SIQQIS_ALLOW_CROSS_LAYER", reason="§J business-governance salad bypass", source="pre_commit_check:693")
        except Exception:
            pass
        return True

    sublayer_hits: dict[str, list[str]] = {}
    for path in staged_files:
        sub = _classify_code_sublayer(path)
        if sub is None:
            continue
        sublayer_hits.setdefault(sub, []).append(path)

    has_biz = "code.business" in sublayer_hits
    has_gov = "code.governance" in sublayer_hits
    if not (has_biz and has_gov):
        return True

    msg = _read_commit_message()
    m = MIXED_LAYERS_OK_TRAILER.search(msg)
    if m:
        reason = m.group(1).strip()
        if reason:
            print(f"[治理] Mixed-Layers-OK trailer 已声明 · reason='{reason[:80]}' · 放行 (SOP §J)")
            return True

    print("\n[治理强拦 v0.8.2] business + governance 跨层 salad · 拒绝提交")
    print("  (SOP SYSTEM_SELF_HEAL §J · 复盘 commit 621dd335 · 2026-04-22)")
    print("  code.business staged (业务层):")
    for p in sublayer_hits["code.business"][:5]:
        print(f"    - {p}")
    if len(sublayer_hits["code.business"]) > 5:
        print(f"    ... 共 {len(sublayer_hits['code.business'])} 条")
    print("  code.governance staged (治理层):")
    for p in sublayer_hits["code.governance"][:5]:
        print(f"    - {p}")
    if len(sublayer_hits["code.governance"]) > 5:
        print(f"    ... 共 {len(sublayer_hits['code.governance'])} 条")
    print("")
    print("  修法 (三选一):")
    print("    1) git reset --soft HEAD~1 后分两批 commit")
    print("       · feat(<scope>):  只含 code.business 文件")
    print("       · feat(governance):  只含 code.governance 文件")
    print("    2) 确需合提 · commit message 末尾加 trailer:")
    print("       Mixed-Layers-OK: <你明示合提的正当理由>")
    print("    3) 应急逃生: 环境变量 SIQQIS_ALLOW_CROSS_LAYER=1 (全局 opt-in · 慎用)")
    print("")
    return False


def check_cross_layer_salad(staged_files: list[str]) -> bool:
    """跨层杂吃门禁 v0.8.1 弱模式:
    - staged 跨 ≥ 3 个 layer (code/rules/config/docs)
    - AND commit message 是泛 message(全量/session closure/snapshot 等)
    -> 拒绝 · 要求人手分批或写明 scope

    允许逃生口:环境变量 SIQQIS_ALLOW_CROSS_LAYER=1 (人手显式 opt-in)

    v0.8.2 注: 本函数是"宽层 + vague"弱模式 · 由 check_business_governance_salad
    负责"业务+治理"强模式。两者共同生效 · 先跑 strict 再跑 vague。
    """
    # env-flag-truthy-consistency:allow pre-commit hook 早期启动
    # 且强制语义"精确输入 1 才 opt-in" · 类比 SMOKE_CLEAN_CONFIRM=yes
    # 的破坏性确认语义 · 不接受宽容变体以免误解锁
    if os.environ.get("SIQQIS_ALLOW_CROSS_LAYER") == "1":
        try:
            from scripts.governance.escape_hatch_auditor import log_escape_hatch
            log_escape_hatch("SIQQIS_ALLOW_CROSS_LAYER", reason="§I cross-layer salad bypass", source="pre_commit_check:754")
        except Exception:
            pass
        return True

    layer_hits: dict[str, list[str]] = {}
    for path in staged_files:
        layer = _classify_layer(path)
        if layer is None:
            continue
        layer_hits.setdefault(layer, []).append(path)

    if len(layer_hits) < 3:
        return True

    msg = _read_commit_message()
    is_vague = any(re.search(p, msg, re.IGNORECASE | re.MULTILINE) for p in VAGUE_COMMIT_PATTERNS)
    if not is_vague:
        return True

    print("\n[治理拦截] 跨层杂吃 · 拒绝提交")
    print(f"  staged 跨了 {len(layer_hits)} 个 layer · commit message 为泛 message:")
    print(f"  message: {msg[:120]}")
    for layer, paths in layer_hits.items():
        print(f"  [{layer}] {len(paths)} 个文件 · 例: {paths[0] if paths else ''}")
    print("")
    print("  原因: 2026-04 发现此模式导致 agent 间产物互吃 · 破坏 commit 作者归属。")
    print("  修法:")
    print("    1) 按 layer 分批 commit · 每批写明 scope (如 feat(api): ... / docs(sop): ...)")
    print("    2) 如确需跨层合提 · 改用明确的 scope 说明(非'全量'/'session closure')")
    print("    3) 应急逃生: 设置环境变量 SIQQIS_ALLOW_CROSS_LAYER=1 显式放行")
    print("")
    return False


def check_runtime_artifacts(staged_files: list[str]) -> bool:
    blocked = [path for path in staged_files if is_runtime_artifact(path)]
    if not blocked:
        return True
    print("\n[运行时门禁] ❌ 检测到运行时/投影文件进入暂存区：")
    for path in blocked:
        print(f"  {path}")
    print("  这些文件属于共享运行时或派生产物，禁止通过 worker 提交链入库。")
    return False


def needs_sovereignty_acceptance(staged_files: list[str]) -> bool:
    return any(path in SOVEREIGNTY_GUARD_PATHS for path in staged_files)


def run_sovereignty_acceptance(staged_files: list[str]) -> bool:
    """主权专项硬门禁：关键文件改动时，必须通过主权回归与可检索性验收。"""
    if not needs_sovereignty_acceptance(staged_files):
        return True

    print("\n[主权门禁] 检测到主权关键路径变更，执行专项验收...")
    commands = [
        (
            "主权回归测试",
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/platform/test_agent_router_ownership.py",
                "tests/platform/test_pitfall_storage.py",
            ],
        ),
        (
            "主权 pitfall 可检索性",
            [sys.executable, "scripts/search/project_search.py", "--pitfall", "主权"],
        ),
        (
            "handoff 链路可检索性",
            [sys.executable, "scripts/search/project_search.py", "--chain", "handoff"],
        ),
        (
            "activation 链路可检索性",
            [sys.executable, "scripts/search/project_search.py", "--chain", "activation"],
        ),
    ]

    for label, cmd in commands:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            print(f"[主权门禁] ❌ {label} 失败")
            _emit_compact_failure(label, output)
            return False
        if label != "主权回归测试" and "(no " in output:
            print(f"[主权门禁] ❌ {label} 未通过")
            _emit_compact_failure(label, output)
            return False

    print("[主权门禁] ✅ 主权专项验收通过")
    return True


def needs_search_acceptance(staged_files: list[str]) -> bool:
    return any(path in SEARCH_GUARD_PATHS for path in staged_files)


def run_search_acceptance(staged_files: list[str]) -> bool:
    """搜索专项硬门禁：搜索索引/查询变更时，必须通过符号可发现性验收。"""
    if not needs_search_acceptance(staged_files):
        return True

    print("\n[搜索门禁] 检测到搜索关键路径变更，执行专项验收...")
    commands = [
        (
            "搜索回归测试",
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/search/test_code_symbol_search.py",
                "tests/search/test_calls_edge.py",
                "tests/platform/test_pre_commit_check.py",
            ],
        ),
        (
            "符号键名可检索性",
            [sys.executable, "scripts/search/project_search.py", "--code", "needs_recon_6d"],
        ),
        (
            "调用链可检索性",
            [sys.executable, "scripts/search/project_search.py", "--callee", "search_all"],
        ),
        (
            "热区可检索性",
            [sys.executable, "scripts/search/project_search.py", "--hotspot"],
        ),
    ]

    for label, cmd in commands:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            print(f"[搜索门禁] ❌ {label} 失败")
            _emit_compact_failure(label, output)
            return False
        if label != "搜索回归测试" and "(no " in output:
            print(f"[搜索门禁] ❌ {label} 未通过")
            _emit_compact_failure(label, output)
            return False

    print("[搜索门禁] ✅ 搜索专项验收通过")
    return True


def needs_code_level_711_advisory(staged_files: list[str]) -> bool:
    norm = {p.replace("\\", "/") for p in staged_files}
    return bool(CODE_LEVEL_711_GUARD_PATHS & norm)


def iter_code_level_711_header_advisories(staged_files: list[str]) -> list[str]:
    """试点文件：核对文件头是否含锚点 + 自描述最小字段（仅用于 pre-commit 提示）。"""
    advisories: list[str] = []
    norm = {p.replace("\\", "/") for p in staged_files}
    for rel in sorted(CODE_LEVEL_711_GUARD_PATHS & norm):
        path = BASE_DIR / rel
        if not path.is_file():
            advisories.append(f"{rel}: 文件不存在，跳过核对")
            continue
        try:
            raw = path.read_bytes()[:_CODE711_HEAD_BYTES]
            head = raw.decode("utf-8", errors="replace")
        except OSError as exc:
            advisories.append(f"{rel}: 无法读取文件头 ({exc})")
            continue
        if CODE_LEVEL_711_ANCHOR not in head:
            advisories.append(f"{rel}: 缺少代码级711锚点 `{CODE_LEVEL_711_ANCHOR}`")
        if "修改前置条件" not in head:
            advisories.append(f"{rel}: 缺少 `修改前置条件`（文件头自描述）")
        if "修改约束" not in head:
            advisories.append(f"{rel}: 缺少 `修改约束`（文件头自描述）")
    return advisories


def run_code_level_711_light_advisory(staged_files: list[str]) -> None:
    """不阻塞提交；与 docs/platform/CODE_LEVEL_711_MINIMUM_SSOT.md 试点清单对齐。"""
    if not needs_code_level_711_advisory(staged_files):
        return
    notes = iter_code_level_711_header_advisories(staged_files)
    if not notes:
        return
    print("\n[代码级711·轻量提示] 试点文件暂存变更建议满足文件头最小集（不阻塞提交）：")
    for msg in notes:
        print(f"  ⚠️ {msg}")
    print(f"  SSOT: {CODE_LEVEL_711_ANCHOR}\n")


def _run_intercept_self_desc_coverage_gate() -> bool:
    """Layer1 运行时自描述 vs 登记（warn=不阻塞，hard=exit 1 由子脚本定）。"""
    cmd = [
        sys.executable,
        str(BASE_DIR / "scripts" / "governance" / "check_self_describing_intercepts.py"),
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=45,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "").strip() + "\n" + (proc.stderr or "").strip()
    if out.strip():
        print(out.strip())
    if proc.returncode != 0:
        return False
    return True


def _run_awakeable_probe_advisory() -> bool:
    """Awakeable 设计机制探针软对账；异常只提示，不阻断提交。"""
    commands = [
        [
            sys.executable,
            str(BASE_DIR / "scripts" / "governance" / "check_awakeable_token_balance.py"),
            "--max-age-days",
            "30",
        ],
        [
            sys.executable,
            str(BASE_DIR / "scripts" / "governance" / "check_awakeable_ghost_blocking.py"),
            "--recent",
            "10",
        ],
    ]
    for cmd in commands:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(BASE_DIR),
                capture_output=True,
                text=True,
                timeout=8,  # advisory-only: 无需等超过 8s，超时直接 warn-skip
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired as exc:
            print(
                "[pre-commit] Awakeable 设计机制探针对账超时（warn-only）: "
                f"{' '.join(str(part) for part in exc.cmd)}"
            )
            continue
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if out:
            print(out)
        if err:
            print(err)
        if proc.returncode != 0:
            print("[pre-commit] Awakeable 设计机制探针对账告警（warn-only）")


def _run_test_falcon_advisory(staged_files: list[str]) -> None:
    """猎隼触发增强：检测到 Python/JS/CSS/HTML 变更时提醒运行测试。

    非阻塞 advisory，仅当暂存区含超过 3 个测试相关文件变更时提示。
    猎隼（test-falcon）是 hook-triggered 专工，此提醒桥接 git→Agent 触发路径。
    """
    _test_trigger_suffixes = {".py", ".js", ".ts", ".tsx", ".css", ".html", ".vue"}
    hits = [f for f in staged_files if Path(f).suffix.lower() in _test_trigger_suffixes]
    if len(hits) >= 3:
        file_list = ", ".join(Path(f).name for f in hits[:5])
        more = f" +{len(hits)-5} files" if len(hits) > 5 else ""
        print(
            f"[pre-commit] 猎隼建议: {len(hits)} 个代码文件变更"
            f" ({file_list}{more})，建议运行 test-falcon 进行回归测试"
        )
        print("  触发方式: 在对话中输入「跑测试」或「猎隼体检」即可触发")


def _run_file_length_scan_advisory() -> None:
    """ADR-0088 文件行数 CI 门禁 — 全仓扫描 P0/P1 超大文件，仅告警不阻断。

    与阶段2的单文件 staged 行数检查互补：
    - 阶段2：仅检查本次暂存的单文件（快，< 1s）
    - 本函数：全仓扫描所有代码文件（全量，~5s），识别全局债务趋势
    """
    cmd = [
        sys.executable,
        str(BASE_DIR / "scripts" / "governance" / "file_length_scan.py"),
        "--json",
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=15,  # 全仓扫描约 5s，15s 足够防止挂死
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        print("[pre-commit] 文件行数全仓扫描超时（warn-only），跳过")
        return

    out = (proc.stdout or "").strip()
    if not out:
        return

    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return

    summary = data.get("summary", {})
    p0_count = summary.get("p0_count", 0)
    p1_count = summary.get("p1_count", 0)

    if p0_count == 0 and p1_count == 0:
        return  # 一切正常，静默

    print(f"\n[文件行数门禁 ADR-0088] P0={p0_count} P1={p1_count}（仅告警，不阻断）")
    for f in data.get("files", []):
        tier = f.get("tier", "")
        if tier in ("P0", "P1"):
            print(f"  {'🔴' if tier == 'P0' else '🟡'} {f['lines']:5d}行 | {f.get('ext',''):5s} | {f['path']}")
    return True


def _run_engine_taiji_anchor_gate() -> bool:
    """太极 + ADR-0041 文件头指针（硬门禁）。"""
    cmd = [
        sys.executable,
        str(BASE_DIR / "scripts" / "governance" / "check_engine_touch_has_711_anchor.py"),
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "").strip() + "\n" + (proc.stderr or "").strip()
    if out.strip():
        print(out.strip())
    if proc.returncode != 0:
        print("[pre-commit] 太极/ADR-0041 引擎头指针门禁失败（exit 1）")
        return False
    return True


def run_self_heal_ledger_schema_precommit() -> bool:
    """eng-self-heal-medic · ledger.jsonl schema 预提交校验。

    SSOT: docs/platform/SIQQIS_SYSTEM_SELF_HEAL_DESIGN.md
    SOP:  docs/sop/SELF_HEAL_MEDIC_SOP.md
    """
    cmd = [sys.executable, str(BASE_DIR / "scripts" / "governance" / "check_self_heal_ledger_schema.py")]
    proc = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "").strip() + "\n" + (proc.stderr or "").strip()
    if proc.returncode != 0:
        print("\n[self_heal_ledger_schema] ❌ schema 违规：")
        print(out[:2000])
        return False
    if proc.stdout:
        print(proc.stdout.strip())
    return True


def run_rule_draft_iron_rules_precommit() -> bool:
    """eng-sharingan · rule_draft 铁律预提交校验。

    ① source=eng-sharingan 的 draft 必须有非空 external_citations（不闭门造车）
    ② 任何 draft 的 frontmatter touches_core_identity: true → 拒（VIGIL v2 immutability）

    SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
    """
    cmd = [sys.executable, str(BASE_DIR / "scripts" / "governance" / "check_rule_draft_iron_rules.py"), "--staged-only"]
    proc = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "").strip() + "\n" + (proc.stderr or "").strip()
    if proc.returncode != 0:
        print("\n[rule_draft_iron_rules] ❌ 铁律违规（sharingan/core-identity）：")
        print(out[:2500])
        return False
    if proc.stdout:
        print(proc.stdout.strip())
    return True


def run_engine_codex_integrity_precommit() -> bool:
    """ENGINE_CODEX 完整性；integrator 模式 --strict 失败则返回 False。"""
    cmd = [sys.executable, str(BASE_DIR / "scripts" / "governance" / "check_engine_codex_integrity.py")]
    if os.environ.get("SIQQIS_GIT_GOV_MODE") == "integrator":
        cmd.append("--strict")
    proc = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "").strip() + "\n" + (proc.stderr or "").strip()
    if proc.returncode != 0:
        print("\n[engine_codex] ❌ 完整性检查失败：")
        print(out[:2500])
        return False
    if proc.stdout:
        print(proc.stdout.strip())
    return True


_CANVAS_SHARED_WORKBENCH_RE = re.compile(r"^human_review/web_ui/static/js/canvas-SharedWorkbenchModal-.*\.js$")


def check_canvas_shared_workbench_chunk_dup(staged_files: list[str]) -> bool:
    """阻止一次提交中混入多份 SharedWorkbenchModal hash chunk。"""
    matches = []
    for rel in staged_files:
        normalized = rel.replace("\\", "/")
        if _CANVAS_SHARED_WORKBENCH_RE.match(normalized):
            matches.append(normalized)
    if len(matches) <= 1:
        return True
    print("[pre-commit] ❌ 检测到多份 canvas-SharedWorkbenchModal hash chunk：")
    for rel in sorted(matches):
        print(f"  - {rel}")
    print("  请先执行: npm run clean:canvas-chunks:apply")
    return False


def needs_port_consistency_acceptance(staged_files: list[str]) -> bool:
    return any(path.replace("\\", "/") in PORT_GUARD_PATHS for path in staged_files)


def run_port_consistency_acceptance() -> bool:
    """硬门禁：重定向表/端口映射变更时，对账 port_service_map.json SSOT。"""
    cmd = [sys.executable, str(BASE_DIR / "scripts" / "governance" / "check_port_consistency.py"), "--quiet"]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=15,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        print("[端口门禁] ⏱️ 端口一致性检查超时 (>15s)，已跳过")
        return True
    except Exception as e:
        print(f"[端口门禁] ⚠️ 端口一致性检查执行失败（不阻塞）: {e}")
        return True
    if proc.returncode != 0:
        print("\n[端口门禁] ❌ 端口一致性检查失败（重定向表与 port_service_map.json SSOT 不一致）：")
        print((proc.stdout or proc.stderr or "")[:2000])
        return False
    if proc.stdout:
        print(proc.stdout.strip())
    return True


def check_dom_content_loaded_spa_drift(staged_files: list[str]) -> bool:
    """Wave A-R2 · SPA 漂位 LINT 门禁。

    只在暂存区含 templates/*.html 时触发（避免拖慢无关提交）。
    规则：SPA 受害模板（extends settings_base.html）禁用裸 DOMContentLoaded。
    合法例外：PATTERN-2 readyState 双分支 / IIFE+data-bound 幂等闸。
    SSOT：tools/lint_dom_content_loaded.py · dynamic-template-lifecycle.mdc §BANNED
    """
    # 任何 staged 文件落在 human_review/web_ui/templates/ 下都触发全量扫
    relevant = any(
        "human_review/web_ui/templates" in p.replace("\\", "/") and p.endswith(".html") for p in staged_files
    )
    # js 改动影响 settings.js SPA 注入面 · 也触发
    if not relevant:
        relevant = any(
            "human_review/web_ui/static/js" in p.replace("\\", "/") and p.endswith(".js") for p in staged_files
        )
    if not relevant:
        return True

    script = BASE_DIR / "tools" / "lint_dom_content_loaded.py"
    if not script.exists():
        return True
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
    except Exception as e:
        print(f"[pre-commit] ⚠️ DOMContentLoaded LINT 执行失败（不阻塞）: {e}")
        return True

    if proc.returncode != 0:
        print("[pre-commit] ❌ DOMContentLoaded SPA 漂位违规（Wave A-R2）：")
        print((proc.stdout or "").rstrip())
        _emit_compact_failure("dcl_spa_drift", proc.stdout or proc.stderr)
        return False
    return True


# ── SSOT Auto-Sync: 端口常量自动重生成 (auto_fix) ──
# ADR-0195 Phase 3: 当 port_service_map.json 在暂存区时自动重生成端口常量


def auto_sync_port_defaults(staged_files: list[str]) -> bool:
    """auto_fix: 若 port_service_map.json 已暂存，自动重生成端口常量+lint+文档。

    重生成后自动 git add 产物文件。若生成器失败（exit != 0）→ 硬拦阻断。
    不阻断非 SSOT 变更的 commit。
    """
    ssot_rel = "data/port_service_map.json"
    if ssot_rel not in staged_files and ssot_rel.replace("/", "\\") not in staged_files:
        return True

    generator = BASE_DIR / "scripts" / "governance" / "generate_port_defaults.py"
    if not generator.exists():
        print("[端口SSOT] ⚠️  生成器缺失，跳过自动重生成")
        return True

    print("[端口SSOT] 🔧 检测到 port_service_map.json 变更，自动重生成端口常量...")
    proc = subprocess.run(
        [sys.executable, str(generator)],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        print("[端口SSOT] ❌ 生成器失败:")
        print(proc.stderr or proc.stdout)
        return False

    # git add 产物
    generated_files = [
        "scripts/generated/port_defaults.py",
        "scripts/generated/port_lint_rules.py",
        "docs/generated/port_defaults_reference.md",
    ]
    for f in generated_files:
        fpath = BASE_DIR / f
        if fpath.exists():
            subprocess.run(
                ["git", "add", "--", f],
                cwd=str(BASE_DIR),
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                creationflags=_NO_WINDOW,
            )
    print("[端口SSOT] ✅ 端口常量已重生成并暂存")
    for line in (proc.stdout or "").strip().splitlines():
        print(f"  {line}")
    return True


# ── 端口8000漂移门禁 (hard_gate) ──
# ADR-0195: 端口8000已退役，新代码禁止硬编码8000引用
# 捕获: localhost + 退役端口 / 127.0.0.1 + 退役端口 / ":退役端口" 字面量
_CHECK_PORT8000_EXTENSIONS = frozenset({".py", ".js", ".ts", ".tsx", ".html", ".mdc", ".md", ".json", ".yaml", ".yml", ".ps1", ".sh", ".bat"})
_CHECK_PORT8000_SKIP_DIRS = frozenset({
    ".git", ".venv", "node_modules", "__pycache__", ".pytest_cache",
    "data/archive", "tests/archive",
})
# 正则: localhost / 127.0.0.1 + ":退役端口"或":退役端口"字面量（排除RETIRED/已迁移注解）
_CHECK_PORT8000_RE = re.compile(
    r'(?:localhost|127\.0\.0\.1)[:\]]8000[^\d]|["\'](?::8000[^\d]|8000["\']?\s*[,)}\]])',
)
_CHECK_PORT8000_ALLOW_RE = re.compile(
    r'(RETIRED|已迁移8001|已退役|deprecated|legacy|old_port|//\s*8000|#\s*8000|<!--\s*8000)',
)


def check_port_8000_drift(staged_files: list[str]) -> bool:
    """ADR-0195 hard_gate: 暂存区中禁止新增退役端口(8000)硬编码引用。

    扫描暂存代码文件中的 localhost + 退役端口 / 127.0.0.1 + 退役端口 / 引号+退役端口 等字面量。
    排除含 RETIRED/已迁移8001 等注解的行。
    排除 archive/test_archive 目录。

    逃生口: env SIQQIS_ALLOW_PORT_8000=1 或 commit message trailer Port-8000-OK: <reason>
    """
    if os.environ.get("SIQQIS_ALLOW_PORT_8000") == "1":
        return True

    msg = _read_commit_message()
    if re.search(r'Port-8000-OK:\s*\S', msg, re.IGNORECASE | re.MULTILINE):
        return True

    violations: list[tuple[str, str]] = []  # (file, matched_line)
    for rel in staged_files:
        norm = rel.replace("\\", "/")
        ext = Path(norm).suffix.lower()
        if ext not in _CHECK_PORT8000_EXTENSIONS:
            continue
        if any(seg in norm.split("/") for seg in _CHECK_PORT8000_SKIP_DIRS):
            continue

        full = BASE_DIR / norm
        if not full.is_file():
            continue

        try:
            lines = full.read_text(encoding="utf-8", errors="replace").splitlines()
        except (OSError, UnicodeDecodeError):
            continue

        for lineno, line in enumerate(lines, 1):
            if _CHECK_PORT8000_ALLOW_RE.search(line):
                continue
            if _CHECK_PORT8000_RE.search(line):
                violations.append((norm, f"L{lineno}: {line.strip()[:120]}"))

    if not violations:
        return True

    print(f"\n[端口8000漂移门禁] ❌ 检测到 {len(violations)} 处硬编码8000端口引用，拒绝提交：")
    for fpath, detail in violations[:10]:
        print(f"  {fpath}  {detail}")
    if len(violations) > 10:
        print(f"  ... 共 {len(violations)} 处")
    print("\n  ADR-0195: 端口8000已退役，所有新代码必须使用8001或其他已分配端口。")
    print("  修法:")
    print("    1) 将 8000 → 8001 或其他正确端口")
    print("    2) 如确需保留8000引用，在行内加注释 # RETIRED ADR-0195")
    print("    3) 应急逃生: 环境变量 SIQQIS_ALLOW_PORT_8000=1 或")
    print("       commit message 尾部加 trailer: Port-8000-OK: <reason>")
    print("")
    return False


# ── L3 门禁加固：文档追踪率预检（软警告） ──
def check_untracked_docs(staged_files: list[str]) -> bool:
    """L3 加固：检查 docs/ 下是否有未追踪的 .md 文件（软警告，不阻断提交）。

    触发条件：暂存区包含 docs/ 下的文件变更。
    """
    docs_staged = [f for f in staged_files if f.startswith("docs/") and f.endswith(".md")]
    if not docs_staged:
        return True  # 非文档提交，跳过

    try:
        import subprocess
        result = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "docs/"],
            capture_output=True, text=True, cwd=str(BASE_DIR), timeout=10, encoding="utf-8", errors="replace",
        )
        untracked = [
            f for f in result.stdout.strip().splitlines()
            if f.endswith(".md") and "_cursor_session" not in f
        ]
    except Exception:
        return True  # 检查失败不阻断

    if not untracked:
        return True

    print(f"[文档追踪率预检] ⚠️ docs/ 下有 {len(untracked)} 个未追踪 .md 文件:")
    from collections import Counter
    domain_counts: Counter = Counter()
    for f in untracked:
        parts = f.split("/")
        if len(parts) >= 2:
            domain_counts[parts[1]] += 1
    for domain, count in domain_counts.most_common(10):
        print(f"  {domain}: {count}")
    print("  建议: python scripts/governance/safe_stage.py docs/**/*.md 后一并提交")
    return True  # 软警告，始终返回 True


# ── 静态资源预压缩 (auto_fix) ──
# 风险链路: JS/CSS 源码修改 → .gz 过期 → nginx gzip_static 返回旧代码 → 修复不可见
# 本门禁自动检测暂存 static/**/*.js|.css|.mjs → 行内精准压缩 → git add 压缩产物
_STATIC_EXTENSIONS = frozenset({".js", ".css", ".mjs"})
_GZIP_COMPRESSLEVEL = 6


def _compress_if_changed(src_path: Path) -> list[str]:
    """精准压缩单个文件，仅在内容变化时写入 .gz。

    返回 written_gz — 实际写入的文件列表。
    """
    written_gz: list[str] = []

    if not src_path.is_file():
        return written_gz

    try:
        data = src_path.read_bytes()
    except OSError:
        return written_gz

    # gzip
    gz_path = Path(str(src_path) + ".gz")
    import gzip as _gzip
    new_gz_data = _gzip.compress(data, compresslevel=_GZIP_COMPRESSLEVEL)
    if not (gz_path.is_file() and gz_path.read_bytes() == new_gz_data):
        gz_path.write_bytes(new_gz_data)
        try:
            written_gz.append(str(gz_path.relative_to(BASE_DIR)))
        except ValueError:
            written_gz.append(str(gz_path))

    return written_gz


def check_static_asset_precompress(staged_files: list[str]) -> bool:
    """hard_gate: static JS/CSS 变更必须确保 .gz 同步更新。

    v1.2 (2026-06-03): 从 auto_fix(永不阻断) 升级为 hard_gate(失败即阻断)。
    背景: 4 次 .gz 过期导致前端故障，auto_fix 不够可靠，必须硬拦。

    注意: .gz 在 .gitignore 中（human_review/**/*.gz），不入库。
          本门禁在文件系统层面确保压缩产物与源码同步，不涉及 git add。

    两层校验:
      1. 行内精准压缩（auto_fix：压缩过期文件）
      2. mtime 终验：压缩后 .gz mtime 必须 ≥ 源码 mtime → 不满足则硬拦

    逃生口: 环境变量 SIQQIS_SKIP_PRECOMPRESS=1（应急，不推荐）
    """
    # 应急逃生
    if os.environ.get("SIQQIS_SKIP_PRECOMPRESS") == "1":
        print("[预压缩门禁] ⚠️ SIQQIS_SKIP_PRECOMPRESS=1 · 跳过硬拦截（应急模式）")
        try:
            from scripts.governance.escape_hatch_auditor import log_escape_hatch
            log_escape_hatch("SIQQIS_SKIP_PRECOMPRESS", reason="precompress gate bypass (emergency)", source="pre_commit_check:1433")
        except Exception:
            pass
        return True

    # 过滤暂存文件中的 static JS/CSS
    static_changed = [
        f for f in staged_files
        if Path(f).suffix.lower() in _STATIC_EXTENSIONS
        and "/static/" in f.replace("\\", "/")
    ]
    if not static_changed:
        return True

    print(f"\n[预压缩门禁·硬闸] 检测到 {len(static_changed)} 个 static JS/CSS 变更，精准重压缩...")

    total_gz = 0
    failed_files: list[str] = []

    for rel in static_changed:
        print(f"  → {rel}")
        src = BASE_DIR / rel
        if not src.is_file():
            failed_files.append(f"{rel}: 源文件不存在")
            continue
        try:
            w_gz = _compress_if_changed(src)
            total_gz += len(w_gz)
        except Exception as e:
            failed_files.append(f"{rel}: {e}")

    # ── 校验 1: 压缩是否成功 ──
    if failed_files:
        print("\n[预压缩门禁] ❌ 压缩失败，拒绝提交：")
        for msg in failed_files:
            print(f"    - {msg}")
        print("  修法: 手动运行 python human_review/web_ui/scripts/precompress_static_assets.py --all")
        return False

    summary = f"gzip updated={total_gz}"
    if total_gz == 0:
        summary = "所有压缩产物已是最新"
    print(f"  [{summary}]")

    # ── 校验 2: mtime 终验（确保 .gz 不比源码旧）──
    stale_after_fix: list[str] = []
    for rel in static_changed:
        src = BASE_DIR / rel
        if not src.is_file():
            continue
        try:
            src_mtime = src.stat().st_mtime
        except OSError:
            continue
        companion = Path(str(src) + ".gz")
        if not companion.is_file():
            stale_after_fix.append(f"{rel}.gz: 不存在")
            continue
        try:
            comp_mtime = companion.stat().st_mtime
        except OSError:
            continue
        if comp_mtime < src_mtime:
            stale_after_fix.append(f"{rel}.gz: mtime 过期 (src={src_mtime:.0f} > gz={comp_mtime:.0f})")

    if stale_after_fix:
        print("\n[预压缩门禁] ❌ 压缩后仍有过期产物，拒绝提交：")
        for msg in stale_after_fix:
            print(f"    - {msg}")
        print("  修法:")
        print("    1) python human_review/web_ui/scripts/precompress_static_assets.py --all")
        print("    2) 或启动后台监听器: python scripts/governance/static_asset_watcher.py --once")
        return False

    print(f"[预压缩门禁·硬闸] ✅ {len(static_changed)} 个文件压缩产物已同步 · 门禁通过")
    return True


def _check_orphan_increment() -> bool:
    """SSOT ADR-0226: pre-commit orphan 增量硬闸。增长>10 → 拒绝提交。"""
    manifest = BASE_DIR / "data" / "code_facts_manifest.json"
    trend_file = BASE_DIR / "data" / "governance" / "orphan_trend.jsonl"
    if not manifest.exists():
        return True  # 数据不足，放行
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        current = data.get("counts", {}).get("orphan_anchors")
        if not isinstance(current, int):
            return True
        if not trend_file.exists():
            return True
        lines = trend_file.read_text(encoding="utf-8").strip().splitlines()
        if not lines:
            return True
        last_trend = json.loads(lines[-1])
        if isinstance(last_trend.get("orphan_anchors"), int):
            prev = last_trend["orphan_anchors"]
            delta = current - prev
            threshold = 10  # ADR-0226: 收紧至10，单次提交 orphan 增长上限
            if delta > threshold:
                if os.environ.get("SIQQIS_ALLOW_ORPHAN_GROWTH"):
                    print(f"[pre-commit] ⚠️ orphan_anchors 增长 +{delta} "
                          f"({prev}→{current})，已通过 SIQQIS_ALLOW_ORPHAN_GROWTH 豁免")
                else:
                    print(f"[pre-commit] ❌ orphan_anchors 增长 +{delta} "
                          f"({prev}→{current})，超过阈值 {threshold}，拒绝提交")
                    print(f"  修法: python scripts/governance/orphan_classifier.py 后重新提交")
                    print(f"  逃生: SIQQIS_ALLOW_ORPHAN_GROWTH=1")
                    record_advisory("orphan_increment",
                        f"orphan_anchors grew by {delta} ({prev}→{current})",
                        sev="block")
                    return False  # 阻断提交
    except Exception:
        pass
    return True



def _run_cross_domain_boundary_guard(staged):
    """W4 hard_gate: services/ 跨域导入边界守卫。
    仅检查暂存或变更涉及的 services/ 域。新增顶层跨域导入 → 阻断提交。
    """
    services_staged = [f for f in staged if f.startswith('services/') and f.endswith('.py')]
    if not services_staged:
        return True
    try:
        from scripts.governance.check_cross_domain_imports import find_violations, check_against_baseline
    except ImportError:
        print('[W4 guard] 边界守卫脚本不可用，跳过（不阻断）')
        return True
    violations = find_violations()
    new_count = check_against_baseline(violations)
    if new_count > 0:
        print(f'[W4 guard] 阻断提交: 新增 {new_count} 个跨域导入违规')
        return False
    return True



def main():
    policy = load_policy()
    staged = get_staged_files()
    mode = "integrator" if os.environ.get("SIQQIS_GIT_GOV_MODE") == "integrator" else "worker"
    branch = get_current_branch() or "unknown"
    worktree = get_worktree_root()
    if staged:
        print(f"[pre-commit] mode={mode} branch={branch} worktree={worktree}")

    # P3: index lock 诊断输出（持续监控 — 锁竞争可视化）
    try:
        from scripts.governance.index_lock import get_lock_info as _lock_info
        _li = _lock_info()
        if _li.get("locked"):
            print(
                f"[pre-commit] 🔒 index lock: holder={_li.get('holder', '?')} "
                f"remaining={_li.get('remaining_seconds', '?')}s"
            )
        elif _li.get("expired"):
            print(
                f"[pre-commit] 🔓 index lock expired: holder={_li.get('holder', '?')} "
                f"elapsed={_li.get('elapsed_seconds', '?')}s (auto-cleanup on next safe_stage)"
            )
    except Exception:
        pass  # 诊断不影响门禁

    # v0.9.2 K.9.P · self_id / git_author 解析 + P2 绑定校验 warning
    self_agent_id = _resolve_self_id()
    git_author_name, git_author_email = _resolve_git_author()
    p2_ok, p2_reason = _check_git_author_binding(self_agent_id, git_author_name)
    if not p2_ok:
        print(f"[治理 WARN v0.9.2 K.9.P2] git author 与 agent_id 绑定不一致: {p2_reason}")
        print("  (SOP §K.9.P2 · 仅警告 · 不阻塞 commit · 如需强制请在 AGENT_REGISTRY 登记 expected_git_author)")
    audit_ctx = {
        "mode": mode,
        "branch": branch,
        "worktree": str(worktree) if worktree else None,
        "git_author_name": git_author_name,
        "git_author_email": git_author_email,
        "author_bind_ok": p2_ok,
        "author_bind_reason": p2_reason,
    }

    # ── 阶段 1：硬闸 + 自动修（hard_gate + auto_fix）· 索引陈旧 + 专项目录验收
    if staged:
        # 下列 return False → exit(1) 为有意硬闸（防多窗互吃/运行态污染/关键契约回滚）≠ 可维护性噪声
        # v0.8.3 先跑 mutex (治上游抢占) · 再跑 §J strict · 再跑 §I vague · 最后 runtime
        # v0.9.2 K.9.P1/P3 · 传入 audit_ctx + self_id · mutex 内部写 audit log 并支持 STRICT
        if not check_staged_ownership_conflict(staged, self_agent_id=self_agent_id, audit_ctx=audit_ctx):
            sys.exit(1)
        if not check_business_governance_salad(staged):
            sys.exit(1)
        if not check_cross_layer_salad(staged):
            sys.exit(1)
        if not check_runtime_artifacts(staged):
            sys.exit(1)
        if not check_canvas_shared_workbench_chunk_dup(staged):
            sys.exit(1)
        if not check_model_usage_unified_append_guard():
            sys.exit(1)
        if not check_dom_content_loaded_spa_drift(staged):
            sys.exit(1)
        if not auto_sync_port_defaults(staged):
            sys.exit(1)
        if not check_port_8000_drift(staged):
            sys.exit(1)
        # L3 加固：文档追踪率预检（软警告，不阻断）
        check_untracked_docs(staged)
        if needs_port_consistency_acceptance(staged) and not run_port_consistency_acceptance():
            sys.exit(1)
        check_index_staleness(staged, mode=mode)
        if not check_static_asset_precompress(staged):
            sys.exit(1)
        if not run_sovereignty_acceptance(staged):
            sys.exit(1)
        if not run_search_acceptance(staged):
            sys.exit(1)
        if not run_engine_codex_integrity_precommit():
            sys.exit(1)
        if not run_rule_draft_iron_rules_precommit():
            sys.exit(1)
        if not run_self_heal_ledger_schema_precommit():
            sys.exit(1)
        run_code_level_711_light_advisory(staged)
        if not _run_engine_taiji_anchor_gate():
            sys.exit(1)
        if not _run_cross_domain_boundary_guard(staged):
            sys.exit(1)
        if not run_both_for_precommit(staged, _read_commit_message()):
            print("[pre-commit] 设计先行 SOP 门禁失败（exit 1）")
            sys.exit(1)
        if not _run_intercept_self_desc_coverage_gate():
            print("[pre-commit] 运行时自描述 Layer1 对账失败（exit 1）")
            sys.exit(1)
        _run_awakeable_probe_advisory()
        _run_file_length_scan_advisory()
        _run_test_falcon_advisory(staged)
        # ── v2.0 ADR-0226: orphan 增量硬闸（增长>10 阻断提交）──
        if not _check_orphan_increment():
            sys.exit(1)

    # ── 阶段 2：advisory · 单文件行数（永不阻断 commit，仅记日志与债务台账）──
    if not policy:
        sys.exit(0)

    rule = policy.get("rules", {}).get("file_max_lines")
    if not rule:
        sys.exit(0)

    warn_threshold = rule.get("warn_threshold", 2000)
    block_threshold = rule.get("block_threshold", 3000)
    extensions = rule.get("scan_extensions", [".py", ".js", ".html", ".css"])
    excludes = rule.get("exclude_patterns", [])

    for rel_path in staged:
        if not any(rel_path.endswith(ext) for ext in extensions):
            continue
        if matches_exclude(rel_path, excludes):
            continue

        full_path = BASE_DIR / rel_path
        if not full_path.exists():
            continue

        lines = count_lines(full_path)
        if lines < warn_threshold:
            continue

        if lines >= block_threshold:
            sev = "debt"
            print(f"  [治理advisory] {rel_path}: {lines} 行（超过 debt 阈值 {block_threshold}，集中治理，不拦提交）")
        else:
            sev = "warn"
            print(f"  [治理advisory] {rel_path}: {lines} 行（超过 warn 阈值 {warn_threshold}，集中治理，不拦提交）")

        record_advisory(
            "file_max_lines",
            sev,
            f"{rel_path}: {lines} 行 (warn>={warn_threshold}, debt>={block_threshold})",
            path=rel_path.replace("\\", "/"),
            extra={"lines": lines, "warn_threshold": warn_threshold, "block_threshold": block_threshold},
        )

    sys.exit(0)


def _emit_compact_failure(label: str, output: str) -> None:
    session_id = str(os.environ.get("DWS_SESSION") or "global").strip() or "global"
    runtime_dir = BASE_DIR / "data" / "session_runtime" / session_id
    runtime_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_label = "".join(ch if ch.isalnum() else "_" for ch in label)[:48] or "check"
    detail_file = runtime_dir / f"precommit_fail_{safe_label}_{ts}.log"
    detail_file.write_text(output or "", encoding="utf-8")
    compact = " ".join((output or "").split())[:220]
    print(f"  摘要: {compact}")
    print(f"  详情: {detail_file.relative_to(BASE_DIR)}")


if __name__ == "__main__":
    main()
