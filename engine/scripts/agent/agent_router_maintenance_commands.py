"""Agent router maintenance commands extracted from agent_router_commands.

修改前置条件:
  - 理解 agent_router.py 的 CLI 分发入口
  - 理解 LOG_FILE / retrospective_state / task_planner 的数据契约
修改约束:
  - 仅承载维护型 cmd_*，不得反向耦合 route/return/handoff/cancel 主权执行链
  - 输出 JSON 结构与原命令保持兼容
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_PROJECT_ROOT)

from scripts.agent.agent_router_registry import AGENT_REGISTRY
from scripts.agent.agent_router_state import BASE_DIR, LOG_FILE, now, _DATA_ROOT
from utils.storage_roots import get_agent_inbox_root, get_king_evolution_root, get_local_data_root


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen = set()
    unique: list[Path] = []
    for path in paths:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path.absolute())
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _retrospective_state_paths() -> list[Path]:
    # 2026-09-26 双根分裂修复（大王批准）：daemon 侧读 KING_DIR（=get_king_evolution_root()，
    # 热根 _hot_data/data/king_evolution）的 retrospective_state.json；而写侧此前只写
    # [data 根 + local 根]，写读集合交集为空 → "定期复盘提醒"检查1 恒判"从未复盘"、
    # 检查6 delta 恒≈热根日志行数 → 无限重报。补热根后运行中的 daemon（旧代码）也能
    # 读到新文件，无需重启即生效；daemon 读侧另有多根取最新加固（重启后装载）。
    return _dedupe_paths(
        [
            _DATA_ROOT / "king_evolution" / "retrospective_state.json",
            get_local_data_root() / "king_evolution" / "retrospective_state.json",
            get_king_evolution_root() / "retrospective_state.json",
        ]
    )


def _read_newest_retrospective_state() -> dict[str, Any]:
    existing = [path for path in _retrospective_state_paths() if path.exists()]
    if not existing:
        return {}
    newest = max(existing, key=lambda path: path.stat().st_mtime)
    try:
        data = json.loads(newest.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _write_retrospective_state(state: dict[str, Any]) -> list[Path]:
    payload = json.dumps(state, ensure_ascii=False, indent=2)
    written: list[Path] = []
    for path in _retrospective_state_paths():
        try:
            if any(path.resolve() == old.resolve() for old in written):
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(path)
            written.append(path)
        except OSError:
            continue
    return written


def _agent_inbox_roots() -> list[Path]:
    return _dedupe_paths(
        [
            _DATA_ROOT / "agent_inbox",
            get_agent_inbox_root(),
            get_local_data_root() / "agent_inbox",
        ]
    )


def cmd_govern_memory(dry_run: bool = False, since: str | None = None) -> None:
    """P4: 历史 session 文件全量回填 — 从 chain_log 投影替换 auto-log 行（SSOT）。"""
    import re

    session_dir = BASE_DIR / "docs" / "_cursor_session"
    chain_logs_dir = _DATA_ROOT / "chain_logs"
    session_dir.mkdir(parents=True, exist_ok=True)
    session_files = [
        f
        for f in session_dir.iterdir()
        if f.suffix == ".md"
        and len(f.name) >= 11
        and f.name[0:4].isdigit()
        and f.name[4] == "-"
        and f.name[5:7].isdigit()
        and f.name[7] == "-"
        and f.name[8:10].isdigit()
    ]
    if since:
        session_files = [f for f in session_files if f.name >= since or f.name[:10] >= since[:10]]
    stats = {"files_scanned": 0, "auto_log_lines": 0, "updated": 0, "orphan_traces": 0, "diffs": []}

    try:
        from scripts.agent.chain_logger import read_trace
    except ImportError:
        print(json.dumps({"ok": False, "error": "chain_logger.read_trace not available"}, ensure_ascii=False, indent=2))
        return

    trace_id_re = re.compile(r"[a-f0-9]{8}")

    for sf in sorted(session_files):
        stats["files_scanned"] += 1
        try:
            content = sf.read_text(encoding="utf-8")
        except OSError:
            continue
        lines = content.splitlines()
        new_lines = []
        for line in lines:
            if "auto-log" not in line:
                new_lines.append(line)
                continue
            stats["auto_log_lines"] += 1
            match = trace_id_re.search(line)
            trace_id = match.group(0)[:8] if match else None
            if not trace_id:
                new_lines.append(line)
                continue
            log_path = chain_logs_dir / f"{trace_id}.jsonl"
            if not log_path.exists():
                stats["orphan_traces"] += 1
                new_lines.append(line)
                continue
            entries = read_trace(trace_id, last_n=1)
            if not entries:
                new_lines.append(line)
                continue
            entry = entries[-1]
            agent_id = entry.get("agent_id", "unknown")
            status = entry.get("status", "?")
            status_icon = {
                "success": "✅",
                "failed": "⚠️",
                "partial": "⚠️",
                "cancelled": "⚠️",
                "force_returned": "⚠️",
            }.get(status, "❓")
            summary = (entry.get("summary") or "").strip() or f"{trace_id} auto-log"
            if len(summary) > 15:
                summary = summary[:15]
            files = entry.get("files_touched") or []
            files_str = files[0] if files else "-"
            if len(files) > 1:
                files_str = f"{files_str} +{len(files)-1}"
            ts = entry.get("ts", "")
            try:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                now_str = dt.strftime("%H:%M")
            except Exception:
                now_str = "??:??"
            new_line = f"| {now_str} | {summary} | {agent_id} | {status_icon} | {files_str} |"
            new_lines.append(new_line)
            stats["diffs"].append({"file": sf.name, "old": line.strip()[:60], "new": new_line[:60]})
            stats["updated"] += 1
        if not dry_run and new_lines != lines:
            sf.write_text("\n".join(new_lines) + ("\n" if content.endswith("\n") else ""), encoding="utf-8")

    result = {"ok": True, "action": "govern-memory", "dry_run": dry_run, "stats": stats}
    if stats.get("diffs"):
        result["diffs_sample"] = stats["diffs"][:5]
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_next_task(graph_id: str | None = None) -> None:
    """DAG感知路由：从任务图谱取下一任务，自动路由到对应智能体。"""
    planner = BASE_DIR / "scripts" / "task_planner.py"
    cmd = [sys.executable, str(planner), "next"]
    if graph_id:
        cmd.extend(["--graph-id", graph_id])

    creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(BASE_DIR), creationflags=creation_flags, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(
            json.dumps(
                {"ok": False, "error": "task_planner next 失败", "stderr": proc.stderr.strip()},
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(1)

    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(
            json.dumps(
                {"ok": False, "error": "task_planner 输出格式错误", "raw": proc.stdout[:200]},
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(1)

    if result.get("done"):
        print(
            json.dumps(
                {"ok": True, "action": "next", "done": True, "message": "所有任务已完成，无需路由"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if result.get("blocked"):
        print(
            json.dumps(
                {"ok": True, "action": "next", "blocked": True, "message": result.get("message", "任务被阻塞")},
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    task = result.get("task", {})
    agent_id = task.get("agent", "")
    if agent_id not in AGENT_REGISTRY:
        print(
            json.dumps(
                {"ok": False, "error": f"任务指定的智能体 {agent_id} 不在路由表中", "task": task},
                ensure_ascii=False,
                indent=2,
            )
        )
        sys.exit(1)

    context_str = json.dumps(
        {
            "dag_task_id": task.get("id"),
            "dag_graph_id": result.get("graph_id"),
            "title": task.get("title"),
            "acceptance_criteria": task.get("acceptance_criteria", []),
        },
        ensure_ascii=False,
    )

    print(
        json.dumps(
            {
                "ok": True,
                "action": "next",
                "task": task,
                "routing_to": agent_id,
                "routing_to_name": AGENT_REGISTRY[agent_id]["name"],
                "remaining": result.get("remaining", 0),
                "queue": result.get("queue", []),
                "hint": f"接下来执行 route --agent {agent_id} --context '{context_str}'",
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_list() -> None:
    """输出路由表：关键词→智能体ID映射。"""
    table = []
    for aid, info in AGENT_REGISTRY.items():
        table.append(
            {
                "agent_id": aid,
                "name": info["name"],
                "keywords": info.get("keywords", []),
                "description": info["description"],
            }
        )
    result = {"ok": True, "action": "list", "agent_count": len(table), "routing_table": table}
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_stats() -> None:
    """路由统计仪表盘：从JSONL完整审计日志读取，支持--days筛选。"""
    all_entries: list[dict] = []
    if LOG_FILE.exists():
        for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    all_entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    returns = [e for e in all_entries if e.get("event") == "return" and e.get("agent")]

    days_filter = getattr(cmd_stats, "_days", None)
    if days_filter:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days_filter)).isoformat()
        returns = [r for r in returns if r.get("timestamp", "") >= cutoff]

    agent_stats: dict[str, dict] = defaultdict(lambda: {"count": 0, "total_duration": 0, "durations": []})
    for history in returns:
        aid = history.get("agent", "unknown")
        if aid not in AGENT_REGISTRY:
            continue
        stats = agent_stats[aid]
        stats["count"] += 1
        duration = history.get("duration_seconds")
        if duration:
            stats["total_duration"] += duration
            stats["durations"].append(duration)

    total = sum(stats["count"] for stats in agent_stats.values())
    nv_yao_count = agent_stats.get("nv-yao", {}).get("count", 0)
    nv_yao_pct = round(nv_yao_count / total * 100, 1) if total > 0 else 0

    table = []
    for aid, stats in sorted(agent_stats.items(), key=lambda item: -item[1]["count"]):
        avg = round(stats["total_duration"] / len(stats["durations"]), 1) if stats["durations"] else 0
        name = AGENT_REGISTRY.get(aid, {}).get("name", aid)
        table.append(
            {
                "agent_id": aid,
                "name": name,
                "count": stats["count"],
                "avg_duration_s": avg,
                "pct": round(stats["count"] / total * 100, 1) if total > 0 else 0,
            }
        )

    present_ids = {row["agent_id"] for row in table}
    for aid, info in AGENT_REGISTRY.items():
        if aid not in present_ids:
            table.append(
                {
                    "agent_id": aid,
                    "name": info.get("name", aid),
                    "count": 0,
                    "avg_duration_s": 0,
                    "pct": 0,
                }
            )

    source_info = f"jsonl({len(all_entries)} events, {len(returns)} returns)"
    result = {
        "ok": True,
        "action": "stats",
        "total_routes": total,
        "source": source_info,
        "nv_yao_pct": nv_yao_pct,
        "nv_yao_overload": nv_yao_pct > 20,
        "by_agent": table,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def persist_retrospective_state(*, increment_count: bool = True) -> dict[str, Any]:
    """写入 `data/king_evolution/retrospective_state.json`，供治理页「复盘状态」与 `/api/governance/retrospective` 读取。

    - increment_count=True：与历史 `retro-done` 行为一致（累计次数 + history 追加 + 清理收件箱待办）。
    - increment_count=False：仅刷新 `last_retrospective` 与 `routes_at_last_retro`，不增加累计次数（适合同一会话内第二次 collect）。
    """
    current_routes = 0
    try:
        if LOG_FILE.exists():
            current_routes = len(LOG_FILE.read_text(encoding="utf-8").splitlines())
    except Exception:
        pass

    ts = now()
    state: dict[str, Any] = {
        "last_retrospective": ts,
        "routes_at_last_retro": current_routes,
        "retrospective_count": 1,
    }

    old = _read_newest_retrospective_state()
    if old:
        if increment_count:
            state["retrospective_count"] = old.get("retrospective_count", 0) + 1
            state["history"] = old.get("history", [])
            state["history"].append(
                {
                    "timestamp": ts,
                    "routes_total": current_routes,
                    "number": state["retrospective_count"],
                }
            )
            state["history"] = state["history"][-10:]
        else:
            state["retrospective_count"] = old.get("retrospective_count", 0)
            state["history"] = old.get("history", [])
    else:
        if increment_count:
            state["history"] = [{"timestamp": ts, "routes_total": current_routes, "number": 1}]
        else:
            state["retrospective_count"] = 0
            state["history"] = []

    _write_retrospective_state(state)

    if increment_count:
        for inbox_root in _agent_inbox_roots():
            inbox_pending = inbox_root / "pending"
            if not inbox_pending.exists():
                continue
            for pending_file in inbox_pending.glob("*retrospective*.json"):
                try:
                    pending_file.unlink()
                except OSError:
                    pass

    return state


def cmd_retro_done() -> None:
    """标记复盘完成，更新 retrospective_state.json。"""
    state = persist_retrospective_state(increment_count=True)
    current_routes = state.get("routes_at_last_retro", 0)
    result = {
        "ok": True,
        "action": "retro-done",
        "retrospective_count": state["retrospective_count"],
        "routes_at_checkpoint": current_routes,
        "next_retro_due": f"约{3}天后（定期节拍）或事件触发时",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


__all__ = [
    "cmd_govern_memory",
    "cmd_next_task",
    "cmd_list",
    "cmd_stats",
    "cmd_retro_done",
    "persist_retrospective_state",
]
