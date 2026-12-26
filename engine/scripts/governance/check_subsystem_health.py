#!/usr/bin/env python3
"""月度 / CI：子系统设计文档 vs 源码新鲜度对账。

SSOT: docs/engine/SOP_DESIGN_FIRST.md §八
用法:
  python scripts/governance/check_subsystem_health.py
  python scripts/governance/check_subsystem_health.py --fail-days 180
"""

from __future__ import annotations

import argparse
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

BASE = Path(__file__).resolve().parent.parent.parent

# 子系统目录名 -> 对账源码前缀（任一匹配即纳入该桶）
SUBSYSTEM_CODE_PREFIXES: dict[str, tuple[str, ...]] = {
    "dsl": ("services/workflow_engine.py", "services/workflow_engine_node_handlers.py"),
    "capability_manifest": (
        "data/node_registry.json",
        "docs/workflow_studio/NODE_CONTRACT_AND_711_SSOT.md",
    ),
    "dispatch": (
        "api/dispatch_endpoints.py",
        "models/dispatch_models.py",
        "dispatch/templates/dispatch_console.html",
    ),
    "fanout": ("services/workflow_flatten_fanout.py",),
    "checkpoint": (
        "services/workflow_flatten_execution_impl/",
        "services/workflow_flatten_resume_impl/",
        "data/workflow_storage.py",
    ),
    "awakeable_registry": ("services/review_awakeable_registry.py",),
    "review_bridge": ("services/workflow_review_session_bridge.py",),
    "human_gate": ("api/human_qc_endpoints.py", "human_review/api/review_endpoints.py"),
    "worker": (
        "services/execution_runtime_ssot.py",
        "services/review_decision_wakeup.py",
        "services/execution_queue_bridge.py",
    ),
    "final_qc": ("api/workflow_execution_endpoints.py",),
}

SKETCH_FILES = ("00_component_sketch.md", "10_invariants.md", "20_contracts.md")


def _mtime(p: Path) -> float | None:
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _max_sketch_mtime(sub: str) -> float | None:
    root = BASE / "docs" / "engine" / "subsystems" / sub
    mt: list[float] = []
    for name in SKETCH_FILES:
        t = _mtime(root / name)
        if t is not None:
            mt.append(t)
    return max(mt) if mt else None


def _collect_code_mtimes(prefixes: tuple[str, ...]) -> list[float]:
    out: list[float] = []
    for pref in prefixes:
        path = BASE / pref
        if path.is_file():
            t = _mtime(path)
            if t is not None:
                out.append(t)
        elif path.is_dir():
            for p in path.rglob("*.py"):
                t = _mtime(p)
                if t is not None:
                    out.append(t)
    return out


def _days_ago(ts: float) -> float:
    return (datetime.now(timezone.utc).timestamp() - ts) / 86400.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--warn-days", type=float, default=90.0)
    ap.add_argument("--fail-days", type=float, default=180.0)
    args = ap.parse_args()

    rows: list[tuple[str, float | None, float | None, str]] = []
    worst = 0.0
    failed = False

    for sub, prefs in sorted(SUBSYSTEM_CODE_PREFIXES.items()):
        smax = _max_sketch_mtime(sub)
        code_ts = _collect_code_mtimes(prefs)
        cmax = max(code_ts) if code_ts else None
        if smax is None:
            rows.append((sub, None, cmax, "missing_sketch"))
            failed = True
            continue
        if cmax is None:
            rows.append((sub, smax, None, "no_code_match"))
            continue
        age_s = _days_ago(smax)
        age_c = _days_ago(cmax)
        stale_skew = age_s - age_c
        rows.append((sub, smax, cmax, f"sketch_stale_skew_days={stale_skew:+.1f}"))
        if stale_skew > args.fail_days:
            failed = True
        elif stale_skew > args.warn_days:
            worst = max(worst, stale_skew)

    print("[subsystem_health] 子系统设计文档 vs 源码（sketch_stale_skew_days 正且大=设计显著旧于代码）")
    for sub, smax, cmax, note in rows:
        print(f"  - {sub}: {note}")
    if failed:
        print("\n[subsystem_health] ❌ 存在 missing_sketch 或 sketch 落后于代码超过 fail-days")
        return 1
    if worst > args.warn_days:
        print(f"\n[subsystem_health] ⚠️ 存在超过 warn-days({args.warn_days}) 的设计滞后风险（未 fail）")
    else:
        print("\n[subsystem_health] ✅ 对账完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
