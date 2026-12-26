#!/usr/bin/env python
"""guard_status.py — 守卫状态诊断工具

一次性诊断 6 层 PreToolUse 守卫的 TTL 状态，快速定位「门禁被锁死」根因。

用法:
    python scripts/governance/guard_status.py [--session <sid>] [--json]
    python scripts/governance/guard_status.py --all-sessions  # 所有 session

输出:
    每层守卫的状态: ✅ 新鲜 / ⚠️ 即将过期 / ❌ 已过期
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


# ── 守卫注册表 ──────────────────────────────────────────────
# 每项: (name, ttl_seconds, state_filename, extract_freshness_fn)
GUARD_REGISTRY = [
    {
        "name": "gate-guard",
        "label": "门禁守卫 CP-002",
        "ttl": 600,  # normal; active=900 但保守取 600
        "state_file": "session_anchor.json",
        "freshness_key": "mtime",  # 用文件 mtime 判断
    },
    {
        "name": "mind-bootstrap-guard",
        "label": "心智引导守卫 CP-010",
        "ttl": 180,
        "state_file": "mind_bootstrap_state.json",
        "freshness_key": "ts",
    },
    {
        "name": "scope-filename-guard",
        "label": "星图定界守卫 CP-011",
        "ttl": 3600,
        "state_file": "starmap_scope.json",
        "freshness_key": "updated_at",
    },
    {
        "name": "tool-sequence-combined",
        "label": "问谱优先守卫 CP-004",
        "ttl": 1800,
        "state_file": "tool_sequence_tracker.json",
        "freshness_key": "last_update",
    },
    {
        "name": "kg-preflight-guard",
        "label": "KG预检守卫 (PostToolUse)",
        "ttl": 1800,
        "state_file": "kg_preflight_tracker.json",
        "freshness_key": "mtime",
    },
    {
        "name": "funnel-enforce-guard",
        "label": "漏斗强制守卫 CP-009",
        "ttl": 7200,
        "state_file": "funnel_level.json",
        "freshness_key": "updated_at",
    },
]


def _get_freshness(path: Path, guard: dict) -> tuple[float, str, dict]:
    """返回 (age_seconds, detail_str, raw_data)。"""
    now = time.time()
    raw: dict = {}
    try:
        if not path.exists():
            return float("inf"), "文件不存在", raw
        raw_text = path.read_text(encoding="utf-8")
        if raw_text.strip():
            raw = json.loads(raw_text)
        mtime = path.stat().st_mtime
        fk = guard.get("freshness_key", "mtime")
        if fk == "mtime":
            ts = mtime
        else:
            ts = raw.get(fk, mtime)
        age = now - ts
        return age, "", raw
    except (OSError, json.JSONDecodeError, ValueError) as e:
        return float("inf"), f"读取失败: {e}", raw


def _status_emoji(age: float, ttl: float) -> str:
    ratio = age / ttl if ttl > 0 else 1
    if ratio < 0.5:
        return "✅"
    elif ratio < 0.9:
        return "⚠️"
    else:
        return "❌"


def _age_str(seconds: float) -> str:
    if seconds == float("inf"):
        return "∞"
    if seconds < 60:
        return f"{seconds:.0f}s"
    elif seconds < 3600:
        return f"{seconds / 60:.1f}m"
    else:
        return f"{seconds / 3600:.1f}h"


def diagnose_session(sid: str) -> dict:
    """诊断一个 session 的所有守卫状态，返回诊断报告 dict。"""
    base = SESSION_RUNTIME / sid
    results = []
    all_fresh = True
    for guard in GUARD_REGISTRY:
        # kg-preflight 状态文件在 session_runtime 根目录
        if guard["name"] == "kg-preflight-guard":
            state_file = SESSION_RUNTIME / guard["state_file"]
        else:
            state_file = base / guard["state_file"]
        age, err, raw = _get_freshness(state_file, guard)
        ttl = guard["ttl"]
        fresh = age < ttl
        if not fresh:
            all_fresh = False
        entry = {
            "guard": guard["name"],
            "label": guard["label"],
            "ttl_seconds": ttl,
            "age_seconds": round(age, 1) if age != float("inf") else None,
            "fresh": fresh,
            "state_file": str(state_file),
        }
        if err:
            entry["error"] = err
        # 附加 guard 特有状态
        if guard["name"] == "tool-sequence-combined" and raw:
            entry["kg_used"] = raw.get("kg_used", False)
            entry["kg_budget"] = raw.get("kg_budget", 0)
            entry["violation_count"] = raw.get("violation_count", 0)
        if guard["name"] == "scope-filename-guard" and raw:
            entry["starmap_scope_bounded"] = raw.get("starmap_scope_bounded", False)
        if guard["name"] == "mind-bootstrap-guard" and raw:
            entry["bootstrapped"] = raw.get("bootstrapped", False)
        if guard["name"] == "kg-preflight-guard" and raw:
            sessions_data = raw.get("sessions", {})
            sid_data = sessions_data.get(sid, {})
            entry["preflight_done"] = sid_data.get("preflight_done", False)
            entry["skip_count"] = sid_data.get("skip_count", 0)
        if guard["name"] == "funnel-enforce-guard" and raw:
            entry["funnel_level"] = raw.get("level", 0)
        results.append(entry)

    return {
        "session_id": sid,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "all_fresh": all_fresh,
        "fresh_count": sum(1 for r in results if r["fresh"]),
        "total": len(results),
        "guards": results,
    }


def format_human(report: dict) -> str:
    """格式化人类可读输出。"""
    lines = [
        f"🔐 守卫状态诊断 — session: {report['session_id']}",
        f"   时间: {report['timestamp']}",
        f"   总评: {'✅ 全部新鲜' if report['all_fresh'] else '❌ 有守卫已过期'}",
        f"   新鲜: {report['fresh_count']}/{report['total']}",
        "",
    ]

    for g in report["guards"]:
        emoji = _status_emoji(g["age_seconds"] or float("inf"), g["ttl_seconds"])
        age = _age_str(g["age_seconds"] or float("inf"))
        ttl = _age_str(g["ttl_seconds"])
        line = f"  {emoji} {g['label']:30s} age={age:>8s}  ttl={ttl:>8s}"
        if "kg_used" in g:
            line += f"  kg_used={g['kg_used']} budget={g.get('kg_budget',0)} violations={g.get('violation_count',0)}"
        if "starmap_scope_bounded" in g:
            line += f"  bounded={g['starmap_scope_bounded']}"
        if "bootstrapped" in g:
            line += f"  bootstrapped={g['bootstrapped']}"
        if "preflight_done" in g:
            line += f"  preflight={g['preflight_done']} skip={g.get('skip_count',0)}"
        if "funnel_level" in g:
            line += f"  level={g['funnel_level']}"
        if "error" in g:
            line += f"  ⛔ {g['error']}"
        lines.append(line)

    lines.append("")
    lines.append("🔧 修复建议:")
    if not report["all_fresh"]:
        lines.append("  运行: python scripts/governance/guard_refresh.py [--session <sid>]")
    else:
        lines.append("  所有守卫状态新鲜，无需修复。")
    lines.append("  实时监控: python scripts/governance/guard_status.py --watch 10")
    return "\n".join(lines)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="守卫状态诊断工具")
    parser.add_argument("--session", "-s", default="", help="Session ID，默认自动检测最新 session")
    parser.add_argument("--all-sessions", "-a", action="store_true", help="扫描所有 session")
    parser.add_argument("--json", "-j", action="store_true", help="JSON 格式输出")
    parser.add_argument("--watch", "-w", type=int, default=0, help="Watch 模式（秒间隔）")
    args = parser.parse_args()

    if args.watch:
        import time as _time
        try:
            while True:
                sid = args.session or _detect_latest_session()
                report = diagnose_session(sid)
                os.system("cls" if os.name == "nt" else "clear")
                print(format_human(report))
                _time.sleep(args.watch)
        except KeyboardInterrupt:
            print("\n👋 监控已停止")
        return

    if args.all_sessions:
        all_reports = []
        if SESSION_RUNTIME.exists():
            for entry in sorted(SESSION_RUNTIME.iterdir()):
                if entry.is_dir():
                    sid = entry.name
                    report = diagnose_session(sid)
                    all_reports.append(report)
                    if args.json:
                        continue
                    print(format_human(report))
                    print("=" * 70)
        if args.json:
            print(json.dumps(all_reports, ensure_ascii=False, indent=2))
        return

    sid = args.session or _detect_latest_session()
    report = diagnose_session(sid)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_human(report))


def _detect_latest_session() -> str:
    """自动检测最新的活跃 session。"""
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


if __name__ == "__main__":
    main()
