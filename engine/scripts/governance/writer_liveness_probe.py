"""Writer Liveness Probe · ORDER-OBSERVABILITY-WRITER-004

从 kind 静态契约升级到 probe 动态证据的关键一跳：

- Registry 静态回答："该 writer 该被怎么算作 stale"（行为模型）
- Probe   动态回答："该 writer 的 owner 进程此刻活着吗"（运行事实）

两维合并 → stale-但-alive（假沉默 · 降级 info）vs stale-且-dead（真死 · 升级 error）。

ProbeStatus 四态
────────────────
- alive   : process_hints 任一命中系统进程 cmdline · writer 有活 owner
- dead    : process_hints 非空但无命中 · writer owner 进程死了
- unknown : process_hints 非空但 psutil 不可用 · 无法判定
- n/a     : process_hints 为空（event_driven / on_demand / 无 owner 语义）

CLI
───
  python scripts/governance/writer_liveness_probe.py --json
  python scripts/governance/writer_liveness_probe.py --path data/guardian/heartbeat.jsonl

调用方
──────
- scripts/governance/governance_health_check.py::check_log_health
  在 stale 判定后查 probe_status · 用于 severity 联合升级
- api/settings_siqqis_vitals.py::_compute_ultrasound
  消费 probe_status 生成 dead_writers_count / suspect_writers_count

SSOT
────
- data/_governance/WRITER_LIVENESS_REGISTRY_SSOT.md §probe
- docs/sop/SYSTEM_SELF_HEAL_SOP.md §走过记录 G.5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

try:
    import psutil  # type: ignore

    _PSUTIL_OK = True
except Exception:  # pragma: no cover - psutil 缺失时降级 unknown
    _PSUTIL_OK = False

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.writer_liveness import (  # noqa: E402
    WRITER_REGISTRY,
    get_process_hints,
    get_writer_kind,
)

# ProbeStatus 四态 · 统一字符串常量 · 供 alert/vitals 一致消费
PROBE_ALIVE = "alive"
PROBE_DEAD = "dead"
PROBE_UNKNOWN = "unknown"
PROBE_NA = "n/a"

VALID_PROBE_STATUSES = frozenset({PROBE_ALIVE, PROBE_DEAD, PROBE_UNKNOWN, PROBE_NA})

# psutil.process_iter 扫全系统约 1-2s · 短 TTL 避免连续调用浪费
_CACHE_TTL_SECONDS = 30.0
_cache: Dict[str, Any] = {"at": 0.0, "cmdlines": []}


def _collect_cmdlines(use_cache: bool = True) -> List[str]:
    """采集系统所有进程的 cmdline 字符串列表（按空格拼接一行）。

    失败进程静默跳过（NoSuchProcess / AccessDenied 常见）。
    psutil 不可用时返回空列表 · 上游按 unknown 处理。
    """
    if not _PSUTIL_OK:
        return []
    now = time.time()
    if use_cache and now - _cache["at"] < _CACHE_TTL_SECONDS and _cache["cmdlines"]:
        return list(_cache["cmdlines"])

    cmdlines: List[str] = []
    for proc in psutil.process_iter(["cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
            joined = " ".join(str(c) for c in cmdline)
            if joined:
                cmdlines.append(joined)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    _cache["at"] = now
    _cache["cmdlines"] = cmdlines
    return cmdlines


def probe_writer(rel_path: str, use_cache: bool = True) -> Dict[str, Any]:
    """探活单条 writer。

    返回 dict:
        rel_path     : 相对路径
        writer_kind  : kind.value 或 None
        probe_status : alive | dead | unknown | n/a
        matched_hint : 命中的 process_hints 子串（仅 alive）
        hints_tried  : 尝试的 hints（仅 dead，便于诊断）
        reason       : 辅助字段（如 psutil_unavailable）
    """
    kind = get_writer_kind(rel_path)
    hints = get_process_hints(rel_path)
    kind_str = kind.value if kind else None
    base: Dict[str, Any] = {"rel_path": rel_path, "writer_kind": kind_str}

    if not hints:
        # event_driven / on_demand / 未声明 owner · probe 没意义
        return {**base, "probe_status": PROBE_NA}

    if not _PSUTIL_OK:
        return {
            **base,
            "probe_status": PROBE_UNKNOWN,
            "reason": "psutil_unavailable",
        }

    cmdlines = _collect_cmdlines(use_cache=use_cache)
    for cmdline in cmdlines:
        for hint in hints:
            if hint and hint in cmdline:
                return {
                    **base,
                    "probe_status": PROBE_ALIVE,
                    "matched_hint": hint,
                }

    return {
        **base,
        "probe_status": PROBE_DEAD,
        "hints_tried": list(hints),
    }


def probe_all_writers(use_cache: bool = True) -> Dict[str, Any]:
    """扫全 Registry · 返回 {psutil_available, total_registered, status_counts, results[]}。"""
    results: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {
        PROBE_ALIVE: 0,
        PROBE_DEAD: 0,
        PROBE_UNKNOWN: 0,
        PROBE_NA: 0,
    }
    for rel_path in WRITER_REGISTRY.keys():
        r = probe_writer(rel_path, use_cache=use_cache)
        results.append(r)
        status = r.get("probe_status", PROBE_UNKNOWN)
        counts[status] = counts.get(status, 0) + 1
    return {
        "psutil_available": _PSUTIL_OK,
        "total_registered": len(WRITER_REGISTRY),
        "status_counts": counts,
        "results": results,
    }


def _print_human(report: Dict[str, Any]) -> None:
    """人类可读摘要（非 --json 模式）。"""
    if "results" in report:
        print(
            f"psutil={report['psutil_available']} · "
            f"total={report['total_registered']} · counts={report['status_counts']}"
        )
        for r in report["results"]:
            status = r.get("probe_status", "?")
            kind = r.get("writer_kind") or "-"
            print(f"  [{status:>7}] kind={kind:<13} path={r['rel_path']}")
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))


def main() -> int:
    p = argparse.ArgumentParser(description="ORDER-004 · Writer Liveness Probe · 主动探活 WRITER_REGISTRY")
    p.add_argument("--json", action="store_true", help="输出 JSON（供下游消费）")
    p.add_argument("--no-cache", action="store_true", help="跳过 TTL 缓存 · 强制实测")
    p.add_argument("--path", help="只探单条 rel_path（相对仓库根）")
    args = p.parse_args()

    if args.path:
        report: Dict[str, Any] = probe_writer(args.path, use_cache=not args.no_cache)
    else:
        report = probe_all_writers(use_cache=not args.no_cache)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_human(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "PROBE_ALIVE",
    "PROBE_DEAD",
    "PROBE_UNKNOWN",
    "PROBE_NA",
    "VALID_PROBE_STATUSES",
    "probe_writer",
    "probe_all_writers",
]


# ═════════════════════════════════════════════════════════════
# SIQQIS_CORE Capability Manifest · 星图投影锚点（ORDER-004 本域图谱）
# ─────────────────────────────────────────────────────────────
# 本脚本是 writer-liveness 双维度系统的"动态证据"层：
# 回答"该 writer 的 owner 进程此刻活着吗"（运行事实）。
# 上游消费 utils/writer_liveness.py::WRITER_REGISTRY + psutil；
# 下游被 governance_health_check（severity 联合升级）与
# settings_siqqis_vitals（ultrasound dead_writers_count）
# 共同消费；投影到硅炁 writer_liveness_monitor 面板。
# ═════════════════════════════════════════════════════════════
__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "governance_writer_liveness_probe",
            "type": "script",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/governance/writer_liveness_probe.py",
            },
            "upstream": [
                "utils/writer_liveness.py",
                "psutil",
            ],
            "downstream": [
                "scripts/governance/governance_health_check.py",
                "api/settings_siqqis_vitals.py",
            ],
            "observability_surface": {
                "siqqis_panel": "writer_liveness_monitor",
                "api_endpoint": None,
                "rationale_if_none": None,
            },
            "upstream_doc": "docs/platform/SIQQIS_SELF_STARMAP.md",
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g5",
            "adr_trace": "ORDER-OBSERVABILITY-WRITER-004",
            "notes": "动态证据层 · probe_status 四态 (alive/dead/unknown/n-a) · cmdline 子串匹配 process_hints · cache 30s TTL",
        }
    ],
}
