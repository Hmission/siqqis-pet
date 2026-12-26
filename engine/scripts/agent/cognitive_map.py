"""
认知地图 / 态势压缩器 — cognitive_map.py

功能：读取系统6索引+治理数据，压缩成 <500 token 的态势简报。
用途：鸿雁规划前的态势感知（STEP1）；任何智能体需要全局视野时调用。

CLI:
  python scripts/agent/cognitive_map.py --brief           # 全局简报
  python scripts/agent/cognitive_map.py --module <id>     # 模块简报
  python scripts/agent/cognitive_map.py --agent-roster    # 智能体阵容简报
"""

import argparse
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Optional

# 路径注入必须早于 `from siqqis_core import binds` · 否则某些宿主（例如 8099 review 服务）
# 的 sys.path 会先 resolve 到 siqqis_core/src/siqqis_core/__init__.py（只有 __version__，无 binds），
# 导致 ImportError。保证先把项目根放 sys.path 顶，走根 `siqqis_core/__init__.py` 的 re-export。
BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from siqqis_core import binds  # noqa: E402 · 必须在 sys.path 注入后

# Windows 控制台默认 GBK 代码页无法输出 →/❌ 等非 ASCII 字符（UnicodeEncodeError 崩溃），
# 统一 UTF-8 输出 + errors=replace（先例: scripts/hooks/hook_health.py）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr

    DATA = _gdr()
except Exception:
    DATA = BASE / "data"

# 模块简报：中文名 / 简称 -> module_registry.json 中的 id
_MODULE_ID_ALIASES: dict[str, str] = {
    "创编": "creative_center",
    "creative_center": "creative_center",
    "creative": "creative_center",
    "调度": "dispatch_center",
    "dispatch_center": "dispatch_center",
    "dispatch": "dispatch_center",
    "审校·剪辑台": "review_editing",
    "审校": "review_editing",
    "剪辑台": "review_editing",
    "review_editing": "review_editing",
    "review": "review_editing",
    "视频中心": "video_center",
    "video_center": "video_center",
    "video": "video_center",
}


def _resolve_module_id(raw: str, registry: dict) -> Optional[str]:
    """将 CLI 输入解析为 module_registry 中的 id。"""
    key = (raw or "").strip()
    if not key:
        return None
    if key in _MODULE_ID_ALIASES:
        return _MODULE_ID_ALIASES[key]
    for m in registry.get("modules", []):
        if m.get("id") == key or m.get("name") == key:
            return m.get("id")
    return None


def _count_md_under_roots(roots: list[str]) -> int:
    """统计 docs_roots 下 .md 文件数量（目录则递归；支持 glob 通配）。"""
    import fnmatch

    n = 0
    seen: set[Path] = set()
    for rel in roots or []:
        rel_n = rel.replace("\\", "/")
        if any(ch in rel_n for ch in "*?["):
            for p in BASE.glob(rel_n):
                if p.is_file() and p.suffix.lower() == ".md" and p not in seen:
                    seen.add(p)
                    n += 1
            continue
        p = BASE / rel
        if p.is_dir():
            for f in p.rglob("*.md"):
                if f not in seen:
                    seen.add(f)
                    n += 1
        elif p.is_file() and p.suffix.lower() == ".md" and p not in seen:
            seen.add(p)
            n += 1
    return n


