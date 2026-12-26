"""
E10: Debug 会话追踪器 — 记录 debug 会话的时长/步骤/结果。
用法：
  python scripts/session/debug_session_tracker.py --start --issue "xxxError"
  python scripts/session/debug_session_tracker.py --step "found root cause in xxx.py:42"
  python scripts/session/debug_session_tracker.py --end --result "fixed by ..."
  python scripts/session/debug_session_tracker.py --report
  python scripts/session/debug_session_tracker.py --stats
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
SESSION_DIR = _BASE / "data" / "debug_sessions"
ACTIVE_FILE = SESSION_DIR / "_active.json"


def start_session(issue: str, agent_id: str | None = None) -> dict:
    """开始一个 debug 会话。"""
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    session = {
        "id": datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"),
        "issue": issue,
        "agent_id": agent_id,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "steps": [],
        "result": None,
        "ended_at": None,
    }
    ACTIVE_FILE.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "session_id": session["id"]}


def add_step(description: str) -> dict:
    """添加 debug 步骤。"""
    if not ACTIVE_FILE.exists():
        return {"ok": False, "error": "No active debug session"}
    session = json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))
    session["steps"].append(
        {
            "description": description,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    ACTIVE_FILE.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "step_count": len(session["steps"])}


def end_session(result: str, success: bool = True) -> dict:
    """结束 debug 会话。"""
    if not ACTIVE_FILE.exists():
        return {"ok": False, "error": "No active debug session"}
    session = json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))
    session["result"] = result
    session["success"] = success
    session["ended_at"] = datetime.now(timezone.utc).isoformat()

    # 计算时长
    try:
        start = datetime.fromisoformat(session["started_at"])
        end = datetime.fromisoformat(session["ended_at"])
        session["duration_seconds"] = round((end - start).total_seconds(), 1)
    except Exception:
        pass

    # 存档
    archive = SESSION_DIR / f"{session['id']}.json"
    archive.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    ACTIVE_FILE.unlink(missing_ok=True)

    return {"ok": True, "session_id": session["id"], "duration_seconds": session.get("duration_seconds")}


def get_report() -> dict:
    """获取当前活跃或最近的 debug 会话报告。"""
    if ACTIVE_FILE.exists():
        return json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))

    # 找最近的存档
    archives = sorted(SESSION_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    archives = [a for a in archives if a.name != "_active.json"]
    if archives:
        return json.loads(archives[0].read_text(encoding="utf-8"))
    return {"error": "No debug sessions found"}


def get_stats() -> dict:
    """debug 会话统计。"""
    if not SESSION_DIR.exists():
        return {"total": 0}

    sessions = []
    for f in SESSION_DIR.glob("*.json"):
        if f.name == "_active.json":
            continue
        try:
            sessions.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            continue

    if not sessions:
        return {"total": 0}

    total_duration = sum(s.get("duration_seconds", 0) for s in sessions)
    avg_steps = sum(len(s.get("steps", [])) for s in sessions) / len(sessions)
    success_count = sum(1 for s in sessions if s.get("success"))

    return {
        "total_sessions": len(sessions),
        "success_rate": round(success_count / len(sessions) * 100, 1),
        "avg_duration_seconds": round(total_duration / len(sessions), 1) if sessions else 0,
        "avg_steps": round(avg_steps, 1),
        "total_duration_seconds": round(total_duration, 1),
    }


def main():
    parser = argparse.ArgumentParser(description="Debug 会话追踪器")
    parser.add_argument("--start", action="store_true", help="开始 debug 会话")
    parser.add_argument("--step", help="添加 debug 步骤")
    parser.add_argument("--end", action="store_true", help="结束 debug 会话")
    parser.add_argument("--report", action="store_true", help="查看报告")
    parser.add_argument("--stats", action="store_true", help="统计")
    parser.add_argument("--issue", default="unknown", help="问题描述")
    parser.add_argument("--result", default="", help="修复结果")
    parser.add_argument("--success", action="store_true", default=True, help="修复成功")
    args = parser.parse_args()

    if args.start:
        result = start_session(args.issue)
    elif args.step:
        result = add_step(args.step)
    elif args.end:
        result = end_session(args.result, args.success)
    elif args.report:
        result = get_report()
    elif args.stats:
        result = get_stats()
    else:
        parser.print_help()
        return

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
