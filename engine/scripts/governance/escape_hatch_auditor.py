#!/usr/bin/env python3
"""escape_hatch_auditor.py — 逃生口审计日志工具

追踪所有治理逃生口（SIQQIS_ALLOW_* 环境变量）的使用情况：
  · 写入 data/_governance/escape_hatch_audit.jsonl
  · 供 pre_commit_check / safe_stage / git_governance 等调用
  · 支持查询和报告

用法：
    # 作为模块导入（在逃生口触发时调用）
    from scripts.governance.escape_hatch_auditor import log_escape_hatch
    log_escape_hatch(hatch="SIQQIS_ALLOW_CROSS_LAYER", reason="P1 fix needed self-claim", context={"staged": 3})

    # CLI 查询
    python scripts/governance/escape_hatch_auditor.py                 # 显示最近 10 条
    python scripts/governance/escape_hatch_auditor.py --last 20       # 最近 20 条
    python scripts/governance/escape_hatch_auditor.py --stats         # 统计汇总
    python scripts/governance/escape_hatch_auditor.py --since 7d      # 最近 7 天
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT_PATH = ROOT / "data" / "_governance" / "escape_hatch_audit.jsonl"

# 已注册的逃生口清单
KNOWN_HATCHES = [
    "SIQQIS_ALLOW_CROSS_LAYER",     # §K/§J 跨层放行
    "SIQQIS_ALLOW_ORPHAN_STAGE",    # stage_ownership_gate 跳过孤儿检查
    "SIQQIS_ALLOW_RAW_GIT_ADD",     # 绕过 safe_stage 强制
    "SIQQIS_SKIP_PRECOMPRESS",      # 跳过静态资源预压缩
    "SIQQIS_ALLOW_NGINX_RESTART",   # 允许 nginx stop/restart
    "SIQQIS_K_MUTEX_STRICT",        # §K STRICT 模式（反向：设为 0 时放行）
]


def log_escape_hatch(
    hatch: str,
    reason: str = "",
    context: dict | None = None,
    *,
    source: str = "",
) -> str:
    """记录一次逃生口使用。

    Args:
        hatch: 逃生口环境变量名（如 "SIQQIS_ALLOW_CROSS_LAYER"）
        reason: 使用原因（人读）
        context: 附加上下文数据
        source: 调用来源（脚本/函数名）

    Returns:
        写入的 JSON 行
    """
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)

    # 解析当前 agent 身份
    agent_id = None
    for key in ("SIQQIS_AGENT_ID", "KAL_AGENT_ID", "DWS_SESSION", "AGENT_SESSION_ID"):
        val = (os.environ.get(key) or "").strip()
        if val:
            agent_id = val
            break

    record = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "hatch": hatch,
        "reason": reason[:200] if reason else "",
        "agent_id": agent_id,
        "source": source or _guess_source(),
        "context": context or {},
        "git_branch": _current_branch(),
        "git_author": _git_author(),
    }

    line = json.dumps(record, ensure_ascii=False)
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

    return line


def _guess_source() -> str:
    """从调用栈推断来源脚本。"""
    import traceback
    stack = traceback.extract_stack()
    for frame in reversed(stack):
        filename = os.path.basename(frame.filename)
        if filename not in ("escape_hatch_auditor.py", "pre_commit_check.py", "__init__.py"):
            return f"{filename}:{frame.lineno}"
    return "unknown"


def _current_branch() -> str:
    try:
        import subprocess
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=3,
            cwd=str(ROOT), encoding="utf-8", errors="replace",
        )
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _git_author() -> str:
    try:
        import subprocess
        result = subprocess.run(
            ["git", "config", "--get", "user.name"],
            capture_output=True, text=True, timeout=3,
            cwd=str(ROOT), encoding="utf-8", errors="replace",
        )
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _load_records(since_days: float | None = None) -> list[dict]:
    """加载审计记录。"""
    if not AUDIT_PATH.exists():
        return []
    records = []
    cutoff = None
    if since_days is not None:
        cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=since_days)

    with AUDIT_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if cutoff:
                    ts = dt.datetime.fromisoformat(rec.get("ts", "").replace("Z", "+00:00"))
                    if ts < cutoff:
                        continue
                records.append(rec)
            except json.JSONDecodeError:
                continue
    return records


def _print_records(records: list[dict], limit: int = 10) -> None:
    """打印审计记录。"""
    if not records:
        print("[auditor] 无记录")
        return

    print(f"[escape_hatch_audit] 最近 {min(limit, len(records))} 条记录：")
    print("-" * 80)
    for rec in records[-limit:]:
        ts = rec.get("ts", "?")[:19]
        hatch = rec.get("hatch", "?")
        agent = rec.get("agent_id", "?")
        reason = rec.get("reason", "")[:50]
        source = rec.get("source", "?")
        branch = rec.get("git_branch", "?")
        print(f"  {ts}  {hatch}")
        print(f"    agent={agent}  branch={branch}  src={source}")
        if reason:
            print(f"    reason: {reason}")
        print()


def _print_stats(records: list[dict]) -> None:
    """打印统计汇总。"""
    if not records:
        print("[auditor] 无记录")
        return

    # 按 hatch 统计
    hatch_counts: dict[str, int] = {}
    agent_counts: dict[str, int] = {}
    branch_counts: dict[str, int] = {}

    for rec in records:
        h = rec.get("hatch", "?")
        hatch_counts[h] = hatch_counts.get(h, 0) + 1
        a = rec.get("agent_id") or "None"
        agent_counts[a] = agent_counts.get(a, 0) + 1
        b = rec.get("git_branch", "?")
        branch_counts[b] = branch_counts.get(b, 0) + 1

    print(f"[escape_hatch_audit] 统计汇总 ({len(records)} 条记录)")
    print("=" * 60)

    print("\n按逃生口:")
    for h, c in sorted(hatch_counts.items(), key=lambda x: -x[1]):
        print(f"  {h}: {c}")

    print("\n按 agent:")
    for a, c in sorted(agent_counts.items(), key=lambda x: -x[1])[:10]:
        print(f"  {a}: {c}")

    print("\n按分支:")
    for b, c in sorted(branch_counts.items(), key=lambda x: -x[1])[:10]:
        print(f"  {b}: {c}")


def _parse_since(s: str) -> float:
    """解析时间范围参数（如 '7d', '24h', '30m'）。"""
    s = s.strip().lower()
    if s.endswith("d"):
        return float(s[:-1])
    elif s.endswith("h"):
        return float(s[:-1]) / 24
    elif s.endswith("m"):
        return float(s[:-1]) / 1440
    return float(s)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="逃生口审计日志 · 查询和统计",
    )
    parser.add_argument(
        "--last",
        type=int,
        default=10,
        help="显示最近 N 条（默认 10）",
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="时间范围: 7d / 24h / 30m",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="显示统计汇总",
    )
    args = parser.parse_args()

    since_days = _parse_since(args.since) if args.since else None
    records = _load_records(since_days=since_days)

    if args.stats:
        _print_stats(records)
    else:
        _print_records(records, limit=args.last)

    return 0


if __name__ == "__main__":
    sys.exit(main())
