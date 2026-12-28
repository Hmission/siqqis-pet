"""Star Map Query CLI · 把 nodes.jsonl / edges.jsonl 做成可查询的图。

从"造图（build_starmap_projection）"升级到"用图"。提供四类查询回答
奴家 & 专工的日常三问（我是谁 / 我有什么 / 我此刻健康如何）中的"什么"维度：

子命令
──────
- orphans [--kind cap|panel|signal|doc|all]
    列出没有任何入/出边的节点（信息孤岛）。默认 all。

- panel-chain <panel_id> [--depth N]
    从 panel 反向走信号链：panel →(observed_by/consumes)→ capability
    →(depends_on/feeds^-1)→ upstream capabilities。默认 depth=3。

- cap-impact <cap_id> [--depth N]
    正向走影响面：capability →(feeds/observed_by)→ downstream + panels。

- subgraph <ref> [--depth N]
    任意节点 N 跳邻域（双向）。输出 DOT / 列表 / 摘要。

- summary
    全图一屏：节点/边分布 · 孤儿数 · 最深链 · 最高出入度节点。

- health
    结构分（五分项加权 0-100 · 四级评级 A/B/C/D）与证据分**并列** ·
    读取派生 artifact data/starmap/probe_execution.json · 证据 UNKNOWN 时
    overall_grade=UNKNOWN（结构 grade 仍可见，grade_scope=structural）。

- evidence-run
    只读探针执行器 · 只跑安全集合（file_exists/file_fresh/file_nonempty/
    file_lines/json_field/glob_count/function_exists）· 结果原子写入
    data/starmap/probe_execution.json · unsafe/网络/DB/写探针一律
    NOT_RUN(unsafe_method)，绝不代跑。file_exists 记 existence 证据，不算 liveness。

- next-actions [--top N]
    反向引用推荐引擎 · 按 reverse_references 降序 · Top N 孤儿治理队列；
    证据 UNKNOWN 时追加 evidence_gap 候选（缺探针/缺 711/未执行），不凑数量。

- snapshot [--event snapshot|build|manual|ci|pre-commit|shift-open|shift-close] [--note "..."]
    读当前 health + 上次 timeline 末条 · 计算 delta · 追加一条到
    data/governance/starmap_timeline.jsonl（append-only 时序记忆）。
    auto-snapshot 走 event=snapshot（ADR-0400 D3：只重打分，不重建图）。

- trend [--last N] [--days D]
    读 timeline · 展示健康分/孤儿/边走势 · 回落告警。

- gate --added-caps <id1,id2,...> [--new-files <f1,f2,...>]
    pre-commit / CI 守卫 · 检查新增能力是否骨架合规
    （upstream/downstream 至少各 1 条且能解析到已登记能力）· 违规 exit=1。

- digest [--top-actions N] [--trend-last M]
    紧凑型星图健康摘要 · 供 active_snapshot / governance_packet / shift-opening
    三面共消费。JSON 格式，非终端人读。健康分 + 级别 + 最近 M 条 trend
    + Top N next-actions + 新鲜度指示。

- autofix [--top N] [--min-confidence F] [--dry-run]
    L7 自演化 · 对 Top N 孤儿 AST 扫源文件 import 关系 + 反向引用 · 生成
    upstream/downstream 候选 patch 提案到 data/governance/starmap_autofix_proposals/
    · 只写 JSON 提案 · 不自动改代码 · 应用请人工 review 后 StrReplace。

- timeline-rotate [--older-than-days D] [--dry-run]
    L7 长期 retention · 把 D 天前 timeline 记录归档到
    data/governance/starmap_timeline_archive/YYYYMM.jsonl.gz · 保主 timeline 常绿。

用例
────
  python scripts/governance/starmap_query.py orphans --kind capability
  python scripts/governance/starmap_query.py panel-chain writer_liveness_monitor
  python scripts/governance/starmap_query.py cap-impact governance_writer_liveness_registry
  python scripts/governance/starmap_query.py subgraph governance_health_check --depth 2
  python scripts/governance/starmap_query.py summary
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Iterable

# L6 (2026-08-09): 项目根 sys.path 自注入 — 裸调用时 import scripts.* 不再依赖外部 PYTHONPATH。
_SCRIPT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent.parent
if str(_SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_ROOT))

# W6a (2026-11-26): 证据面已拆到同目录 starmap_evidence.py。本文件只保留 CLI 与汇总，
# 并重导出证据面对象作为 facade —— 既有测试/工具（governance_packet、
# session_mind_snapshot、按文件 spec 装载的 tests）继续从 starmap_query 取到同一对象。
_GOVERNANCE_DIR = Path(__file__).resolve().parent
if str(_GOVERNANCE_DIR) not in sys.path:
    sys.path.insert(0, str(_GOVERNANCE_DIR))

from starmap_evidence import (  # noqa: E402
    EVIDENCE_RUN_HINT,
    EXISTENCE_PROBE_METHODS,
    PROBE_EXECUTION_REL,
    SAFE_PROBE_METHODS,
    _EVIDENCE_GAP_PRIORITY,
    _MEMORY_FORBIDDEN_EDGE,
    _MEMORY_SEMANTIC_CONTRACT,
    _atomic_write_json,
    _check_memory_semantic_alignment,
    _collect_unknown_reasons,
    _compute_evidence_health,
    _empty_probe_counts,
    _execute_probes,
    _execution_strength,
    _implemented_probe_methods,
    _load_probe_execution,
    _merge_probe_results,
    _probe_artifact_meta,
    _probe_execution_path,
    _probe_strength,
    _summarize_probe_results,
    _utc_stamp,
)


def _repo_root() -> Path:
    p = Path(__file__).resolve()
    for parent in [p, *p.parents]:
        if (parent / "data" / "starmap" / "nodes.jsonl").exists():
            return parent
        if (parent / "docs" / "design" / "organ_manifest.json").exists():
            return parent
    raise RuntimeError("cannot locate repo root (data/starmap/nodes.jsonl or docs/design/organ_manifest.json not found)")


def _graph_from_manifest(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """单发行包无 data/starmap 时，从 organ_manifest 生成产品图谱（SSOT=器官清单）。"""
    manifest = json.loads((root / "docs" / "design" / "organ_manifest.json").read_text(encoding="utf-8"))
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_routes: set[str] = set()
    for organ in manifest.get("organs") or []:
        oid = str(organ.get("id") or "").strip()
        if not oid:
            continue
        oref = f"organ:{oid}"
        nodes.append({
            "ref": oref, "kind": "organ", "name": organ.get("name") or oid,
            "status": organ.get("status"), "source": "docs/design/organ_manifest.json",
        })
        for route in organ.get("routes") or []:
            r = str(route).strip()
            if not r:
                continue
            rref = f"route:{r}"
            if r not in seen_routes:
                nodes.append({"ref": rref, "kind": "route", "name": r, "source": "docs/design/organ_manifest.json"})
                seen_routes.add(r)
            edges.append({"from": oref, "to": rref, "kind": "exposes"})
    for route in manifest.get("core_routes") or []:
        r = str(route).strip()
        if not r:
            continue
        rref = f"route:{r}"
        if r not in seen_routes:
            nodes.append({"ref": rref, "kind": "route", "name": r, "source": "docs/design/organ_manifest.json"})
            seen_routes.add(r)
        if not any(e["to"] == rref for e in edges):
            edges.append({"from": "organ:life.service", "to": rref, "kind": "exposes"})
    return nodes, edges


def _load_graph() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    root = _repo_root()
    np = root / "data/starmap/nodes.jsonl"
    ep = root / "data/starmap/edges.jsonl"
    if np.exists() and ep.exists():
        nodes = [json.loads(l) for l in np.open(encoding="utf-8") if l.strip()]
        edges = [json.loads(l) for l in ep.open(encoding="utf-8") if l.strip()]
        return nodes, edges
    return _graph_from_manifest(root)


def _build_index(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    """by_ref: ref→node; out_edges: from_ref→[edge]; in_edges: to_ref→[edge]"""
    by_ref: dict[str, dict[str, Any]] = {}
    for n in nodes:
        ref = str(n.get("ref") or "")
        if ref and ref not in by_ref:
            by_ref[ref] = n
    out_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    in_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        frm = str(e.get("from") or "")
        to = str(e.get("to") or "")
        if frm:
            out_edges[frm].append(e)
        if to:
            in_edges[to].append(e)
    return by_ref, out_edges, in_edges


# ─────────────────────────────────────────────────────────────
# 子命令实现
# ─────────────────────────────────────────────────────────────
def cmd_orphans(args: argparse.Namespace) -> int:
    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)
    wanted_kind = args.kind if args.kind != "all" else None

    orphans: list[dict[str, Any]] = []
    for n in nodes:
        ref = str(n.get("ref") or "")
        if not ref:
            continue
        k = str(n.get("kind") or "")
        if wanted_kind and k != wanted_kind:
            continue
        if not out_edges.get(ref) and not in_edges.get(ref):
            orphans.append(n)

    if args.json:
        print(json.dumps({"total": len(orphans), "orphans": orphans}, ensure_ascii=False, indent=2))
        return 0

    print(f"[orphans · kind={args.kind} · total={len(orphans)}]")
    by_kind: dict[str, list[str]] = defaultdict(list)
    for n in orphans:
        by_kind[str(n.get("kind"))].append(str(n.get("ref")))
    for k in sorted(by_kind):
        items = sorted(by_kind[k])
        print(f"  {k} × {len(items)}")
        for r in items:
            print(f"    - {r}")
    return 0


def _walk(
    start: str,
    out_edges: dict[str, list[dict[str, Any]]],
    in_edges: dict[str, list[dict[str, Any]]],
    depth: int,
    direction: str,  # "down" | "up" | "both"
) -> list[tuple[int, dict[str, Any]]]:
    """BFS walk, yield (depth, edge)."""
    visited: set[str] = {start}
    results: list[tuple[int, dict[str, Any]]] = []
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    while queue:
        node_ref, d = queue.popleft()
        if d >= depth:
            continue
        neighbors: list[dict[str, Any]] = []
        if direction in ("down", "both"):
            neighbors.extend(out_edges.get(node_ref, []))
        if direction in ("up", "both"):
            neighbors.extend(in_edges.get(node_ref, []))
        for e in neighbors:
            results.append((d + 1, e))
            nxt = e["to"] if e["from"] == node_ref else e["from"]
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, d + 1))
    return results


def _fmt_edge(e: dict[str, Any], arrow: str = "→") -> str:
    return f"{e['from']} --{e['kind']}{arrow} {e['to']}"


def cmd_panel_chain(args: argparse.Namespace) -> int:
    nodes, edges = _load_graph()
    by_ref, out_edges, in_edges = _build_index(nodes, edges)
    if args.panel_id not in by_ref:
        print(f"[panel-chain] 未找到 panel '{args.panel_id}'", file=sys.stderr)
        return 2
    if by_ref[args.panel_id].get("kind") != "panel":
        print(f"[panel-chain] '{args.panel_id}' 不是 panel 节点", file=sys.stderr)
        return 2

    walks = _walk(args.panel_id, out_edges, in_edges, args.depth, "up")
    if args.json:
        print(
            json.dumps(
                {"panel": args.panel_id, "depth": args.depth, "chain": walks},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[panel-chain · {args.panel_id} · depth={args.depth}]")
    for d, e in walks:
        prefix = "  " * d
        print(f"{prefix}({d}) {_fmt_edge(e, '↑')}")
    print(f"总计 {len(walks)} 条上游边")
    return 0


def cmd_cap_impact(args: argparse.Namespace) -> int:
    nodes, edges = _load_graph()
    by_ref, out_edges, in_edges = _build_index(nodes, edges)
    if args.cap_id not in by_ref:
        print(f"[cap-impact] 未找到 capability '{args.cap_id}'", file=sys.stderr)
        return 2

    walks = _walk(args.cap_id, out_edges, in_edges, args.depth, "down")
    if args.json:
        print(
            json.dumps(
                {"cap": args.cap_id, "depth": args.depth, "impact": walks},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[cap-impact · {args.cap_id} · depth={args.depth}]")
    for d, e in walks:
        prefix = "  " * d
        print(f"{prefix}({d}) {_fmt_edge(e)}")
    print(f"总计 {len(walks)} 条影响边")
    return 0


def cmd_subgraph(args: argparse.Namespace) -> int:
    nodes, edges = _load_graph()
    by_ref, out_edges, in_edges = _build_index(nodes, edges)
    if args.ref not in by_ref:
        print(f"[subgraph] 未找到节点 '{args.ref}'", file=sys.stderr)
        return 2

    walks = _walk(args.ref, out_edges, in_edges, args.depth, "both")
    nbr_refs: set[str] = {args.ref}
    for _, e in walks:
        nbr_refs.add(e["from"])
        nbr_refs.add(e["to"])

    sub_nodes = [by_ref[r] for r in nbr_refs if r in by_ref]
    sub_edges_keys = {e["id"] for _, e in walks}
    sub_edges = [e for _, e in walks]

    if args.json:
        print(
            json.dumps(
                {
                    "center": args.ref,
                    "depth": args.depth,
                    "nodes": sub_nodes,
                    "edges": sub_edges,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[subgraph · center={args.ref} · depth={args.depth}]")
    print(f"节点 × {len(sub_nodes)}")
    for n in sub_nodes:
        marker = "★" if n.get("ref") == args.ref else " "
        print(f"  {marker} [{n.get('kind')}] {n.get('ref')}")
    print(f"边 × {len(sub_edges_keys)}")
    for e in sub_edges:
        print(f"  {_fmt_edge(e)}")
    return 0


def _compute_health(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    in_edges: dict[str, list[dict[str, Any]]],
    drift_report: dict[str, Any] | None = None,
    probe_artifact: dict[str, Any] | None = None,
    probe_artifact_error: str | None = None,
) -> dict[str, Any]:
    """星图健康分 · 五分项加权 · 每项 0-100 · 总分加权 0-100。

    分项定义（以「骨架连通 + 治理清洁 + 结构均衡」为核心价值观）：

    1. connectivity  (权重 0.30): (总节点 - 孤儿) / 总节点 · 连通率
    2. spine_density (权重 0.20): 边数 / (节点数 × 1.0) · 目标 ≥ 1.0 边/节点
    3. hub_balance   (权重 0.15): 1 - max_in_degree / total_in_edges · 避免单点巨瘤
    4. drift_clean   (权重 0.20): 1 - total_drifts / total_nodes · 漂移清洁度
    5. dim_balance   (权重 0.15): 1 - stddev(dim_orphan_rate) · 维度均衡度

    语义：80+ 健康 · 60-80 亚健康 · <60 告警
    """
    import math

    total_nodes = len(nodes)
    total_edges = len(edges)

    orphan_count = 0
    for n in nodes:
        ref = str(n.get("ref") or "")
        if ref and not out_edges.get(ref) and not in_edges.get(ref):
            orphan_count += 1

    # 1. 连通率
    connectivity = 100.0 * (total_nodes - orphan_count) / max(total_nodes, 1)

    # 2. 骨架密度 · 目标 1.0 边/节点 · clamp 到 100
    ratio = total_edges / max(total_nodes, 1)
    spine_density = 100.0 * min(ratio / 1.0, 1.0)

    # 3. 汇流平衡度 · 避免单点巨瘤
    in_degrees = [len(v) for v in in_edges.values()]
    if in_degrees and sum(in_degrees) > 0:
        max_in = max(in_degrees)
        hub_balance = 100.0 * (1.0 - max_in / max(sum(in_degrees), 1))
    else:
        hub_balance = 100.0

    # 4. 漂移清洁度
    if drift_report and total_nodes > 0:
        total_drifts = int(drift_report.get("total_drifts", 0))
        drift_rate = min(total_drifts / total_nodes, 1.0)
        drift_clean = 100.0 * (1.0 - drift_rate)
    else:
        drift_clean = 100.0

    # 5. 维度均衡度 · 各维度孤儿率的标准差反向
    dim_balance = 100.0
    if drift_report:
        orphan_by_dim = drift_report.get("orphan_by_dimension") or {}
        if orphan_by_dim and len(orphan_by_dim) >= 2:
            rates = list(orphan_by_dim.values())
            mean = sum(rates) / len(rates)
            variance = sum((r - mean) ** 2 for r in rates) / len(rates)
            std = math.sqrt(variance)
            normalized_std = min(std / max(mean, 1), 1.0)
            dim_balance = 100.0 * (1.0 - normalized_std)

    weights = {
        "connectivity": 0.30,
        "spine_density": 0.20,
        "hub_balance": 0.15,
        "drift_clean": 0.20,
        "dim_balance": 0.15,
    }
    components = {
        "connectivity": round(connectivity, 1),
        "spine_density": round(spine_density, 1),
        "hub_balance": round(hub_balance, 1),
        "drift_clean": round(drift_clean, 1),
        "dim_balance": round(dim_balance, 1),
    }
    total = sum(components[k] * weights[k] for k in weights)

    if total >= 80:
        grade = "A (healthy)"
    elif total >= 60:
        grade = "B (sub-healthy)"
    elif total >= 40:
        grade = "C (warning)"
    else:
        grade = "D (critical)"

    raw = {
        "total_nodes": total_nodes,
        "total_edges": total_edges,
        "orphans": orphan_count,
        "total_drifts": int(drift_report.get("total_drifts", 0)) if drift_report else 0,
    }
    structural_health = {
        "status": "MEASURED",
        "score": round(total, 1),
        "grade": grade,
        "grade_scope": "structural",
        "components": components,
        "raw": raw,
    }
    evidence_health = _compute_evidence_health(
        _merge_probe_results(nodes, probe_artifact),
        edges,
        probe_artifact,
        probe_artifact_error,
    )
    overall_status = (
        "MEASURED"
        if structural_health["status"] == "MEASURED" and evidence_health["status"] == "MEASURED"
        else "UNKNOWN"
    )
    return {
        "total_score": round(total, 1),
        # W2a：grade 保留结构口径（兼容旧消费方），但必须带 grade_scope；
        # 证据 UNKNOWN 时 overall_grade 只能是 UNKNOWN，不允许单独给 A。
        "grade": grade,
        "grade_scope": "structural",
        "overall_status": overall_status,
        "overall_grade": grade if overall_status == "MEASURED" else "UNKNOWN",
        "components": components,
        "weights": weights,
        "raw": raw,
        "structural_health": structural_health,
        "evidence_health": evidence_health,
    }


def _compute_health_live(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    out_edges: dict[str, list[dict[str, Any]]],
    in_edges: dict[str, list[dict[str, Any]]],
    drift_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """health/snapshot/digest 共用入口：先读派生 probe_execution.json，再评分。

    只读 artifact，不执行任何探针；artifact 缺失/损坏都按 UNKNOWN 处理。
    """
    artifact, artifact_error = _load_probe_execution(_repo_root())
    return _compute_health(
        nodes,
        edges,
        out_edges,
        in_edges,
        drift_report,
        probe_artifact=artifact,
        probe_artifact_error=artifact_error,
    )


def _evidence_gap_actions(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    cap_manifest: dict[str, Any],
    cap_to_dim: dict[str, str],
) -> tuple[str, list[dict[str, Any]]]:
    """证据 UNKNOWN 时把真实缺口变成候选；无可执行探针的缺口给 blocked_reason。"""
    artifact, artifact_error = _load_probe_execution(_repo_root())
    evidence = _compute_evidence_health(
        _merge_probe_results(nodes, artifact), edges, artifact, artifact_error
    )
    status = str(evidence["status"])
    if status == "MEASURED":
        return status, []

    gaps: list[dict[str, Any]] = []
    implemented = _implemented_probe_methods()
    for reason in evidence["unknown_reasons"]:
        kind = str(reason["kind"])
        method = reason.get("method")
        reason_kind = kind
        executable_hint: str | None = None
        blocked_reason: str | None = None
        if kind == "probe_not_executed":
            if method and str(method) in SAFE_PROBE_METHODS and implemented and str(method) in implemented:
                executable_hint = EVIDENCE_RUN_HINT
            elif method and str(method) in SAFE_PROBE_METHODS:
                reason_kind = "probe_not_implemented"
                blocked_reason = f"probe_not_implemented: {method} 属只读集合但 registry 未实现，先补探针"
            else:
                reason_kind = "unsafe_method"
                blocked_reason = (
                    f"unsafe_method: {method} 需要 fixture/canary 或外部依赖，evidence-run 不执行"
                )
        elif kind == "probe_not_run":
            if str(reason.get("reason")) == "unsafe_method":
                reason_kind = "unsafe_method"
            blocked_reason = f"{reason.get('reason')}: 该探针未被执行，证据仍为 UNKNOWN"
        elif kind == "no_probe_declared":
            blocked_reason = "能力未声明 health_probe：需先补声明，runner 不代填"
        elif kind == "missing_711_checks":
            blocked_reason = "711 证据需能力自述+验证记录，无只读探针可代填"
        elif kind == "probe_unknown":
            blocked_reason = f"探针返回 UNKNOWN（{reason.get('reason')}）：需人工核验"
        gaps.append(
            {
                "kind": "evidence_gap",
                "cap_id": reason["cap_id"],
                "ref": reason["cap_id"],
                "dimension": reason.get("dimension") or cap_to_dim.get(reason["cap_id"], "?"),
                "file": _file_of_capability(str(reason["cap_id"]), cap_manifest),
                "reason": reason_kind,
                "detail": reason["reason"],
                "method": method,
                "executable_hint": executable_hint,
                "blocked_reason": blocked_reason,
            }
        )
    gaps.sort(key=lambda gap: (_EVIDENCE_GAP_PRIORITY.get(gap["reason"], 9), gap["cap_id"]))
    return status, gaps


def cmd_evidence_run(args: argparse.Namespace) -> int:
    """只读探针执行 · 结果原子写入 data/starmap/probe_execution.json（health 的派生输入）。"""
    root = _repo_root()
    nodes, _edges = _load_graph()
    artifact = _execute_probes(nodes)
    _atomic_write_json(_probe_execution_path(root), artifact)

    if args.json:
        print(json.dumps(artifact, ensure_ascii=False, indent=2))
        return 0

    summary = artifact["summary"]
    print(f"[evidence-run · {artifact['generated_at']}]")
    print(f"  artifact: {PROBE_EXECUTION_REL}  probe_base_dir={artifact['probe_base_dir']}")
    print(
        f"  probeable={summary['probeable']}/{summary['capabilities']}  executed={summary['executed']}  "
        f"healthy={summary['healthy']}  unhealthy={summary['unhealthy']}  "
        f"unknown={summary['unknown']}  not_run={summary['not_run']}"
    )
    for strength in ("existence", "liveness"):
        block = summary["by_strength"][strength]
        print(
            f"  {strength:<9} declared={block['declared']} executed={block['executed']} "
            f"healthy={block['healthy']} unhealthy={block['unhealthy']}"
        )
    print("  note: unsafe/未实现方法只记 NOT_RUN(unsafe_method)，网络/DB/写探针永不由本 runner 执行")
    return 0


def _file_of_capability(cap_id: str, capability_manifest: dict[str, Any]) -> str | None:
    for _, block in capability_manifest.get("dimensions", {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities", []) or []:
            if isinstance(cap, dict) and cap.get("id") == cap_id:
                return cap.get("file")
    return None


def _reverse_reference_count(target_file: str, all_manifest_files: list[str]) -> int:
    """统计 target_file 被其它已登记能力的 .py 源文件里 import/字串引用的次数。

    简化启发式: grep 模块名 (file path stem) 或 file path 字串 在每个源文件里出现。
    目的: 找出"被用但未登记上下游"的孤儿 — 修这些杠杆最大。
    """
    import re

    if not target_file:
        return 0

    root = _repo_root()
    target_path = Path(target_file)
    target_stem = target_path.stem
    if target_stem in {"__init__", "__main__"}:
        return 0

    target_as_dot = target_file.replace("/", ".").rstrip(".py").rstrip(".")
    target_as_slash = target_file

    patterns: list[re.Pattern[str]] = [
        re.compile(rf"\bimport\s+.*\b{re.escape(target_stem)}\b"),
        re.compile(rf"\bfrom\s+\S*{re.escape(target_stem)}\b"),
        re.compile(re.escape(target_as_slash)),
    ]

    count = 0
    for f in all_manifest_files:
        if f == target_file:
            continue
        src_path = root / f
        if not src_path.exists() or not src_path.is_file():
            continue
        try:
            text = src_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if any(p.search(text) for p in patterns):
            count += 1
    return count


def cmd_next_actions(args: argparse.Namespace) -> int:
    """自驱动推荐 · 对每条孤儿能力算反向引用次数 · 杠杆最大者先治。"""
    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)

    root = _repo_root()
    cap_manifest_path = root / "config" / "capability_manifest.json"
    if not cap_manifest_path.exists():
        print("[next-actions] capability_manifest.json 不存在", file=sys.stderr)
        return 2
    try:
        cap_manifest = json.loads(cap_manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[next-actions] capability_manifest.json 解析失败: {e}", file=sys.stderr)
        return 2

    # 反向表 + 所有已登记 file 清单
    all_manifest_files: list[str] = []
    cap_to_dim: dict[str, str] = {}
    for dim_id, block in cap_manifest.get("dimensions", {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities", []) or []:
            if isinstance(cap, dict):
                if cap.get("file"):
                    all_manifest_files.append(cap["file"])
                if cap.get("id"):
                    cap_to_dim[cap["id"]] = dim_id

    # 孤儿列表
    orphan_refs: list[str] = []
    for n in nodes:
        ref = str(n.get("ref") or "")
        if not ref or n.get("kind") != "capability":
            continue
        if not out_edges.get(ref) and not in_edges.get(ref):
            orphan_refs.append(ref)

    # 每条孤儿算反向引用杠杆
    recommendations: list[dict[str, Any]] = []
    for ref in orphan_refs:
        target_file = _file_of_capability(ref, cap_manifest)
        if not target_file:
            continue
        refcount = _reverse_reference_count(target_file, all_manifest_files)
        if refcount <= 0 and not args.include_zero:
            continue
        recommendations.append(
            {
                "cap_id": ref,
                "dimension": cap_to_dim.get(ref, "?"),
                "file": target_file,
                "reverse_references": refcount,
                "rationale": f"被 {refcount} 个已登记能力源文件引用 · 修它可一口气激活多条边",
            }
        )

    recommendations.sort(key=lambda r: -r["reverse_references"])
    top = recommendations[: args.top]

    # W2a：证据 UNKNOWN 时追加真实缺口候选（不设任意数量阈值 · 不凑数量）
    evidence_status, evidence_gaps = _evidence_gap_actions(nodes, edges, cap_manifest, cap_to_dim)

    if args.json:
        print(
            json.dumps(
                {
                    "total": len(recommendations),
                    "top": top,
                    "evidence_status": evidence_status,
                    "evidence_gap_total": len(evidence_gaps),
                    "evidence_gaps": evidence_gaps,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[next-actions · 候选孤儿 × {len(recommendations)} · Top {args.top}]")
    print("  (按反向引用次数降序 · 修高分者杠杆最大)")
    for i, r in enumerate(top, 1):
        print(f"  {i}. {r['cap_id']}  [dim={r['dimension']}]  refs={r['reverse_references']}")
        print(f"     file: {r['file']}")
        print(f"     {r['rationale']}")
    if evidence_gaps:
        print(f"  [evidence gaps · evidence {evidence_status} · {len(evidence_gaps)} 条]")
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for gap in evidence_gaps:
            grouped[gap["reason"]].append(gap)
        for reason in sorted(grouped, key=lambda r: (_EVIDENCE_GAP_PRIORITY.get(r, 9), r)):
            items = grouped[reason]
            print(f"    {reason:<20} × {len(items)}")
            hint = next((item["executable_hint"] for item in items if item["executable_hint"]), None)
            blocked = next((item["blocked_reason"] for item in items if item["blocked_reason"]), None)
            if hint:
                print(f"      run: {hint}")
            if blocked:
                print(f"      blocked: {blocked}")
            for item in items[:3]:
                print(f"      - {item['cap_id']}  [dim={item['dimension']}]  file={item['file']}")
            if len(items) > 3:
                print(f"      … +{len(items) - 3} more（--json 看全量）")
    return 0


def _timeline_path() -> Path:
    return _repo_root() / "data" / "governance" / "starmap_timeline.jsonl"


def _last_timeline_record() -> dict[str, Any] | None:
    p = _timeline_path()
    if not p.exists():
        return None
    last: dict[str, Any] | None = None
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    last = json.loads(line)
                except json.JSONDecodeError:
                    continue
    return last


def _current_head_sha() -> str:
    import subprocess

    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(_repo_root()),
            stderr=subprocess.DEVNULL,
        )
        return out.decode("ascii", errors="ignore").strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def cmd_snapshot(args: argparse.Namespace) -> int:
    """抓取当前 health + 图规模快照 · 追加到 timeline.jsonl · 打印 delta。"""
    from datetime import datetime, timezone

    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)

    drift_report: dict[str, Any] | None = None
    drift_path = _repo_root() / "data/governance/starmap_alignment_report.json"
    if drift_path.exists():
        try:
            drift_report = json.loads(drift_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            drift_report = None

    health = _compute_health_live(nodes, edges, out_edges, in_edges, drift_report)

    record: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "event": args.event,
        "note": args.note or "",
        "commit": _current_head_sha(),
        "health": {
            "total_score": health["total_score"],
            "grade": health["grade"],
            "grade_scope": health["grade_scope"],
            "overall_status": health["overall_status"],
            "overall_grade": health["overall_grade"],
            "components": health["components"],
            "structural_health": health["structural_health"],
            "evidence_health": health["evidence_health"],
        },
        "raw": health["raw"],
    }

    prev = _last_timeline_record()
    if prev:
        prev_score = prev.get("health", {}).get("total_score")
        prev_raw = prev.get("raw", {})
        if isinstance(prev_score, (int, float)):
            record["delta_vs_prev"] = {
                "score": round(record["health"]["total_score"] - prev_score, 1),
                "nodes": record["raw"]["total_nodes"] - int(prev_raw.get("total_nodes", 0)),
                "edges": record["raw"]["total_edges"] - int(prev_raw.get("total_edges", 0)),
                "orphans": record["raw"]["orphans"] - int(prev_raw.get("orphans", 0)),
                "drifts": record["raw"]["total_drifts"] - int(prev_raw.get("total_drifts", 0)),
            }

    tp = _timeline_path()
    tp.parent.mkdir(parents=True, exist_ok=True)
    with tp.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    if args.json:
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0

    print(f"[snapshot · appended to {tp.name}]")
    print(f"  t={record['timestamp']}  event={record['event']}  commit={record['commit']}")
    print(f"  score={record['health']['total_score']} ({record['health']['grade']})")
    raw = record["raw"]
    print(
        f"  raw: nodes={raw['total_nodes']} edges={raw['total_edges']} "
        f"orphans={raw['orphans']} drifts={raw['total_drifts']}"
    )
    if "delta_vs_prev" in record:
        d = record["delta_vs_prev"]
        sign = "+" if d["score"] >= 0 else ""
        print(
            f"  Δvs.prev: score={sign}{d['score']}  nodes={d['nodes']:+d}  "
            f"edges={d['edges']:+d}  orphans={d['orphans']:+d}  drifts={d['drifts']:+d}"
        )
    return 0


def cmd_trend(args: argparse.Namespace) -> int:
    """读 timeline · 展示走势 + 回落告警。"""
    from datetime import datetime, timedelta, timezone

    tp = _timeline_path()
    if not tp.exists():
        print("[trend] timeline 尚未建立 · 先跑 starmap_query snapshot", file=sys.stderr)
        return 2

    records: list[dict[str, Any]] = []
    with tp.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    if args.days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
        kept: list[dict[str, Any]] = []
        for r in records:
            try:
                ts = datetime.fromisoformat(r.get("timestamp", ""))
                if ts.astimezone(timezone.utc) >= cutoff:
                    kept.append(r)
            except ValueError:
                continue
        records = kept

    if args.last:
        records = records[-args.last :]

    if not records:
        print("[trend] 无符合条件记录")
        return 0

    warnings: list[str] = []
    for i in range(1, len(records)):
        prev_r = records[i - 1]
        cur_r = records[i]
        prev_score = prev_r.get("health", {}).get("total_score", 0)
        cur_score = cur_r.get("health", {}).get("total_score", 0)
        if cur_score - prev_score <= -5:
            warnings.append(
                f"  [警报] {cur_r.get('timestamp')} 健康分回落 "
                f"{prev_score}→{cur_score}（-{prev_score - cur_score:.1f}）"
            )

    if args.json:
        print(json.dumps({"records": records, "warnings": warnings}, ensure_ascii=False, indent=2))
        return 0

    print(f"[star map trend · {len(records)} records]")
    for r in records:
        ts = r.get("timestamp", "?")
        h = r.get("health", {})
        raw = r.get("raw", {})
        delta = r.get("delta_vs_prev") or {}
        delta_score = delta.get("score")
        delta_str = ""
        if delta_score is not None:
            sign = "+" if delta_score >= 0 else ""
            delta_str = f"  Δ={sign}{delta_score}"
        print(
            f"  {ts}  score={h.get('total_score')} ({h.get('grade', '?'):<18}) "
            f"n={raw.get('total_nodes')} e={raw.get('total_edges')} "
            f"orphans={raw.get('orphans')} drifts={raw.get('total_drifts')}{delta_str}"
        )
    if len(records) >= 2:
        first_score = records[0].get("health", {}).get("total_score", 0)
        last_score = records[-1].get("health", {}).get("total_score", 0)
        overall = last_score - first_score
        sign = "+" if overall >= 0 else ""
        print(
            f"  overall Δscore: {sign}{overall:.1f}  ({records[0].get('timestamp')} → {records[-1].get('timestamp')})"
        )
    if warnings:
        print("  ─── 告警 ───")
        for w in warnings:
            print(w)
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    """守卫新增能力的骨架合规 · pre-commit / CI 消费 · 违规 exit=1。

    输入:
      --added-caps cap1,cap2  逗号分隔的新登记 capability_id 列表
      --new-files f1,f2       新加的 .py 文件路径（可选 · 辅助 file→cap 解析）

    校验规则:
      每个新增能力必须满足：
        · upstream 非空 且 至少 1 条能解析到 (file→cap 或 直接 cap_id) 已登记能力
        · downstream 非空 且 至少 1 条能解析 (或合理说明为终端能力 type in router/panel)
      否则报为"结构孤儿"，阻止 commit。
    """
    root = _repo_root()
    cap_manifest_path = root / "config" / "capability_manifest.json"
    if not cap_manifest_path.exists():
        print("[gate] capability_manifest.json 不存在 · 跳过 (通过)", file=sys.stderr)
        return 0
    try:
        cap_manifest = json.loads(cap_manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[gate] manifest 解析失败: {e}", file=sys.stderr)
        return 2

    all_ids: set[str] = set()
    file_to_cap: dict[str, str] = {}
    id_to_cap: dict[str, dict[str, Any]] = {}
    for _dim_id, block in cap_manifest.get("dimensions", {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities", []) or []:
            if not isinstance(cap, dict):
                continue
            cid = cap.get("id")
            if cid:
                all_ids.add(cid)
                id_to_cap[cid] = cap
            if cap.get("file"):
                file_to_cap[cap["file"]] = cid or ""

    added_caps = [c.strip() for c in (args.added_caps or "").split(",") if c.strip()]
    if not added_caps:
        print("[gate] no added-caps · pass")
        return 0

    # type → 终端能力（不必要 downstream）
    terminal_types = {"signal", "panel", "observability_panel", "event"}

    # L7 智能豁免 · 读 config/starmap_gate_exemptions.yaml
    exemptions = _load_gate_exemptions(root)

    violations: list[dict[str, Any]] = []
    ok_list: list[str] = []
    exempted: list[dict[str, Any]] = []
    for cid in added_caps:
        cap = id_to_cap.get(cid)
        if not cap:
            violations.append(
                {
                    "cap_id": cid,
                    "reason": "能力未在 capability_manifest.json 登记",
                    "hint": "先跑 scripts/agent/capability_scanner.py 重扫",
                }
            )
            continue

        upstream = cap.get("upstream") or []
        downstream = cap.get("downstream") or []
        cap_type = str(cap.get("type") or "").lower()

        def _resolves(ref: str) -> bool:
            if ref in all_ids:
                return True
            if ref in file_to_cap and file_to_cap[ref]:
                return True
            return False

        up_ok = any(_resolves(str(u)) for u in upstream)
        down_ok = any(_resolves(str(d)) for d in downstream)

        # L7 豁免 · 终端能力 downstream 为空不算违规 · 但 upstream 必须有
        exempt_entry = exemptions.get(cid)
        is_exempt = exempt_entry is not None

        if not up_ok and not down_ok:
            if is_exempt and up_ok is False:
                # 豁免但仍要求有 upstream
                pass  # 下沉到下一个分支处理
            else:
                violations.append(
                    {
                        "cap_id": cid,
                        "dimension": cap.get("dimension"),
                        "type": cap_type,
                        "upstream": upstream,
                        "downstream": downstream,
                        "reason": "upstream + downstream 均无法解析到已登记能力 · 结构孤儿",
                        "hint": "查 starmap_query next-actions / autofix 找锚点 + SSOT §5 meta-rule#4",
                    }
                )
                continue
        if not up_ok and cap_type not in terminal_types and not is_exempt:
            violations.append(
                {
                    "cap_id": cid,
                    "dimension": cap.get("dimension"),
                    "type": cap_type,
                    "upstream": upstream,
                    "reason": "upstream 无已登记能力引用 · 非终端类型必须有上游",
                    "hint": "加一条指向实际依赖的 file path 或 cap_id（必须已登记）",
                }
            )

        if is_exempt:
            exempted.append(
                {
                    "cap_id": cid,
                    "type": exempt_entry.get("type"),
                    "reason": exempt_entry.get("reason"),
                    "adr_trace": exempt_entry.get("adr_trace"),
                }
            )

    report = {
        "added_caps_total": len(added_caps),
        "ok": len(ok_list) if not violations else len(added_caps) - len(violations),
        "blocked": len(violations),
        "violations": violations,
        "exempted": exempted,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if violations else 0

    if not violations:
        msg = f"[gate · OK] {len(added_caps)} 条新能力全部骨架合规"
        if exempted:
            msg += f"  (其中 {len(exempted)} 条走 L7 豁免)"
        print(msg)
        for e in exempted:
            print(f"  ⊕ exempt: {e['cap_id']}  type={e['type']}  reason={e['reason']}")
        return 0

    print(f"[gate · BLOCK] {len(violations)}/{len(added_caps)} 条新能力违规:")
    for v in violations:
        print(f"  × {v['cap_id']}  [dim={v.get('dimension', '?')}  type={v.get('type', '?')}]")
        print(f"    reason: {v['reason']}")
        print(f"    hint:   {v['hint']}")
    print("[gate] 修复方式: 在 capabilities[*] 内层加 upstream/downstream 至少各 1 条能解析到已登记能力的引用")
    return 1


def cmd_health(args: argparse.Namespace) -> int:
    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)

    drift_report: dict[str, Any] | None = None
    drift_path = _repo_root() / "data/governance/starmap_alignment_report.json"
    if drift_path.exists():
        try:
            drift_report = json.loads(drift_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            drift_report = None

    health = _compute_health_live(nodes, edges, out_edges, in_edges, drift_report)

    if args.json:
        print(json.dumps(health, ensure_ascii=False, indent=2))
        return 0

    structural = health["structural_health"]
    evidence = health["evidence_health"]
    artifact = evidence["probe_execution_artifact"]
    # 双口径并列：证据 UNKNOWN 时不出现光秃秃的 A（overall_grade 已降为 UNKNOWN）
    print(
        f"[star map health · overall {health['overall_grade']} · structural {health['grade']} "
        f"score={health['total_score']}/100 · evidence {evidence['status']}]"
    )
    print(
        f"  structural_health: {structural['status']} score={structural['score']}/100 "
        f"grade={structural['grade']} (grade_scope={health['grade_scope']})"
    )
    print(
        f"  evidence_health: {evidence['status']}  probeable={evidence['probeable']} "
        f"probe_executed={evidence['probe_executed']} probe_live={evidence['probe_live']} "
        f"existence_only_live={evidence['existence_only_live']} "
        f"checks_711={evidence['checks_711_known']}/"
        f"{evidence['checks_711_known'] + evidence['checks_711_unknown']}"
    )
    print(
        f"  probe_execution: {artifact['path']} present={artifact['present']} "
        f"generated_at={artifact['generated_at']}"
        + (f" error={artifact['error']}" if artifact["error"] else "")
    )
    if evidence["unknown_reasons"]:
        counts: dict[str, int] = defaultdict(int)
        for reason in evidence["unknown_reasons"]:
            counts[str(reason["kind"])] += 1
        print("  unknown_reasons (grouped):")
        for kind, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"    {kind:<22} × {count}")
    print(
        f"  raw: nodes={health['raw']['total_nodes']}  edges={health['raw']['total_edges']}  "
        f"orphans={health['raw']['orphans']}  drifts={health['raw']['total_drifts']}"
    )
    print(f"  components (× weight → weighted):")
    for k, v in health["components"].items():
        w = health["weights"][k]
        print(f"    {k:<16} {v:>6.1f} × {w:.2f} = {v * w:>6.2f}")
    return 0


def _autofix_proposals_dir() -> Path:
    return _repo_root() / "data" / "governance" / "starmap_autofix_proposals"


def _load_gate_exemptions(root: Path) -> dict[str, dict[str, Any]]:
    """读 config/starmap_gate_exemptions.yaml · 返回 {cap_id: {type, reason, adr_trace, expires}}。

    静默失败 · 找不到文件/解析失败都返回空 dict · 不阻断 gate 主流程。
    不强依赖 PyYAML · 优先用 yaml · 缺失则退化极简解析（key: value）。
    """
    from datetime import datetime, timezone

    config_path = root / "config" / "starmap_gate_exemptions.yaml"
    if not config_path.exists():
        return {}

    data: dict[str, Any] = {}
    try:
        import yaml  # type: ignore

        with config_path.open(encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except ImportError:
        # 极简解析 · 只 parse 形如:
        #   - cap_id: foo
        # type: panel
        #     reason: xxx
        current: dict[str, Any] = {}
        entries: list[dict[str, Any]] = []
        with config_path.open(encoding="utf-8") as f:
            for raw in f:
                line = raw.rstrip()
                if not line or line.lstrip().startswith("#"):
                    continue
                stripped = line.lstrip()
                if stripped.startswith("- cap_id:"):
                    if current:
                        entries.append(current)
                    current = {"cap_id": stripped.split(":", 1)[1].strip()}
                elif ":" in stripped and current is not None:
                    k, v = stripped.split(":", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k in ("type", "reason", "adr_trace", "expires") and v.lower() != "null":
                        current[k] = v
            if current:
                entries.append(current)
        data = {"exemptions": entries}
    except Exception:
        return {}

    result: dict[str, dict[str, Any]] = {}
    entries = (data or {}).get("exemptions") or []
    now = datetime.now(timezone.utc)
    for e in entries:
        if not isinstance(e, dict) or not e.get("cap_id"):
            continue
        expires = e.get("expires")
        if expires:
            try:
                exp_dt = datetime.fromisoformat(str(expires))
                if exp_dt.replace(tzinfo=timezone.utc) < now:
                    continue  # 过期豁免跳过
            except ValueError:
                pass
        result[str(e["cap_id"])] = {
            "type": e.get("type"),
            "reason": e.get("reason"),
            "adr_trace": e.get("adr_trace"),
            "expires": expires,
        }
    return result


def _extract_imports_from_file(file_path: Path) -> list[tuple[str, int]]:
    """AST 扫 .py 文件 · 抽所有 import / from X import 语句 · 返回 [(module_path, lineno), ...]。

    失败静默返回空列表（语法错误 / 不是 .py / 文件不可读）。
    """
    import ast

    try:
        src = file_path.read_text(encoding="utf-8")
    except OSError:
        return []
    try:
        tree = ast.parse(src, filename=str(file_path))
    except SyntaxError:
        return []
    imports: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name:
                    imports.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.append((node.module, node.lineno))
    return imports


def _module_path_to_file_candidates(module: str, root: Path, caller_file: str | None = None) -> list[str]:
    """把 `siqqis_core.services.capability_policy` / `pack_schema` (相对) 解析为可能的文件路径。

    返回值相对 repo root。
    策略:
      1. 直接 a/b/c.py 和 a/b/c/__init__.py
      2. siqqis_core.X → siqqis_core/src/siqqis_core/X（workspace 独有的 src-layout）
      3. 相对 import (如 `pack_schema`) → caller_file 所在目录下查兄弟
    """
    if not module or module.startswith("_"):
        return []
    parts = module.split(".")
    candidates: list[str] = []

    def _try(relpath: str):
        if (root / relpath).exists():
            candidates.append(relpath)

    # 策略 1: 直接解析
    _try("/".join(parts) + ".py")
    _try("/".join(parts) + "/__init__.py")

    # 策略 2: siqqis_core.X → siqqis_core/src/siqqis_core/X (workspace src-layout)
    if parts and parts[0] == "siqqis_core":
        tail = "/".join(parts[1:])
        _try(f"siqqis_core/src/siqqis_core/{tail}.py")
        _try(f"siqqis_core/src/siqqis_core/{tail}/__init__.py")

    # 策略 3: 相对 import · 同目录/子目录兄弟
    if caller_file:
        caller_dir = str(Path(caller_file).parent).replace("\\", "/")
        if caller_dir and caller_dir != ".":
            _try(f"{caller_dir}/{'/'.join(parts)}.py")
            _try(f"{caller_dir}/{'/'.join(parts)}/__init__.py")

    return list(dict.fromkeys(candidates))


def _build_file_to_cap_table(cap_manifest: dict[str, Any]) -> dict[str, dict[str, str]]:
    """反向表: file_path → {cap_id, dim}。"""
    table: dict[str, dict[str, str]] = {}
    for dim_id, block in cap_manifest.get("dimensions", {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities", []) or []:
            if not isinstance(cap, dict):
                continue
            f = cap.get("file")
            cid = cap.get("id")
            if f and cid:
                table[f] = {"cap_id": cid, "dim": dim_id}
    return table


def _compute_autofix_proposal(
    cap_id: str,
    cap_manifest: dict[str, Any],
    out_edges: dict[str, list[dict[str, Any]]],
    in_edges: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    """为单个孤儿能力生成 upstream/downstream 候选补丁提案。

    upstream 证据: AST 扫本 cap 源文件的 import · 若 import 路径解析到已登记 cap 的 file · 计入
    downstream 证据: 扫所有已登记 cap 源文件 · 是否 import 本 cap 的 file/module · 计入
    """
    import re

    root = _repo_root()
    # 找 cap 的 file
    file_of_cap = _file_of_capability(cap_id, cap_manifest)
    if not file_of_cap:
        return None

    dim = "?"
    for dim_id, block in cap_manifest.get("dimensions", {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities", []) or []:
            if isinstance(cap, dict) and cap.get("id") == cap_id:
                dim = dim_id
                break

    file_to_cap = _build_file_to_cap_table(cap_manifest)

    # ── upstream 候选: 扫自己的 import ──
    upstream_candidates: list[dict[str, Any]] = []
    src_file = root / file_of_cap
    if src_file.exists():
        for module, lineno in _extract_imports_from_file(src_file):
            resolved_files = _module_path_to_file_candidates(module, root, caller_file=file_of_cap)
            for rf in resolved_files:
                if rf == file_of_cap:
                    continue
                hit = file_to_cap.get(rf)
                if not hit:
                    continue
                target_cap = hit["cap_id"]
                if target_cap == cap_id:
                    continue
                upstream_candidates.append(
                    {
                        "target_file": rf,
                        "target_cap_id": target_cap,
                        "target_dim": hit["dim"],
                        "confidence": 0.9,
                        "evidence": f"import at {file_of_cap}:{lineno} → {module}",
                    }
                )

    # ── downstream 候选: 所有已登记 cap 是否 import 本 cap 的 module 路径 ──
    # 构造本 cap 的可能 module path（从 file 推 · e.g. siqqis_core/src/siqqis_core/services/foo.py → siqqis_core.services.foo / services.foo）
    def _file_to_possible_modules(f: str) -> list[str]:
        stem = f[:-3] if f.endswith(".py") else f
        stem = stem.replace("\\", "/").rstrip("/")
        if stem.endswith("/__init__"):
            stem = stem[: -len("/__init__")]
        parts = stem.split("/")
        possibilities = ["/".join(parts).replace("/", ".")]
        # 去前缀
        for prefix in (("siqqis_core", "src", "siqqis_core"), ("siqqis_core", "src")):
            if tuple(parts[: len(prefix)]) == prefix:
                possibilities.append(".".join(parts[len(prefix) :]))
        return [p for p in possibilities if p]

    my_modules = _file_to_possible_modules(file_of_cap)
    my_stem = Path(file_of_cap).stem
    downstream_candidates: list[dict[str, Any]] = []
    for other_file, hit in file_to_cap.items():
        if other_file == file_of_cap:
            continue
        target_cap = hit["cap_id"]
        other_path = root / other_file
        if not other_path.exists():
            continue
        imps = _extract_imports_from_file(other_path)
        for module, lineno in imps:
            # 解析 other 的 import → 是否指向本 cap 的 file
            resolved = _module_path_to_file_candidates(module, root, caller_file=other_file)
            if file_of_cap in resolved:
                downstream_candidates.append(
                    {
                        "target_file": other_file,
                        "target_cap_id": target_cap,
                        "target_dim": hit["dim"],
                        "confidence": 0.85,
                        "evidence": f"import at {other_file}:{lineno} → {module}",
                    }
                )
                continue
            for my_mod in my_modules:
                if module == my_mod or module.endswith("." + my_stem):
                    downstream_candidates.append(
                        {
                            "target_file": other_file,
                            "target_cap_id": target_cap,
                            "target_dim": hit["dim"],
                            "confidence": 0.85,
                            "evidence": f"import at {other_file}:{lineno} → {module}",
                        }
                    )
                    break

    # 去重（同 cap_id 只留最高 confidence）
    def _dedup(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
        best: dict[str, dict[str, Any]] = {}
        for c in cands:
            key = c["target_cap_id"]
            if key not in best or c["confidence"] > best[key]["confidence"]:
                best[key] = c
        return sorted(best.values(), key=lambda x: -x["confidence"])

    upstream_candidates = _dedup(upstream_candidates)
    downstream_candidates = _dedup(downstream_candidates)

    proposal = {
        "cap_id": cap_id,
        "dim": dim,
        "file": file_of_cap,
        "proposed_patches": {
            "upstream": upstream_candidates,
            "downstream": downstream_candidates,
        },
        "confidence_summary": {
            "upstream_count": len(upstream_candidates),
            "downstream_count": len(downstream_candidates),
            "max_confidence": max([c["confidence"] for c in upstream_candidates + downstream_candidates] + [0.0]),
        },
        "applied": False,
        "applied_at": None,
        "notes": (
            "L7 自演化提案 · 仅 AST 证据 · 非终判 · 需人工 review 后手动 StrReplace 应用到 "
            "__siqqis_core_manifest__['capabilities'][*]['upstream'/'downstream'] 内层字段"
        ),
    }
    return proposal


def cmd_autofix(args: argparse.Namespace) -> int:
    """L7 自演化 · 孤儿 → 提案 · 不改代码 · 只写 JSON。"""
    from datetime import datetime, timezone

    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)

    root = _repo_root()
    cap_manifest_path = root / "config" / "capability_manifest.json"
    if not cap_manifest_path.exists():
        print("[autofix] capability_manifest.json 不存在", file=sys.stderr)
        return 2
    try:
        cap_manifest = json.loads(cap_manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[autofix] capability_manifest.json 解析失败: {e}", file=sys.stderr)
        return 2

    # cap-id 手动模式 · 跳过孤儿筛选
    if args.cap_id:
        top_caps = [args.cap_id]
    else:
        # 孤儿 cap 列表
        orphan_refs: list[str] = []
        for n in nodes:
            ref = str(n.get("ref") or "")
            if not ref or n.get("kind") != "capability":
                continue
            if not out_edges.get(ref) and not in_edges.get(ref):
                orphan_refs.append(ref)

        # 按反向引用杠杆排序（复用 next-actions 逻辑）
        all_manifest_files: list[str] = [
            cap["file"]
            for block in cap_manifest.get("dimensions", {}).values()
            if isinstance(block, dict)
            for cap in block.get("capabilities", []) or []
            if isinstance(cap, dict) and cap.get("file")
        ]
        scored: list[tuple[str, int]] = []
        for ref in orphan_refs:
            tf = _file_of_capability(ref, cap_manifest)
            if not tf:
                continue
            scored.append((ref, _reverse_reference_count(tf, all_manifest_files)))
        scored.sort(key=lambda x: -x[1])
        top_caps = [c for c, _ in scored[: args.top]]

    if not top_caps:
        print("[autofix] 无可修的孤儿候选 · 图已尽头或全被豁免")
        return 0

    proposals_dir = _autofix_proposals_dir()
    if not args.dry_run:
        proposals_dir.mkdir(parents=True, exist_ok=True)

    proposals: list[dict[str, Any]] = []
    ts = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d_%H%M%S")

    for cap_id in top_caps:
        prop = _compute_autofix_proposal(cap_id, cap_manifest, out_edges, in_edges)
        if not prop:
            continue
        max_c = prop["confidence_summary"]["max_confidence"]
        if max_c < args.min_confidence:
            prop["notes"] = f"{prop['notes']} (跳过 · 最高置信 {max_c:.2f} < 门槛 {args.min_confidence:.2f})"
            prop["skipped"] = True
        prop["timestamp"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        prop["path"] = f"data/governance/starmap_autofix_proposals/{cap_id}_{ts}.json"

        if not args.dry_run and not prop.get("skipped"):
            out_file = proposals_dir / f"{cap_id}_{ts}.json"
            out_file.write_text(json.dumps(prop, ensure_ascii=False, indent=2), encoding="utf-8")
        proposals.append(prop)

    if args.json:
        print(json.dumps({"proposals": proposals, "dry_run": args.dry_run}, ensure_ascii=False, indent=2))
        return 0

    print(f"[autofix · L7 自演化提案]  top={args.top}  dry_run={args.dry_run}")
    for p in proposals:
        mark = "[SKIP]" if p.get("skipped") else "[WRITE]"
        u = p["proposed_patches"]["upstream"]
        d = p["proposed_patches"]["downstream"]
        print(
            f"  {mark} {p['cap_id']}  [dim={p['dim']}]  upstream={len(u)}  downstream={len(d)}  max_conf={p['confidence_summary']['max_confidence']}"
        )
        for c in u[:3]:
            print(f"    ← upstream:   {c['target_cap_id']}  conf={c['confidence']}  [{c['evidence']}]")
        for c in d[:3]:
            print(f"    → downstream: {c['target_cap_id']}  conf={c['confidence']}  [{c['evidence']}]")
        if not p.get("skipped") and not args.dry_run:
            print(f"    proposal → {p['path']}")
    return 0


def cmd_timeline_rotate(args: argparse.Namespace) -> int:
    """L7 长期 retention · 归档 D 天前 timeline 记录到 YYYYMM.jsonl.gz。"""
    import gzip
    from datetime import datetime, timedelta, timezone
    from collections import defaultdict

    tp = _timeline_path()
    if not tp.exists():
        print("[timeline-rotate] timeline.jsonl 不存在 · 跳过", file=sys.stderr)
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.older_than_days)
    keep: list[str] = []
    archive_by_ym: dict[str, list[str]] = defaultdict(list)

    with tp.open(encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                ts = datetime.fromisoformat(r.get("timestamp", ""))
            except (json.JSONDecodeError, ValueError):
                keep.append(line)
                continue
            if ts.astimezone(timezone.utc) >= cutoff:
                keep.append(line)
            else:
                ym = ts.astimezone(timezone.utc).strftime("%Y%m")
                archive_by_ym[ym].append(line)

    total_to_archive = sum(len(v) for v in archive_by_ym.values())

    if args.json:
        print(
            json.dumps(
                {
                    "cutoff": cutoff.isoformat(),
                    "kept": len(keep),
                    "to_archive": total_to_archive,
                    "archive_months": list(archive_by_ym.keys()),
                    "dry_run": args.dry_run,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"[timeline-rotate] cutoff={cutoff.isoformat()}  keep={len(keep)}  archive={total_to_archive}")
    for ym, lines in archive_by_ym.items():
        print(f"  → archive {ym}.jsonl.gz · {len(lines)} records")

    if args.dry_run:
        print("  [DRY RUN] 未写入任何文件")
        return 0

    if total_to_archive == 0:
        print("  无需归档 · 保持原样")
        return 0

    arch_dir = _repo_root() / "data" / "governance" / "starmap_timeline_archive"
    arch_dir.mkdir(parents=True, exist_ok=True)
    for ym, lines in archive_by_ym.items():
        arch_path = arch_dir / f"{ym}.jsonl.gz"
        existing_lines: list[str] = []
        if arch_path.exists():
            try:
                with gzip.open(arch_path, "rt", encoding="utf-8") as gz:
                    existing_lines = [ln.rstrip("\n") for ln in gz if ln.strip()]
            except OSError:
                existing_lines = []
        merged = existing_lines + lines
        with gzip.open(arch_path, "wt", encoding="utf-8") as gz:
            for ln in merged:
                gz.write(ln + "\n")
        print(f"  ✓ wrote {arch_path.name} ({len(merged)} total records)")

    # 重写主 timeline · 只保留 keep
    tp.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
    print(f"  ✓ rewrote {tp.name} ({len(keep)} records retained)")
    return 0


_PROJECTION_REQUIRED_INPUTS = (
    "config/capability_manifest.json",
    "config/starmap_supplement.json",
    "config/observability_manifest.json",
    "config/deployed_services.json",
    "docs/platform/SIQQIS_SELF_STARMAP.md",
    "utils/writer_liveness.py",
    "siqqis_core/src/siqqis_core/scripts/governance/build_starmap_projection.py",
)
_PROJECTION_OPTIONAL_INPUTS = ("docs/platform/SIQQIS_ORRERY_SIGNAL_INVENTORY.md",)


def _compute_projection_freshness(root: Path) -> dict[str, Any]:
    """Projection freshness compares every declaration input with both graph artifacts."""
    graph_mtimes: dict[str, float] = {}
    missing_sources: list[str] = []
    unreadable_sources: list[str] = []
    source_mtimes: dict[str, float] = {}
    for rel in ("data/starmap/nodes.jsonl", "data/starmap/edges.jsonl"):
        try:
            graph_mtimes[rel] = (root / rel).stat().st_mtime
        except FileNotFoundError:
            missing_sources.append(rel)
        except OSError:
            unreadable_sources.append(rel)
    for rel in (*_PROJECTION_REQUIRED_INPUTS, *_PROJECTION_OPTIONAL_INPUTS):
        try:
            source_mtimes[rel] = (root / rel).stat().st_mtime
        except FileNotFoundError:
            if rel in _PROJECTION_REQUIRED_INPUTS:
                missing_sources.append(rel)
        except OSError:
            unreadable_sources.append(rel)

    oldest_graph_mtime = min(graph_mtimes.values()) if len(graph_mtimes) == 2 else None
    stale_sources = sorted(
        rel for rel, mtime in source_mtimes.items()
        if oldest_graph_mtime is not None and mtime > oldest_graph_mtime
    )
    graph_age_days = (
        (time.time() - oldest_graph_mtime) / 86400.0 if oldest_graph_mtime is not None else None
    )
    fresh = bool(
        oldest_graph_mtime is not None
        and graph_age_days is not None
        and graph_age_days <= 1.0
        and not missing_sources
        and not unreadable_sources
        and not stale_sources
    )
    return {
        "fresh": fresh,
        "graph_age_days": None if graph_age_days is None else round(graph_age_days, 2),
        "stale_sources": stale_sources,
        "missing_sources": sorted(set(missing_sources)),
        "unreadable_sources": sorted(set(unreadable_sources)),
        "source_mtimes": source_mtimes,
    }


_TIMELINE_WRITER_REL = "data/governance/starmap_timeline.jsonl"
_DEFAULT_TIMELINE_STALE_HOURS = 24.0


def _timeline_stale_threshold_hours() -> float:
    """timeline 新鲜度阈值 · 由 `utils.writer_liveness.WRITER_REGISTRY` 派生，禁硬编码 24h。

    写方注册为 PERIODIC(4h，= PATROL-27 的 480 cycles × 30s) → 阈值 = 3 × 4 = 12h，
    比默认 24h **更严**：写方漏跑两轮就翻红，而不是等一天才发现观测面空转。

    回落只在注册模块不可导入时发生（降级路径），不是"放宽"手段；若把该写方注册成
    event_driven/on_demand（返回 None），digest 仍按默认 24h 判 —— timeline 是观测产物，
    不能因为写方模型改成"静默合法"就允许一个月前的快照冒充新鲜。
    """
    try:
        from utils.writer_liveness import get_stale_threshold_hours

        threshold = get_stale_threshold_hours(_TIMELINE_WRITER_REL, _DEFAULT_TIMELINE_STALE_HOURS)
    except Exception:  # noqa: BLE001 - 注册模块缺失时降级，不阻断 digest
        return float(_DEFAULT_TIMELINE_STALE_HOURS)
    if threshold is None:
        return float(_DEFAULT_TIMELINE_STALE_HOURS)
    return float(threshold)


def _compute_starmap_digest(top_actions: int = 2, trend_last: int = 3) -> dict[str, Any]:
    """星图健康 · 紧凑型摘要 · 供 active_snapshot / governance_packet / shift-opening 三面共消费。

    设计原则:
      - 体积严格克制：health 主干 + 最近 M 条 trend + Top N next-actions + fresh 指示
      - 失败容忍：任何一步异常静默降级为空/None，不抛给调用方
      - 时序感知：fresh 字段回答"timeline 与图工件都还新吗"，timeline 阈值取自
        `utils.writer_liveness` 的写方注册（当前 PERIODIC 4h → 12h），不写死 24h
    """
    from datetime import datetime, timezone, timedelta

    digest: dict[str, Any] = {
        "score": None,
        "grade": None,
        "grade_scope": None,
        "overall_status": None,
        "overall_grade": None,
        "components": None,
        "structural_health": None,
        "evidence_health": None,
        "projection_freshness": None,
        "orphans": None,
        "drifts": None,
        "trend_last": [],
        "top_next_actions": [],
        "fresh": False,
        "warnings": [],
        "source": "starmap_query.digest",
    }

    try:
        nodes, edges = _load_graph()
        _, out_edges, in_edges = _build_index(nodes, edges)

        drift_report: dict[str, Any] | None = None
        drift_path = _repo_root() / "data/governance/starmap_alignment_report.json"
        if drift_path.exists():
            try:
                drift_report = json.loads(drift_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                drift_report = None

        health = _compute_health_live(nodes, edges, out_edges, in_edges, drift_report)
        digest["score"] = health.get("total_score")
        digest["grade"] = health.get("grade")
        digest["grade_scope"] = health.get("grade_scope")
        digest["overall_status"] = health.get("overall_status")
        digest["overall_grade"] = health.get("overall_grade")
        digest["components"] = health.get("components")
        digest["structural_health"] = health.get("structural_health")
        digest["evidence_health"] = health.get("evidence_health")
        raw = health.get("raw") or {}
        digest["orphans"] = raw.get("orphans")
        digest["drifts"] = raw.get("total_drifts")
    except Exception as e:  # noqa: BLE001
        digest["warnings"].append(f"health_compute_failed: {type(e).__name__}")

    try:
        digest["projection_freshness"] = _compute_projection_freshness(_repo_root())
        digest["graph_age_days"] = digest["projection_freshness"]["graph_age_days"]
    except Exception as e:  # noqa: BLE001
        digest["warnings"].append(f"projection_freshness_failed: {type(e).__name__}")

    # trend: 最近 M 条 + 回落告警检测
    try:
        tp = _timeline_path()
        records: list[dict[str, Any]] = []
        if tp.exists():
            with tp.open(encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            records.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
        tail = records[-trend_last:] if records else []
        compact_tail: list[dict[str, Any]] = []
        for r in tail:
            compact_tail.append(
                {
                    "t": r.get("timestamp"),
                    "event": r.get("event"),
                    "score": (r.get("health") or {}).get("total_score"),
                    "orphans": (r.get("raw") or {}).get("orphans"),
                }
            )
        digest["trend_last"] = compact_tail

        if records:
            last_ts = records[-1].get("timestamp", "")
            stale_threshold_h = _timeline_stale_threshold_hours()
            digest["timeline_stale_threshold_hours"] = stale_threshold_h
            try:
                last_dt = datetime.fromisoformat(last_ts)
                cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_threshold_h)
                timeline_recent = last_dt.astimezone(timezone.utc) >= cutoff
            except ValueError:
                timeline_recent = False
            # ADR-0400 D3：timeline 新鲜 ≠ 投影新鲜。声明输入（含 supplement）新于图工件，
            # 或任一图工件超过 24h，都不能被最近的对账快照洗成 fresh。
            projection = digest.get("projection_freshness") or {}
            graph_fresh = projection.get("fresh") is True
            digest["fresh"] = bool(timeline_recent and graph_fresh)
            if not graph_fresh:
                stale_sources = projection.get("stale_sources") or []
                missing_sources = projection.get("missing_sources") or []
                unreadable_sources = projection.get("unreadable_sources") or []
                digest["warnings"].append(
                    "starmap projection stale or unreadable (graph_age_days="
                    f"{digest.get('graph_age_days')}, stale_sources={stale_sources}, "
                    f"missing_sources={missing_sources}, unreadable_sources={unreadable_sources}): "
                    "a recent timeline entry does not mean the projection was rebuilt"
                )

            if len(records) >= 2:
                prev_s = (records[-2].get("health") or {}).get("total_score", 0) or 0
                cur_s = (records[-1].get("health") or {}).get("total_score", 0) or 0
                if cur_s - prev_s <= -5:
                    digest["warnings"].append(f"score_drop:{prev_s}->{cur_s}({cur_s - prev_s:+.1f})")
    except Exception as e:  # noqa: BLE001
        digest["warnings"].append(f"trend_read_failed: {type(e).__name__}")

    # next-actions: top N · 复用 next-actions 算法但走内部路径
    try:
        root = _repo_root()
        cap_manifest_path = root / "config" / "capability_manifest.json"
        if cap_manifest_path.exists():
            cap_manifest = json.loads(cap_manifest_path.read_text(encoding="utf-8"))
            nodes2, edges2 = _load_graph()
            _, out2, in2 = _build_index(nodes2, edges2)

            all_files: list[str] = []
            cap_to_dim: dict[str, str] = {}
            for dim_id, block in cap_manifest.get("dimensions", {}).items():
                if not isinstance(block, dict):
                    continue
                for cap in block.get("capabilities", []) or []:
                    if isinstance(cap, dict):
                        if cap.get("file"):
                            all_files.append(cap["file"])
                        if cap.get("id"):
                            cap_to_dim[cap["id"]] = dim_id

            recs: list[dict[str, Any]] = []
            for n in nodes2:
                ref = str(n.get("ref") or "")
                if not ref or n.get("kind") != "capability":
                    continue
                if out2.get(ref) or in2.get(ref):
                    continue
                tgt = _file_of_capability(ref, cap_manifest)
                if not tgt:
                    continue
                cnt = _reverse_reference_count(tgt, all_files)
                if cnt > 0:
                    recs.append({"cap_id": ref, "refs": cnt, "dim": cap_to_dim.get(ref, "?")})
            recs.sort(key=lambda r: -r["refs"])
            digest["top_next_actions"] = recs[:top_actions]
    except Exception as e:  # noqa: BLE001
        digest["warnings"].append(f"next_actions_failed: {type(e).__name__}")

    return digest


def cmd_digest(args: argparse.Namespace) -> int:
    """紧凑型星图健康摘要 · 供 active_snapshot / governance_packet / shift-opening 三面消费。"""
    d = _compute_starmap_digest(top_actions=args.top_actions, trend_last=args.trend_last)
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    print(f"[star map digest]")
    print(
        f"  score={d.get('score')}  grade={d.get('grade')}  overall={d.get('overall_grade')}  "
        f"fresh={d.get('fresh')}"
    )
    print(f"  structural_health={(d.get('structural_health') or {}).get('status')}")
    print(f"  evidence_health={(d.get('evidence_health') or {}).get('status')}")
    print(f"  orphans={d.get('orphans')}  drifts={d.get('drifts')}")
    if d.get("trend_last"):
        print("  trend_last:")
        for r in d["trend_last"]:
            print(f"    {r.get('t')}  event={r.get('event')}  score={r.get('score')}  orphans={r.get('orphans')}")
    if d.get("top_next_actions"):
        print("  top_next_actions:")
        for r in d["top_next_actions"]:
            print(f"    {r.get('cap_id')}  refs={r.get('refs')}  dim={r.get('dim')}")
    if d.get("warnings"):
        print("  warnings:")
        for w in d["warnings"]:
            print(f"    - {w}")
    return 0


# ═══════════════════════════════════════════════════════════════════
#  ADR-0250: KG 语料健康 + 星图健康联合视图
# ═══════════════════════════════════════════════════════════════════

def cmd_kg_health(args: argparse.Namespace) -> int:
    """ADR-0250: KG 语料健康 + 星图健康联合视图。"""
    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)

    from collections import Counter

    node_kind = Counter(str(n.get("kind") or "?") for n in nodes)
    edge_kind = Counter(str(e.get("kind") or "?") for e in edges)
    orphan_count = sum(
        1 for n in nodes
        if str(n.get("ref") or "") and not out_edges.get(str(n.get("ref") or ""))
        and not in_edges.get(str(n.get("ref") or ""))
    )

    starmap_summary = {
        "nodes_total": len(nodes),
        "edges_total": len(edges),
        "orphans": orphan_count,
        "nodes_by_kind": dict(node_kind),
        "edges_by_kind": dict(edge_kind),
    }

    # KG 侧: 语料健康
    kg_result: dict[str, Any] = {"error": "KG not available"}
    try:
        from scripts.search.kg_preflight import corpus_health
        from scripts.search.knowledge_graph_query import load_graph

        kg_data = load_graph(tier="lite")
        if kg_data and kg_data.get("nodes"):
            kg_result = corpus_health(kg_data)
    except Exception as e:
        kg_result = {"error": str(e)}

    combined = {
        "starmap": starmap_summary,
        "kg_corpus_health": {
            "health_score": kg_result.get("health_score", 0),
            "healthy": kg_result.get("healthy", False),
            "usage_policy": kg_result.get("usage_policy", ""),
            "usage_policy_reason": kg_result.get("usage_policy_reason", ""),
            "confidence_coverage": kg_result.get("confidence_coverage", 0),
            "confidence_distribution": kg_result.get("confidence_distribution", {}),
            # W5b：哪类边不可引要能指出来；整图 candidate_only 之外还要有按关系分解。
            "confidence_by_relation": kg_result.get("confidence_by_relation", {}),
            "confidence_policy": kg_result.get("confidence_policy", {}),
            "core_edges": kg_result.get("core_edges", {}),
            "flags": kg_result.get("flags", []),
            "orphan_ratio": kg_result.get("orphan_ratio", 0),
            "recommendations": kg_result.get("recommendations", []),
        },
    }

    if args.json:
        print(json.dumps(combined, ensure_ascii=False, indent=2))
        return 0

    print("╔══════════════════════════════════════╗")
    print("║  ADR-0250: 星图+KG 联合健康视图      ║")
    print("╚══════════════════════════════════════╝")
    print()
    print("[star map]")
    print(f"  nodes={starmap_summary['nodes_total']} edges={starmap_summary['edges_total']} orphans={starmap_summary['orphans']}")
    print()
    print("[kg corpus health]")
    kh = kg_result
    if kh.get("error"):
        print(f"  ERROR: {kh['error']}")
    else:
        print(f"  health_score={kh.get('health_score', '?')}/100 {'OK' if kh.get('healthy') else 'WARN'}")
        if kh.get("usage_policy"):
            # W5b：三态口径——unknown 不得落进 "citable" 分支（缺数据不发绿）。
            _policy = kh["usage_policy"]
            if _policy == "candidate_only":
                print(f"  usage: candidate_only — 只做候选发现，不作判据（{kh.get('usage_policy_reason', '')}）")
            elif _policy == "citable":
                print("  usage: citable — 置信覆盖达标，可作判据引用")
            else:
                print(f"  usage: {_policy} — 置信口径无法判定，不当作判据（{kh.get('usage_policy_reason', '')}）")
        cd = kh.get("confidence_distribution", {})
        print(f"  confidence: EXTRACTED={cd.get('EXTRACTED', 0)} INFERRED={cd.get('INFERRED', 0)} AMBIGUOUS={cd.get('AMBIGUOUS', 0)} UNKNOWN={cd.get('UNKNOWN', 0)}")
        print(f"  orphan_ratio: {kh.get('orphan_ratio', 0):.1%}")
        for f in kh.get("flags", []):
            print(f"  [{f['level']}] {f['reason']}")
        if kh.get("recommendations"):
            print("  recommendations:")
            for r in kh["recommendations"][:5]:
                print(f"    - {r}")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    from collections import Counter

    nodes, edges = _load_graph()
    _, out_edges, in_edges = _build_index(nodes, edges)

    node_kind = Counter(str(n.get("kind") or "?") for n in nodes)
    edge_kind = Counter(str(e.get("kind") or "?") for e in edges)

    orphan_count = 0
    for n in nodes:
        ref = str(n.get("ref") or "")
        if ref and not out_edges.get(ref) and not in_edges.get(ref):
            orphan_count += 1

    # 最高出度/入度
    def _top(edges_map: dict[str, list[dict[str, Any]]], k: int = 5) -> list[tuple[str, int]]:
        counts = [(r, len(v)) for r, v in edges_map.items()]
        return sorted(counts, key=lambda x: -x[1])[:k]

    summary_obj = {
        "nodes_total": len(nodes),
        "nodes_by_kind": dict(node_kind),
        "edges_total": len(edges),
        "edges_by_kind": dict(edge_kind),
        "orphans": orphan_count,
        "top_out_degree": _top(out_edges),
        "top_in_degree": _top(in_edges),
    }

    # ADR-0250: 附加 KG 语料健康/信心分布
    kg_health = None
    if getattr(args, "kg_confidence", False):
        try:
            from scripts.search.kg_preflight import corpus_health
            from scripts.search.knowledge_graph_query import load_graph
            kg_data = load_graph(tier="lite")
            if kg_data and kg_data.get("nodes"):
                kg_health = corpus_health(kg_data)
                summary_obj["kg_confidence"] = {
                    "health_score": kg_health["health_score"],
                    "healthy": kg_health["healthy"],
                    "confidence_distribution": kg_health["confidence_distribution"],
                    "flags": kg_health["flags"],
                    "recommendations": kg_health["recommendations"][:3],
                }
        except Exception as e:
            summary_obj["kg_confidence"] = {"error": str(e)}

    if args.json:
        print(json.dumps(summary_obj, ensure_ascii=False, indent=2))
        return 0

    print(f"[star map summary]")
    print(f"  nodes={len(nodes)} edges={len(edges)} orphans={orphan_count}")
    print(f"  nodes_by_kind: {dict(node_kind)}")
    print(f"  edges_by_kind: {dict(edge_kind)}")
    print("  top out-degree (最「影响面」大):")
    for r, c in summary_obj["top_out_degree"]:
        print(f"    {r}  out={c}")
    print("  top in-degree (最「被依赖」大):")
    for r, c in summary_obj["top_in_degree"]:
        print(f"    {r}  in={c}")

    # ADR-0250: 输出 KG 信心分布
    if kg_health:
        print()
        print(f"[kg confidence] health={kg_health['health_score']}/100 {'OK' if kg_health['healthy'] else 'WARN'}")
        cd = kg_health.get("confidence_distribution", {})
        print(f"  confidence: EXTRACTED={cd.get('EXTRACTED',0)} INFERRED={cd.get('INFERRED',0)} AMBIGUOUS={cd.get('AMBIGUOUS',0)} UNKNOWN={cd.get('UNKNOWN',0)}")
        for f in kg_health.get("flags", []):
            print(f"  [{f['level']}] {f['reason']}")

    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="starmap_query",
        description="Star Map Query CLI · orphans/panel-chain/cap-impact/subgraph/summary/health/evidence-run/next-actions/snapshot/trend/gate/digest/autofix/timeline-rotate",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_orph = sub.add_parser("orphans", help="列出无边节点")
    p_orph.add_argument("--kind", choices=["all", "capability", "panel", "signal", "doc"], default="all")
    p_orph.add_argument("--json", action="store_true")
    p_orph.set_defaults(func=cmd_orphans)

    p_pc = sub.add_parser("panel-chain", help="面板上游信号链")
    p_pc.add_argument("panel_id")
    p_pc.add_argument("--depth", type=int, default=3)
    p_pc.add_argument("--json", action="store_true")
    p_pc.set_defaults(func=cmd_panel_chain)

    p_ci = sub.add_parser("cap-impact", help="能力下游影响面")
    p_ci.add_argument("cap_id")
    p_ci.add_argument("--depth", type=int, default=3)
    p_ci.add_argument("--json", action="store_true")
    p_ci.set_defaults(func=cmd_cap_impact)

    p_sg = sub.add_parser("subgraph", help="任意节点 N 跳邻域")
    p_sg.add_argument("ref")
    p_sg.add_argument("--depth", type=int, default=2)
    p_sg.add_argument("--json", action="store_true")
    p_sg.set_defaults(func=cmd_subgraph)

    p_sum = sub.add_parser("summary", help="全图一屏")
    p_sum.add_argument("--json", action="store_true")
    p_sum.add_argument("--kg-confidence", action="store_true", help="ADR-0250: 附加 KG 语料健康/信心分布")
    p_sum.set_defaults(func=cmd_summary)

    p_hp = sub.add_parser("health", help="星图健康分 · 结构分与证据分并列（证据 UNKNOWN 不给 A）")
    p_hp.add_argument("--json", action="store_true")
    p_hp.set_defaults(func=cmd_health)

    p_er = sub.add_parser("evidence-run", help="只读探针执行 · 写 data/starmap/probe_execution.json")
    p_er.add_argument("--json", action="store_true")
    p_er.set_defaults(func=cmd_evidence_run)

    # ADR-0250: KG 语料健康桥接
    p_kgh = sub.add_parser("kg-health", help="ADR-0250: KG 语料健康 + 星图健康联合视图")
    p_kgh.add_argument("--json", action="store_true")
    p_kgh.set_defaults(func=cmd_kg_health)

    p_na = sub.add_parser("next-actions", help="自驱动推荐 · 按反向引用杠杆排序孤儿")
    p_na.add_argument("--top", type=int, default=5, help="取前 N 条")
    p_na.add_argument("--include-zero", action="store_true", help="包含反向引用=0 的孤儿")
    p_na.add_argument("--json", action="store_true")
    p_na.set_defaults(func=cmd_next_actions)

    p_snap = sub.add_parser("snapshot", help="追加当前 health 到 timeline.jsonl")
    p_snap.add_argument(
        "--event",
        # ADR-0400 D3：只重打分不重建图 → event="snapshot"。该值必须在此 choices 里：
        # 缺了它 argparse 直接 exit 2，而调用方（check_starmap_bidirectional_alignment
        # ._append_timeline_snapshot）把 stderr 吞掉 → timeline 静默冻结 39h 无人知（W5c 血证）。
        choices=["snapshot", "build", "manual", "ci", "pre-commit", "shift-open", "shift-close"],
        default="manual",
    )
    p_snap.add_argument("--note", type=str, default="", help="可选 · 短注释")
    p_snap.add_argument("--json", action="store_true")
    p_snap.set_defaults(func=cmd_snapshot)

    p_tr = sub.add_parser("trend", help="读 timeline · 走势 + 回落告警")
    p_tr.add_argument("--last", type=int, default=10, help="最近 N 条 · 默认 10")
    p_tr.add_argument("--days", type=int, default=0, help="最近 N 天 · 默认不过滤")
    p_tr.add_argument("--json", action="store_true")
    p_tr.set_defaults(func=cmd_trend)

    p_gate = sub.add_parser("gate", help="pre-commit / CI 守卫 · 检查新增能力骨架合规")
    p_gate.add_argument("--added-caps", type=str, default="", help="逗号分隔 cap_id 列表")
    p_gate.add_argument("--new-files", type=str, default="", help="逗号分隔新加文件路径 · 辅助")
    p_gate.add_argument("--json", action="store_true")
    p_gate.set_defaults(func=cmd_gate)

    p_dg = sub.add_parser("digest", help="紧凑型星图健康摘要 · 三面共消费")
    p_dg.add_argument("--top-actions", type=int, default=2, help="top N next-actions · 默认 2")
    p_dg.add_argument("--trend-last", type=int, default=3, help="最近 M 条 trend · 默认 3")
    p_dg.add_argument("--json", action="store_true")
    p_dg.set_defaults(func=cmd_digest)

    p_af = sub.add_parser("autofix", help="L7 自演化 · 孤儿 → upstream/downstream 候选 patch 提案")
    p_af.add_argument("--top", type=int, default=3, help="取前 N 条孤儿生成提案")
    p_af.add_argument(
        "--cap-id",
        type=str,
        default="",
        help="手动指定目标 cap_id (任意 · 非孤儿也可) · 会覆盖 --top 的孤儿选择",
    )
    p_af.add_argument(
        "--min-confidence",
        type=float,
        default=0.5,
        help="最低 AST 置信度门槛 · 低于则 skip · 默认 0.5",
    )
    p_af.add_argument("--dry-run", action="store_true", help="只打印 · 不写文件")
    p_af.add_argument("--json", action="store_true")
    p_af.set_defaults(func=cmd_autofix)

    p_tr2 = sub.add_parser("timeline-rotate", help="L7 · 归档 D 天前 timeline 记录")
    p_tr2.add_argument(
        "--older-than-days",
        type=int,
        default=90,
        help="归档 N 天前记录 · 默认 90",
    )
    p_tr2.add_argument("--dry-run", action="store_true", help="只汇报 · 不写文件")
    p_tr2.add_argument("--json", action="store_true")
    p_tr2.set_defaults(func=cmd_timeline_rotate)

    ns = p.parse_args(argv)
    return int(ns.func(ns) or 0)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["main"]


__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "governance_starmap_query",
            "type": "script",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py",
            },
            "upstream": [
                "data/starmap/nodes.jsonl",
                "data/starmap/edges.jsonl",
                "data/governance/starmap_alignment_report.json",
                "data/governance/starmap_timeline.jsonl",
                "config/capability_manifest.json",
                "config/starmap_gate_exemptions.yaml",
                "siqqis_core/src/siqqis_core/scripts/governance/build_starmap_projection.py",
            ],
            "downstream": [
                "siqqis_core/src/siqqis_core/scripts/governance/check_starmap_bidirectional_alignment.py",
                "scripts/hooks/starmap_gate_hook.py",
                "scripts/agent/session_mind_snapshot.py",
                "scripts/agent/governance_packet.py",
                "data/governance/starmap_autofix_proposals/",
                "data/governance/starmap_timeline_archive/",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "CLI 工具 · 供奴家/专工查询星图 · 无独立 dashboard 需求 · 输出喂入已有 starmap_alignment_report + 天眼模式 + timeline.jsonl",
            },
            "upstream_doc": "docs/platform/SIQQIS_SELF_STARMAP.md",
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g10",
            "adr_trace": "ORDER-STARMAP-EVOLVE-001",
            "notes": "星图从被查(L3)→自驱(L4)→自治(L5)→参与决策(L6)→自演化(L7) · 14 子命令 orphans/panel-chain/cap-impact/subgraph/summary/health/evidence-run/next-actions/snapshot/trend/gate/digest/autofix/timeline-rotate · evidence-run 只跑只读探针并写 data/starmap/probe_execution.json，health 结构分与证据分并列（W2a）",
        }
    ],
}
