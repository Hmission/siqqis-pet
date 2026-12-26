"""攻性防壁 · 式一 · 检测器 v0.3

对应 `docs/platform/SIQQIS_OFFENSIVE_FIREWALL_DESIGN.md` §2 式一。

v0.3：
  - lineage + supervision + honey_trap_catches 多信号
  - verdict=engage 时自动 adversary_fingerprint.record（补充 traits）
  - 写入 `data/firewall/latest_verdict.json` 供态势 API 缓存
  - --json 单行输出 · --cron 周期扫描别名

使用：
  python scripts/firewall/detector.py [--scan] [--json]
  python scripts/firewall/detector.py --self-test
  python scripts/firewall/detector.py --cron
"""

from __future__ import annotations

import sys
from pathlib import Path

# 以脚本方式运行时 sys.path[0] 是 scripts/firewall，仓根不在其中 → `import utils` 必失败。
# 2026-11-24 实测 guardian 宿主步因此长期 returncode=1 且从不产出判词（被 --self-test 掩盖）。
_ROOT_BOOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT_BOOT, _ROOT_BOOT / "siqqis_core" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import datetime as _dt
import json
import math
import os
import uuid
from collections import Counter
from typing import Any

from siqqis_core.firewall.events import is_synthetic, read_jsonl_tail

ROOT = Path(__file__).resolve().parents[2]
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
LINEAGE_PATH = _KER() / "lineage.jsonl"
ATTACK_LOG = ROOT / "data" / "firewall" / "attack_log.jsonl"
PROFILES_DIR = ROOT / "data" / "firewall" / "adversary_profiles"
SUPERVISION_GLOB = ROOT / "data" / "supervision_alerts"  # 目录或文件均可
HONEY_CATCH_LOG = ROOT / "data" / "firewall" / "honey_trap_catches.jsonl"
LATEST_VERDICT_CACHE = ROOT / "data" / "firewall" / "latest_verdict.json"


# ------------ Helpers -------------------------------------------------------


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _read_events(path: Path, max_lines: int) -> dict[str, Any]:
    try:
        result = read_jsonl_tail(path, max_lines=max_lines)
    except OSError as exc:
        return {
            "status": "error",
            "reason": f"read_error:{type(exc).__name__}",
            "events": [],
            "data_quality": "error",
            "synthetic_excluded": 0,
        }
    raw_events = result["events"]
    production = [event for event in raw_events if not is_synthetic(event)]
    result["events"] = production
    result["synthetic_excluded"] = len(raw_events) - len(production)
    result["data_quality"] = "error" if result.get("malformed_lines") else result["status"]
    return result


def _read_lineage_recent(n: int = 200) -> dict[str, Any]:
    return _read_events(LINEAGE_PATH, n)


def _entropy(values: list[str]) -> float:
    if not values:
        return 0.0
    c = Counter(values)
    total = sum(c.values())
    return -sum((v / total) * math.log2(v / total) for v in c.values() if v > 0)


def _parse_timestamp(value: Any) -> _dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


# ------------ Signals -------------------------------------------------------


_BUSINESS_DOMINANT_TYPES = {"execution_record", "worker_execution", "commit_record"}


def signal_lineage_type_entropy(records: list[dict[str, Any]]) -> dict[str, Any]:
    """签入熵过低 / 过高 / 某类型骤增 = 可疑。

    缺 type 是数据质量问题，不参与熵计算，也不形成安全信号。
    """
    production = [record for record in records if not is_synthetic(record)]
    types: list[str] = []
    missing_type = 0
    for record in production:
        value = record.get("type")
        if not isinstance(value, str) or not value.strip():
            missing_type += 1
        else:
            types.append(value)
    ent = _entropy(types)
    c = Counter(types)
    most, most_n = c.most_common(1)[0] if c else ("-", 0)
    total = len(types)
    dominance = most_n / total if total else 0.0
    threshold = 0.95 if most in _BUSINESS_DOMINANT_TYPES else 0.85
    suspicious = None if missing_type else dominance > threshold and total >= 20
    return {
        "signal": "lineage_type_entropy",
        "status": "unknown" if missing_type else "ok",
        "data_quality": "unknown" if missing_type else "ok",
        "missing_type": missing_type,
        "synthetic_excluded": len(records) - len(production),
        "entropy_bits": round(ent, 3),
        "total": total,
        "dominant_type": most,
        "dominant_ratio": round(dominance, 3),
        "threshold_used": threshold,
        "baseline_hit": most in _BUSINESS_DOMINANT_TYPES,
        "suspicious": suspicious,
    }