def _module_deps(module_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """从 data/module_dependency_graph.json 读模块级入/出度。"""
    graph = _load_json(DATA / "module_dependency_graph.json", {})
    edges = graph.get("edges", []) if isinstance(graph, dict) else []
    deps_out = [
        {"target": e.get("target"), "weight": e.get("weight", 0)} for e in edges if e.get("source") == module_id
    ]
    deps_in = [{"source": e.get("source"), "weight": e.get("weight", 0)} for e in edges if e.get("target") == module_id]
    deps_out.sort(key=lambda x: -x["weight"])
    deps_in.sort(key=lambda x: -x["weight"])
    return deps_in, deps_out


def _is_code_noise(path: Path) -> bool:
    """字节码与噪声目录不算模块代码。

    实测：治理内核 code_files 442 里大半是 `__pycache__/*.pyc`，`code_sample` 前 12 条
    全清一色 .pyc —— 模块知识面（问谱/天观）把字节码当代码样本呈现，等于噪声冒充知识。
    排除口径与 `scripts/agent/capability_scanner.SKIP_ROOT_DIRS` 同源。
    """
    parts = {p.lower() for p in path.parts}
    if parts & {"__pycache__", "node_modules", ".git", "body-context-isolation", "third_party", "tmp"}:
        return True
    return path.suffix.lower() in (".pyc", ".pyo")


def _glob_code_files(patterns: list[str]) -> list[str]:
    """按 registry code_roots 展开 glob，返回存在的相对路径列表。"""
    out: list[str] = []
    for pat in patterns or []:
        if any(c in pat for c in "*?["):
            for p in BASE.glob(pat):
                if p.is_file() and not _is_code_noise(p):
                    try:
                        out.append(str(p.relative_to(BASE)).replace("\\", "/"))
                    except ValueError:
                        pass
        else:
            p = BASE / pat
            if p.is_file():
                if not _is_code_noise(p):
                    out.append(pat)
            elif p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and not _is_code_noise(f):
                        try:
                            out.append(str(f.relative_to(BASE)).replace("\\", "/"))
                        except ValueError:
                            pass
    return sorted(set(out))


def _module_chains(chain_map: list, module_id: str) -> list[dict[str, Any]]:
    """筛选 chain_map 中 module 列表包含本模块 id 的链路摘要。"""
    rows = []
    for ch in chain_map or []:
        mods = ch.get("module")
        if not mods:
            continue
        if isinstance(mods, str):
            mods = [mods]
        if module_id in mods:
            rows.append(
                {
                    "chain_id": ch.get("chain_id"),
                    "name": ch.get("name"),
                    "type": ch.get("type"),
                    "module_tags": mods,
                }
            )
    return rows


def _pitfalls_for_module(categories: set[str]) -> list[dict[str, Any]]:
    """从 config/exception_patterns.json 按 category 过滤 high/critical。"""
    exp_path = BASE / "config" / "exception_patterns.json"
    data = _load_json(exp_path, {})
    patterns = data.get("patterns", [])
    out = []
    for p in patterns:
        if p.get("severity") not in ("critical", "high"):
            continue
        cat = p.get("category", "")
        if categories and cat not in categories:
            continue
        out.append(
            {
                "id": p.get("id"),
                "severity": p.get("severity"),
                "category": cat,
                "auto_action": (p.get("auto_action") or "")[:120],
            }
        )
    return out[:12]


def _node_registry_hits(node_ids: list[str]) -> list[str]:
    """在 data/node_registry.json 中查找列出的节点名是否存在。"""
    if not node_ids:
        return []
    path = DATA / "node_registry.json"
    data = _load_json(path, {})
    nodes = data.get("nodes", [])
    names = set()
    for n in nodes:
        nm = n.get("name")
        if nm:
            names.add(nm)
    return [nid for nid in node_ids if nid in names]


def _compute_clarity_score(
    chain_rows: list,
    docs_total: int,
    state_path: Optional[Path],
    entry_url: Optional[str],
    node_hits: list[str],
    deps_in: Optional[list] = None,
    deps_out: Optional[list] = None,
    code_files: int = 0,
    is_aspect: bool = False,
) -> int:
    """0–100：核心 60 分（链/文档/代码/依赖）+ 可选 40 分（状态权威/入口/节点）。

    核心维度反映"这个模块是否可知"；可选维度反映"是否已形成一级门面"。
    切面型模块（is_aspect=True，如 error_handling / platform_config / message_bus）
    没有独立入口 URL 是设计使然，而非缺失。此时：
      - entry_url 的 12 分视为"不适用"，固定补足；
      - node_hits 上限放宽到 12（切面没 UI 节点也不扣分）。
    业务模块仍按原公式苛评。
    """
    score = 0
    score += min(20, len(chain_rows) * 4)
    if docs_total >= 10:
        score += 16
    elif docs_total >= 3:
        score += 11
    elif docs_total >= 1:
        score += 6
    if code_files >= 5:
        score += 12
    elif code_files >= 1:
        score += 6
    deps_total = len(deps_in or []) + len(deps_out or [])
    if deps_total >= 4:
        score += 12
    elif deps_total >= 1:
        score += 6
    score += 20 if state_path and state_path.is_file() else 0
    if is_aspect:
        score += 12
        score += 12 if node_hits else 8
    else:
        score += 12 if entry_url else 0
        score += min(8, len(node_hits) * 3)
    return min(100, score)


def _load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _ts_age(ts_str: str) -> str:
    """将 ISO 时间戳转为 '2h前' / '3d前' 等人类可读形式。"""
    if not ts_str:
        return "?"
    try:
        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        delta = datetime.now(timezone.utc) - ts
        hours = delta.total_seconds() / 3600
        if hours < 1:
            return f"{int(delta.total_seconds()/60)}m前"
        if hours < 24:
            return f"{int(hours)}h前"
        return f"{int(hours/24)}d前"
    except (ValueError, TypeError):
        return "?"


def _ts_age_seconds(ts_str: str) -> int:
    """返回时间戳到现在的秒数，失败返回 -1（前端据此判断是否可用）。"""
    if not ts_str:
        return -1
    try:
        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        return max(0, int((datetime.now(timezone.utc) - ts).total_seconds()))
    except (ValueError, TypeError):
        return -1


# ADR-0007.1 §G 治理接入：>72h 视为陈旧；cognitive_map 只投影状态、不打开 duckdb。
CODE_FACT_STALE_HOURS = 72.0


def _build_code_fact_layer(data_dir: Path) -> dict:
    """ADR-0007.1 §A DoD-5 / §G：从 ``code_facts_manifest.json`` 轻量投影状态。

    状态机：
      - ``absent``：manifest 不存在 / 解析失败（零兜底：不伪造数据）
      - ``stale``：age_hours > CODE_FACT_STALE_HOURS
      - ``present``：正常

    本函数**不打开 duckdb**（§D 解耦契约：brief 只读轻量 JSON）。
    """
    manifest_path = data_dir / "code_facts_manifest.json"
    if not manifest_path.exists():
        return {"status": "absent"}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"status": "absent", "reason": "manifest_parse_error"}

    built_at = manifest.get("built_at") or ""
    age_hours: Optional[float] = None
    try:
        if built_at:
            ts = datetime.fromisoformat(built_at.replace("Z", "+00:00"))
            age_hours = round((datetime.now(timezone.utc) - ts).total_seconds() / 3600, 2)
    except (ValueError, TypeError):
        age_hours = None

    counts = manifest.get("counts") or {}
    status = "present"
    if age_hours is not None and age_hours > CODE_FACT_STALE_HOURS:
        status = "stale"
    # ADR-0007.2 §E Wave 3：轻量投影 bindings_count / orphan_anchor_count。
    # 旧 manifest（schema < 0.2）无这两个字段，读不到时保持 None（而非 0）
    # —— None 语义是"未知"，给消费者区分"真无"与"旧数据"的余地；brief 负载本身
    # 仍保持 <500 tokens 预算。
    bindings_count = counts.get("bindings_kv")
    orphan_anchor_count = counts.get("orphan_anchors")
    return {
        "status": status,
        "age_hours": age_hours,
        "files": counts.get("files", 0),
        "symbols": counts.get("symbols", 0),
        "calls": counts.get("calls", 0),
        "schema_version": manifest.get("schema_version", "?"),
        "languages": manifest.get("languages_covered") or [],
        "duckdb_written": bool(manifest.get("duckdb_written", False)),
        "perf_violation": bool(manifest.get("perf_violation", False)),
        "bindings_count": bindings_count if isinstance(bindings_count, int) else None,
        "orphan_anchor_count": (orphan_anchor_count if isinstance(orphan_anchor_count, int) else None),
    }


