"""攻性防壁 · attack_log 抽检与误报标记建议

用法:
  python scripts/firewall/attack_log_review.py --tail 50
  python scripts/firewall/attack_log_review.py --tail 100 --verdict alert
  python scripts/firewall/attack_log_review.py --json-summary
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _attack_log_path() -> Path:
    """审计路径：env 覆盖优先（对齐 sanitizer 设计 · 测试沙箱纪律）。"""
    env = os.environ.get("SIQQIS_FIREWALL_ATTACK_LOG", "").strip()
    return Path(env) if env else (ROOT / "data" / "firewall" / "attack_log.jsonl")


def _load_entries() -> list[dict[str, Any]]:
    path = _attack_log_path()
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _is_banner_served(e: dict[str, Any]) -> bool:
    return e.get("type") == "banner_served"


def _has_known_event(e: dict[str, Any]) -> bool:
    """事件行（eggshell_blocked / indirect_injection_detected 等）——与 detector 判决行分流。

    ADR-0396 复查轮：旧口径把事件行混入 detector 统计（verdict 落 "?"），
    污染 detector_entries_in_window 与 verdict_counts 语义（eggshell 管与注入检测行均受害）。
    """
    if _is_banner_served(e):
        return False
    return bool(e.get("event_type") or e.get("type"))


def _maybe_historical_fp(e: dict[str, Any]) -> bool:
    """启发式：白名单加固后仍可能把 execution_record 判 suspicious 的老记录。"""
    if e.get("scan_type", "").startswith("offensive_firewall_detector"):
        sigs = e.get("signals") or []
        for s in sigs:
            if s.get("signal") == "lineage_type_entropy" and s.get("suspicious"):
                dom = str(s.get("dominant_type") or "")
                thr = float(s.get("threshold_used") or 0)
                if dom == "execution_record" and thr < 0.95:
                    return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="attack_log review")
    ap.add_argument("--tail", type=int, default=50)
    ap.add_argument("--verdict", default=None, help="filter scan verdict")
    ap.add_argument("--json-summary", action="store_true")
    args = ap.parse_args()

    entries = _load_entries()
    entries.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
    pick = entries[: max(1, args.tail)]

    banner_only = [e for e in pick if _is_banner_served(e)]
    event_rows = [e for e in pick if _has_known_event(e)]
    detector_rows = [e for e in pick if not _is_banner_served(e) and not _has_known_event(e)]

    if args.verdict:
        detector_rows = [e for e in detector_rows if str(e.get("verdict")) == args.verdict]

    verdict_c = Counter(str(e.get("verdict") or "?") for e in detector_rows)
    event_c = Counter(str(e.get("event_type") or e.get("type") or "?") for e in event_rows)
    stale_c = sum(1 for e in detector_rows if _maybe_historical_fp(e))

    summary: dict[str, Any] = {
        "tail": args.tail,
        "detector_entries_in_window": len(detector_rows),
        "banner_served_in_window": len(banner_only),
        "event_entries_in_window": len(event_rows),
        "event_type_counts": dict(event_c),
        "verdict_counts": dict(verdict_c),
        "historical_false_positive_hint_count": stale_c,
    }

    if args.json_summary:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print("attack_log review")
    print("=" * 48)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for e in detector_rows[:15]:
        print(
            "-",
            e.get("ts"),
            e.get("verdict"),
            e.get("scan_type") or e.get("type"),
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
