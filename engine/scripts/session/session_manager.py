# <!-- D-FORMAT:v1 -->
"""
session_manager.py — 会话生命周期管理

管理会话级别：bootstrap 启动、checkpoint 存档、handoff 交接、budget 预算估算。
与 agent_router_state 互补：session_manager 管理会话生命周期，agent_router_state 管理路由级别状态。

用法:
  python scripts/session/session_manager.py --bootstrap    # 新对话启动引导
  python scripts/session/session_manager.py --checkpoint   # 保存当前快照
  python scripts/session/session_manager.py --handoff     # 交接存档
  python scripts/session/session_manager.py --budget      # 估算上下文预算
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
SESSION_DATA_DIR = BASE_DIR / "data" / "session"

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
INBOX_PENDING_DIR = BASE_DIR / "data" / "agent_inbox" / "pending"
INBOX_DIR = BASE_DIR / "data" / "agent_inbox"
SESSION_LOG_DIR = BASE_DIR / "docs" / "_cursor_session"
CHAIN_LOGS_DIR = BASE_DIR / "data" / "chain_logs"
MAX_CONTEXT_TOKENS = 128000
TOKENS_PER_SESSION_LINE = 30

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "session_lifecycle_manager",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/session/session_manager.py"},
            "upstream": [],
            "downstream": ["docs/_cursor_session"],
            "upstream": ["database/storage_bridge.py", "scripts/agent/agent_router_state.py", "scripts/session/context_budget_monitor.py"],
        }
    ],
}


def _ensure_session_dir() -> None:
    SESSION_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _now_ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _load_last_handoff() -> dict | None:
    """加载最近一次 handoff 摘要。"""
    if not SESSION_DATA_DIR.exists():
        return None
    handoffs = sorted(SESSION_DATA_DIR.glob("handoff_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not handoffs:
        return None
    try:
        return json.loads(handoffs[0].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_pending_inbox() -> list[dict]:
    """读取待处理的 inbox 消息。"""
    tasks = []
    try:
        if INBOX_PENDING_DIR.exists():
            for f in sorted(INBOX_PENDING_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]:
                try:
                    msg = json.loads(f.read_text(encoding="utf-8"))
                    tasks.append(
                        {
                            "title": msg.get("title", msg.get("type", "?")),
                            "priority": msg.get("priority", "normal"),
                            "action_required": msg.get("action_required", ""),
                        }
                    )
                except (OSError, json.JSONDecodeError):
                    continue
        for f in INBOX_DIR.glob("*_trigger.json"):
            try:
                msg = json.loads(f.read_text(encoding="utf-8"))
                if msg.get("status") == "pending":
                    tasks.append(
                        {
                            "title": msg.get("body", msg.get("type", "?")),
                            "priority": "normal",
                            "action_required": "",
                        }
                    )
            except (OSError, json.JSONDecodeError):
                continue
    except OSError:
        pass
    return tasks


def _read_recent_session_log(lines: int = 10) -> list[str]:
    """读取最近 session 日志的最后 N 行。"""
    today = datetime.now().strftime("%Y-%m-%d")
    session_file = SESSION_LOG_DIR / f"{today}.md"
    if not session_file.exists():
        # 取最新存在的 session 文件
        session_files = sorted(SESSION_LOG_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not session_files:
            return []
        session_file = session_files[0]
    try:
        all_lines = session_file.read_text(encoding="utf-8").splitlines()
        return all_lines[-lines:] if len(all_lines) > lines else all_lines
    except OSError:
        return []


def _load_last_checkpoint() -> dict | None:
    """加载最近的 session checkpoint（锚定恢复用）。"""
    if not SESSION_DATA_DIR.exists():
        return None
    cps = sorted(SESSION_DATA_DIR.glob("checkpoint_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cps:
        return None
    try:
        data = json.loads(cps[0].read_text(encoding="utf-8"))
        return {
            "checkpoint_id": data.get("checkpoint_id"),
            "current_agent": data.get("routing_state", {}).get("current_agent"),
            "git_changed_count": data.get("state_summary", {}).get("git_changed_count", 0),
            "timestamp": data.get("state_summary", {}).get("timestamp"),
        }
    except (OSError, json.JSONDecodeError):
        return None


class SessionManager:
    """会话生命周期管理器。与 agent_router_state 互补，不替代。"""

    def __init__(self) -> None:
        self.data_dir = SESSION_DATA_DIR
        _ensure_session_dir()

    def bootstrap(self) -> dict:
        """新对话启动时调用。恢复路由状态、最近 checkpoint、pending 任务。"""
        last_handoff = _load_last_handoff()
        last_handoff_summary = None
        if last_handoff:
            last_handoff_summary = {
                "handoff_id": last_handoff.get("handoff_id"),
                "timestamp": last_handoff.get("timestamp"),
                "agents_used": last_handoff.get("summary", {}).get("agents_used", []),
                "files_changed": last_handoff.get("summary", {}).get("files_changed", [])[:10],
                "decisions": last_handoff.get("summary", {}).get("decisions", [])[:5],
            }

        pending_tasks = _read_pending_inbox()
        recent_memory = _read_recent_session_log(10)

        # 路由状态锚定：恢复上次会话的智能体状态
        routing_anchor = None
        try:
            from scripts.agent.agent_router_state import read_state as _rs

            _st = _rs()
            if _st.get("current_agent") or _st.get("active_agents"):
                routing_anchor = {
                    "current_agent": _st.get("current_agent"),
                    "active_agents": [a.get("id") for a in _st.get("active_agents", [])],
                    "routed_at": _st.get("routed_at"),
                    "task_context": _st.get("task_context", "")[:100],
                }
        except Exception:
            pass

        # 最近 checkpoint 恢复
        last_checkpoint = _load_last_checkpoint()

        # 粗略 budget 估算（session 行数 × 30）
        session_lines = len(recent_memory)
        estimated_session_tokens = session_lines * TOKENS_PER_SESSION_LINE
        budget_estimate = {
            "estimated_session_tokens": estimated_session_tokens,
            "max_tokens": MAX_CONTEXT_TOKENS,
            "remaining_estimate": max(0, MAX_CONTEXT_TOKENS - estimated_session_tokens),
        }

        result = {
            "ok": True,
            "last_handoff_summary": last_handoff_summary,
            "pending_tasks": pending_tasks,
            "recent_memory": recent_memory,
            "budget_estimate": budget_estimate,
        }
        if routing_anchor:
            result["routing_anchor"] = routing_anchor
        if last_checkpoint:
            result["last_checkpoint"] = last_checkpoint
        return result

    def checkpoint(self) -> dict:
        """中间保存：快照路由状态 + git 状态。"""
        try:
            import agent_router_state as _ars

            routing_state = _ars.read_state()
        except ImportError:
            routing_state = {}

        try:
            out = subprocess.check_output(
                ["git", "status", "--porcelain"],
                cwd=str(BASE_DIR),
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            )
            git_line_count = len([l for l in out.strip().splitlines() if l.strip()])
        except Exception:
            git_line_count = 0

        state_summary = {
            "routing": {
                "current_agent": routing_state.get("current_agent"),
                "active_agents": [a.get("id") for a in routing_state.get("active_agents", [])],
                "routed_at": routing_state.get("routed_at"),
            },
            "git_changed_count": git_line_count,
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }

        timestamp = _now_ts()
        checkpoint_path = SESSION_DATA_DIR / f"checkpoint_{timestamp}.json"
        payload = {
            "checkpoint_id": timestamp,
            "state_summary": state_summary,
            "routing_state": routing_state,
        }
        checkpoint_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        # 双写 PostgreSQL (gov.session_checkpoints)
        try:
            from utils.env_bootstrap import bootstrap as _bs

            _bs()
            from database.storage_bridge import _get_conn, _is_db

            if _is_db():
                _c = _get_conn()
                try:
                    _c.execute(
                        "INSERT INTO gov.session_checkpoints (checkpoint_id, routing_state, git_changed_count, summary) "
                        "VALUES (%s, %s, %s, %s) ON CONFLICT (checkpoint_id) DO NOTHING",
                        (timestamp, json.dumps(routing_state), git_line_count, json.dumps(state_summary)),
                    )
                    _c.commit()
                finally:
                    _c.close()
        except Exception:
            pass

        return {
            "ok": True,
            "checkpoint_id": timestamp,
            "state_summary": state_summary,
        }

    def handoff(self) -> dict:
        """对话结束交接：从路由日志和 chain_logs 提取执行记录、变更、决策。"""
        agents_used = []
        files_changed = []
        decisions = []

        # 从 agent_routing_log.jsonl 提取最近 route/return
        from utils.storage_roots import get_king_evolution_root as _gk
        # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 BASE_DIR / "data" / "king_evolution"
        routing_log = _gk() / "agent_routing_log.jsonl"
        if routing_log.exists():
            try:
                lines = routing_log.read_text(encoding="utf-8").strip().splitlines()
                for line in lines[-50:]:  # 最近 50 条
                    try:
                        entry = json.loads(line)
                        ev = entry.get("event")
                        agent = entry.get("agent") or entry.get("agent_id")
                        if agent and agent not in agents_used:
                            agents_used.append(agent)
                        if ev == "return" and entry.get("summary"):
                            decisions.append(entry.get("summary", "")[:200])
                    except json.JSONDecodeError:
                        continue
            except OSError:
                pass

        # 从 chain_logs 提取 files_touched、agent、trace
        if CHAIN_LOGS_DIR.exists():
            chain_files = sorted(CHAIN_LOGS_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
            for cf in chain_files[:20]:
                try:
                    for line in cf.read_text(encoding="utf-8").strip().splitlines():
                        try:
                            entry = json.loads(line)
                            for f in entry.get("files_touched", []):
                                if f and f not in files_changed:
                                    files_changed.append(f)
                            aid = entry.get("agent_id")
                            if aid and aid not in agents_used:
                                agents_used.append(aid)
                            trace = entry.get("trace") or entry
                            if isinstance(trace, dict) and trace.get("decisions"):
                                decisions.extend(trace["decisions"][:3])
                        except json.JSONDecodeError:
                            continue
                except OSError:
                    continue

        summary = {
            "agents_used": agents_used[-10:],
            "files_changed": list(dict.fromkeys(files_changed))[:30],
            "decisions": decisions[-10:],
        }

        timestamp = _now_ts()
        handoff_path = SESSION_DATA_DIR / f"handoff_{timestamp}.json"
        payload = {
            "handoff_id": timestamp,
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "summary": summary,
        }
        handoff_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        return {
            "ok": True,
            "handoff_id": timestamp,
            "summary": summary,
        }

    def budget(self) -> dict:
        """预算估算：调用 context_budget_monitor.scan_all_files，结合 session 日志估算。"""
        try:
            from scripts.session.context_budget_monitor import scan_all_files

            files = scan_all_files()
            total_project_tokens = sum(f.get("tokens", 0) for f in files)
        except ImportError:
            total_project_tokens = 0

        recent = _read_recent_session_log(100)
        session_lines = len(recent)
        estimated_session_tokens = min(session_lines * TOKENS_PER_SESSION_LINE, MAX_CONTEXT_TOKENS)

        # remaining 为上下文窗口剩余（会话视角）
        remaining_budget = max(0, MAX_CONTEXT_TOKENS - estimated_session_tokens)

        return {
            "ok": True,
            "total_project_tokens": total_project_tokens,
            "estimated_session_tokens": estimated_session_tokens,
            "remaining_budget": remaining_budget,
            "max_context_tokens": MAX_CONTEXT_TOKENS,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Session lifecycle manager")
    parser.add_argument("--bootstrap", action="store_true", help="新对话启动引导")
    parser.add_argument("--checkpoint", action="store_true", help="保存当前快照")
    parser.add_argument("--handoff", action="store_true", help="交接存档")
    parser.add_argument("--budget", action="store_true", help="估算上下文预算")
    args = parser.parse_args()

    manager = SessionManager()

    if args.bootstrap:
        result = manager.bootstrap()
    elif args.checkpoint:
        result = manager.checkpoint()
    elif args.handoff:
        result = manager.handoff()
    elif args.budget:
        result = manager.budget()
    else:
        parser.print_help()
        return

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
