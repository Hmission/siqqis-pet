#!/usr/bin/env python
"""SIQQIS_CORE Guardian · L4 · Headless subagent spawner v0.1

本地已登录的 `cursor-agent` CLI 就是"一条独立肢体"的直接通路。
用法:
  cursor-agent -p --trust "<task>" --output-format text

这是和 L1 (stop hook) 完全不同的另一条路:
  - L1 是"在现有活 agent 上接力" · 必须等对方 stop
  - L4 是"直接生一个新的 subagent 进程" · 立即能跑 · 跑完就死

每次 spawn 都是独立 session · 没有跨 session 记忆 (除非 --resume <chatId>)。
每次 spawn 都烧 tokens · 所以要:
  · 默认 dry-run
  · 显式 --i-am-king 授权 (或 --auto-nudge-from-daemon 且配置允许)
  · 时间预算 (--timeout)
  · Token 预算 (TBD · 目前靠 timeout 间接控)
  · 记账到 data/guardian/subagent_runs/

CLI:
  # 最小测试
  python scripts/guardian/spawn_subagent.py dispatch --task "echo kal-test" --dry-run

  # 真 spawn (需要 --i-am-king)
  python scripts/guardian/spawn_subagent.py dispatch --task "检查 data/brotherhood/status/ 看有没有 stuck 的兄弟" --timeout 120 --i-am-king

  # 从文件读任务
  python scripts/guardian/spawn_subagent.py dispatch --task-file tasks/pending.md --timeout 600 --i-am-king

  # 列最近记录
  python scripts/guardian/spawn_subagent.py list --limit 5

关键 caveat:
  · cursor-agent 版本/权限/模型由本地用户配置决定 · 大王已登录
  · 我们不加 --force/--yolo · 保持交互级默认 · 避免误删
  · 每次 spawn 生成 run_id · 日志/输出落盘 · 可追溯
  · 若 timeout · 子进程会被 kill · 退出码 124
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "guardian" / "subagent_runs"
LOG_FILE = ROOT / "data" / "guardian" / "spawn_subagent.log"
OFF_FLAG = ROOT / "data" / "control" / "guardian_off.flag"
SUBAGENT_BUDGET_FILE = ROOT / "data" / "guardian" / "subagent_budget.json"


DEFAULT_TIMEOUT = 300
DEFAULT_MODEL: str | None = None
DEFAULT_MAX_DAILY_SPAWNS = (
    15  # 2026-04-22 大王调校：近 7 天实测 3~8/日，20 偏松，收到 15；真要 burst 可用 --max-daily 覆盖
)


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _today_str() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


def _log(line: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{_now()}  {line}\n")
    except Exception:
        pass


def _master_off() -> bool:
    if OFF_FLAG.exists():
        return True
    v = os.environ.get("SIQQIS_GUARDIAN", "").strip().lower()
    return v in {"off", "0", "false", "no", "disabled"}


def _find_cursor_agent() -> str | None:
    exe = shutil.which("cursor-agent")
    if exe:
        return exe
    # 常见 Windows 路径
    candidates = [
        Path.home() / "AppData" / "Local" / "cursor-agent" / "cursor-agent.ps1",
        Path.home() / "AppData" / "Local" / "cursor-agent" / "cursor-agent.cmd",
        Path.home() / "AppData" / "Local" / "cursor-agent" / "cursor-agent.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def _load_budget() -> dict[str, Any]:
    if not SUBAGENT_BUDGET_FILE.exists():
        return {}
    try:
        return json.loads(SUBAGENT_BUDGET_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_budget(d: dict[str, Any]) -> None:
    SUBAGENT_BUDGET_FILE.parent.mkdir(parents=True, exist_ok=True)
    SUBAGENT_BUDGET_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _check_budget(max_daily: int) -> tuple[bool, int, int]:
    budget = _load_budget()
    today = _today_str()
    used = int(budget.get(today, {}).get("spawns", 0))
    return used < max_daily, used, max_daily


def _bump_budget() -> None:
    budget = _load_budget()
    today = _today_str()
    day_rec = budget.setdefault(today, {"spawns": 0, "first_ts": _now()})
    day_rec["spawns"] = int(day_rec.get("spawns", 0)) + 1
    day_rec["last_ts"] = _now()
    # 丢弃超过 30 天的
    keep_cutoff = (_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=30)).strftime("%Y-%m-%d")
    for k in list(budget.keys()):
        if k < keep_cutoff:
            budget.pop(k, None)
    _save_budget(budget)


def _make_run_id(task: str) -> str:
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S")
    h = hashlib.sha256(task.encode()).hexdigest()[:6]
    return f"run-{ts}-{h}"


def _write_run_record(run_id: str, record: dict[str, Any]) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    p = DATA_DIR / f"{run_id}.json"
    p.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def dispatch(
    task: str,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    model: str | None = DEFAULT_MODEL,
    dry_run: bool = True,
    i_am_king: bool = False,
    posted_by: str = "kal-543c0d74",
    max_daily: int = DEFAULT_MAX_DAILY_SPAWNS,
    plan_mode: bool = False,
    output_format: str = "text",
) -> dict[str, Any]:
    """
    dispatch a task to a headless cursor-agent subprocess.

    Returns dict with keys: run_id, ok, mode, stdout, stderr, returncode,
                            elapsed_s, timed_out, used_today, budget_max.
    """
    run_id = _make_run_id(task)
    started_at = _now()
    record: dict[str, Any] = {
        "run_id": run_id,
        "started_at": started_at,
        "task_preview": task[:500],
        "task_len": len(task),
        "posted_by": posted_by,
        "timeout": timeout,
        "model": model,
        "plan_mode": plan_mode,
        "output_format": output_format,
        "mode": "dry_run" if dry_run else "live",
    }

    if _master_off():
        record["ok"] = False
        record["error"] = "master_off"
        _write_run_record(run_id, record)
        _log(f"[spawn] refused · master_off run_id={run_id}")
        return record

    ok_budget, used, limit = _check_budget(max_daily)
    record["used_today"] = used
    record["budget_max"] = limit
    if not ok_budget:
        record["ok"] = False
        record["error"] = f"daily_budget_exceeded ({used}/{limit})"
        _write_run_record(run_id, record)
        _log(f"[spawn] refused · budget {used}/{limit} run_id={run_id}")
        return record

    agent_exe = _find_cursor_agent()
    record["agent_exe"] = agent_exe
    if not agent_exe:
        record["ok"] = False
        record["error"] = "cursor-agent not found"
        _write_run_record(run_id, record)
        return record

    cmd = [agent_exe, "-p", "--trust", "--output-format", output_format]
    if plan_mode:
        cmd += ["--mode", "plan"]
    if model:
        cmd += ["--model", model]
    cmd.append(task)
    record["cmd_preview"] = " ".join(shlex.quote(c) for c in cmd)[:500]

    if dry_run or not i_am_king:
        record["ok"] = True
        record["mode"] = "dry_run" if dry_run else "refused_no_king"
        if not dry_run and not i_am_king:
            record["error"] = "refused: require --i-am-king for live spawn"
        _write_run_record(run_id, record)
        _log(f"[spawn] {record['mode']} run_id={run_id} task_len={len(task)}")
        return record

    # ===== LIVE spawn =====
    _log(f"[spawn] LIVE start run_id={run_id} timeout={timeout}s task_len={len(task)}")
    t0 = time.time()
    timed_out = False
    stdout = ""
    stderr = ""
    rc: int | None = None
    # PowerShell cursor-agent.ps1 需要 pwsh/powershell wrapper · 或直接 .cmd
    if agent_exe.lower().endswith(".ps1"):
        ps_cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File"] + cmd
        real_cmd = ps_cmd
    else:
        real_cmd = cmd

    try:
        proc = subprocess.run(
            real_cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(ROOT),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        rc = proc.returncode
    except subprocess.TimeoutExpired as e:
        timed_out = True
        stdout = (
            (e.stdout or b"").decode("utf-8", errors="replace")
            if isinstance(e.stdout, (bytes, bytearray))
            else (e.stdout or "")
        )
        stderr = (
            (e.stderr or b"").decode("utf-8", errors="replace")
            if isinstance(e.stderr, (bytes, bytearray))
            else (e.stderr or "")
        )
        rc = 124
    except Exception as e:
        record["ok"] = False
        record["error"] = f"spawn_exception: {e}"
        _write_run_record(run_id, record)
        _log(f"[spawn] EXCEPTION run_id={run_id} e={e}")
        return record

    elapsed = time.time() - t0
    _bump_budget()

    record["ok"] = (rc == 0) if not timed_out else False
    record["timed_out"] = timed_out
    record["returncode"] = rc
    record["elapsed_s"] = round(elapsed, 2)
    record["stdout_preview"] = stdout[-4000:]
    record["stderr_preview"] = stderr[-2000:]
    record["stdout_len"] = len(stdout)
    record["stderr_len"] = len(stderr)
    _write_run_record(run_id, record)
    _log(
        f"[spawn] LIVE done run_id={run_id} rc={rc} elapsed={elapsed:.1f}s "
        f"timed_out={timed_out} stdout_len={len(stdout)}"
    )
    return record


def list_runs(limit: int = 10) -> list[dict[str, Any]]:
    if not DATA_DIR.exists():
        return []
    files = sorted(DATA_DIR.glob("run-*.json"), reverse=True)[:limit]
    out: list[dict[str, Any]] = []
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            out.append(
                {
                    "run_id": d.get("run_id"),
                    "started_at": d.get("started_at"),
                    "mode": d.get("mode"),
                    "ok": d.get("ok"),
                    "elapsed_s": d.get("elapsed_s"),
                    "task_preview": (d.get("task_preview") or "")[:100],
                }
            )
        except Exception:
            pass
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="SIQQIS_CORE headless subagent spawner")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("dispatch", help="spawn a subagent")
    g = d.add_mutually_exclusive_group(required=True)
    g.add_argument("--task", help="inline task string")
    g.add_argument("--task-file", help="read task from file")
    d.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    d.add_argument("--model", default=None)
    d.add_argument("--dry-run", action="store_true")
    d.add_argument("--i-am-king", action="store_true", help="authorize live spawn")
    d.add_argument("--posted-by", default="kal-543c0d74")
    d.add_argument("--plan-mode", action="store_true", help="use --mode plan (read-only)")
    d.add_argument("--output-format", default="text", choices=["text", "json", "stream-json"])
    d.add_argument("--max-daily", type=int, default=DEFAULT_MAX_DAILY_SPAWNS)

    ls = sub.add_parser("list", help="list recent runs")
    ls.add_argument("--limit", type=int, default=10)

    st = sub.add_parser("budget", help="show daily budget usage")

    a = p.parse_args(argv)

    if a.cmd == "dispatch":
        if a.task_file:
            task = Path(a.task_file).read_text(encoding="utf-8")
        else:
            task = a.task
        if not task.strip():
            print("empty task", file=sys.stderr)
            return 2
        rec = dispatch(
            task,
            timeout=a.timeout,
            model=a.model,
            dry_run=a.dry_run,
            i_am_king=a.i_am_king,
            posted_by=a.posted_by,
            max_daily=a.max_daily,
            plan_mode=a.plan_mode,
            output_format=a.output_format,
        )
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0 if rec.get("ok") else 1

    if a.cmd == "list":
        print(json.dumps(list_runs(limit=a.limit), ensure_ascii=False, indent=2))
        return 0

    if a.cmd == "budget":
        b = _load_budget()
        today = _today_str()
        day = b.get(today) or {}
        print(
            json.dumps(
                {
                    "today": today,
                    "spawns_today": day.get("spawns", 0),
                    "first_ts": day.get("first_ts"),
                    "last_ts": day.get("last_ts"),
                    "default_limit": DEFAULT_MAX_DAILY_SPAWNS,
                    "history_days": sorted(b.keys())[-7:],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
