# -*- coding: utf-8 -*-
"""攻性防壁 · G11 骨架 · ML 训练样本采集器（v0.7）
===============================================================

目标：为未来 `immune_learner` 的 ML 升级预先积累三个月的结构化样本。
**不做任何决策 · 不发动任何动作**。只把当天的可读数据冻结成 jsonl。

每次运行输出一行到 `data/firewall/ml_samples/YYYY-MM.jsonl`：

  {
    "ts": ISO8601,
    "window_hours": 24,
    "signals": { ... immune_learner._derive_signals 全量 ... },
    "feedback_stats": { ... 反馈分组 ... },
    "capability_coverage_snapshot": { ... 八域覆盖 ... },
    "suggestions_latest_count": N,
    "source_status": { ... 各源数据质量 ... },
    "notes": "auto-archive by guardian or CLI"
  }

为什么不写到数据库：保持 jsonl 可人类可视、零外部依赖、可 git-ignore。
未来 ML pipeline 读 3 个月后开始训练 · 见 `SIQQIS_OFFENSIVE_FIREWALL_CAPABILITY_AUDIT_V5.md` §G11。

CLI：
  python scripts/firewall/immune_sample_collector.py --once
  python scripts/firewall/immune_sample_collector.py --dry-run

Guardian：`_step_firewall_immune_sample_archive`（默认每日 1 条 · 见 SOP §X）
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

SAMPLES_DIR = _ROOT / "data" / "firewall" / "ml_samples"


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _collect_sample() -> dict[str, Any]:
    from siqqis_core.api.firewall_router import build_situation
    from siqqis_core.firewall.events import read_jsonl_tail
    from scripts.firewall import immune_learner as il

    situation = build_situation(_ROOT)
    drills_read = il.read_drills_recent(_ROOT, 5)
    history_read = read_jsonl_tail(_ROOT / "data" / "firewall" / "stage_coverage_history.jsonl", max_lines=30)
    signals, _, _, _ = il._derive_signals(situation, drills_read, history_read)
    feedback_stats = il._read_feedback_stats()
    latest_path = _ROOT / "data" / "firewall" / "immune_suggestions" / "latest.json"
    try:
        latest = json.loads(latest_path.read_text(encoding="utf-8-sig"))
        latest_status = "ok" if isinstance(latest, dict) else "error"
    except FileNotFoundError:
        latest = {}
        latest_status = "unknown"
    except (OSError, ValueError):
        latest = {}
        latest_status = "error"
    source_status = {
        "arsenal": signals["coverage_data_quality"],
        "attack_log": signals["attack_log_data_quality"],
        "drills": drills_read["status"],
        "history": history_read["status"],
        "immune_latest": latest_status,
    }
    coverage = situation.get("capabilities") or {}
    return {
        "ts": _now_iso(),
        "window_hours": 24,
        "signals": signals,
        "feedback_stats": feedback_stats,
        "capability_coverage_snapshot": {
            "total_on": sum(1 for item in coverage.values() if item.get("effective_enabled") is True),
            "total_weapons": len(coverage),
            "per_capability_on": {
                name: 1 if item.get("effective_enabled") is True else 0 for name, item in coverage.items()
            },
        },
        "drills_recent_count": len(drills_read["drills"]) if drills_read["status"] == "ok" else None,
        "attack_log_in_window": (
            situation["stranger_attempts"]["honey_triggered_24h"]
            if situation["stranger_attempts"]["data_quality"] == "ok"
            else None
        ),
        "history_points": len(history_read["events"]) if history_read["status"] == "ok" else None,
        "suggestions_latest_count": latest.get("count") if latest_status == "ok" else None,
        "source_status": source_status,
        "notes": "auto-archive",
    }


def _write(sample: dict[str, Any]) -> Path:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    month = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m")
    p = SAMPLES_DIR / f"{month}.jsonl"
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(sample, ensure_ascii=False) + "\n")
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    sample = _collect_sample()
    if args.dry_run:
        if args.json:
            print(json.dumps(sample, ensure_ascii=False, indent=2))
        else:
            print(f"[immune_sample] dry-run · signals.keys={list(sample['signals'].keys())[:5]}")
        return 0
    p = _write(sample)
    if args.json:
        print(json.dumps(sample, ensure_ascii=False, indent=2))
    else:
        print(f"[immune_sample] archived → {p.relative_to(_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