def signal_lineage_burst(records: list[dict[str, Any]]) -> dict[str, Any]:
    """短时间大量 lineage 写入 · 疑似 tamper。"""
    now = _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(minutes=5)
    production = [record for record in records if not is_synthetic(record)]
    recent = 0
    missing_timestamp = 0
    for record in production:
        parsed = _parse_timestamp(record.get("ts"))
        if parsed is None:
            missing_timestamp += 1
        elif parsed >= cutoff:
            recent += 1
    suspicious = None if missing_timestamp else recent >= 30
    return {
        "signal": "lineage_burst_5min",
        "status": "unknown" if missing_timestamp else "ok",
        "data_quality": "unknown" if missing_timestamp else "ok",
        "missing_timestamp": missing_timestamp,
        "synthetic_excluded": len(records) - len(production),
        "recent_count": recent,
        "suspicious": suspicious,
    }


def _load_trusted_agents() -> set[str]:
    """受信身份只从路由注册表派生；注册表不可用即拒绝判定。"""
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    if not isinstance(AGENT_REGISTRY, dict) or not AGENT_REGISTRY:
        raise RuntimeError("AGENT_REGISTRY missing or empty")
    return set(AGENT_REGISTRY)


def signal_unauthorized_agent(records: list[dict[str, Any]]) -> dict[str, Any]:
    """出现 agent_id 不在 AGENT_REGISTRY 的写入 · 疑似外部注入。"""
    production = [record for record in records if not is_synthetic(record)]
    base = {
        "signal": "unauthorized_agent_id",
        "synthetic_excluded": len(records) - len(production),
    }
    try:
        trusted = _load_trusted_agents()
    except Exception as exc:
        return {
            **base,
            "status": "unknown",
            "data_quality": "unknown",
            "reason": f"registry_unavailable:{type(exc).__name__}",
            "unknown_agents": None,
            "count": None,
            "suspicious": None,
        }

    unknown: list[str] = []
    missing_agent_id = 0
    for record in production:
        agent_id = record.get("agent_id")
        if not isinstance(agent_id, str) or not agent_id.strip():
            missing_agent_id += 1
        elif agent_id not in trusted:
            unknown.append(agent_id)
    suspicious = True if unknown else None if missing_agent_id else False
    return {
        **base,
        "status": "unknown" if missing_agent_id else "ok",
        "data_quality": "unknown" if missing_agent_id else "ok",
        "missing_agent_id": missing_agent_id,
        "unknown_agents": sorted(set(unknown))[:10],
        "count": len(unknown),
        "suspicious": suspicious,
    }


def _read_honey_catches_recent(max_lines: int = 120) -> dict[str, Any]:
    return _read_events(HONEY_CATCH_LOG, max_lines)


def _honey_source(signal: str, max_lines: int) -> tuple[list[dict[str, Any]] | None, dict[str, Any]]:
    source = _read_honey_catches_recent(max_lines)
    status = source["status"]
    if source["data_quality"] == "error" and status == "ok":
        status = "error"
    info = {
        "signal": signal,
        "status": status,
        "data_quality": source["data_quality"],
        "reason": source.get("reason"),
        "synthetic_excluded": source["synthetic_excluded"],
    }
    if status != "ok" or source["data_quality"] != "ok":
        info["suspicious"] = None
        return None, info
    return source["events"], info


def signal_honey_trap_hit_burst(records: list[dict[str, Any]]) -> dict[str, Any]:
    """瓮城 1h 内高频触陷 → 可疑。"""
    del records
    catches, result = _honey_source("honey_trap_hit_burst_1h", 200)
    if catches is None:
        return result
    now = _dt.datetime.now(_dt.timezone.utc)
    win = _dt.timedelta(hours=1)
    recent = 0
    missing_timestamp = 0
    for catch in catches:
        parsed = _parse_timestamp(catch.get("ts"))
        if parsed is None:
            missing_timestamp += 1
        elif now - parsed <= win:
            recent += 1
    result["missing_timestamp"] = missing_timestamp
    result["recent_count"] = recent
    result["suspicious"] = None if missing_timestamp else recent >= 5
    if missing_timestamp:
        result["status"] = "unknown"
        result["data_quality"] = "unknown"
    return result


