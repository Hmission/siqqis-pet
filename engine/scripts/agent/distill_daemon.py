#!/usr/bin/env python3
"""distill_daemon.py — 增量distill守护进程（GAP-E iter-014）

handoff_v2 GAP-E: "增量 distill 守护进程 · 当前 transcripts 蒸馏靠手动"
    新 session 产生后不会自动进 memory_graph

机制:
    1. 监听 agent-transcripts 目录（或扫描最近N分钟新增）
    2. 对新增 transcript 文件 → 触发 transcript_distiller.py --rules-only
    3. 每轮 distill 后写审计日志
    4. daemon 模式可配间隔周期

依赖:
    scripts/agent/transcript_distiller.py（已有）
    scripts/agent/memory_graph_paths.py（已有）

使用:
    python scripts/agent/distill_daemon.py                    # 单次扫描+distill
    python scripts/agent/distill_daemon.py --watch            # 持续监控（60s间隔）
    python scripts/agent/distill_daemon.py --since "2026-05-13T00:00:00"  # 指定起点
    python scripts/agent/distill_daemon.py --report           # 仅报告新增量
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta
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

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AUDIT_PATH = ROOT / "data" / "knowledge_graph" / "audit_ledger.jsonl"
STATE_PATH = ROOT / "data" / "governance" / "distill_daemon_state.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_agent_transcripts() -> Path | None:
    """查找 agent-transcripts 目录。"""
    candidates = [
        ROOT / "agent-transcripts",
        ROOT / "data" / "agent_transcripts",
        Path.home() / "agent-transcripts",
    ]

    # 也尝试从 memory_graph_paths 获取
    try:
        from scripts.agent.memory_graph_paths import default_transcripts_root

        root_path = default_transcripts_root()
        if root_path and root_path.exists():
            candidates.insert(0, root_path)
    except Exception:
        pass

    for c in candidates:
        if c.exists() and c.is_dir():
            return c
    return None


def _scan_new_transcripts(
    transcripts_dir: Path,
    since: datetime | None = None,
    state: dict | None = None,
) -> tuple[list[Path], str | None]:
    """扫描新增 transcript 文件。

    返回: (新文件列表, 最后处理到的时间戳)
    """

    if since is None:
        # 从上次状态中恢复
        last_ts = state.get("last_distilled_ts") if state else None
        if last_ts:
            since = datetime.fromisoformat(last_ts)
        else:
            since = datetime.now(timezone.utc) - timedelta(hours=1)

    new_files = []
    newest_mtime = since

    for f in sorted(transcripts_dir.rglob("*.jsonl")):
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc)
            if mtime > since:
                new_files.append(f)
                if mtime > newest_mtime:
                    newest_mtime = mtime
        except OSError:
            continue

    return new_files, newest_mtime.isoformat()


def _run_distill(transcript_files: list[Path]) -> dict:
    """触发 transcript_distiller 处理指定文件。"""

    if not transcript_files:
        return {"distilled": 0, "status": "nothing_new"}

    # 仅对前30个文件做蒸馏（避免一次太多）
    batch = transcript_files[:30]
    file_arg = ";".join(str(f) for f in batch[:5])  # 传前5个

    try:
        import subprocess

        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "agent" / "transcript_distiller.py"),
                "--rules-only",
                "--files",
                file_arg,
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(ROOT), encoding="utf-8", errors="replace",
        )

        stdout_summary = result.stdout[:200] if result.stdout else ""
        stderr_summary = result.stderr[:200] if result.stderr else ""

        return {
            "distilled": len(batch),
            "status": "ok" if result.returncode == 0 else "warning",
            "returncode": result.returncode,
            "stdout": stdout_summary,
            "stderr": stderr_summary,
        }
    except Exception as e:
        return {
            "distilled": 0,
            "status": "error",
            "error": str(e)[:200],
        }


def _load_state() -> dict:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"last_distilled_ts": None, "total_distilled_sessions": 0, "daemon_cycles": 0}


def _save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def run_once(since: datetime | None = None) -> dict:
    """单次扫描+distill循环。"""

    state = _load_state()
    transcripts_dir = _find_agent_transcripts()

    if not transcripts_dir:
        return {
            "error": "agent-transcripts 目录未找到",
            "searched": ["agent-transcripts/", "data/agent_transcripts/", "~/agent-transcripts/"],
        }

    new_files, newest_ts = _scan_new_transcripts(transcripts_dir, since, state)
    result = _run_distill(new_files)

    # 更新状态
    state["last_distilled_ts"] = newest_ts or _now_iso()
    state["last_cycle_ts"] = _now_iso()
    state["daemon_cycles"] = state.get("daemon_cycles", 0) + 1
    state["last_new_count"] = len(new_files)
    state["total_distilled_sessions"] = state.get("total_distilled_sessions", 0) + result.get("distilled", 0)
    _save_state(state)

    # 写 audit
    audit_entry = json.dumps(
        {
            "schema": "kg_audit_event.v1",
            "timestamp": _now_iso(),
            "operation": "distill_daemon_cycle",
            "source": "distill_daemon.GAP-E",
            "evidence": {
                "new_transcripts": len(new_files),
                "distilled": result.get("distilled", 0),
                "status": result.get("status", "unknown"),
            },
        }
    )
    with open(AUDIT_PATH, "a", encoding="utf-8") as f:
        f.write(audit_entry + "\n")

    return {
        "transcripts_dir": str(transcripts_dir),
        "new_files_count": len(new_files),
        "newest_ts": newest_ts,
        "distill_result": result,
        "daemon_state": {
            "total_cycles": state["daemon_cycles"],
            "total_distilled": state["total_distilled_sessions"],
        },
    }


def watch_loop(interval_seconds: int = 60):
    """持续监控循环。"""
    print(f"👁 distill_daemon watching · interval={interval_seconds}s · press Ctrl+C to stop")
    try:
        while True:
            report = run_once()
            summary = f"  new={report.get('new_files_count',0)} distilled={report.get('distill_result',{}).get('distilled',0)}"
            print(f"[{_now_iso()}] {summary}")
            time.sleep(interval_seconds)
    except KeyboardInterrupt:
        print("\n👁 distill_daemon stopped")


def main():
    parser = argparse.ArgumentParser(description="增量distill守护进程")
    parser.add_argument("--watch", action="store_true", help="持续监控模式")
    parser.add_argument("--interval", type=int, default=60, help="监控间隔（秒）")
    parser.add_argument("--since", default=None, help="扫描起点 ISO时间戳")
    parser.add_argument("--report", action="store_true", help="仅报告新增量不蒸馏")
    args = parser.parse_args()

    since = None
    if args.since:
        since = datetime.fromisoformat(args.since)

    if args.report:
        state = _load_state()
        transcripts_dir = _find_agent_transcripts()
        if transcripts_dir:
            new_files, newest_ts = _scan_new_transcripts(transcripts_dir, since, state)
            print(
                json.dumps(
                    {
                        "transcripts_dir": str(transcripts_dir),
                        "new_since": since.isoformat() if since else state.get("last_distilled_ts", "unknown"),
                        "new_file_count": len(new_files),
                        "new_files": [str(f.relative_to(transcripts_dir)) for f in new_files[:20]],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(json.dumps({"error": "agent-transcripts not found"}, ensure_ascii=False))
        return

    if args.watch:
        watch_loop(args.interval)
    else:
        report = run_once(since)
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
