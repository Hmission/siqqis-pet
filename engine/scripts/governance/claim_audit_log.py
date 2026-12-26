"""claim_audit_log.py · agent_owner_registry claim/release 事件审计日志 (v0.9.3 K.9.P 对称升级)

与 v0.9.2 `pre_commit_audit` (决策端留痕) 对称 · 本模块为 owner_registry 端留痕:
  · claim_paths(...) 成功 → 记一条 action=claim
  · release(agent_id) → 记一条 action=release
  · marker 过期被动清除不记 (pruned 由 list_active_owners 主动触发时记)

日志位置 · 按天 jsonl:
    data/_governance/agent_claim_audit/YYYYMMDD.jsonl

字段:
    {
      "ts": "2026-04-22T03:10:11Z",
      "action": "claim" | "release" | "prune",
      "agent_id": "kal-...",
      "task_label": "...",
      "paths": ["scripts/governance/..."],
      "paths_count": 3,
      "ttl_seconds": 7200,
      "expires_at": "2026-04-22T05:10:11Z",
      "caller_pid": 12345,
      "trigger": "claim_paths" | "release" | "prune_expired"
    }

容错 · 审计日志写失败静默 · 不反噬 claim/release 语义。
用途 · 下次抢占活体时 · `tail` 当天 jsonl 即可还原 "谁在什么时候 claim 了什么 / 谁又 release / 谁过期失效"。
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CLAIM_AUDIT_DIR = BASE_DIR / "data" / "_governance" / "agent_claim_audit"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def append_claim_event(
    action: str,
    agent_id: str,
    *,
    paths: Iterable[str] | None = None,
    task_label: str = "",
    ttl_seconds: int | None = None,
    expires_at: str | None = None,
    trigger: str = "",
    extra: dict | None = None,
) -> bool:
    """追加一条 claim/release/prune 事件到按天 jsonl。

    失败静默返回 False · 不反噬上游 claim/release 语义。
    """
    try:
        CLAIM_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": _now_iso(),
            "action": action,
            "agent_id": agent_id,
            "task_label": (task_label or "")[:200],
            "paths": list(paths) if paths else [],
            "paths_count": len(list(paths)) if paths else 0,
            "ttl_seconds": ttl_seconds,
            "expires_at": expires_at,
            "caller_pid": os.getpid(),
            "trigger": trigger or action,
        }
        if extra:
            record.update({k: v for k, v in extra.items() if k not in record})
        fname = datetime.now(timezone.utc).strftime("%Y%m%d") + ".jsonl"
        p = CLAIM_AUDIT_DIR / fname
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def tail_events(days: int = 1, limit: int = 50, agent_id: str | None = None) -> list[dict]:
    """读最近 N 天的 jsonl · 倒序返回最多 limit 条 · 可按 agent_id 过滤。

    离线查询用 · 不写盘。
    """
    if not CLAIM_AUDIT_DIR.exists():
        return []
    files = sorted(CLAIM_AUDIT_DIR.glob("*.jsonl"), reverse=True)[: max(1, days)]
    out: list[dict] = []
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        for ln in reversed(lines):
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if agent_id and rec.get("agent_id") != agent_id:
                continue
            out.append(rec)
            if len(out) >= limit:
                return out
    return out


def _cli():
    import argparse

    ap = argparse.ArgumentParser(description="agent_claim_audit log CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    tail = sub.add_parser("tail", help="读最近日志")
    tail.add_argument("--days", type=int, default=1)
    tail.add_argument("--limit", type=int, default=50)
    tail.add_argument("--agent-id", default=None)
    tail.add_argument("--json", action="store_true", help="输出 jsonl")

    stats = sub.add_parser("stats", help="按 agent_id/action 聚合统计最近日志")
    stats.add_argument("--days", type=int, default=1)

    args = ap.parse_args()

    if args.cmd == "tail":
        events = tail_events(days=args.days, limit=args.limit, agent_id=args.agent_id)
        if args.json:
            for e in events:
                print(json.dumps(e, ensure_ascii=False))
        else:
            for e in events:
                print(
                    f"{e['ts']} {e['action']:7s} {e['agent_id'][:30]:30s}"
                    f" paths={e.get('paths_count',0):3d} label={(e.get('task_label') or '')[:40]}"
                    f" pid={e.get('caller_pid')}"
                )
        return 0

    if args.cmd == "stats":
        events = tail_events(days=args.days, limit=100000)
        from collections import Counter

        by_agent = Counter(e.get("agent_id") for e in events)
        by_action = Counter(e.get("action") for e in events)
        print(f"events_total={len(events)}")
        print("by_action:")
        for k, v in by_action.most_common():
            print(f"  {k:10s} {v}")
        print("by_agent:")
        for k, v in by_agent.most_common(20):
            print(f"  {(k or '?')[:40]:40s} {v}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(_cli())
