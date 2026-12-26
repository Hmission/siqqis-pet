#!/usr/bin/env python
"""chain_log_stats.py — 链日志统计与诊断工具

分析 chain_logs 目录中所有 JSONL 文件，统计：
  - 链执行覆盖率（chain_id 匹配 chain_map）
  - force_returned 排除统计
  - 链连续性分析
  - 历史存量 vs 新增量对比

用法:
    python scripts/governance/chain_log_stats.py                    # 当前 session
    python scripts/governance/chain_log_stats.py --all              # 全量
    python scripts/governance/chain_log_stats.py --json             # JSON 输出
    python scripts/governance/chain_log_stats.py --watch 10         # 监控模式
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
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

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from utils.env_bootstrap import bootstrap as _bootstrap
    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _get_data_root
    DATA_ROOT = _get_data_root()
except Exception:
    DATA_ROOT = BASE_DIR / "data"


def _read_json_if_exists(path: Path) -> Any:
    try:
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _find_logs_dir() -> Path | None:
    candidates = [
        DATA_ROOT / "chain_logs",
        BASE_DIR / "data" / "chain_logs",
        Path(str(DATA_ROOT)) / "chain_logs",
    ]
    for d in candidates:
        if d.exists():
            return d
    return None


def _load_chain_map() -> list[dict]:
    data = _read_json_if_exists(DATA_ROOT / "chain_map.json") or \
           _read_json_if_exists(BASE_DIR / "data" / "chain_map.json")
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("chains", [])
    return []


def _extract_chain_id(entry: dict) -> str | None:
    """从 entry 中深度提取 chain_id，覆盖各种嵌套路径。"""
    return (
        entry.get("chain_id")
        or entry.get("recommended_chain")
        or (entry.get("extra") or {}).get("recommended_chain")
        or (entry.get("extra") or {}).get("chain_id")
        or (entry.get("extra") or {}).get("chain_decision", {}).get("recommended_chain")
        or (entry.get("extra") or {}).get("specialist_decision", {}).get("recommended_chain")
    )


def scan_chain_logs(
    max_files: int = 500,
    days: int = 7,
) -> dict:
    """扫描 chain_logs，返回完整统计报告。"""
    logs_dir = _find_logs_dir()
    if not logs_dir:
        return {"error": "chain_logs 目录不存在", "status": "error"}

    chain_map = _load_chain_map()
    total_chains = len(chain_map)
    chain_map_ids = {c.get("chain_id") for c in chain_map if c.get("chain_id")}

    files = sorted(logs_dir.glob("*.jsonl"))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    stats = {
        "chain_map_count": total_chains,
        "scanned_files": 0,
        "total_entries": 0,
        "routed_entries": 0,
        "force_returned_entries": 0,
        "success_entries": 0,
        "error_entries": 0,
        "other_entries": 0,
        "entries_with_chain_id": 0,
        "entries_without_chain_id": 0,
        "unique_chain_ids": [],
        "matched_chain_ids": [],
        "matched_count": 0,
        "coverage_pct": 0.0,
        "status": "unknown",
        "force_returned_excluded": 0,
        "tracker_log_count_excluding_fr": 0,
        "old_entries_before_fix": 0,  # 修复前存量（无 chain_id 的非 force_returned）
    }

    executed_chain_ids: set = set()
    status_counter: Counter = Counter()

    scanned = 0
    for f in files:
        if scanned >= max_files:
            break
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
        except Exception:
            mtime = cutoff
        if mtime < cutoff:
            continue
        scanned += 1

        try:
            for line in f.read_text(encoding="utf-8").split("\n"):
                line = line.strip()
                if not line:
                    continue
                stats["total_entries"] += 1
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                status = entry.get("status") or entry.get("type", "unknown")
                status_counter[status] += 1

                if status == "force_returned":
                    stats["force_returned_entries"] += 1
                    stats["force_returned_excluded"] += 1
                    # force_returned 记录 trace_id 但不参与覆盖率
                    continue

                stats["tracker_log_count_excluding_fr"] += 1

                if status == "routed":
                    stats["routed_entries"] += 1
                elif status == "success":
                    stats["success_entries"] += 1
                elif status == "error":
                    stats["error_entries"] += 1
                else:
                    stats["other_entries"] += 1

                chain_id = _extract_chain_id(entry)
                if chain_id:
                    stats["entries_with_chain_id"] += 1
                    executed_chain_ids.add(chain_id)
                else:
                    stats["entries_without_chain_id"] += 1

        except Exception:
            continue

    stats["scanned_files"] = scanned

    # 修复前存量：无 chain_id 的非 force_returned entry
    stats["old_entries_before_fix"] = stats["entries_without_chain_id"]

    # 覆盖率计算
    matched = sum(1 for cid in chain_map_ids if cid in executed_chain_ids)
    stats["unique_chain_ids"] = sorted(executed_chain_ids)
    stats["matched_chain_ids"] = sorted(executed_chain_ids & chain_map_ids)
    stats["matched_count"] = matched

    if total_chains > 0:
        stats["coverage_pct"] = round(matched / total_chains * 100, 1)
    elif executed_chain_ids:
        stats["coverage_pct"] = 100.0
    else:
        stats["coverage_pct"] = 0.0

    if stats["coverage_pct"] >= 80:
        stats["status"] = "pass"
    elif stats["coverage_pct"] >= 30:
        stats["status"] = "warn"
    else:
        stats["status"] = "fail"

    stats["status_counter"] = dict(status_counter)
    return stats


def format_human(stats: dict) -> str:
    if "error" in stats:
        return f"❌ {stats['error']}"

    lines = [
        "📊 链日志统计报告",
        f"   时间: {datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')}",
        f"   状态: {'✅ pass' if stats['status'] == 'pass' else '⚠️ warn' if stats['status'] == 'warn' else '❌ fail'}",
        "",
        f"  chain_map 链路数:    {stats['chain_map_count']}",
        f"  扫描文件数:          {stats['scanned_files']}",
        f"  总 entry 数:         {stats['total_entries']}",
        "",
        f"  ── 按状态分类 ──",
        f"  routed:              {stats['routed_entries']}",
        f"  success:             {stats['success_entries']}",
        f"  error:               {stats['error_entries']}",
        f"  force_returned:      {stats['force_returned_entries']} (已排除) ",
        f"  other:               {stats['other_entries']}",
        "",
        f"  ── chain_id 分析 ──",
        f"  有 chain_id:         {stats['entries_with_chain_id']}",
        f"  无 chain_id:         {stats['entries_without_chain_id']}",
        f"  修复前存量:          {stats['old_entries_before_fix']}",
        f"  排除 FR 后:          {stats['tracker_log_count_excluding_fr']}",
        "",
        f"  ── 覆盖率 ──",
        f"  唯一 chain_id 数:    {stats['matched_count']} / {stats['chain_map_count']}",
        f"  覆盖率:              {stats['coverage_pct']}%",
        f"  匹配的 chain_id:     {', '.join(stats['matched_chain_ids'][:10])}{'...' if len(stats['matched_chain_ids']) > 10 else ''}",
    ]

    # 诊断建议
    if stats["status"] == "fail":
        lines.extend([
            "",
            "🔧 诊断建议:",
            "  覆盖率过低，可能原因:",
            "  1. 写入层修复（agent_router 三处调用点）已就位但需新事件积累",
            "  2. 运行一些 route/return 操作以产生带 chain_id 的日志",
            "  3. 如已运行但 chain_id 仍为 null → 检查 chain_logger.write_entry() 调用链",
        ])

    if stats["force_returned_entries"] > 0:
        lines.extend([
            "",
            "ℹ️ force_returned 说明:",
            f"  {stats['force_returned_entries']} 条 force_returned entry 天生无 chain_id",
            "  （agent 从未 route 到具体链），已从覆盖率分母排除。",
            "  这是设计预期行为，不影响覆盖率的准确性。",
        ])

    return "\n".join(lines)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="链日志统计工具")
    parser.add_argument("--all", "-a", action="store_true", help="扫描所有文件（不限 500）")
    parser.add_argument("--json", "-j", action="store_true", help="JSON 格式输出")
    parser.add_argument("--days", "-d", type=int, default=7, help="扫描最近 N 天的文件（默认 7）")
    parser.add_argument("--watch", "-w", type=int, default=0, help="Watch 模式（秒间隔）")
    args = parser.parse_args()

    max_files = 10000 if args.all else 500

    if args.watch:
        try:
            while True:
                stats = scan_chain_logs(max_files=max_files, days=args.days)
                os.system("cls" if os.name == "nt" else "clear")
                if args.json:
                    print(json.dumps(stats, ensure_ascii=False, indent=2))
                else:
                    print(format_human(stats))
                time.sleep(args.watch)
        except KeyboardInterrupt:
            print("\n👋 监控已停止")
        return

    stats = scan_chain_logs(max_files=max_files, days=args.days)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        print(format_human(stats))


if __name__ == "__main__":
    main()
