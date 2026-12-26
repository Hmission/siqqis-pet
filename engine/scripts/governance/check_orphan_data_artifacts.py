"""
ADR-0218 P7-3: orphan data_artifact 清理脚本

查询 KG 中 type=data_artifact 节点，分类评估：
  - active:  文件存在 + 有入边引用（保留）
  - stale:   文件已删除（可安全清理）
  - orphan:  文件存在但无入边引用（需评估后决定）

用法:
  python scripts/governance/check_orphan_data_artifacts.py           # 文本报告
  python scripts/governance/check_orphan_data_artifacts.py --json    # JSON 输出
  python scripts/governance/check_orphan_data_artifacts.py --clean   # 清理 stale 节点（交互确认）

集成入口: run_data_artifact_check() → dict
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
KG_PATH = BASE_DIR / "data" / "knowledge_graph.json"


def load_graph() -> dict:
    """加载知识图谱 JSON。"""
    if not KG_PATH.exists():
        return {"nodes": [], "edges": []}
    return json.loads(KG_PATH.read_text(encoding="utf-8"))


def run_data_artifact_check() -> dict:
    """公共入口：返回 data_artifact 节点分类报告。
    供 code_governance.py 等治理工具集成调用。
    """
    graph = load_graph()
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])

    # 仅筛选 data_artifact 节点
    artifacts = [n for n in nodes if n.get("type") == "data_artifact"]
    if not artifacts:
        return {
            "total": 0,
            "active": 0,
            "stale": 0,
            "orphan": 0,
            "details": [],
            "passed": True,
        }

    # 构建入边索引（被谁引用）
    incoming = defaultdict(list)
    for e in edges:
        tgt = e.get("target") or e.get("to")
        if tgt:
            incoming[tgt].append(e)

    active = []
    stale = []
    orphan = []

    for node in artifacts:
        nid = node.get("id", "")
        meta = node.get("meta", {})
        file_path = meta.get("path", "")
        label = node.get("label", nid)

        exists = False
        if file_path:
            full_path = BASE_DIR / file_path
            exists = full_path.exists()

        # belongs_to 边不算"有入边引用"
        meaningful_incoming = [
            e for e in incoming.get(nid, [])
            if e.get("relation") != "belongs_to"
        ]
        has_references = len(meaningful_incoming) > 0

        record = {
            "id": nid,
            "label": label,
            "path": file_path,
            "file_exists": exists,
            "incoming_refs": len(meaningful_incoming),
            "incoming_from": [e.get("source", "?") for e in meaningful_incoming[:5]],
        }

        if not exists:
            stale.append(record)
        elif not has_references:
            orphan.append(record)
        else:
            active.append(record)

    return {
        "total": len(artifacts),
        "active": len(active),
        "stale": len(stale),
        "orphan": len(orphan),
        "details": {
            "active": active,
            "stale": stale,
            "orphan": orphan,
        },
        "passed": len(stale) == 0 and len(orphan) == 0,
    }


def format_report(result: dict) -> str:
    """生成人类可读文本报告。"""
    lines = []
    lines.append("=" * 60)
    lines.append("DATA_ARTIFACT 孤岛审计报告")
    lines.append("=" * 60)
    lines.append(f"总计: {result['total']} | 活跃: {result['active']} | 过期: {result['stale']} | 孤岛: {result['orphan']}")
    lines.append("")

    if result["details"]["stale"]:
        lines.append(f"--- 过期节点 ({len(result['details']['stale'])}) — 文件已删除，可安全清理 ---")
        for d in result["details"]["stale"]:
            lines.append(f"  [STALE] {d['id']} ({d['path']})")
        lines.append("")

    if result["details"]["orphan"]:
        lines.append(f"--- 孤岛节点 ({len(result['details']['orphan'])}) — 文件存在但无引用 ---")
        for d in result["details"]["orphan"]:
            lines.append(f"  [ORPHAN] {d['id']} ({d['path']})")
        lines.append("")

    if result["details"]["active"]:
        lines.append(f"--- 活跃节点 ({len(result['details']['active'])}) — 有引用链，保留 ---")
        lines.append(f"  (省略详情，共 {len(result['details']['active'])} 个)")

    lines.append("")
    if result["passed"]:
        lines.append("结果: PASS — 无过期/孤岛 data_artifact 节点")
    else:
        lines.append(f"结果: NEEDS_ATTENTION — {result['stale']} stale, {result['orphan']} orphan")
        lines.append("建议: 先 dry-run，确认后执行 --clean")

    return "\n".join(lines)


def clean_artifacts(result: dict, dry_run: bool = True) -> dict:
    """清理过期 data_artifact 节点及其关联边。"""
    stale_ids = {d["id"] for d in result["details"]["stale"]}

    if not stale_ids:
        return {"dry_run": dry_run, "removed": 0, "message": "无过期节点需清理"}

    if dry_run:
        return {
            "dry_run": True,
            "would_remove": len(stale_ids),
            "ids": sorted(stale_ids),
            "message": f"Dry-run: 将移除 {len(stale_ids)} 个过期节点",
        }

    graph = load_graph()
    original_nodes = len(graph.get("nodes", []))
    original_edges = len(graph.get("edges", []))

    graph["nodes"] = [n for n in graph["nodes"] if n.get("id") not in stale_ids]
    graph["edges"] = [
        e for e in graph["edges"]
        if (e.get("source") or e.get("from")) not in stale_ids
        and (e.get("target") or e.get("to")) not in stale_ids
    ]

    KG_PATH.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "dry_run": False,
        "removed": len(stale_ids),
        "ids": sorted(stale_ids),
        "nodes_before": original_nodes,
        "nodes_after": len(graph["nodes"]),
        "edges_before": original_edges,
        "edges_after": len(graph["edges"]),
    }


def main():
    parser = argparse.ArgumentParser(description="ADR-0218 P7-3: orphan data_artifact 审计与清理")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("--clean", action="store_true", help="清理过期节点（交互确认）")
    parser.add_argument("--dry-run", action="store_true", help="模拟清理，不实际修改文件")
    args = parser.parse_args()

    result = run_data_artifact_check()

    if args.clean:
        if args.dry_run:
            print(json.dumps(clean_artifacts(result, dry_run=True), ensure_ascii=False, indent=2))
            return

        if result["stale"] == 0:
            print("无过期节点需要清理。")
            return

        print(format_report(result))
        print()
        confirm = input(f"确认移除 {result['stale']} 个过期节点? [y/N]: ").strip().lower()
        if confirm == "y":
            clean_result = clean_artifacts(result, dry_run=False)
            print(json.dumps(clean_result, ensure_ascii=False, indent=2))
        else:
            print("已取消。")
    elif args.json:
        # JSON 模式下不输出 details 的完整数组（太大），只输出摘要
        summary = dict(result)
        summary["details"] = {
            k: len(v) for k, v in result["details"].items()
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(format_report(result))


if __name__ == "__main__":
    main()
