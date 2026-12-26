"""Daemon 字节码新鲜度探针 —— 第九班 §14.2 立项。

**要解决的现象**（来自 LEDGER §13.4）：
    生产 daemon 可以活非常久；我们修 `king_agent_daemon.py` / `daemon/*.py` 源码后，
    如果不重启 daemon，**跑的仍是旧字节码** —— "修抽象 vs 跑遗迹" (L13-04)。
    治理诊断会看到"活体 daemon"在写 trace，实际上它是木乃伊。

**检测思路**：
    对每一个仍活着的 daemon 进程，计算：
        delta = file_mtime(king_agent_daemon.py) - process_create_time
    如果 delta > STALE_THRESHOLD_SECONDS（默认 1800s = 30 分钟），说明：
        - daemon 启动**早于**源码最近修改
        - 因此跑的字节码可能不是最新版
    → 生成一条 warn 级别的 drift report。

**字段**：
    - daemon_processes: [{pid, create_time, create_iso, stale, stale_seconds, delta}...]
    - stale_count: int
    - fresh_count: int
    - status: pass | warn | fail
    - action_hint: 必要时给大王的重启提示

**挂接**：
    `governance_health_check.py` 可在 full 模式下调用 `daemon_freshness()`；
    也可以单独跑：
        python scripts/governance/daemon_code_freshness_probe.py --json

注意：本探针**不强制**杀进程；只输出诊断。主意识 daemon 生命周期归大王决定（L12-??）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore

    _PSUTIL_OK = True
except Exception:
    _PSUTIL_OK = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# 监视的 daemon 源码入口；一个 entry 多个源文件时取最新 mtime
DAEMON_ENTRY_SCRIPTS: list[Path] = [
    PROJECT_ROOT / "king_agent_daemon.py",
]
DAEMON_MODULE_DIRS: list[Path] = [
    PROJECT_ROOT / "daemon",
    # 第十班 §15.1：治理探针自身更新也要求 daemon 重启才能生效
    # （daemon/governance.py 走同进程 import 调 run_check → import 的是 scripts/governance/*.py）
    PROJECT_ROOT / "scripts" / "governance",
    # 上岗契约 C1（2026-09-14 · SSOT §十）：提示词装配链与网关全部是 import 面，
    # 不改这里就会发生“改了 king_console/api_gateway 但探针永远 pass”的假上岗。
    # 判据是“进不了运行态”而不是“哪个目录名字好听”：这些包均被 daemon/serve 进内存。
    PROJECT_ROOT / "king_console",
    PROJECT_ROOT / "siqqis_core" / "rules",
    PROJECT_ROOT / "api_gateway",
    PROJECT_ROOT / "scripts" / "agent",
]

# 进程标记：不能只盯 daemon。两个常驻消费者都会把装配链 import 进内存，
# 不重启都会旧码旧规则（get_rule_engine 是单例，agent_rules.json 只在 __init__ 读一次）。
DAEMON_PROCESS_MARKERS: list[str] = ["king_agent_daemon", "siqqis_core.api.serve"]

# 第十班 §15.1：__pycache__ 和临时文件不参与 mtime 计算
_EXCLUDE_NAME_PREFIXES = ("__pycache__", ".", "_tmp_", "_cache_", "_archive")
_EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".bak", ".swp", ".tmp")

STALE_THRESHOLD_SECONDS = 1800.0


def _collect_newest_source_mtime() -> tuple[float, Path | None]:
    newest_mt = 0.0
    newest_path: Path | None = None
    for entry in DAEMON_ENTRY_SCRIPTS:
        if entry.exists():
            mt = entry.stat().st_mtime
            if mt > newest_mt:
                newest_mt = mt
                newest_path = entry
    for mod_dir in DAEMON_MODULE_DIRS:
        if not mod_dir.exists():
            continue
        for p in mod_dir.rglob("*.py"):
            # 第十班 §15.1：排除 __pycache__/临时文件/编译产物
            parts = p.relative_to(mod_dir).parts
            if any(part.startswith(_EXCLUDE_NAME_PREFIXES) for part in parts):
                continue
            if p.suffix.lower() in _EXCLUDE_SUFFIXES:
                continue
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if mt > newest_mt:
                newest_mt = mt
                newest_path = p
    return newest_mt, newest_path


def _find_daemon_processes() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not _PSUTIL_OK:
        return out
    root = PROJECT_ROOT.resolve()
    for proc in psutil.process_iter(["pid", "name", "create_time", "cmdline", "cwd"]):
        try:
            cmdline = proc.info.get("cmdline") or []
            cmd_str = " ".join(str(c) for c in cmdline)
            if not any(marker in cmd_str for marker in DAEMON_PROCESS_MARKERS):
                continue
            # 归属门（2026-09-15 实测）：同名命令不等于本仓进程。
            # 实测 pid 11604 的 `siqqis_core.api.serve --port 8100` 其实 cwd=<外部仓>（另一检出），
            # 上一版只看 cmdline 就把它当“本仓常驻”并永久报 stale —— 假阳性会淹没真信号。
            cwd_raw = proc.info.get("cwd")
            if cwd_raw:
                try:
                    Path(cwd_raw).resolve().relative_to(root)
                except Exception:
                    continue  # 确属他仓进程：不是我们的上岗问题，直接不计
            ct = proc.info.get("create_time") or 0.0
            out.append(
                {
                    "pid": proc.info["pid"],
                    "name": proc.info.get("name"),
                    "create_time": ct,
                    "create_iso": datetime.fromtimestamp(ct, tz=timezone.utc).isoformat(),
                    "cmdline": [str(c)[:80] for c in cmdline][:6],
                    "cwd": cwd_raw or "",
                    # cwd 读不到时不排除（宁可多报一条，不可漏报真上岗），但打标说明归属未验。
                    "cwd_unverified": not bool(cwd_raw),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


# 第十班 §15.1：TTL 缓存 —— psutil.process_iter 扫全系统进程约 1.4s，加 30s 缓存
# 让 quick 模式每分钟只实测一次；更频繁的调用直接复用缓存（仍会重新扫源码 mtime，便宜）
_CACHE_TTL_SECONDS = 30.0
_cache: dict[str, Any] = {"at": 0.0, "procs": []}


def _cached_find_daemon_processes() -> tuple[list[dict[str, Any]], bool]:
    """返回 (processes, cache_hit)。cache 超过 TTL 时重新实测。"""
    import time as _time

    now = _time.time()
    if now - _cache["at"] < _CACHE_TTL_SECONDS and _cache["procs"] is not None:
        return _cache["procs"], True
    procs = _find_daemon_processes()
    _cache["at"] = now
    _cache["procs"] = procs
    return procs, False


def daemon_freshness(
    stale_threshold_seconds: float = STALE_THRESHOLD_SECONDS, use_cache: bool = True
) -> dict[str, Any]:
    """核心探测函数：返回可 JSON 序列化的报告字典。

    Args:
        stale_threshold_seconds: delta 阈值（默认 1800s = 30 min）
        use_cache: True 时用 TTL 缓存（quick 模式下每分钟真实扫一次）；
                   False 时强制实测（full 模式或首次调用）
    """
    newest_mt, newest_path = _collect_newest_source_mtime()
    newest_iso = datetime.fromtimestamp(newest_mt, tz=timezone.utc).isoformat() if newest_mt else None

    if not _PSUTIL_OK:
        return {
            "check": "daemon_code_freshness",
            "status": "skip",
            "skip_kind": "missing",
            "reason": "psutil unavailable",
            "newest_source_mtime": newest_iso,
            "newest_source_path": str(newest_path) if newest_path else None,
            "daemon_processes": [],
            "stale_count": 0,
            "fresh_count": 0,
        }

    cache_hit = False
    if use_cache:
        procs, cache_hit = _cached_find_daemon_processes()
    else:
        procs = _find_daemon_processes()
    stale: list[dict[str, Any]] = []
    fresh: list[dict[str, Any]] = []
    for p in procs:
        ct = p["create_time"]
        delta = newest_mt - ct  # positive = source newer than process = stale
        entry = {**p, "delta_seconds": round(delta, 2)}
        if delta > stale_threshold_seconds:
            entry["stale"] = True
            stale.append(entry)
        else:
            entry["stale"] = False
            fresh.append(entry)

    status = "pass"
    action_hint = None
    if stale:
        status = "warn"
        action_hint = (
            f"{len(stale)} daemon process(es) started before latest source modification "
            f"by > {stale_threshold_seconds:.0f}s — consider restart to pick up new bytecode. "
            f"pids: {[e['pid'] for e in stale]}"
        )

    return {
        "check": "daemon_code_freshness",
        "status": status,
        "newest_source_mtime": newest_iso,
        "newest_source_path": str(newest_path) if newest_path else None,
        "stale_threshold_seconds": stale_threshold_seconds,
        "daemon_processes": stale + fresh,
        "stale_count": len(stale),
        "fresh_count": len(fresh),
        "action_hint": action_hint,
        "cache_hit": cache_hit,
    }


def _main() -> int:
    ap = argparse.ArgumentParser(description="Daemon bytecode freshness probe")
    ap.add_argument("--json", action="store_true", help="emit JSON report")
    ap.add_argument(
        "--threshold",
        type=float,
        default=STALE_THRESHOLD_SECONDS,
        help=f"stale threshold in seconds (default {STALE_THRESHOLD_SECONDS})",
    )
    args = ap.parse_args()

    report = daemon_freshness(args.threshold)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("status") in ("pass", "skip") else 1


if __name__ == "__main__":
    sys.exit(_main())