def _code_fact_layer_insights(layer: dict) -> list[str]:
    """ADR-0007.1 M1 Wave 5 治理接入 —— **软告警**，不阻断（§G 不新增治理阻断）。

    规则（order-preserving）：
      absent         → 引导用户启用 code_facts；
      stale          → 建议立即重建（>72h 未更新，见 CODE_FACT_STALE_HOURS）；
      perf_violation → 全量超 DoD-8 的 90s 预算，登记以进 retro；
      duckdb_missing → 已产出但未写 DuckDB，M2 SQL 查询将无法使用（仅当 present）。
    本函数**纯函数**，零 IO，便于单测覆盖。
    """
    if not isinstance(layer, dict):
        return []
    insights: list[str] = []
    status = layer.get("status")
    if status == "absent":
        insights.append(
            "code_fact_layer_absent: 运行 "
            "`python scripts/search/build_all_indexes.py --code-facts-duckdb` "
            "启用 SQL 级代码自省（ADR-0007.1 M1）"
        )
        return insights  # absent 优先；其它字段无意义
    if status == "stale":
        age = layer.get("age_hours")
        insights.append(f"code_fact_layer_stale: {age}h 未更新 (阈值 {CODE_FACT_STALE_HOURS}h)，" "重建命令同上")
    if layer.get("perf_violation"):
        insights.append("code_fact_layer_perf_violation: 全量抽取超 90s 预算 (ADR-0007.1 DoD-8)，" "进 M1 retro")
    if status == "present" and not layer.get("duckdb_written"):
        insights.append(
            "code_fact_layer_no_duckdb: 事实层已产出但未写 DuckDB；追加 "
            "`--code-facts-duckdb` 才能被 M2 `code_fact_query.py` 以 SQL 消费"
        )
    return insights


