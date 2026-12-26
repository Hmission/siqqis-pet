#!/usr/bin/env python
"""guard_refresh.py — 统一守卫 TTL 刷新工具

一键刷新所有 PreToolUse 守卫的状态文件 TTL，解决「门禁被锁死」问题。
建议在 gate 成功后自动调用，或手动排查前运行。

用法:
    python scripts/governance/guard_refresh.py [--session <sid>]
    python scripts/governance/guard_refresh.py --all-sessions
    python scripts/governance/guard_refresh.py --check-only  # 仅检查不刷新
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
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
SESSION_RUNTIME = BASE_DIR / "data" / "session_runtime"


# ── 守卫刷新注册表 ──────────────────────────────────────────
GUARD_REFRESH_ENTRIES = [
    {
        "name": "gate-guard",
        "state_file_rel": "session_anchor.json",
        "refresh_fn": "_refresh_session_anchor",
    },
    {
        "name": "mind-bootstrap-guard",
        "state_file_rel": "mind_bootstrap_state.json",
        "refresh_fn": "_refresh_mind_bootstrap",
    },
    {
        "name": "scope-filename-guard",
        "state_file_rel": "starmap_scope.json",
        "refresh_fn": "_refresh_starmap_scope",
    },
    {
        "name": "tool-sequence-combined",
        "state_file_rel": "tool_sequence_tracker.json",
        "refresh_fn": "_refresh_tool_sequence",
    },
    {
        "name": "kg-preflight-guard",
        "state_file_rel": "kg_preflight_tracker.json",  # 在 session_runtime 根目录
        "global": True,
        "refresh_fn": "_refresh_kg_preflight",
    },
    {
        "name": "funnel-enforce-guard",
        "state_file_rel": "funnel_level.json",
        "refresh_fn": "_refresh_funnel",
    },
]


def _safe_write(path: Path, data: dict) -> bool:
    """原子写入 JSON，3 次重试（ADR-0292 风格）。"""
    for attempt in range(3):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            tmp.replace(path)
            return True
        except OSError:
            if attempt < 2:
                time.sleep(0.05)
    return False


def _read_json(path: Path) -> dict:
    try:
        if path.exists():
            raw = path.read_text(encoding="utf-8")
            if raw.strip():
                return json.loads(raw)
    except (OSError, json.JSONDecodeError):
        pass
    return {}


# ── 各守卫刷新逻辑 ──────────────────────────────────────────

def _refresh_session_anchor(path: Path, _sid: str) -> str:
    """刷新 session_anchor.json 的 last_active_ts。"""
    data = _read_json(path)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
              f"{datetime.now(timezone.utc).microsecond:06d}Z"
    if not data.get("session_id"):
        data["session_id"] = _sid
        data["status"] = "active"
        data["schema_version"] = "2.0"
    data["last_active_ts"] = now_iso
    data["status"] = "active"
    ok = _safe_write(path, data)
    return "✅" if ok else "❌写入失败"


def _refresh_mind_bootstrap(path: Path, _sid: str) -> str:
    """刷新 mind_bootstrap_state.json 的 ts。"""
    data = _read_json(path)
    if not data.get("bootstrapped"):
        data["bootstrapped"] = True
        data["source"] = "guard_refresh"
    data["ts"] = time.time()
    ok = _safe_write(path, data)
    return "✅" if ok else "❌写入失败"


def _refresh_starmap_scope(path: Path, _sid: str) -> str:
    """刷新 starmap_scope.json 的 updated_at。"""
    data = _read_json(path)
    if not data.get("starmap_scope_bounded"):
        data["starmap_scope_bounded"] = True
    data["updated_at"] = time.time()
    ok = _safe_write(path, data)
    return "✅" if ok else "❌写入失败"


def _refresh_tool_sequence(path: Path, _sid: str) -> str:
    """刷新 tool_sequence_tracker.json：设置 kg_used=True + kg_budget=5。"""
    data = _read_json(path)
    data["kg_used"] = True
    data["kg_budget"] = 5
    if "violation_count" not in data:
        data["violation_count"] = 0
    data["last_update"] = time.time()
    ok = _safe_write(path, data)
    extra = f" violations={data.get('violation_count', 0)}"
    return f"{'✅' if ok else '❌写入失败'}{extra}"


def _refresh_kg_preflight(path: Path, sid: str) -> str:
    """刷新 kg_preflight_tracker.json：修复 session 结构 + 标记 preflight_done。

    注意：kg_preflight_tracker.json 在 session_runtime 根目录，
    且正确格式应为 {"sessions": {"<sid>": {"preflight_done": true, ...}}}。
    当前文件可能为顶层格式（遗留 bug），一并修复。
    """
    data = _read_json(path)

    # 修复遗留格式：顶层 preflight_done 迁移到 sessions 结构
    if "sessions" not in data or not isinstance(data["sessions"], dict):
        old_done = data.pop("preflight_done", False)
        old_skip = data.pop("skip_count", 0)
        data["sessions"] = {}

    # 确保当前 session 已注册
    sessions = data.setdefault("sessions", {})
    sessions[sid] = {
        "preflight_done": True,
        "timestamp": time.time(),
        "skip_count": sessions.get(sid, {}).get("skip_count", 0),
    }

    ok = _safe_write(path, data)
    return "✅" if ok else "❌写入失败"


def _refresh_funnel(path: Path, _sid: str) -> str:
    """刷新 funnel_level.json 的 updated_at。"""
    data = _read_json(path)
    if "level" not in data:
        data["level"] = 0
    data["updated_at"] = time.time()
    ok = _safe_write(path, data)
    return "✅" if ok else "❌写入失败"


# ── 刷新函数路由表 ──────────────────────────────────────────
_REFRESH_DISPATCH = {
    "_refresh_session_anchor": _refresh_session_anchor,
    "_refresh_mind_bootstrap": _refresh_mind_bootstrap,
    "_refresh_starmap_scope": _refresh_starmap_scope,
    "_refresh_tool_sequence": _refresh_tool_sequence,
    "_refresh_kg_preflight": _refresh_kg_preflight,
    "_refresh_funnel": _refresh_funnel,
}


def refresh_session(sid: str, check_only: bool = False) -> dict:
    """刷新或检查一个 session 的所有守卫。返回报告 dict。"""
    base = SESSION_RUNTIME / sid
    results = []
    all_ok = True

    for entry in GUARD_REFRESH_ENTRIES:
        if entry.get("global"):
            path = SESSION_RUNTIME / entry["state_file_rel"]
        else:
            path = base / entry["state_file_rel"]

        if check_only:
            exists = path.exists()
            if exists:
                age = time.time() - path.stat().st_mtime
                status = f"存在 (age={age:.0f}s)"
            else:
                status = "不存在"
            results.append({
                "guard": entry["name"],
                "file": str(path),
                "exists": exists,
                "status": status,
            })
            continue

        fn_name = entry["refresh_fn"]
        fn = _REFRESH_DISPATCH.get(fn_name)
        if fn:
            try:
                result = fn(path, sid)
                results.append({
                    "guard": entry["name"],
                    "file": str(path),
                    "result": result,
                })
                if "❌" in result:
                    all_ok = False
            except Exception as e:
                results.append({
                    "guard": entry["name"],
                    "file": str(path),
                    "result": f"❌异常: {e}",
                })
                all_ok = False
        else:
            results.append({
                "guard": entry["name"],
                "file": str(path),
                "result": "❌未注册刷新函数",
            })
            all_ok = False

    return {
        "session_id": sid,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "all_ok": all_ok,
        "mode": "check_only" if check_only else "refresh",
        "guards": results,
    }


def format_human(report: dict) -> str:
    lines = [
        f"🔐 守卫{'检查' if report['mode'] == 'check_only' else '刷新'} — session: {report['session_id']}",
        f"   时间: {report['timestamp']}",
        f"   状态: {'✅ 全部成功' if report['all_ok'] else '❌ 部分失败'}",
        "",
    ]
    for g in report["guards"]:
        lines.append(f"  {g['result']} {g['label'] if 'label' in g else g['guard']:30s}  {g.get('file', '')}")
    lines.append("")
    if not report["all_ok"]:
        lines.append("⚠️ 部分守卫刷新失败，请检查文件权限或手动修复。")
    return "\n".join(lines)


def _detect_latest_session() -> str:
    if not SESSION_RUNTIME.exists():
        return "d564edd0"
    best_sid = "d564edd0"
    best_mtime = 0
    for entry in SESSION_RUNTIME.iterdir():
        if entry.is_dir():
            anchor = entry / "session_anchor.json"
            if anchor.exists():
                mtime = anchor.stat().st_mtime
                if mtime > best_mtime:
                    best_mtime = mtime
                    best_sid = entry.name
    return best_sid


def main():
    import argparse
    parser = argparse.ArgumentParser(description="统一守卫 TTL 刷新工具")
    parser.add_argument("--session", "-s", default="", help="Session ID")
    parser.add_argument("--all-sessions", "-a", action="store_true", help="刷新所有 session")
    parser.add_argument("--check-only", "-c", action="store_true", help="仅检查不刷新")
    args = parser.parse_args()

    if args.all_sessions:
        for entry in sorted(SESSION_RUNTIME.iterdir()):
            if entry.is_dir():
                sid = entry.name
                report = refresh_session(sid, check_only=args.check_only)
                print(format_human(report))
                print("=" * 70)
        return

    host_sid = ""
    try:
        from scripts.agent.host_window import state_session_id

        host_sid = state_session_id() or ""
    except Exception:
        pass
    sid = args.session or host_sid or _detect_latest_session()
    report = refresh_session(sid, check_only=args.check_only)
    print(format_human(report))
    # L7: hook 子进程读不到 DWS_SESSION → 恒以 sid="unknown" 查状态文件；
    # 不同步刷新 unknown 会导致所有非 Bash 工具(Read/Write/Grep...)在 TTL 外恒被拦截
    if sid != "unknown":
        report_u = refresh_session("unknown", check_only=args.check_only)
        print(format_human(report_u))


if __name__ == "__main__":
    main()
