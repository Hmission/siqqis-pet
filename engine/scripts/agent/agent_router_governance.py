"""
智能体路由器 — 变更扫描 + 治理提示生成 + 图谱保底机制。
从 agent_router.py 拆出。route 时做预飞检查，return 时做变更影响扫描。

修改前置条件:
  - 理解 graph_impact_scan 和 graph_preflight 的边遍历逻辑
  - 读取 config/governance_policy.json 中 graph_scan_relations 配置
修改约束:
  - 边类型过滤必须使用 _GRAPH_SCAN_RELS（模块级配置）
  - BFS 结果截断上限 20 个节点
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_BASE)
from utils.env_bootstrap import bootstrap

bootstrap(verbose=False)

from database.storage_bridge import storage

# graph_scan_relations: 图谱扫描时纳入的边类型（imports + calls）
_GRAPH_SCAN_RELS = ["imports", "calls"]
try:
    import json as _json

    _gov_policy = _BASE / "config" / "governance_policy.json"
    if _gov_policy.exists():
        with open(_gov_policy, "r", encoding="utf-8") as _f:
            _GRAPH_SCAN_RELS = _json.load(_f).get("graph_scan_relations", ["imports", "calls"])
except Exception:
    pass
from scripts.agent.agent_router_state import BASE_DIR

logger = logging.getLogger(__name__)

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# 智能体 → 关联模块映射（图谱 module 名）
AGENT_MODULE_MAP: dict[str, list[str]] = {
    # "liu-yi-fei": merged into qing-she-ya-tou
    "hu-mei-ren": ["dashboard", "creative"],
    "hei-xiong-jing": ["api", "services", "api_gateway", "pipeline", "agents"],
    "hong-yan": [],  # 规划智能体，不绑定特定模块
    "zhuo-mu-niao": ["tests", "scripts"],  # debug + 测试/脚本工具
    "lao-gui": ["platform"],  # 文档治理 → platform 模块
    "ye-xiao": ["config", "operations"],
    "qing-she-ya-tou": ["workflow_studio", "lab", "review", "pipeline", "agents"],
    # "chuan-shan-jia": removed
    "nv-yao": [],  # 综合协调，跨域
}


# ── 文件后缀分类 ─────────────────────────────────────
_CODE_EXTS = {".py", ".js", ".ts", ".html", ".css", ".jsx", ".tsx", ".vue"}
_DOC_EXTS = {".md", ".mdc"}
_CONFIG_EXTS = {".json", ".yaml", ".yml", ".toml"}


def scan_changed_files(base_hash: str | None = None) -> list[str]:
    """获取变更文件列表。若提供 base_hash 则只扫描该 hash 之后的变更（本轮隔离）。"""
    changed: set[str] = set()
    diff_ref = base_hash if base_hash else "HEAD"
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-only", diff_ref],
            cwd=str(BASE_DIR),
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        changed.update(f.strip() for f in out.splitlines() if f.strip())
    except Exception:
        # fallback: unstaged only
        try:
            out = subprocess.check_output(
                ["git", "diff", "--name-only"],
                cwd=str(BASE_DIR),
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            )
            changed.update(f.strip() for f in out.splitlines() if f.strip())
        except Exception:
            pass
    try:
        # untracked（始终扫描，不受 base_hash 影响）
        out = subprocess.check_output(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=str(BASE_DIR),
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        changed.update(f.strip() for f in out.splitlines() if f.strip())
    except Exception:
        pass
    return sorted(changed)


def filter_changed_files_by_pathspecs(changed_files: list[str], pathspecs: list[str] | None) -> list[str]:
    """按 route claim 的路径边界过滤 changed_files。

    pathspecs 只按仓库相对路径前缀/精确文件匹配，不解释 shell glob；这是 return
    验收边界，不是 git pathspec 语言。空 pathspecs 保留旧的全量行为。
    """
    if not pathspecs:
        return sorted({str(path).replace("\\", "/") for path in changed_files if path})

    normalized_specs: list[str] = []
    for spec in pathspecs:
        norm = str(spec or "").strip().replace("\\", "/")
        if not norm:
            continue
        while norm.startswith("./"):
            norm = norm[2:]
        normalized_specs.append(norm)
    if not normalized_specs:
        return sorted({str(path).replace("\\", "/") for path in changed_files if path})

    scoped: set[str] = set()
    for path in changed_files:
        norm_path = str(path or "").strip().replace("\\", "/")
        if not norm_path:
            continue
        for spec in normalized_specs:
            if spec.endswith("/"):
                if norm_path.startswith(spec):
                    scoped.add(norm_path)
                    break
            elif norm_path == spec or norm_path.startswith(f"{spec}/"):
                scoped.add(norm_path)
                break
    return sorted(scoped)


_UNCOMMITTED_SKIP = (".tmp_", "data/chain_logs/", "data/session/", "data\\chain_logs\\", "data\\session\\")


def _count_uncommitted() -> int:
    """统计未提交文件数，排除临时和运行时文件。"""
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(BASE_DIR),
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        # 勿对整段 out strip：首行 porcelain " M path" 的前导空格必须保留。
        lines = [l for l in out.splitlines() if l.strip()]
        filtered = []
        for l in lines:
            fname = l[3:].strip().strip('"')
            norm = fname.replace("\\", "/")
            # 与 git-governance / 多维 SOP 一致：data/** 为运行态禁提，不计入「待提交」焦虑指标
            if norm.startswith("data/"):
                continue
            if any(fname.startswith(skip) or norm.startswith(skip.replace("\\", "/")) for skip in _UNCOMMITTED_SKIP):
                continue
            filtered.append(l)
        return len(filtered)
    except Exception:
        return 0


def generate_governance_hints(changed_files: list[str]) -> dict:
    """根据变更文件列表生成治理提示。分 auto（每轮自动）和 manual（标记待办）两级。"""
    auto = {
        "doc_sync": False,  # 改了代码 → 需要 doc_governance_sync.py
        "index_update": False,  # 改了代码/文档 → 需要 build_all_indexes.py（覆盖 code_index+block_index+doc_index）
        "kb_sync": False,  # 改了知识库/智能体相关 → 需要检查 knowledge_base.json
        "d_format_check": [],  # 本轮改过的 .md 文件 → 需检查 D-FORMAT
        "git_commit_due": False,  # 未提交文件数超阈值 → 需要夜枭提交（不push）
    }
    manual = {
        "large_file_review": [],  # 接近或超过体积阈值的文件
    }

    for f in changed_files:
        path = Path(f)
        ext = path.suffix.lower()
        name = path.name.lower()

        # 代码变更 → doc_sync + index_update（code_index/block_index 需刷新）
        if ext in _CODE_EXTS:
            auto["doc_sync"] = True
            auto["index_update"] = True

        # 文档变更 → doc_sync(现已内含索引/图谱重建) + d_format_check
        if ext in _DOC_EXTS:
            auto["doc_sync"] = True
            auto["d_format_check"].append(f)

        # 知识库/智能体相关配置变更
        if name in ("knowledge_base.json", "agent_skill.py") or "skill" in f.lower():
            auto["kb_sync"] = True

        # 配置变更 → doc_sync（配置变更通常需要文档说明）
        if ext in _CONFIG_EXTS and "config" in f.lower():
            auto["doc_sync"] = True

        # 大文件检测（仅代码文件）
        if ext in _CODE_EXTS:
            full_path = BASE_DIR / f
            if full_path.exists():
                try:
                    line_count = sum(1 for _ in open(full_path, encoding="utf-8", errors="replace"))
                    if line_count > 800:
                        manual["large_file_review"].append(f"{f} ({line_count}行)")
                except Exception:
                    pass

    # ── git_commit_due 检测：未提交文件数超阈值 → 自动标记 ──
    uncommitted_count = _count_uncommitted()
    git_commit_threshold = 10  # 半自动阈值：10文件触发（低于旧的20，更早介入）
    if uncommitted_count >= git_commit_threshold:
        auto["git_commit_due"] = True
        auto["uncommitted_count"] = uncommitted_count
    else:
        auto["uncommitted_count"] = uncommitted_count

    # 压缩输出：只保留计数和信号，详情由 cmd_inspect 按需查询
    d_format_files = auto["d_format_check"]
    auto["d_format_count"] = len(d_format_files)
    auto["d_format_check"] = d_format_files[:3] if d_format_files else []  # 最多展示3个

    large_files = manual["large_file_review"]
    manual["large_file_count"] = len(large_files)
    manual.pop("large_file_review")  # 详情移至 cmd_inspect --large-files

    return {"auto": auto, "manual": manual}


# ── 图谱保底机制 ───────────────────────────────────────


def _load_graph() -> dict | None:
    """加载知识图谱 JSON（轻量，仅在需要时加载）。"""
    data = storage.load_knowledge_graph()
    return data if (data.get("nodes") or data.get("edges")) else None


def _filepath_to_node_id(filepath: str) -> str:
    """将文件路径转为图谱 node id。"""
    return "code_" + filepath.replace("/", "_").replace("\\", "_").replace(".", "_")


def graph_preflight(agent_module: str) -> dict | None:
    """预飞检查：给定智能体关联模块，返回该模块的图谱邻居概要。

    在 route 时调用，让智能体开工前就知道自己领域的关联全貌。
    返回 None 表示图谱不可用（不阻塞流程）。
    """
    graph = _load_graph()
    if not graph:
        return None

    nodes_by_id = {n["id"]: n for n in graph.get("nodes", [])}
    edges = graph.get("edges", [])

    # 找到该模块节点
    mod_id = f"mod_{agent_module}"
    if mod_id not in nodes_by_id:
        return None

    # 收集模块下所有代码文件和文档
    code_files = []
    doc_files = []
    for e in edges:
        rel = e.get("relation") or e.get("type", "")
        if e["target"] == mod_id and rel == "belongs_to":
            src = nodes_by_id.get(e["source"], {})
            if src.get("type") == "code_unit":
                code_files.append(src.get("meta", {}).get("path", ""))
            elif src.get("type") == "doc":
                doc_files.append(src.get("meta", {}).get("doc_id", ""))
        elif e["source"] == mod_id:
            tgt = nodes_by_id.get(e["target"], {})
            if tgt.get("type") == "doc":
                doc_files.append(tgt.get("meta", {}).get("doc_id", ""))

    # 找跨模块 import 依赖（本模块代码 import 了其他模块的代码）
    module_code_ids = {_filepath_to_node_id(f) for f in code_files if f}
    cross_module_deps = []
    for e in edges:
        rel = e.get("relation") or e.get("type", "")
        if rel in _GRAPH_SCAN_RELS and e["source"] in module_code_ids:
            tgt = nodes_by_id.get(e["target"], {})
            tgt_module = tgt.get("meta", {}).get("module", "")
            if tgt_module and tgt_module != agent_module:
                cross_module_deps.append(
                    {
                        "from": nodes_by_id.get(e["source"], {}).get("meta", {}).get("path", ""),
                        "to": tgt.get("meta", {}).get("path", ""),
                        "target_module": tgt_module,
                    }
                )

    result = {
        "module": agent_module,
        "code_files": len(code_files),
        "cross_module_imports": len(cross_module_deps),
    }
    if cross_module_deps:
        result["warning"] = f"本模块有 {len(cross_module_deps)} 个跨模块依赖，修改时注意影响范围"
    # cross_deps_sample 移至 cmd_inspect --preflight 按需查询
    return result


def graph_impact_scan(changed_files: list[str]) -> dict | None:
    """变更后影响扫描：基于实际变更文件，查图谱找到所有被影响的节点。

    在 return 时调用，检测变更是否跨模块、是否影响了关键节点。
    返回 None 表示图谱不可用。
    """
    graph = _load_graph()
    if not graph:
        return None

    nodes_by_id = {n["id"]: n for n in graph.get("nodes", [])}
    edges = graph.get("edges", [])

    # 构建反向邻接表（谁 import/call 了我 → 谁被我影响）
    reverse_imports: dict[str, list[str]] = {}
    for e in edges:
        rel = e.get("relation") or e.get("type", "")
        if rel in _GRAPH_SCAN_RELS:
            reverse_imports.setdefault(e["target"], []).append(e["source"])

    # 找到变更文件对应的图谱节点
    changed_code_ids = set()
    for f in changed_files:
        # 统一路径分隔符
        normalized = f.replace("\\", "/")
        node_id = _filepath_to_node_id(normalized)
        if node_id in nodes_by_id:
            changed_code_ids.add(node_id)

    if not changed_code_ids:
        return {"impact": "none", "message": "变更文件未在图谱中找到对应节点"}

    # BFS 1 层：谁 import 了变更文件
    directly_affected = set()
    for cid in changed_code_ids:
        for importer in reverse_imports.get(cid, []):
            if importer not in changed_code_ids:
                directly_affected.add(importer)

    # 检测跨模块影响
    changed_modules = set()
    for cid in changed_code_ids:
        node = nodes_by_id.get(cid, {})
        mod = node.get("meta", {}).get("module", "")
        if mod:
            changed_modules.add(mod)

    affected_modules = set()
    cross_module_affected = []
    for aid in directly_affected:
        node = nodes_by_id.get(aid, {})
        mod = node.get("meta", {}).get("module", "")
        if mod:
            affected_modules.add(mod)
            if mod not in changed_modules:
                cross_module_affected.append(
                    {
                        "file": node.get("meta", {}).get("path", aid),
                        "module": mod,
                    }
                )

    result = {
        "changed_in_graph": len(changed_code_ids),
        "directly_affected": len(directly_affected),
        "cross_module_impact": len(cross_module_affected),
    }
    if len(directly_affected) > 20:
        result["truncated"] = True
    # affected_files_sample + cross_module_details 移至 cmd_inspect --impact 按需查询
    if cross_module_affected:
        result["warning"] = (
            f"⚠ 本次变更跨模块影响 {len(cross_module_affected)} 个文件，"
            f"涉及模块: {', '.join(sorted(affected_modules - changed_modules))}"
        )
    return result


# ── 三层风险分级引擎（零 LLM token，纯规则引擎）──────────
import json as _json
import fnmatch

_RISK_RULES_PATH = BASE_DIR / "config" / "risk_rules.json"
_risk_rules_cache: dict | None = None


def _load_risk_rules() -> dict:
    """加载风险规则配置（带缓存）。"""
    global _risk_rules_cache
    if _risk_rules_cache is not None:
        return _risk_rules_cache
    if _RISK_RULES_PATH.exists():
        try:
            _risk_rules_cache = _json.loads(_RISK_RULES_PATH.read_text(encoding="utf-8"))
            return _risk_rules_cache
        except (_json.JSONDecodeError, OSError):
            pass
    # 降级默认规则
    _risk_rules_cache = {
        "levels": {
            "L1": {"actions": ["read", "search", "list", "status", "gate", "inspect"]},
            "L2": {"actions": ["write", "edit", "create", "generate", "route", "return"]},
            "L3": {"actions": ["delete", "publish", "deploy", "config_change", "rollback"]},
        },
        "file_pattern_overrides": {"L3": [], "L2": []},
        "agent_overrides": {},
    }
    return _risk_rules_cache


def assess_risk(agent_id: str, action: str, target_files: list[str] | None = None) -> dict:
    """评估操作的风险等级。零 LLM token 消耗——纯规则引擎。

    返回: {level: "L1"|"L2"|"L3", reason: str, gate_policy: str}
    """
    rules = _load_risk_rules()
    levels = rules.get("levels", {})
    file_overrides = rules.get("file_pattern_overrides", {})
    agent_overrides = rules.get("agent_overrides", {})

    # 1. 基于 action 的基线分级
    baseline = "L2"  # 默认中风险
    for level_id in ["L1", "L2", "L3"]:
        if action.lower() in levels.get(level_id, {}).get("actions", []):
            baseline = level_id
            break

    # 2. 基于 agent 的 override
    agent_cfg = agent_overrides.get(agent_id, {})
    if agent_cfg.get("default_level"):
        baseline = agent_cfg["default_level"]

    # 3. 基于文件模式的 escalation（只升不降）
    final_level = baseline
    escalation_reason = None
    if target_files:
        for fpath in target_files:
            fpath_normalized = fpath.replace("\\", "/")
            # 检查 L3 文件模式
            for pattern in file_overrides.get("L3", []):
                if fnmatch.fnmatch(fpath_normalized, pattern):
                    if final_level != "L3":
                        final_level = "L3"
                        escalation_reason = f"文件 {fpath_normalized} 匹配 L3 保护模式 {pattern}"
                    break
            # 检查 agent 级别的 escalation
            for esc_pattern in agent_cfg.get("escalate_to_L3", []):
                if fnmatch.fnmatch(fpath_normalized, esc_pattern):
                    if final_level != "L3":
                        final_level = "L3"
                        escalation_reason = f"智能体 {agent_id} 对文件 {fpath_normalized} 需 L3 审批"
                    break

    gate_policy = levels.get(final_level, {}).get("gate_policy", "execute_then_verify")

    result = {
        "level": final_level,
        "baseline": baseline,
        "gate_policy": gate_policy,
        "reason": escalation_reason or f"action={action} → {final_level}",
    }
    if escalation_reason:
        result["escalated"] = True
        result["escalated_from"] = baseline
    return result
