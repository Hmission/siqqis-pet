"""latest_check 写者轨迹回放 / 并发检出工具（战四子装置 · v1.0）

用途：
  读 `logs/governance/latest_check_writers.jsonl`，回放谁在何时以什么内容覆写了
  `latest_check.json`。用于：

  1. 验证「战三装置」在工作（有活体数据就是成功）
  2. 检出 C9 concurrent-writer 活体证据：同一路径在短窗口内被多个 pid / writer_id
     以不同 sha1 覆盖 → 后写覆盖前写
  3. 为架构决策（单一 writer / filelock / append-only）提供数据基线

用法：
  python scripts/governance/latest_check_writers_report.py           # 最近 24h 文字摘要
  python scripts/governance/latest_check_writers_report.py --json    # JSON 输出
  python scripts/governance/latest_check_writers_report.py --since 2026-04-16T00:00:00Z
  python scripts/governance/latest_check_writers_report.py --window-sec 60  # 冲突窗口阈值
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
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

_ROOT = Path(__file__).resolve().parent.parent.parent
_TRACE_PATH = _ROOT / "logs" / "governance" / "latest_check_writers.jsonl"


def _parse_at(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def _load_entries(since: datetime | None) -> list[dict[str, Any]]:
    if not _TRACE_PATH.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in _TRACE_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        at_s = obj.get("at")
        if not at_s:
            continue
        try:
            obj["_at_dt"] = _parse_at(at_s)
        except ValueError:
            continue
        if since is not None and obj["_at_dt"] < since:
            continue
        out.append(obj)
    out.sort(key=lambda x: x["_at_dt"])
    return out


def _detect_c9_conflicts(entries: list[dict[str, Any]], window_sec: int) -> list[dict[str, Any]]:
    """C9 concurrent-writer 探针：按 path 分组，检出 window_sec 内 ≥2 distinct pid
    或 writer_id 各写不同 sha1 的情况（= last-writer-wins 活体证据）。"""
    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in entries:
        by_path[e.get("path", "<unknown>")].append(e)

    conflicts: list[dict[str, Any]] = []
    for path, arr in by_path.items():
        n = len(arr)
        for i in range(n):
            e1 = arr[i]
            t1: datetime = e1["_at_dt"]
            for j in range(i + 1, n):
                e2 = arr[j]
                t2: datetime = e2["_at_dt"]
                if (t2 - t1).total_seconds() > window_sec:
                    break
                same_pid = e1.get("pid") == e2.get("pid")
                same_writer = e1.get("writer_id") == e2.get("writer_id")
                same_sha = e1.get("sha1") == e2.get("sha1")
                if same_pid and same_writer and same_sha:
                    continue
                conflicts.append(
                    {
                        "path": path,
                        "window_seconds": round((t2 - t1).total_seconds(), 2),
                        "first": {
                            "at": e1.get("at"),
                            "writer_id": e1.get("writer_id"),
                            "pid": e1.get("pid"),
                            "sha1": e1.get("sha1"),
                            "score": e1.get("score"),
                        },
                        "second": {
                            "at": e2.get("at"),
                            "writer_id": e2.get("writer_id"),
                            "pid": e2.get("pid"),
                            "sha1": e2.get("sha1"),
                            "score": e2.get("score"),
                        },
                        "differ": {
                            "writer_id": not same_writer,
                            "pid": not same_pid,
                            "sha1": not same_sha,
                        },
                    }
                )
    return conflicts


def _summary(entries: list[dict[str, Any]], conflicts: list[dict[str, Any]]) -> dict[str, Any]:
    writers: dict[str, int] = defaultdict(int)
    pids: set[int] = set()
    paths: set[str] = set()
    score_series: list[tuple[str, Any]] = []
    for e in entries:
        writers[str(e.get("writer_id", "?"))] += 1
        if isinstance(e.get("pid"), int):
            pids.add(e["pid"])
        paths.add(str(e.get("path", "?")))
        score_series.append((e.get("at", ""), e.get("score")))

    return {
        "trace_path": str(_TRACE_PATH.relative_to(_ROOT)).replace("\\", "/"),
        "total_entries": len(entries),
        "distinct_pids": len(pids),
        "distinct_paths": len(paths),
        "writer_distribution": dict(writers),
        "c9_concurrent_conflict_count": len(conflicts),
        "score_timeline": score_series,
        "first_at": entries[0].get("at") if entries else None,
        "last_at": entries[-1].get("at") if entries else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=None, help="ISO8601 cutoff; default = now - 24h")
    ap.add_argument("--window-sec", type=int, default=60, help="C9 并发冲突检出时间窗（秒），默认 60")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()

    if args.since:
        since = _parse_at(args.since)
    else:
        since = datetime.now(timezone.utc) - timedelta(hours=24)

    entries = _load_entries(since)
    conflicts = _detect_c9_conflicts(entries, args.window_sec)
    summary = _summary(entries, conflicts)
    report = {"summary": summary, "c9_conflicts": conflicts}

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0

    s = summary
    print(f"== latest_check writer 轨迹回放 ==")
    print(f"trace:        {s['trace_path']}")
    print(f"since:        {since.isoformat()}")
    print(f"条目数:       {s['total_entries']}")
    print(f"distinct pid: {s['distinct_pids']}")
    print(f"distinct path:{s['distinct_paths']}")
    print(f"writer 分布:  {s['writer_distribution']}")
    print(f"首次:         {s['first_at']}")
    print(f"末次:         {s['last_at']}")
    print()

    if not entries:
        print(
            "[empty] 窗口内无写者记录。若 daemon 在运行而这里为空，"
            "说明长驻 daemon 的 python 进程 import 的 governance_health_check 是旧版本"
            "（trace 装置于 战三/commit db534fc5 新增）。"
        )
        return 0

    print(f"== score 时间线 ==")
    for at, score in s["score_timeline"]:
        print(f"  {at}  score={score}")
    print()

    print(f"== C9 concurrent-writer 冲突检出（window={args.window_sec}s）==")
    if not conflicts:
        print("  [none] 本窗口内未发现冲突。")
        print("  注：若已知多进程（如 King daemon + 手动）同时在写但此处无冲突，")
        print(
            "      很可能是 daemon 还跑旧版无 trace 的 governance_health_check，"
            "需 daemon 重启才会现形（PSEUDO_STABILITY §3.2 C9 注脚）。"
        )
    else:
        for c in conflicts:
            differ = [k for k, v in c["differ"].items() if v]
            print(f"  ⚠ {c['first']['at']} → {c['second']['at']} " f"(Δ={c['window_seconds']}s, differ={differ})")
            print(
                f"     first:  writer={c['first']['writer_id']} pid={c['first']['pid']} "
                f"sha1={(c['first']['sha1'] or '')[:10]} score={c['first']['score']}"
            )
            print(
                f"     second: writer={c['second']['writer_id']} pid={c['second']['pid']} "
                f"sha1={(c['second']['sha1'] or '')[:10]} score={c['second']['score']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