@binds(agent="hong-yan", pipeline="situation_awareness", kg_node="cognitive_map")
def build_global_brief() -> dict:
    """构建全局态势简报（目标 <500 tokens）。"""
    # EXP-GOV-010：system_state 存在本地/NAS 双写分叉（daemon 启动时 env 解析可能分叉），
    # 所以读侧统一走 agent_inbox_utils.read_system_state_newest()，
    # 选两端中 mtime 最新那份，天然容忍任一侧陈旧。
    try:
        from scripts.agent.agent_inbox_utils import read_system_state_newest

        state = read_system_state_newest()
    except Exception:
        state = _load_json(DATA / "agent_inbox" / "system_state.json", {})
    try:
        from siqqis_core.data_service import siqqis_core_data

        scores_711 = siqqis_core_data.get_latest_711() or {}
    except Exception:
        scores_711 = {}
    doc_index = _load_json(DATA / "doc_index.json", [])
    code_index = _load_json(DATA / "code_index.json", [])
    chain_map = _load_json(DATA / "chain_map.json", [])
    # PERF-KG-LITE-01 (2026-06-05): 只读 kg_metrics.json (2.5KB) 取 node/edge 计数，
    # 不再加载全量 knowledge_graph.json (1.55GB)。siqqis 仅需治理指标，不需全图。
    kg_metrics = _load_json(DATA / "kg_metrics.json", {})
    dep_graph = _load_json(DATA / "code_dependency_graph.json", {})

    gov_score = state.get("governance_score", "?")
    last_check = _ts_age(state.get("last_governance_check", ""))
    uncommitted = state.get("uncommitted_changes", 0)
    files_scanned = state.get("files_scanned", 0)
    inbox_pending = state.get("pending_count", 0)
    uncommitted_refresh_at_iso = state.get("last_uncommitted_refresh_at", "")
    uncommitted_refresh_age = _ts_age(uncommitted_refresh_at_iso)
    uncommitted_refresh_age_s = _ts_age_seconds(uncommitted_refresh_at_iso)
    uncommitted_refresh_trigger = state.get("last_uncommitted_refresh_trigger", "")
    # 每次简报做一次轻量 live git 扫描：让硅炁显示“需提交”的实时值，
    # 避免仅依赖 daemon/post-commit 缓存导致计数滞后。
    try:
        from scripts.governance.uncommitted_changes_core import (
            collect_uncommitted_changes_metrics,
            load_uncommitted_policy_rules,
        )

        _live_metrics = collect_uncommitted_changes_metrics(
            load_uncommitted_policy_rules(),
            cwd=BASE,
        )
        if _live_metrics.get("ok"):
            uncommitted = int(_live_metrics.get("count", uncommitted) or 0)
            uncommitted_refresh_at_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            uncommitted_refresh_age = "刚刚"
            uncommitted_refresh_age_s = 0
            uncommitted_refresh_trigger = "live_scan"
    except Exception:
        pass

    over_limit = state.get("files_over_limit", [])
    block_files = [f["path"] for f in over_limit if f.get("level") == "block"]
    warn_files = [f["path"] for f in over_limit if f.get("level") == "warn"]

    avg_711 = scores_711.get("average_percentage", "?")
    rating_dist = scores_711.get("rating_distribution", {})
    modules_711 = scores_711.get("modules", [])
    weak_modules = [m["module_id"] for m in modules_711 if m.get("percentage", 100) < 60]

    _kg_counts = kg_metrics.get("counts", {})
    kg_nodes = _kg_counts.get("node_count", 0)
    kg_edges = _kg_counts.get("edge_count", 0)
    dep_modules = dep_graph.get("module_count", len(dep_graph.get("modules", [])))

    alerts = state.get("log_alerts", [])
    active_alerts = [a for a in alerts if a.get("level") in ("warn", "error")]

    brief = {
        "type": "global_brief",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "governance": {
            "score": gov_score,
            "last_check": last_check,
            "uncommitted": uncommitted,
            "files_scanned": files_scanned,
            "uncommitted_refresh_age": uncommitted_refresh_age,
            "uncommitted_refresh_age_s": uncommitted_refresh_age_s,
            "uncommitted_refresh_trigger": uncommitted_refresh_trigger,
        },
        "inbox_pending": inbox_pending,
        "711_maturity": {
            "avg_pct": avg_711,
            "ratings": rating_dist,
            "weak_modules": weak_modules,
        },
        "knowledge": {
            "docs": len(doc_index),
            "code_entries": len(code_index),
            "chains": len(chain_map),
            "kg_nodes": kg_nodes,
            "kg_edges": kg_edges,
            "dep_modules": dep_modules,
        },
        "health": {
            "block_files": len(block_files),
            "warn_files": len(warn_files),
            "active_alerts": len(active_alerts),
        },
    }

    # ── L3-3: Guardian AI 健康诊断 ─────────────────────────────────────────
    tick_dir = BASE / "data" / "guardian" / "ticks"
    try:
        tick_files = sorted(tick_dir.glob("tick_*.json"), reverse=True)
    except Exception:
        tick_files = []
    guardian_ai: dict[str, Any] = {"available": False}
    if tick_files:
        try:
            latest_tick = json.loads(tick_files[0].read_text(encoding="utf-8"))
            ai_step = latest_tick.get("steps", {}).get("ai_health_diagnosis")
            if ai_step and ai_step.get("called"):
                tick_time = latest_tick.get("tick_time", "")
                tick_no = latest_tick.get("tick_no", 0)
                diag = ai_step.get("diagnosis") or {}
                guardian_ai = {
                    "available": True,
                    "severity": diag.get("severity", ai_step.get("severity", "normal")),
                    "summary": diag.get("summary", ""),
                    "root_cause_hypothesis": diag.get("root_cause_hypothesis", ""),
                    "affected_modules": diag.get("affected_modules", [])[:5],
                    "recommended_actions": diag.get("recommended_actions", [])[:3],
                    "confidence": diag.get("confidence"),
                    "age_seconds": _ts_age_seconds(tick_time) if tick_time else 0,
                    "model": ai_step.get("model"),
                    "latency_ms": ai_step.get("latency_ms"),
                    "tokens": ai_step.get("tokens"),
                    "kg_blasts_count": len(ai_step.get("kg_blasts", [])),
                    "tick_no": tick_no,
                }
        except Exception:
            guardian_ai = {"available": False, "error": "parse_failed"}
    brief["health"]["guardian_ai"] = guardian_ai

    node_reg_path = DATA / "node_registry.json"
    if node_reg_path.exists():
        try:
            node_reg = json.loads(node_reg_path.read_text(encoding="utf-8"))
            brief["node_registry"] = {
                "total": node_reg.get("total_nodes", 0),
                "doc_coverage": node_reg.get("coverage_stats", {}),
                "stale": False,
            }
        except Exception:
            brief["node_registry"] = {"total": 0, "stale": True}
    else:
        brief["node_registry"] = {"total": 0, "stale": True}

    state_topo_path = DATA / "state_topology_index.json"
    if state_topo_path.exists():
        try:
            st = json.loads(state_topo_path.read_text(encoding="utf-8"))
            brief["state_topology"] = {
                "total_nodes": st.get("summary", {}).get("total_nodes", len(st.get("nodes", []))),
                "by_storage": st.get("summary", {}).get("by_storage", {}),
                "causal_chains": len(st.get("causal_chains", [])),
                "known_failure_count": sum(len(n.get("known_failures", [])) for n in st.get("nodes", [])),
            }
        except Exception:
            brief["state_topology"] = {"total_nodes": 0, "stale": True}
    else:
        brief["state_topology"] = {"total_nodes": 0, "missing": True}

    if block_files:
        brief["health"]["block_list"] = block_files[:3]
    if active_alerts:
        brief["health"]["alert_summary"] = [f"{a['file']}({a.get('level','?')})" for a in active_alerts[:3]]

    mk_report = DATA / "module_knowledge_report.json"
    if mk_report.exists():
        try:
            mk = json.loads(mk_report.read_text(encoding="utf-8"))
            sm = mk.get("summary", {})
            cov = mk.get("coverage", {})
            brief["module_knowledge"] = {
                "verdict": mk.get("verdict", "?"),
                "module_count": sm.get("module_count", 0),
                "avg_clarity": sm.get("avg_clarity", 0),
                "min_clarity": sm.get("min_clarity", 0),
                "min_clarity_module": sm.get("min_clarity_module", "?"),
                "coverage_ratio": cov.get("ratio", 0),
                "generated_at": mk.get("generated_at", ""),
                "age_hours": _ts_age(mk.get("generated_at", "")),
                "fix_cmd": "python scripts/platform/module_knowledge_sop.py",
            }
        except Exception:
            brief["module_knowledge"] = {"status": "parse_error"}
    else:
        brief["module_knowledge"] = {
            "status": "missing",
            "fix_cmd": "python scripts/platform/module_knowledge_sop.py",
        }

    insights = []
    # 2026-09-19：node_doc_gap 洞察撤下——data/node_registry.json 的 135 节点属业务仓
    # OneTake VACE 生产智能体（2026-09-07 母/业务仓分域定调：该面已从 52 项全检移除、
    # 不回流母仓治理面；业务面如需 SSOT 回归由 OneTake 仓自治）。此处为分域漏网残留：
    # 业务面新鲜度不得混入母仓简报洞察。（node_registry 数据段保留供查询展示，不产报警）
    chains = brief.get("knowledge", {}).get("chains", 0)
    if chains < 30:
        insights.append(f"chain_gap: 仅 {chains} 条链路，建议更新 SYSTEM_CHAIN_MAP.md")
    mk = brief.get("module_knowledge", {})
    if mk.get("status") == "missing":
        insights.append("module_knowledge_missing: 跑 scripts/platform/module_knowledge_sop.py")
    elif mk.get("verdict") == "FAIL":
        # 2026-09-21 P2（MOLT）：UNEVALUATED 不报（未喂养的知识模型不苛评）；
        # 只报真 FAIL。狼来了止血（消息总线=18 天天报而无人能修）。
        insights.append(
            f"module_clarity_fail: 最弱模块 {mk.get('min_clarity_module','?')}={mk.get('min_clarity',0)}"
        )
    # ADR-0007.1 M1 Wave 5：code_fact_layer 软告警（absent/stale/perf/no-duckdb）
    insights.extend(_code_fact_layer_insights(brief.get("code_fact_layer", {})))
    if insights:
        brief["insights"] = insights

    # high_severity_pitfalls: 从 exception_patterns 中取 critical/high 陷阱
    exp_path = BASE / "config" / "exception_patterns.json"
    exp_data = _load_json(exp_path, {})
    patterns = exp_data.get("patterns", [])
    high_pitfalls = [
        {
            "id": p["id"],
            "severity": p["severity"],
            "category": p.get("category", ""),
            "auto_action": p.get("auto_action", "")[:80],
        }
        for p in patterns
        if p.get("severity") in ("critical", "high")
    ]
    brief["high_severity_pitfalls"] = high_pitfalls

    # 声明漂移（§9.7：仅 count + top3 id，不全量展开）
    # T3-A TTL：报告超过 24h 视为 stale，消费者应忽略 count 并触发重建
    _DRIFT_TTL_HOURS = 24.0
    _ps_path = DATA / "governance" / "pseudo_stability_report.json"
    if _ps_path.exists():
        try:
            _ps = json.loads(_ps_path.read_text(encoding="utf-8"))
            _items = _ps.get("drift_items") or []
            _gen_at = _ps.get("generated_at", "")
            _age_s = _ts_age_seconds(_gen_at)
            _age_h = round(_age_s / 3600, 2) if _age_s >= 0 else None
            _is_stale = _age_h is not None and _age_h > _DRIFT_TTL_HOURS
            brief["declaration_drift"] = {
                "count": len(_items),
                "top3": [str(x.get("drift_id", "")) for x in _items[:3]],
                "by_severity": (_ps.get("summary") or {}).get("by_severity", {}),
                "age_hours": _age_h,
                "stale": _is_stale,
            }
        except Exception:
            brief["declaration_drift"] = {"count": 0, "top3": [], "stale": True}
    else:
        brief["declaration_drift"] = {"count": 0, "missing": True}

    # 代码事实层（ADR-0007.1 §A DoD-5 / §G）：轻量投影 code_facts_manifest.json。
    # manifest 不存在时 status=absent 不阻断 brief 输出（§G：不新增治理阻断）。
    brief["code_fact_layer"] = _build_code_fact_layer(DATA)

    # 设置中心「系统管理」十页（module_registry.settings_pages）
    brief["settings_pages"] = {"count": 0, "pages": []}
    for _mrp in (DATA / "module_registry.json", BASE / "data" / "module_registry.json"):
        if not _mrp.exists():
            continue
        try:
            _mr = json.loads(_mrp.read_text(encoding="utf-8"))
            _pgs = (_mr.get("settings_pages") or {}).get("pages") or {}
            if not _pgs:
                continue
            _out = []
            for _pid in sorted(_pgs.keys()):
                _meta = _pgs[_pid] or {}
                _out.append(
                    {
                        "kind": "settings_page",
                        "page_id": _pid,
                        "route": _meta.get("route", ""),
                        "layer": _meta.get("layer", ""),
                    }
                )
            brief["settings_pages"] = {"count": len(_out), "pages": _out}
            break
        except Exception:
            continue

    return brief


