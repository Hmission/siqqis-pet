"""taichi_arbitrary_restart_audit.py · Gate G 任意节点重启 · 结构化审计日志

对称于 agent_claim_audit / pre_commit_audit · 本模块给 Gate G 端点
`POST /api/dispatch/projects/{task_id}/restart-from-node` 的每次调用留痕。

日志位置 · 按天 jsonl:
    data/_governance/taichi_arbitrary_restart_audit/YYYYMMDD.jsonl

字段:
    {
      "ts": "2026-04-22T18:12:33Z",
      "task_id": "TASK-DFBA-N-abc123",
      "execution_id": "exec-xxx",
      "resume_node_id": "script-split-node",
      "resume_mode": "continue_next",
      "override_inputs_keys": ["script-split-node"],
      "admin_override_blocking_review": true,
      "reason": "人工定稿 chapters 已注入 · 跳到下一波",
      "blocking_review_hit": true,
      "result": "enqueued" | "rejected_empty_node_id" | "rejected_bad_mode" |
                "rejected_project_not_found" | "rejected_terminal" |
                "rejected_deleted" | "rejected_blocking_review",
      "http_status": 200 | 400 | 404 | 409,
      "caller_pid": 12345,
      "recovery_mode": "manual_restart_from_node"
    }

容错 · 审计日志写失败静默 · 不反噬端点业务语义。
用途 · 事后追溯谁在什么时候跳了哪个节点 + 为什么 + 是否绕过人审。
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
RESTART_AUDIT_DIR = BASE_DIR / "data" / "_governance" / "taichi_arbitrary_restart_audit"

# 允许的 result 枚举 · 外部调用者传入错误值会被 coerce 成 "unknown"
ALLOWED_RESULTS = {
    "enqueued",
    "rejected_empty_node_id",
    "rejected_bad_mode",
    "rejected_project_not_found",
    "rejected_terminal",
    "rejected_deleted",
    "rejected_blocking_review",
    "unknown",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def append_restart_event(
    *,
    task_id: str,
    execution_id: Optional[str],
    resume_node_id: str,
    resume_mode: str,
    override_inputs: Optional[dict],
    admin_override_blocking_review: bool,
    reason: Optional[str],
    blocking_review_hit: bool,
    result: str,
    http_status: int,
    recovery_mode: str = "manual_restart_from_node",
    extra: Optional[dict] = None,
) -> bool:
    """追加一条 Gate G · restart-from-node 调用事件。

    失败静默返回 False · 不反噬端点业务。
    """
    try:
        RESTART_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        safe_result = result if result in ALLOWED_RESULTS else "unknown"
        override_keys: list[str] = []
        if isinstance(override_inputs, dict):
            try:
                override_keys = sorted(str(k) for k in override_inputs.keys())
            except Exception:
                override_keys = []
        record = {
            "ts": _now_iso(),
            "task_id": (task_id or "")[:200],
            "execution_id": (execution_id or "")[:200],
            "resume_node_id": (resume_node_id or "")[:200],
            "resume_mode": (resume_mode or "")[:50],
            "override_inputs_keys": override_keys,
            "override_inputs_count": len(override_keys),
            "admin_override_blocking_review": bool(admin_override_blocking_review),
            "reason": (reason or "")[:500],
            "blocking_review_hit": bool(blocking_review_hit),
            "result": safe_result,
            "http_status": int(http_status) if isinstance(http_status, int) else -1,
            "recovery_mode": recovery_mode,
            "caller_pid": os.getpid(),
        }
        if extra:
            record.update({k: v for k, v in extra.items() if k not in record})
        fname = datetime.now(timezone.utc).strftime("%Y%m%d") + ".jsonl"
        p = RESTART_AUDIT_DIR / fname
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def tail_events(
    days: int = 1,
    limit: int = 50,
    *,
    task_id: Optional[str] = None,
    only_admin_override: bool = False,
    only_enqueued: bool = False,
) -> list[dict]:
    """读最近 N 天的 jsonl · 倒序返回最多 limit 条 · 支持常用过滤。

    离线查询用 · 不写盘。
    """
    if not RESTART_AUDIT_DIR.exists():
        return []
    files = sorted(RESTART_AUDIT_DIR.glob("*.jsonl"), reverse=True)[: max(1, days)]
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
            if task_id and rec.get("task_id") != task_id:
                continue
            if only_admin_override and not rec.get("admin_override_blocking_review"):
                continue
            if only_enqueued and rec.get("result") != "enqueued":
                continue
            out.append(rec)
            if len(out) >= limit:
                return out
    return out


def _cli():
    import argparse

    ap = argparse.ArgumentParser(description="Gate G · 任意节点重启审计日志 CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    tail = sub.add_parser("tail", help="读最近日志")
    tail.add_argument("--days", type=int, default=1)
    tail.add_argument("--limit", type=int, default=50)
    tail.add_argument("--task-id", default=None)
    tail.add_argument("--only-admin-override", action="store_true")
    tail.add_argument("--only-enqueued", action="store_true")
    tail.add_argument("--json", action="store_true")

    stats = sub.add_parser("stats", help="按 task_id/result 聚合统计")
    stats.add_argument("--days", type=int, default=7)

    args = ap.parse_args()

    if args.cmd == "tail":
        events = tail_events(
            days=args.days,
            limit=args.limit,
            task_id=args.task_id,
            only_admin_override=args.only_admin_override,
            only_enqueued=args.only_enqueued,
        )
        if args.json:
            for e in events:
                print(json.dumps(e, ensure_ascii=False))
        else:
            for e in events:
                ov = "Y" if e.get("admin_override_blocking_review") else "-"
                br = "Y" if e.get("blocking_review_hit") else "-"
                print(
                    f"{e['ts']} {e.get('http_status','?'):>3} "
                    f"{e.get('result','?')[:24]:24s} "
                    f"ov={ov} br={br} "
                    f"task={e.get('task_id','?')[:32]:32s} "
                    f"node={e.get('resume_node_id','?')[:24]:24s} "
                    f"mode={e.get('resume_mode','?')[:14]:14s} "
                    f"reason={(e.get('reason') or '')[:40]}"
                )
        return 0

    if args.cmd == "stats":
        events = tail_events(days=args.days, limit=100000)
        from collections import Counter

        by_task = Counter(e.get("task_id") for e in events)
        by_result = Counter(e.get("result") for e in events)
        by_mode = Counter(e.get("resume_mode") for e in events)
        overrides = sum(1 for e in events if e.get("admin_override_blocking_review"))
        enqueued = sum(1 for e in events if e.get("result") == "enqueued")
        print(f"events_total={len(events)}")
        print(f"enqueued={enqueued} admin_override={overrides}")
        print("by_result:")
        for k, v in by_result.most_common():
            print(f"  {(k or '?'):28s} {v}")
        print("by_mode:")
        for k, v in by_mode.most_common():
            print(f"  {(k or '?'):20s} {v}")
        print("top_tasks:")
        for k, v in by_task.most_common(15):
            print(f"  {(k or '?')[:40]:40s} {v}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(_cli())