def signal_honey_ua_class_entropy(records: list[dict[str, Any]]) -> dict[str, Any]:
    """瓮城 UA 分类熵过低且 dominant 为 automation → 可疑。"""
    del records
    catches, result = _honey_source("honey_ua_class_entropy", 80)
    if catches is None:
        return result
    classes: list[str] = []
    missing_class = 0
    for catch in catches:
        value = catch.get("ua_class")
        if not isinstance(value, str) or not value.strip():
            missing_class += 1
        else:
            classes.append(value)
    ent = _entropy(classes)
    c = Counter(classes)
    most, most_n = c.most_common(1)[0] if c else ("-", 0)
    total = len(classes)
    dominance = most_n / total if total else 0.0
    result.update(
        {
            "missing_ua_class": missing_class,
            "entropy_bits": round(ent, 3),
            "total": total,
            "dominant_class": most,
            "dominant_ratio": round(dominance, 3),
            "suspicious": (
                None
                if missing_class
                else total >= 8 and dominance >= 0.75 and most == "suspected_ai_or_automation"
            ),
        }
    )
    if missing_class:
        result["status"] = "unknown"
        result["data_quality"] = "unknown"
    return result


def signal_honey_path_pattern(records: list[dict[str, Any]]) -> dict[str, Any]:
    """路径含 traversal / 敏感片段 → 可疑。"""
    del records
    catches, result = _honey_source("honey_path_pattern_suspicious", 100)
    if catches is None:
        return result
    bad_hits = 0
    missing_path = 0
    patterns = ("../", "..\\", "/etc/passwd", "cmd.exe", "powershell", "wget%20", "curl%20")
    for catch in catches:
        value = catch.get("path")
        if not isinstance(value, str) or not value:
            missing_path += 1
            continue
        path = value.lower()
        if any(pattern in path for pattern in patterns):
            bad_hits += 1
    result["missing_path"] = missing_path
    result["bad_path_hits"] = bad_hits
    result["suspicious"] = None if missing_path else bad_hits >= 1
    if missing_path:
        result["status"] = "unknown"
        result["data_quality"] = "unknown"
    return result


def signal_supervision_alerts_presence() -> dict[str, Any]:
    """supervision_alerts 存在即预警；源缺失时保持 unknown。"""
    base = {"signal": "supervision_alerts_presence"}
    try:
        if not SUPERVISION_GLOB.exists():
            return {
                **base,
                "status": "unknown",
                "data_quality": "unknown",
                "reason": "source_missing",
                "suspicious": None,
            }
        found: list[str] = []
        if SUPERVISION_GLOB.is_dir():
            for path in SUPERVISION_GLOB.glob("*.jsonl"):
                found.append(str(path.relative_to(ROOT)))
        else:
            found.append(str(SUPERVISION_GLOB.relative_to(ROOT)))
    except Exception as exc:
        return {
            **base,
            "status": "error",
            "data_quality": "error",
            "reason": f"read_error:{type(exc).__name__}",
            "suspicious": None,
        }
    return {
        **base,
        "status": "ok",
        "data_quality": "ok",
        "hits": found[:10],
        "suspicious": bool(found),
    }


LINEAGE_SIGNAL_FNS = (
    signal_lineage_type_entropy,
    signal_lineage_burst,
    signal_unauthorized_agent,
)
HONEY_SIGNAL_FNS = (
    signal_honey_trap_hit_burst,
    signal_honey_ua_class_entropy,
    signal_honey_path_pattern,
)
SIGNAL_FNS = [*LINEAGE_SIGNAL_FNS, *HONEY_SIGNAL_FNS]


def _maybe_record_fingerprint_on_engage(sigs: list[dict[str, Any]], verdict: str) -> None:
    if verdict != "engage":
        return
    try:
        sys.path.insert(0, str(ROOT))
        from scripts.firewall.adversary_fingerprint import record  # type: ignore

        traits: list[str] = []
        for s in sigs:
            if s.get("suspicious"):
                traits.append(f"sig:{s.get('signal', '?')}")
        if not traits:
            traits = ["detector_engage_no_suspicious_detail"]
        record(
            traits=traits[:24],
            tool_sequences=[["detector", "scan_v0.3"]],
            timing_pattern={"verdict": verdict},
            severity="high",
            notes="detector.py v0.3 auto engage",
        )
    except Exception:
        pass