def build_module_brief(module_id: str) -> dict:
    """构建单模块态势简报（module_registry + chain_map + 文档/陷阱/节点）。"""
    registry = _load_json(DATA / "module_registry.json", {})
    resolved = _resolve_module_id(module_id, registry)
    if not resolved:
        return {
            "type": "module_brief",
            "error": "unknown_module",
            "module_id": module_id,
            "hint": "使用 id（creative_center）或中文名（创编）；见 data/module_registry.json",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    mod: Optional[dict] = None
    for m in registry.get("modules", []):
        if m.get("id") == resolved:
            mod = m
            break
    if not mod:
        return {
            "type": "module_brief",
            "error": "module_not_in_registry",
            "module_id": resolved,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    try:
        from siqqis_core.data_service import siqqis_core_data

        scores_711 = siqqis_core_data.get_latest_711() or {}
    except Exception:
        scores_711 = {}

    module_score = None
    for m in scores_711.get("modules", []):
        mid = m.get("module_id")
        if mid == resolved or mid == mod.get("name") or mid == module_id:
            module_score = m
            break

    code_index = _load_json(DATA / "code_index.json", [])

    code_roots = mod.get("code_roots") or []
    module_files = _glob_code_files(code_roots)
    if not module_files:
        if isinstance(code_index, dict):
            legacy_paths = [p for p in code_index if isinstance(p, str) and p.startswith(resolved + "/")]
        else:
            legacy_paths = []
            for e in code_index or []:
                if not isinstance(e, dict):
                    continue
                if e.get("module") == resolved or str(e.get("path", "")).startswith(resolved + "/"):
                    p = e.get("path")
                    if p:
                        legacy_paths.append(p)
        module_files = legacy_paths

    deps_in, deps_out = _module_deps(resolved)

    chain_map = _load_json(DATA / "chain_map.json", [])
    chain_rows = _module_chains(chain_map if isinstance(chain_map, list) else [], resolved)

    docs_roots = mod.get("docs_roots") or []
    docs_count = _count_md_under_roots(docs_roots)
    ref_roots = mod.get("docs_reference_roots") or []
    docs_ref_count = _count_md_under_roots(ref_roots) if ref_roots else 0
    docs_total = docs_count + docs_ref_count

    state_rel = mod.get("state_authority_doc") or ""
    state_path = (BASE / state_rel) if state_rel else None
    entry_url = mod.get("entry_url") or ""

    pit_cats = set(mod.get("pitfall_categories") or [])
    pitfalls = _pitfalls_for_module(pit_cats)

    node_hits = _node_registry_hits(mod.get("node_registry_ids") or [])

    clarity_score = _compute_clarity_score(
        chain_rows,
        docs_total,
        state_path,
        entry_url,
        node_hits,
        deps_in=deps_in,
        deps_out=deps_out,
        code_files=len(module_files) if isinstance(module_files, list) else 0,
        is_aspect=bool(mod.get("aspect")),
    )

    brief: dict[str, Any] = {
        "type": "module_brief",
        "module_id": resolved,
        "display_name": mod.get("name", resolved),
        "tier": mod.get("tier", ""),
        "resolved_from": module_id if module_id != resolved else None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "entry_url": entry_url,
        "state_authority": state_rel if state_path and state_path.is_file() else state_rel,
        "state_authority_exists": bool(state_path and state_path.is_file()),
        "docs_roots": docs_roots,
        "docs_count": docs_count,
        "docs_reference_count": docs_ref_count,
        "docs_total": docs_total,
        "chains": chain_rows,
        "chain_count": len(chain_rows),
        "code_files": len(module_files) if isinstance(module_files, list) else 0,
        "code_sample": module_files[:12] if isinstance(module_files, list) else [],
        "deps_in": deps_in[:10],
        "deps_out": deps_out[:10],
        "node_registry_hits": node_hits,
        "pitfalls": pitfalls,
        "clarity_score": clarity_score,
    }

    if mod.get("entry_sop_doc"):
        brief["entry_sop_doc"] = mod["entry_sop_doc"]
    if mod.get("docs_reference_roots"):
        brief["docs_reference_roots"] = mod["docs_reference_roots"]

    if module_score:
        brief["711"] = {
            "percentage": module_score.get("percentage", "?"),
            "rating": module_score.get("rating", "?"),
            "owner": module_score.get("owner", "?"),
            "weak_dims": [k for k, v in (module_score.get("scores") or {}).items() if v < 3],
        }

    # D10.4: creative_center 专属 — 附五闸仪表盘摘要（若可用）
    if resolved == "creative_center":
        qg_summary = _load_quality_gate_summary()
        if qg_summary:
            brief["quality_gate"] = qg_summary

    return brief


def _load_quality_gate_summary() -> Optional[dict]:
    """读取 data/creative/quality_gate_dashboard.json，返回轻量摘要供 brief 使用。"""
    dash_path = DATA / "creative" / "quality_gate_dashboard.json"
    if not dash_path.exists():
        # ADR-0380 W2：该产物由 scripts/creative/aggregate_quality_gate_dashboard.py 生成，
        # 而脚本已迁 onetake-mvp（归属声明见 config/repo_registry.json owns_domains）。
        # 本模块是 print(json.dumps(...)) 的 JSON 输出工具、无 logging，故不把"原因"打进
        # 日志（会污染 JSON 契约），而是**在 brief 里放一个显式状态字段** ——
        # 让「业务面坏了」与「业务不属母仓域」在观测面上长成两个样子。
        # 实测全仓（含前端 JS/HTML）无任何 quality_gate 读点，新增键不破既有契约。
        try:
            from utils.repo_identity import foreign_domain_reason

            why = foreign_domain_reason(dash_path) or "无人声明归属 → 需查写者"
        except Exception:  # noqa: BLE001 - 解析器坏了不该带崩 brief
            why = "归属解析失败（utils.repo_identity 不可用）"
        return {"status": "not_owned" if why.startswith("not_owned:") else "missing",
                "reason": why,
                "dashboard_path": "data/creative/quality_gate_dashboard.json"}
    dash = _load_json(dash_path, {})
    if not isinstance(dash, dict):
        return None
    win_all = (dash.get("windows") or {}).get("all") or {}
    gates = win_all.get("gates") or {}
    summary = {
        "dashboard_path": "data/creative/quality_gate_dashboard.json",
        "generated_at_iso": dash.get("generated_at_iso", ""),
        "events_total": dash.get("events_total", 0),
        "health": dash.get("health") or {},
        "gate_stats": {
            gid: {
                "total": (gates.get(gid) or {}).get("total", 0),
                "pass_rate": (gates.get(gid) or {}).get("pass_rate"),
                "hard_fail_rate": (gates.get(gid) or {}).get("hard_fail_rate"),
            }
            for gid in ("qg1", "qg2", "qg3", "qg4", "qg5")
        },
        "can_submit_rate": ((gates.get("qg5") or {}).get("can_submit_rate")),
        "recent_hard_fails_count": len(dash.get("recent_hard_fails") or []),
    }
    return summary


def build_agent_roster() -> dict:
    """构建智能体阵容简报。"""
    sys.path.insert(0, str(BASE))
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    roster = []
    for aid, info in AGENT_REGISTRY.items():
        roster.append(
            {
                "id": aid,
                "name": info["name"],
                "desc": info["description"],
                "keywords_count": len(info.get("keywords", [])),
            }
        )
    return {
        "type": "agent_roster",
        "count": len(roster),
        "agents": roster,
    }


def main():
    sys.path.insert(0, str(BASE))
    from utils.env_bootstrap import bootstrap

    bootstrap()
    parser = argparse.ArgumentParser(description="认知地图 / 态势压缩器")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--brief", action="store_true", help="全局态势简报")
    group.add_argument("--module", type=str, help="模块态势简报")
    group.add_argument("--agent-roster", action="store_true", help="智能体阵容简报")

    args = parser.parse_args()

    if args.brief:
        result = build_global_brief()
    elif args.module:
        result = build_module_brief(args.module)
    elif args.agent_roster:
        result = build_agent_roster()
    else:
        parser.print_help()
        sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))

    # 思维面包屑：记录实际执行，供谛听审计验证
    try:
        from scripts.agent.thinking_breadcrumb import drop_breadcrumb

        mode = "brief" if args.brief else f"module:{args.module}" if args.module else "roster"
        drop_breadcrumb("cognitive_map", mode)
    except Exception:
        pass


if __name__ == "__main__":
    main()
