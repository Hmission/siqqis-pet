"""
Browser Session Lease Manager — 浏览器进程隔离锁

铁律:
- 每个浏览器会话 (a-h) 同一时间只能被一个 agent 持有
- 大王（人类用户）直接操作浏览器不受限制（不经过 MCP）
- 租约带心跳，心跳超时 300s 自动释放

用法:
  python scripts/agent/browser_lease.py acquire <session_name> [--agent <agent_id>] [--pid <pid>]
  python scripts/agent/browser_lease.py release <session_name> [--agent <agent_id>]
  python scripts/agent/browser_lease.py check  <session_name> --agent <agent_id>
  python scripts/agent/browser_lease.py list
  python scripts/agent/browser_lease.py heartbeat <session_name> --agent <agent_id>
  python scripts/agent/browser_lease.py steal  <session_name> --agent <agent_id>  # 大王强占

租约文件: data/browser_leases/{session_name}.json
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

LEASE_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "browser_leases"
LEASE_TTL_SECONDS = 300  # 5 分钟心跳超时
LEASE_ROOT.mkdir(parents=True, exist_ok=True)


def _lease_path(session_name: str) -> Path:
    safe = session_name.replace("\\", "_").replace("/", "_").replace(":", "_")
    return LEASE_ROOT / f"{safe}.json"


def _read_lease(session_name: str) -> dict | None:
    path = _lease_path(session_name)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _write_lease(session_name: str, data: dict) -> None:
    path = _lease_path(session_name)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _delete_lease(session_name: str) -> None:
    path = _lease_path(session_name)
    if path.exists():
        path.unlink()


def _is_expired(lease: dict) -> bool:
    """心跳超时判断"""
    last_heartbeat = lease.get("last_heartbeat", 0)
    return (time.time() - last_heartbeat) > LEASE_TTL_SECONDS


def acquire(session_name: str, agent_id: str, pid: int | None = None) -> dict:
    """获取浏览器会话租约。返回 {ok, reason, lease}"""
    existing = _read_lease(session_name)

    if existing and not _is_expired(existing):
        if existing.get("agent_id") == agent_id:
            # 同一 agent 续约
            existing["last_heartbeat"] = time.time()
            _write_lease(session_name, existing)
            return {"ok": True, "reason": "renewed", "lease": existing}
        else:
            return {
                "ok": False,
                "reason": f"会话 {session_name} 已被 agent={existing.get('agent_id')} 持有 (pid={existing.get('pid')})，剩余 {int(LEASE_TTL_SECONDS - (time.time() - existing.get('last_heartbeat', 0)))}s",
                "lease": existing,
            }

    # 空闲或过期 → 获取
    lease = {
        "session_name": session_name,
        "agent_id": agent_id,
        "pid": pid,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
        "last_heartbeat": time.time(),
    }
    _write_lease(session_name, lease)
    return {"ok": True, "reason": "acquired", "lease": lease}


def release(session_name: str, agent_id: str) -> dict:
    """释放浏览器会话租约"""
    existing = _read_lease(session_name)
    if not existing:
        return {"ok": True, "reason": "not_held"}
    if existing.get("agent_id") != agent_id and not _is_expired(existing):
        return {
            "ok": False,
            "reason": f"租约不属于 agent={agent_id}，当前持有者为 agent={existing.get('agent_id')}",
            "lease": existing,
        }
    _delete_lease(session_name)
    return {"ok": True, "reason": "released"}


def check(session_name: str, agent_id: str) -> dict:
    """检查 agent 是否持有租约（或租约空闲/过期）"""
    existing = _read_lease(session_name)
    if not existing:
        return {"ok": True, "reason": "free", "can_use": True}
    if _is_expired(existing):
        _delete_lease(session_name)
        return {"ok": True, "reason": "expired_cleaned", "can_use": True}
    if existing.get("agent_id") == agent_id:
        return {"ok": True, "reason": "owned", "can_use": True, "lease": existing}
    return {
        "ok": False,
        "reason": f"被 agent={existing.get('agent_id')} 持有",
        "can_use": False,
        "lease": existing,
    }


def heartbeat(session_name: str, agent_id: str) -> dict:
    """心跳续约"""
    existing = _read_lease(session_name)
    if not existing:
        return {"ok": False, "reason": "lease not found"}
    if existing.get("agent_id") != agent_id:
        return {"ok": False, "reason": f"lease owned by {existing.get('agent_id')}"}
    existing["last_heartbeat"] = time.time()
    _write_lease(session_name, existing)
    return {"ok": True, "reason": "heartbeat_ok", "lease": existing}


def list_sessions() -> list[dict]:
    """列出所有租约"""
    result = []
    for path in sorted(LEASE_ROOT.glob("*.json")):
        try:
            lease = json.loads(path.read_text(encoding="utf-8"))
            lease["expired"] = _is_expired(lease)
            lease["remaining_seconds"] = max(
                0, int(LEASE_TTL_SECONDS - (time.time() - lease.get("last_heartbeat", 0)))
            )
            result.append(lease)
        except (json.JSONDecodeError, OSError):
            pass
    return result


def steal(session_name: str, agent_id: str) -> dict:
    """大王强占（无视当前持有者）"""
    existing = _read_lease(session_name)
    previous_owner = existing.get("agent_id") if existing else None
    lease = {
        "session_name": session_name,
        "agent_id": agent_id,
        "pid": None,
        "acquired_at": datetime.now(timezone.utc).isoformat(),
        "last_heartbeat": time.time(),
        "stolen_from": previous_owner,
    }
    _write_lease(session_name, lease)
    return {"ok": True, "reason": f"stolen from {previous_owner}", "lease": lease}


def cleanup_expired() -> int:
    """清理所有过期租约，返回清理数量"""
    count = 0
    for path in LEASE_ROOT.glob("*.json"):
        try:
            lease = json.loads(path.read_text(encoding="utf-8"))
            if _is_expired(lease):
                path.unlink()
                count += 1
        except (json.JSONDecodeError, OSError):
            path.unlink()
            count += 1
    return count


# ── CLI ──────────────────────────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="浏览器会话租约管理器")
    sub = parser.add_subparsers(dest="command", required=True)

    p_acquire = sub.add_parser("acquire", help="获取租约")
    p_acquire.add_argument("session", help="会话名称 (如 a, b, c)")
    p_acquire.add_argument("--agent", required=True, help="Agent ID")
    p_acquire.add_argument("--pid", type=int, help="Chrome PID")

    p_release = sub.add_parser("release", help="释放租约")
    p_release.add_argument("session", help="会话名称")
    p_release.add_argument("--agent", required=True, help="Agent ID")

    p_check = sub.add_parser("check", help="检查租约状态")
    p_check.add_argument("session", help="会话名称")
    p_check.add_argument("--agent", required=True, help="Agent ID")

    p_list = sub.add_parser("list", help="列出所有租约")

    p_hb = sub.add_parser("heartbeat", help="心跳续约")
    p_hb.add_argument("session", help="会话名称")
    p_hb.add_argument("--agent", required=True, help="Agent ID")

    p_steal = sub.add_parser("steal", help="强占租约（大王专用）")
    p_steal.add_argument("session", help="会话名称")
    p_steal.add_argument("--agent", required=True, help="Agent ID")

    p_clean = sub.add_parser("cleanup", help="清理过期租约")

    args = parser.parse_args()

    if args.command == "acquire":
        result = acquire(args.session, args.agent, args.pid)
    elif args.command == "release":
        result = release(args.session, args.agent)
    elif args.command == "check":
        result = check(args.session, args.agent)
    elif args.command == "list":
        result = {"sessions": list_sessions()}
    elif args.command == "heartbeat":
        result = heartbeat(args.session, args.agent)
    elif args.command == "steal":
        result = steal(args.session, args.agent)
    elif args.command == "cleanup":
        count = cleanup_expired()
        result = {"ok": True, "cleaned": count}
    else:
        result = {"ok": False, "reason": "unknown command"}

    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result.get("ok", True) else 1)


if __name__ == "__main__":
    main()
