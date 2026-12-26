"""PATROL-23：CIP 锁健康度巡检。

背景
----
W2-6 把 ``chain_continuity.cross_file_interleave`` 告警根因定位到
``scripts/agent/chain_logger.py`` 的 ``_cip_write_lock`` 在高并发下回退到
``cip_lock_degraded=True`` 路径（写入时未持锁，prev_hash 失配）。
W3-1 把锁原语升级为 OS 级 advisory lock（Windows ``msvcrt.locking`` /
POSIX ``fcntl.flock``），进程异常退出时 OS 自动释放，预期 ``cip_lock_degraded``
命中率应降到近零。

本脚本扫描 ``data/chain_logs/*.jsonl``，统计近 24h / 7d / all 三个窗口内
带 ``extra.cip_lock_degraded=True`` 的条目数与占比，产出
``data/governance/cip_lock_health.json``，并在 24h 占比超阈值时写 agent_inbox
告警，用于驱动下一波锁硬化/架构决策。

写入策略
--------
- 所有写出均走 ``utils.storage_roots.get_data_root``，避免 NAS 根切换漂移。
- 告警阈值：24h 降级条数 >= ``alert_threshold_24h``（默认 10）**或** 24h 占比
  >= ``alert_ratio_24h``（默认 0.5%），就按日去重写 ``agent_inbox``
  （priority=normal，source=``patrol_cip_lock_health``）。

非目标
------
- 不修复，只统计。实际修复已在 W3-1 完成（OS advisory lock），本巡检只是留一条
  可观测的「健康度」刻度线，用于评估后续劣化。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix

try:
    from utils.storage_roots import get_data_root  # type: ignore

    _DATA_ROOT = get_data_root()
except Exception:
    _DATA_ROOT = BASE_DIR / "data"

CHAIN_LOG_DIR = _DATA_ROOT / "chain_logs"
OUTPUT_PATH = _DATA_ROOT / "governance" / "cip_lock_health.json"
ALERT_PATH = _DATA_ROOT / "agent_inbox" / "pending"


def _parse_ts(raw: str) -> Optional[datetime]:
    if not raw:
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _iter_chain_entries(chain_dir: Path) -> List[Tuple[datetime, Dict, Path]]:
    entries: List[Tuple[datetime, Dict, Path]] = []
    if not chain_dir.exists():
        return entries
    for jsonl in sorted(chain_dir.glob("*.jsonl")):
        try:
            with jsonl.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ts = _parse_ts(obj.get("ts", ""))
                    if ts is None:
                        continue
                    entries.append((ts, obj, jsonl))
        except OSError:
            continue
    return entries


def aggregate(
    entries: List[Tuple[datetime, Dict, Path]],
    now: Optional[datetime] = None,
) -> Dict:
    now = now or datetime.now(timezone.utc)
    cutoff_24h = now - timedelta(hours=24)
    cutoff_7d = now - timedelta(days=7)

    total_24h = total_7d = total_all = 0
    degraded_24h = degraded_7d = degraded_all = 0
    agents_24h: Dict[str, int] = {}
    samples: List[Dict] = []

    for ts, obj, path in entries:
        total_all += 1
        in_24h = ts >= cutoff_24h
        in_7d = ts >= cutoff_7d
        if in_24h:
            total_24h += 1
        if in_7d:
            total_7d += 1
        extra = obj.get("extra") or {}
        degraded = isinstance(extra, dict) and bool(extra.get("cip_lock_degraded"))
        if not degraded:
            continue
        degraded_all += 1
        if in_7d:
            degraded_7d += 1
        if in_24h:
            degraded_24h += 1
            agent = obj.get("agent_id") or obj.get("agent_name") or "unknown"
            agents_24h[agent] = agents_24h.get(agent, 0) + 1
        if len(samples) < 20:
            samples.append(
                {
                    "ts": obj.get("ts"),
                    "trace_id": obj.get("trace_id"),
                    "agent_id": obj.get("agent_id"),
                    "file": path.name,
                }
            )

    def _ratio(deg: int, tot: int) -> float:
        return round(deg / tot, 6) if tot else 0.0

    return {
        "generated_at": now.isoformat(),
        "windows": {
            "24h": {
                "total": total_24h,
                "degraded": degraded_24h,
                "ratio": _ratio(degraded_24h, total_24h),
                "top_agents": sorted(agents_24h.items(), key=lambda kv: -kv[1])[:10],
            },
            "7d": {
                "total": total_7d,
                "degraded": degraded_7d,
                "ratio": _ratio(degraded_7d, total_7d),
            },
            "all": {
                "total": total_all,
                "degraded": degraded_all,
                "ratio": _ratio(degraded_all, total_all),
            },
        },
        "samples": samples,
    }


def decide_status(report: Dict, threshold_24h: int, ratio_24h: float) -> Tuple[str, List[str]]:
    w24 = report["windows"]["24h"]
    reasons: List[str] = []
    if w24["degraded"] >= threshold_24h:
        reasons.append(f"degraded_24h={w24['degraded']} >= {threshold_24h}")
    if w24["ratio"] >= ratio_24h:
        reasons.append(f"ratio_24h={w24['ratio']} >= {ratio_24h}")
    return ("needs_attention" if reasons else "healthy", reasons)


def _write_alert(report: Dict, reasons: List[str]) -> Optional[Path]:
    ALERT_PATH.mkdir(parents=True, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    path = ALERT_PATH / f"patrol_cip_lock_health_{day}.json"
    if path.exists():
        return None
    payload = {
        "source": "patrol_cip_lock_health",
        "priority": "normal",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "subject": "CIP 锁降级写入 24h 异常偏高",
        "reasons": reasons,
        "windows": report["windows"],
        "samples": report["samples"][:5],
        "next_actions": [
            "查 chain_logger._cip_write_lock 是否仍走 OS advisory 锁",
            "若 Windows msvcrt/POSIX fcntl 异常，走 _legacy_exclusive_acquire 回退路径",
            "若 degraded 继续上升，开启 W4 锁架构决策（WAL / 双缓冲）",
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run(
    threshold_24h: int = 10,
    ratio_24h: float = 0.005,
    write_alert: bool = True,
    chain_dir: Optional[Path] = None,
    output_path: Optional[Path] = None,
) -> Dict:
    chain_dir = chain_dir or CHAIN_LOG_DIR
    output_path = output_path or OUTPUT_PATH

    entries = _iter_chain_entries(chain_dir)
    report = aggregate(entries)
    status, reasons = decide_status(report, threshold_24h, ratio_24h)
    report["status"] = status
    report["reasons"] = reasons
    report["thresholds"] = {"degraded_24h_ge": threshold_24h, "ratio_24h_ge": ratio_24h}

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if write_alert and status == "needs_attention":
        _write_alert(report, reasons)

    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="PATROL-23: CIP 锁健康度巡检")
    parser.add_argument("--threshold-24h", type=int, default=10)
    parser.add_argument("--ratio-24h", type=float, default=0.005)
    parser.add_argument("--no-alert", action="store_true")
    parser.add_argument("--json", action="store_true", help="stdout 打印报告 JSON")
    args = parser.parse_args(argv)

    report = run(
        threshold_24h=args.threshold_24h,
        ratio_24h=args.ratio_24h,
        write_alert=not args.no_alert,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        w = report["windows"]["24h"]
        print(
            f"[PATROL-23] status={report['status']} 24h: {w['degraded']}/{w['total']} "
            f"(ratio={w['ratio']}) → {OUTPUT_PATH}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
