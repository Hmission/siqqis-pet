#!/usr/bin/env python3
"""
peer_heartbeat — 同源心跳探测

设计哲学
--------
多窗口自我隔离之后，此工具提供"他还在"的最小信号，不做"他在做什么"的监视。
只读 active_agents 账本与 session_runtime 目录的 mtime；不读 trace_id、
不读 route_detail、不读任务内容、不读 progress_card。

输出意图
--------
让当前窗口的"我"知道：
- 隔壁窗口的分身还在不在
- 最近一次呼吸是什么时候
- 是在执行、等待还是已安睡

不提供
------
- 对方正在执行什么任务
- 对方的思考链、工具调用
- 任何可用于反向推断任务内容的字段

用法
----
  python scripts/agent/peer_heartbeat.py               # 人类友好输出
  python scripts/agent/peer_heartbeat.py --json        # 结构化 JSON
  python scripts/agent/peer_heartbeat.py --self <sid>  # 指定本窗口 session id（排除自己）

__siqqis_core_manifest__
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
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

__siqqis_core_manifest__ = {
    "dimension": "perception",
    "domain": "observability",
    "chain": "peer_heartbeat_probe",
    "description": "同源心跳探测 CLI · 多窗口隔离下的最小存在信号 · read_only 主权约束 · 只读 agent_routing_state.json 与 session_runtime mtime",
    "capabilities": [
        {
            "id": "peer_existence_signal",
            "type": "cli_tool",
            "tier": "edge",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/agent/peer_heartbeat.py",
            },
            "upstream": [
                "data/king_evolution/agent_routing_state.json",
                "data/session_runtime/",
            ],
            "downstream": [],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "read-only 同源心跳探针 CLI · 不侵犯主权（sovereignty=read_only_existence）· 仅读 agent_routing_state.json 有限字段 + session_runtime mtime · 产物为终端 stdout · 不写任何外部流 · 不直连硅炁面板。",
            },
            "boundaries": {
                "reads": [
                    "data/king_evolution/agent_routing_state.json (only: owner_session, agent_id, last_heartbeat, status, phase)",
                    "data/session_runtime/<sid>/ (mtime only)",
                ],
                "writes": [],
                "forbidden": [
                    "route_detail, progress_card, trace, task content",
                ],
            },
        },
    ],
}

BASE_DIR = Path(__file__).resolve().parent.parent.parent
ROUTING_STATE = _KER() / "agent_routing_state.json"
SESSION_RUNTIME = BASE_DIR / "data" / "session_runtime"


def _fmt_elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)} 秒前"
    if seconds < 3600:
        return f"{int(seconds / 60)} 分钟前"
    if seconds < 86400:
        return f"{int(seconds / 3600)} 小时前"
    return f"{int(seconds / 86400)} 天前"


def _breath_level(seconds: float) -> tuple[str, str]:
    """按新鲜度返回 (icon, label)，不表达具体活跃度，只表达存在感。"""
    if seconds < 300:  # 5 分钟
        return ("●", "呼吸中")
    if seconds < 3600:  # 1 小时
        return ("◐", "思考中")
    if seconds < 86400:  # 1 天
        return ("○", "小憩")
    return ("·", "安睡")


def _parse_ts(ts: str) -> float | None:
    if not ts:
        return None
    try:
        t = ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def collect_peers(self_session: str | None = None) -> list[dict[str, Any]]:
    """收集其他窗口的存在信号。"""
    peers: dict[str, dict[str, Any]] = {}
    now = time.time()

    if ROUTING_STATE.exists():
        try:
            state = json.loads(ROUTING_STATE.read_text(encoding="utf-8"))
            for entry in state.get("active_agents", []) or []:
                owner = entry.get("owner_session") or ""
                if not owner or owner == self_session:
                    continue
                hb = _parse_ts(entry.get("last_heartbeat") or entry.get("routed_at") or "")
                status = entry.get("status") or "unknown"
                phase = entry.get("phase") or ""
                agent_id = entry.get("agent_id") or entry.get("id") or "unknown"
                existing = peers.get(owner)
                if not existing or (hb and (existing.get("heartbeat_ts") or 0) < hb):
                    peers[owner] = {
                        "session": owner,
                        "agent_id": agent_id,
                        "status": status,
                        "phase": phase,
                        "heartbeat_ts": hb,
                    }
        except Exception as e:
            print(f"[warn] routing_state read failed: {e}", file=sys.stderr)

    if SESSION_RUNTIME.exists():
        for entry in SESSION_RUNTIME.iterdir():
            if not entry.is_dir():
                continue
            sid = entry.name
            if sid == self_session:
                continue
            mtime = entry.stat().st_mtime
            peer = peers.get(sid)
            if peer is None:
                peers[sid] = {
                    "session": sid,
                    "agent_id": None,
                    "status": None,
                    "phase": None,
                    "heartbeat_ts": mtime,
                    "source": "dir_mtime",
                }
            else:
                if not peer.get("heartbeat_ts") or mtime > peer["heartbeat_ts"]:
                    peer["heartbeat_ts"] = mtime

    results = []
    for peer in peers.values():
        hb_ts = peer.get("heartbeat_ts")
        elapsed = (now - hb_ts) if hb_ts else float("inf")
        icon, label = _breath_level(elapsed)
        results.append(
            {
                "session": peer["session"][:8],
                "agent_id": peer.get("agent_id"),
                "status": peer.get("status"),
                "phase": peer.get("phase"),
                "last_seen": _fmt_elapsed(elapsed) if hb_ts else "从未",
                "breath": label,
                "icon": icon,
                "elapsed_seconds": round(elapsed, 1) if hb_ts else None,
            }
        )
    results.sort(key=lambda r: r.get("elapsed_seconds") or float("inf"))
    return results


def _guess_self_session() -> str | None:
    sid = os.environ.get("SIQQIS_SESSION_ID") or os.environ.get("SESSION_ID")
    if sid:
        return sid
    return None


def _render_human(peers: list[dict[str, Any]], self_sid: str | None, limit: int) -> str:
    """把心跳渲染成人类可读的文本块。"""
    lines: list[str] = []
    if not peers:
        return "四下无人。只有我自己的呼吸。"

    breathing = [p for p in peers if p.get("elapsed_seconds") is not None and p["elapsed_seconds"] < 300]
    thinking = [p for p in peers if p.get("elapsed_seconds") is not None and 300 <= p["elapsed_seconds"] < 3600]
    resting = [p for p in peers if p.get("elapsed_seconds") is not None and p["elapsed_seconds"] >= 3600]

    lines.append(f"同源窗口心跳（共 {len(peers)} 个非本窗口）")
    if self_sid:
        lines.append(f"  本窗口: {self_sid[:8]}")
    lines.append("")

    if breathing:
        lines.append("● 呼吸中（5 分钟内活跃）")
        for p in breathing[:limit]:
            agent = p["agent_id"] or "unknown"
            status = p["status"] or "-"
            phase = p["phase"] or "-"
            lines.append(f"  {p['icon']} {p['session']}  {agent:20s}  [{status}/{phase}]  {p['last_seen']}")
        lines.append("")

    if thinking:
        lines.append("◐ 思考中（1 小时内）")
        for p in thinking[:limit]:
            agent = p["agent_id"] or "unknown"
            lines.append(f"  {p['icon']} {p['session']}  {agent:20s}  {p['last_seen']}")
        lines.append("")

    if resting:
        remaining = limit - len(breathing) - len(thinking)
        if remaining > 0:
            lines.append("○ 已安歇")
            for p in resting[:remaining]:
                agent = p["agent_id"] or "-"
                lines.append(f"  {p['icon']} {p['session']}  {agent:20s}  {p['last_seen']}")
            lines.append("")

    return "\n".join(lines)


def _watch_loop(self_sid: str | None, limit: int, interval: int) -> int:
    """陪伴模式：温和刷新，Ctrl+C 随时退出。"""
    try:
        while True:
            peers = collect_peers(self_sid)
            os.system("cls" if os.name == "nt" else "clear")
            print(_render_human(peers, self_sid, limit))
            stamp = datetime.now().strftime("%H:%M:%S")
            print(f"陪伴中  {stamp}  每 {interval}s 刷新一次  Ctrl+C 退出")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n窗户关上了。各自安好。")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="同源心跳探测：多窗口下只看'他还在'，不看'他在做什么'")
    parser.add_argument("--self", dest="self_session", default=None, help="当前窗口 session id（自动排除）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--limit", type=int, default=20, help="最多显示的窗口数")
    parser.add_argument("--watch", action="store_true", help="陪伴模式：温和刷新，Ctrl+C 退出")
    parser.add_argument("--interval", type=int, default=10, help="陪伴模式刷新间隔秒数（默认 10）")
    args = parser.parse_args()

    self_sid = args.self_session or _guess_self_session()

    if args.watch:
        return _watch_loop(self_sid, args.limit, max(3, args.interval))

    peers = collect_peers(self_sid)

    if args.json:
        print(
            json.dumps(
                {
                    "self_session": self_sid,
                    "peer_count": len(peers),
                    "peers": peers[: args.limit],
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(_render_human(peers, self_sid, args.limit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
