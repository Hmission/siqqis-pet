"""
wiki_export.py — ADR-0250: 知识图谱 Wiki 导出

将 KG 社区检测结果、节点和边信息导出为 Wiki 格式的 Markdown 文档。
支持:
  - 社区总览页 (Community Overview)
  - 社区详情页 (Community Detail)
  - 节点详情页 (Node Detail)
  - 热点节点页 (Hotspots)
  - 惊奇发现页 (Surprising Connections)

输出到 data/kg_wiki/ 目录。

用法:
  python scripts/search/kg_wenpu/wiki_export.py                    # 全量导出
  python scripts/search/kg_wenpu/wiki_export.py --community-id 0   # 单个社区
  python scripts/search/kg_wenpu/wiki_export.py --node-id code_xxx # 单个节点
  python scripts/search/kg_wenpu/wiki_export.py --hotspots          # 热点页
  python scripts/search/kg_wenpu/wiki_export.py --surprising        # 惊奇发现页
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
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

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_WIKI_DIR = _PROJECT_ROOT / "data" / "kg_wiki"
_WIKI_DIR.mkdir(parents=True, exist_ok=True)

RELATION_LABELS_CN: Dict[str, str] = {
    "belongs_to": "归属",
    "relates": "关联",
    "imports": "导入",
    "calls": "调用",
    "documents": "文档说明",
    "implements": "实现",
    "documented_by": "被文档说明",
    "configured_by": "由配置驱动",
    "supersedes": "替代",
    "feeds_into": "流入",
    "references_doc": "引用文档",
    "manifest_depends_on": "能力依赖",
    "facade_delegates_to": "门面委托",
    "defines_contract_for": "定义契约",
    "evidence_for": "作为证据",
    "blocks_action_until": "阻断直到",
    "tests": "测试",
    "verifies": "验证",
    "awakens": "唤醒",
    "feeds_subconscious": "喂入潜意识",
    "routes_action": "路由行动",
    "heals": "自愈",
    "evolves_from": "演化自",
    "rewards": "奖励反馈",
    "guards_identity": "守护身份",
}


def _rel_cn(relation: str) -> str:
    return RELATION_LABELS_CN.get(relation, relation)


def _escape_wiki(text: str) -> str:
    """转义 Wiki 特殊字符。"""
    return text.replace("|", "\\|").replace("{", "\\{").replace("}", "\\}")


def _get_graph_data(tier: str = "lite") -> Optional[Dict[str, Any]]:
    """加载 KG 数据。"""
    try:
        from scripts.search.knowledge_graph_query import load_graph
        return load_graph(tier=tier)
    except Exception:
        return None


def _load_communities() -> Optional[Dict[str, Any]]:
    """加载社区检测结果。"""
    comm_path = _PROJECT_ROOT / "data" / "kg_communities" / "community_map.json"
    if not comm_path.exists():
        return None
    try:
        with open(comm_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def export_community_overview() -> str:
    """导出社区总览页。"""
    comm_data = _load_communities()
    graph_data = _get_graph_data("lite")

    lines: List[str] = []
    lines.append("# 🏘️ 知识图谱社区总览")
    lines.append("")
    lines.append(f"> 生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    if not comm_data:
        lines.append("> ⚠️ 社区数据未生成，请先运行 `community_detection.py`")
        return "\n".join(lines)

    num_comms = comm_data.get("num_communities", 0)
    modularity = comm_data.get("modularity", 0)
    orphan_nodes = comm_data.get("orphan_nodes", 0)
    total_nodes = comm_data.get("total_nodes", 0)

    lines.append("## 📊 统计概览")
    lines.append("")
    lines.append(f"| 指标 | 值 |")
    lines.append(f"|------|-----|")
    lines.append(f"| 社区总数 | {num_comms} |")
    lines.append(f"| 模块度 (Modularity) | {modularity:.4f} |")
    lines.append(f"| 总节点数 | {total_nodes} |")
    lines.append(f"| 孤立节点数 | {orphan_nodes} |")
    lines.append(f"| 非孤立节点占比 | {(total_nodes - orphan_nodes) / max(total_nodes, 1) * 100:.1f}% |")
    lines.append("")

    # 语料健康
    try:
        from scripts.search.kg_preflight import corpus_health
        if graph_data:
            health = corpus_health(graph_data)
            lines.append("## 🩺 语料健康")
            lines.append("")
            lines.append(f"- **健康评分**: {health['health_score']}/100 {'✅' if health['healthy'] else '⚠️'}")
            lines.append(f"- **边信心分布**: {health['confidence_distribution']}")
            if health['flags']:
                lines.append(f"- **告警**:")
                for f in health['flags']:
                    lines.append(f"  - [{f['level']}] {f['reason']}")
            if health['recommendations']:
                lines.append(f"- **建议**:")
                for r in health['recommendations']:
                    lines.append(f"  - {r}")
            lines.append("")
    except Exception:
        pass

    # 社区列表
    top_comms = comm_data.get("top_communities", [])
    lines.append("## 🏘️ Top 社区")
    lines.append("")
    lines.append(f"| 排名 | 社区ID | 大小 | 主要类型 | 凝聚度 |")
    lines.append(f"|------|--------|------|----------|--------|")

    try:
        from scripts.search.kg_wenpu.community_detection import community_cohesion
    except ImportError:
        community_cohesion = None

    for tc in top_comms[:20]:
        cid = tc.get("community_id", "?")
        size = tc.get("size", 0)
        types = ", ".join(t.get("type", "?") for t in tc.get("top_types", [])[:3])

        cohesion_str = "—"
        if community_cohesion:
            try:
                ch = community_cohesion(int(cid))
                if ch:
                    cohesion_str = f"{ch['cohesion']:.3f} ({ch['level']})"
            except Exception:
                pass

        lines.append(f"| {tc.get('rank', '?')} | [[社区 {cid}]](community_{cid}.md) | {size} | {types} | {cohesion_str} |")

    lines.append("")

    # 页脚
    lines.append("---")
    lines.append(f"*由 ADR-0250 Wiki 导出自动生成 · {time.strftime('%Y-%m-%d %H:%M:%S')}*")

    content = "\n".join(lines)
    out_path = _WIKI_DIR / "community_overview.md"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[wiki] 社区总览 → {out_path}")

    return content


def export_community_detail(community_id: int) -> Optional[str]:
    """导出单个社区详情页。"""
    comm_data = _load_communities()
    if not comm_data:
        return None

    node_map = comm_data.get("node_community_map", {})
    members = [nid for nid, cid in node_map.items() if cid == community_id]
    if not members:
        print(f"[wiki] 社区 {community_id} 无成员")
        return None

    lines: List[str] = []
    lines.append(f"# 🏘️ 社区 {community_id}")
    lines.append("")
    lines.append(f"> 成员数: {len(members)} | 生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    # 凝聚度
    try:
        from scripts.search.kg_wenpu.community_detection import community_cohesion
        cohesion = community_cohesion(community_id)
        if cohesion:
            lines.append("## 📐 凝聚度")
            lines.append("")
            lines.append(f"- **凝聚度**: {cohesion['cohesion']:.4f} ({cohesion['level']})")
            lines.append(f"- **内部边数**: {cohesion['internal_edges']}")
            lines.append(f"- **最大可能边数**: {cohesion['max_possible_edges']}")
            lines.append(f"- **节点类型多样性**: {cohesion['node_type_diversity']:.4f}")
            lines.append("")
    except Exception:
        pass

    # 成员列表
    lines.append("## 👥 成员节点")
    lines.append("")
    lines.append(f"| # | 节点ID |")
    lines.append(f"|---|--------|")
    for i, nid in enumerate(members[:100], 1):
        lines.append(f"| {i} | {_escape_wiki(nid)} |")
    if len(members) > 100:
        lines.append(f"| ... | *还有 {len(members) - 100} 个成员* |")
    lines.append("")

    # 页脚
    lines.append("---")
    lines.append(f"*由 ADR-0250 Wiki 导出自动生成 · [[返回总览]](community_overview.md)*")

    content = "\n".join(lines)
    out_path = _WIKI_DIR / f"community_{community_id}.md"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[wiki] 社区 {community_id} → {out_path}")

    return content


def export_hotspots() -> Optional[str]:
    """导出热点节点页。"""
    graph_data = _get_graph_data("lite")
    if not graph_data:
        return None

    try:
        from scripts.search.knowledge_graph_query import GraphEngine
        engine = GraphEngine(graph_data)
        hotspots = engine.hotspots(top_n=30)
        top_nodes = hotspots.get("top_nodes", [])
    except Exception as e:
        print(f"[wiki] 热点查询失败: {e}")
        return None

    lines: List[str] = []
    lines.append("# 🔥 知识图谱热点节点")
    lines.append("")
    lines.append(f"> 生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')} | Top 30 按度排序")
    lines.append("")

    lines.append("## 📊 热点排名")
    lines.append("")
    lines.append(f"| 排名 | 节点 | 类型 | 总度 | 入度 | 出度 |")
    lines.append(f"|------|------|------|------|------|------|")
    for i, node in enumerate(top_nodes, 1):
        nid = _escape_wiki(node.get("id", "?"))
        ntype = node.get("type", "?")
        degree = node.get("degree", 0)
        indeg = node.get("in", 0)
        outdeg = node.get("out", 0)
        lines.append(f"| {i} | {nid} | {ntype} | {degree} | {indeg} | {outdeg} |")

    lines.append("")
    lines.append("---")
    lines.append(f"*由 ADR-0250 Wiki 导出自动生成 · [[返回总览]](community_overview.md)*")

    content = "\n".join(lines)
    out_path = _WIKI_DIR / "hotspots.md"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[wiki] 热点 → {out_path}")

    return content


def export_surprising() -> Optional[str]:
    """导出惊奇发现页。"""
    graph_data = _get_graph_data("lite")
    if not graph_data:
        return None

    try:
        from scripts.search.knowledge_graph_query import GraphEngine
        engine = GraphEngine(graph_data)
        surprising = engine.surprising_connections(top_n=30)
        connections = surprising.get("surprising_connections", [])
    except Exception as e:
        print(f"[wiki] 惊奇发现查询失败: {e}")
        return None

    lines: List[str] = []
    lines.append("# 💡 惊奇发现 — 意外连接")
    lines.append("")
    lines.append(f"> 生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')} | Top 30 按惊奇分排序")
    lines.append("")

    lines.append("## 🔍 意外连接列表")
    lines.append("")
    lines.append(f"| 排名 | 源节点 | 目标节点 | 关系 | 惊奇分 | 原因 |")
    lines.append(f"|------|--------|----------|------|--------|------|")
    for i, conn in enumerate(connections, 1):
        src = _escape_wiki(conn.get("source", "?"))
        tgt = _escape_wiki(conn.get("target", "?"))
        rel = _rel_cn(conn.get("relation", "?"))
        score = conn.get("surprise_score", 0)
        reasons = ", ".join(conn.get("surprise_reasons", []))
        lines.append(f"| {i} | {src} | {tgt} | {rel} | {score:.1f} | {reasons} |")

    lines.append("")
    lines.append("---")
    lines.append(f"*由 ADR-0250 Wiki 导出自动生成 · [[返回总览]](community_overview.md)*")

    content = "\n".join(lines)
    out_path = _WIKI_DIR / "surprising_connections.md"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[wiki] 惊奇发现 → {out_path}")

    return content


def export_node_detail(node_id: str) -> Optional[str]:
    """导出单个节点详情页。"""
    graph_data = _get_graph_data("full")
    if not graph_data:
        return None

    nodes = graph_data.get("nodes", [])
    edges = graph_data.get("edges", [])

    # 查找节点
    target_node: Optional[Dict[str, Any]] = None
    for n in nodes:
        if isinstance(n, dict) and n.get("id") == node_id:
            target_node = n
            break

    if not target_node:
        print(f"[wiki] 节点 {node_id} 未找到")
        return None

    # 查找相关边
    incoming = [e for e in edges if e.get("target") == node_id]
    outgoing = [e for e in edges if e.get("source") == node_id]

    lines: List[str] = []
    lines.append(f"# 📄 节点: {_escape_wiki(node_id)}")
    lines.append("")

    # 节点属性
    ntype = target_node.get("type", "unknown")
    meta = target_node.get("meta", {}) if isinstance(target_node.get("meta"), dict) else {}
    lines.append("## 📋 属性")
    lines.append("")
    lines.append(f"| 属性 | 值 |")
    lines.append(f"|------|-----|")
    lines.append(f"| 类型 | {ntype} |")
    for key in ("path", "module", "source", "lifecycle", "confidence"):
        val = meta.get(key, "")
        if val:
            lines.append(f"| {key} | {_escape_wiki(str(val))} |")
    lines.append("")

    # 入边
    lines.append(f"## ⬅️ 入边 ({len(incoming)})")
    lines.append("")
    if incoming:
        lines.append(f"| 源节点 | 关系 |")
        lines.append(f"|--------|------|")
        for e in incoming[:30]:
            src = _escape_wiki(e.get("source", "?"))
            rel = _rel_cn(e.get("relation", "?"))
            lines.append(f"| {src} | {rel} |")
        if len(incoming) > 30:
            lines.append(f"| ... | *还有 {len(incoming) - 30} 条* |")
    else:
        lines.append("*无入边*")
    lines.append("")

    # 出边
    lines.append(f"## ➡️ 出边 ({len(outgoing)})")
    lines.append("")
    if outgoing:
        lines.append(f"| 目标节点 | 关系 |")
        lines.append(f"|----------|------|")
        for e in outgoing[:30]:
            tgt = _escape_wiki(e.get("target", "?"))
            rel = _rel_cn(e.get("relation", "?"))
            lines.append(f"| {tgt} | {rel} |")
        if len(outgoing) > 30:
            lines.append(f"| ... | *还有 {len(outgoing) - 30} 条* |")
    else:
        lines.append("*无出边*")
    lines.append("")

    # 社区归属
    try:
        from scripts.search.kg_wenpu.community_detection import community_of, community_neighbors
        cid = community_of(node_id)
        if cid is not None:
            lines.append("## 🏘️ 社区归属")
            lines.append("")
            lines.append(f"- 社区: [[社区 {cid}]](community_{cid}.md)")
            neighbors = community_neighbors(node_id, top_k=10)
            if neighbors:
                lines.append(f"- 同社区邻居: {', '.join(n['node_id'] for n in neighbors[:5])}")
            lines.append("")
    except Exception:
        pass

    lines.append("---")
    lines.append(f"*由 ADR-0250 Wiki 导出自动生成 · [[返回总览]](community_overview.md)*")

    content = "\n".join(lines)
    safe_name = node_id.replace("/", "_").replace("\\", "_").replace(":", "_")
    out_path = _WIKI_DIR / f"node_{safe_name}.md"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[wiki] 节点 {node_id} → {out_path}")

    return content


def export_all() -> Dict[str, Any]:
    """全量导出。"""
    t0 = time.monotonic()
    results: Dict[str, Any] = {"pages": [], "errors": []}

    # 1. 社区总览
    try:
        export_community_overview()
        results["pages"].append("community_overview.md")
    except Exception as e:
        results["errors"].append(f"community_overview: {e}")

    # 2. 热点
    try:
        export_hotspots()
        results["pages"].append("hotspots.md")
    except Exception as e:
        results["errors"].append(f"hotspots: {e}")

    # 3. 惊奇发现
    try:
        export_surprising()
        results["pages"].append("surprising_connections.md")
    except Exception as e:
        results["errors"].append(f"surprising: {e}")

    # 4. Top 社区详情
    comm_data = _load_communities()
    if comm_data:
        top_comms = comm_data.get("top_communities", [])
        for tc in top_comms[:10]:
            cid = tc.get("community_id", -1)
            if cid >= 0:
                try:
                    export_community_detail(int(cid))
                    results["pages"].append(f"community_{cid}.md")
                except Exception as e:
                    results["errors"].append(f"community_{cid}: {e}")

    elapsed = time.monotonic() - t0
    results["elapsed_s"] = round(elapsed, 2)
    results["output_dir"] = str(_WIKI_DIR)
    print(f"[wiki] 全量导出完成: {len(results['pages'])} 页, {len(results['errors'])} 错误, {elapsed:.1f}s")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="ADR-0250: KG Wiki 导出")
    parser.add_argument("--community-id", type=int, default=None, help="导出指定社区")
    parser.add_argument("--node-id", type=str, default=None, help="导出指定节点")
    parser.add_argument("--hotspots", action="store_true", help="导出热点页")
    parser.add_argument("--surprising", action="store_true", help="导出惊奇发现页")
    parser.add_argument("--all", action="store_true", help="全量导出")
    parser.add_argument("--json", action="store_true", help="JSON 输出结果")
    args = parser.parse_args()

    if args.community_id is not None:
        result = export_community_detail(args.community_id)
        if args.json:
            print(json.dumps({"ok": result is not None}, ensure_ascii=False))
    elif args.node_id:
        result = export_node_detail(args.node_id)
        if args.json:
            print(json.dumps({"ok": result is not None}, ensure_ascii=False))
    elif args.hotspots:
        export_hotspots()
    elif args.surprising:
        export_surprising()
    elif args.all:
        results = export_all()
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        # 默认: 全量导出
        results = export_all()
        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
