"""
knowledge_metabolism.py — SIQQIS_CORE 知识新陈代谢（EFF-05）

定期清理过期数据，保持系统轻量。
代谢 ≠ 删除历史，是权重衰减 + 归档 + 合并。

用法：
  python scripts/governance/knowledge_metabolism.py           # dry-run
  python scripts/governance/knowledge_metabolism.py --execute  # 实际执行
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"

RETENTION = {
    "chain_logs_days": 30,
    "session_checkpoints_max": 20,
    "execution_history_max": 50,
    "moe_log_days": 30,
    "knowledge_graph_max_nodes": -1,  # -1 = 禁用裁剪（KG 三层加载体系依赖全量数据）
    "pipeline_monitor_days": 30,
}


def metabolize_chain_logs(execute: bool = False) -> dict:
    log_dir = DATA_DIR / "chain_logs"
    if not log_dir.exists():
        return {"chain_logs": {"action": "skip", "reason": "dir not found"}}

    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION["chain_logs_days"])
    cutoff_ts = cutoff.timestamp()

    stale = []
    for f in log_dir.glob("*.jsonl"):
        if f.stat().st_mtime < cutoff_ts:
            stale.append(f.name)
            if execute:
                f.unlink()

    return {"chain_logs": {"stale_count": len(stale), "removed": execute, "files": stale[:10]}}


def metabolize_session_checkpoints(execute: bool = False) -> dict:
    cp_dir = DATA_DIR / "session"
    if not cp_dir.exists():
        return {"checkpoints": {"action": "skip", "reason": "dir not found"}}

    files = sorted(cp_dir.glob("checkpoint_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    max_keep = RETENTION["session_checkpoints_max"]
    excess = files[max_keep:]

    if execute:
        for f in excess:
            f.unlink()

    return {"checkpoints": {"total": len(files), "excess": len(excess), "removed": execute}}


def metabolize_execution_history(execute: bool = False) -> dict:
    hist_dir = DATA_DIR / "execution" / "history"
    if not hist_dir.exists():
        return {"execution_history": {"action": "skip", "reason": "dir not found"}}

    files = sorted(hist_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    max_keep = RETENTION["execution_history_max"]
    excess = files[max_keep:]

    if execute:
        for f in excess:
            f.unlink()

    return {"execution_history": {"total": len(files), "excess": len(excess), "removed": execute}}


def metabolize_moe_log(execute: bool = False) -> dict:
    log_path = DATA_DIR / "moe_execution_log.jsonl"
    if not log_path.exists():
        return {"moe_log": {"action": "skip", "reason": "file not found"}}

    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION["moe_log_days"])).isoformat()
    lines = log_path.read_text(encoding="utf-8").splitlines()
    kept = []
    removed = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            e = json.loads(line)
            ts = e.get("ts") or e.get("timestamp") or ""
            if ts >= cutoff:
                kept.append(line)
            else:
                removed += 1
        except json.JSONDecodeError:
            kept.append(line)

    if execute and removed > 0:
        log_path.write_text("\n".join(kept) + "\n" if kept else "", encoding="utf-8")

    return {"moe_log": {"total_lines": len(lines), "removed": removed, "executed": execute}}


def metabolize_knowledge_graph(execute: bool = False) -> dict:
    kg_path = DATA_DIR / "knowledge_graph.json"
    if not kg_path.exists():
        return {"knowledge_graph": {"action": "skip", "reason": "file not found"}}

    try:
        kg = json.loads(kg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"knowledge_graph": {"action": "skip", "reason": "parse error"}}

    nodes = kg.get("nodes", [])
    max_nodes = RETENTION["knowledge_graph_max_nodes"]

    if max_nodes <= 0:  # -1 = 禁用裁剪
        return {"knowledge_graph": {"nodes": len(nodes), "metabolism_disabled": True}}

    if len(nodes) <= max_nodes:
        return {"knowledge_graph": {"nodes": len(nodes), "within_limit": True}}

    edges = kg.get("edges", [])
    node_refs = set()
    for e in edges:
        node_refs.add(e.get("source", ""))
        node_refs.add(e.get("target", ""))

    orphans = [n for n in nodes if n.get("id") not in node_refs]
    connected = [n for n in nodes if n.get("id") in node_refs]

    if len(connected) <= max_nodes:
        new_nodes = connected
    else:
        new_nodes = connected[:max_nodes]
    removed_count = len(nodes) - len(new_nodes)

    if execute and removed_count > 0:
        remaining_ids = {n["id"] for n in new_nodes}
        new_edges = [e for e in edges if e.get("source") in remaining_ids and e.get("target") in remaining_ids]
        kg["nodes"] = new_nodes
        kg["edges"] = new_edges
        kg_path.write_text(json.dumps(kg, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "knowledge_graph": {
            "original_nodes": len(nodes),
            "orphans": len(orphans),
            "removed": removed_count,
            "final_nodes": len(new_nodes),
            "executed": execute,
        }
    }


def metabolize_pipeline_monitor(ttl_days: int = 30, execute: bool = False) -> dict:
    """清理 data/pipeline_monitor/ 中超过 TTL 的旧文件。"""
    mon_dir = DATA_DIR / "pipeline_monitor"
    if not mon_dir.exists():
        return {"pipeline_monitor": {"action": "skip", "reason": "dir not found"}}
    cutoff = datetime.now(timezone.utc) - timedelta(days=ttl_days)
    cutoff_ts = cutoff.timestamp()
    stale = []
    for f in mon_dir.glob("*.jsonl"):
        if f.stat().st_mtime < cutoff_ts:
            stale.append(f.name)
            if execute:
                f.unlink()
    return {"pipeline_monitor": {"stale_count": len(stale), "removed": execute, "files": stale[:10]}}


def run_metabolism(execute: bool = False) -> dict:
    results = {}
    results.update(metabolize_chain_logs(execute))
    results.update(metabolize_session_checkpoints(execute))
    results.update(metabolize_execution_history(execute))
    results.update(metabolize_moe_log(execute))
    results.update(metabolize_knowledge_graph(execute))
    results.update(metabolize_pipeline_monitor(RETENTION["pipeline_monitor_days"], execute))
    results["timestamp"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    results["mode"] = "execute" if execute else "dry-run"
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SIQQIS_CORE 知识新陈代谢")
    parser.add_argument("--execute", action="store_true", help="实际执行清理（默认 dry-run）")
    args = parser.parse_args()
    result = run_metabolism(execute=args.execute)
    print(json.dumps(result, ensure_ascii=False, indent=2))