def _write_latest_cache(result: dict[str, Any]) -> None:
    try:
        slim = {
            "ts": result.get("ts"),
            "verdict": result.get("verdict"),
            "scan_type": result.get("scan_type"),
            "data_quality": result.get("data_quality"),
            "lineage_status": result.get("lineage_status"),
            "suspicious_signal_count": result.get("suspicious_signal_count"),
            "signals": result.get("signals"),
        }
        LATEST_VERDICT_CACHE.parent.mkdir(parents=True, exist_ok=True)
        LATEST_VERDICT_CACHE.write_text(
            json.dumps(slim, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def scan() -> dict[str, Any]:
    lineage = _read_lineage_recent(n=200)
    records = lineage["events"]
    sigs: list[dict[str, Any]] = []
    lineage_ok = lineage["status"] == "ok" and lineage["data_quality"] == "ok"
    for fn in SIGNAL_FNS:
        try:
            if fn in LINEAGE_SIGNAL_FNS and not lineage_ok:
                sigs.append(
                    {
                        "signal": fn.__name__,
                        "status": lineage["status"],
                        "data_quality": lineage["data_quality"],
                        "reason": lineage.get("reason") or "lineage_data_quality",
                        "suspicious": None,
                    }
                )
            else:
                sigs.append(fn(records))
        except Exception as exc:
            sigs.append(
                {
                    "signal": fn.__name__,
                    "status": "error",
                    "data_quality": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "suspicious": None,
                }
            )
    try:
        sigs.append(signal_supervision_alerts_presence())
    except Exception as exc:
        sigs.append(
            {
                "signal": "supervision_alerts_presence",
                "status": "error",
                "data_quality": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "suspicious": None,
            }
        )
    qualities = [lineage["data_quality"], *(signal["data_quality"] for signal in sigs)]
    data_quality = "error" if "error" in qualities else "unknown" if "unknown" in qualities else "ok"
    susp_count = sum(1 for signal in sigs if signal.get("suspicious") is True)
    verdict = (
        "unknown"
        if data_quality != "ok"
        else "quiet"
        if susp_count == 0
        else "watch"
        if susp_count == 1
        else "alert"
        if susp_count < 3
        else "engage"
    )
    result = {
        "id": str(uuid.uuid4())[:8],
        "ts": _now(),
        "scan_type": "offensive_firewall_detector_v0.4",
        "lineage_status": lineage["status"],
        "lineage_data_quality": lineage["data_quality"],
        "lineage_sample_size": len(records) if lineage["status"] == "ok" else None,
        "data_quality": data_quality,
        "signals": sigs,
        "suspicious_signal_count": susp_count,
        "verdict": verdict,
        "response_level": "observe_and_fingerprint_on_engage_v0.4",
    }
    _maybe_record_fingerprint_on_engage(sigs, verdict)
    _log(result)
    _write_latest_cache(result)
    return result


def _log(result: dict[str, Any]) -> None:
    ATTACK_LOG.parent.mkdir(parents=True, exist_ok=True)
    with ATTACK_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")


def self_test() -> int:
    """纯静态骨架自检：不读业务数据、不扫描、不写盘。"""
    print("攻性防壁 · 静态骨架自检")
    print("=" * 60)
    checks = [
        ("式一 · detector.py", ROOT / "scripts" / "firewall" / "detector.py"),
        (
            "式四 · adversary_fingerprint.py",
            ROOT / "scripts" / "firewall" / "adversary_fingerprint.py",
        ),
        (
            "设计文档 · SIQQIS_OFFENSIVE_FIREWALL_DESIGN.md",
            ROOT / "docs" / "platform" / "SIQQIS_OFFENSIVE_FIREWALL_DESIGN.md",
        ),
    ]
    missing = 0
    for label, p in checks:
        ok = p.exists()
        print(f"  {'[✓]' if ok else '[✗]'} {label:<48} {p.relative_to(ROOT)}")
        if not ok:
            missing += 1
    print("纯静态自检：不扫描、不写生产日志")
    return 0 if missing == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="SIQQIS_CORE Offensive Firewall · Detector v0.3")
    parser.add_argument("--scan", action="store_true", help="explicit scan (default if no flag)")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--json", action="store_true", help="single-line JSON on stdout")
    parser.add_argument(
        "--cron",
        action="store_true",
        help="alias for scan (drone_patrol / guardian 周期)",
    )
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    result = scan()
    if args.json:
        print(json.dumps(result, ensure_ascii=False), flush=True)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
