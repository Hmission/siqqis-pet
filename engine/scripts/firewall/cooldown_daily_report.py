"""攻性防壁 · v1.0 · G22 · 免疫冷冻日报

职责：
  扫 `immune_suggestions/latest.json` 和 `immune_feedback.jsonl` 并集 · 对每对 (weapon, action)
  调用 `immune_learner._derive_cooldown()` · 聚合当前冷冻全景并落日报。

输出：
  data/firewall/cooldown_daily/YYYY-MM-DD.json
    {
      "date": "2026-04-22",
      "generated_at": "...",
      "total_pairs": 3,
      "frozen_count": 1,
      "thawing_count": 1,
      "cold_count": 1,
      "frozen": [{weapon, action, frozen_until, remaining_sec, reject_14d, ...}],
      "thawing": [{weapon, action, late_accepts, effective_cooldown_days, ...}],
      "cold": [{weapon, action, reject_14d, threshold}]
    }

纪律：
  - 只读 immune_feedback.jsonl + immune_suggestions/latest.json · 不改盘
  - 日报文件按日期幂等覆写（同一天多次跑 · 末次为准）
  - 永不自动 apply 任何建议

CLI:
  python -m scripts.firewall.cooldown_daily_report              # 当日报
  python -m scripts.firewall.cooldown_daily_report --json       # 机器友好
  python -m scripts.firewall.cooldown_daily_report --snapshot   # 只算 · 不落盘

被调用：
  - guardian_loop 每日步（见 scripts/guardian/guardian_loop.py 的 _step_firewall_cooldown_daily）
  - /situation.cooldown_daily 透出末 N 天摘要（UI 冷冻日报面板）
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

SUGGESTIONS_LATEST = _ROOT / "data" / "firewall" / "immune_suggestions" / "latest.json"
FEEDBACK_FILE = _ROOT / "data" / "firewall" / "immune_feedback.jsonl"
DAILY_DIR = _ROOT / "data" / "firewall" / "cooldown_daily"


def _collect_pairs() -> list[tuple[str, str]]:
    """扫 suggestions + feedback 的并集 (weapon, action) pairs."""
    seen: set[tuple[str, str]] = set()
    if SUGGESTIONS_LATEST.exists():
        try:
            d = json.loads(SUGGESTIONS_LATEST.read_text(encoding="utf-8-sig"))
            for s in d.get("suggestions") or []:
                w = str(s.get("weapon") or "")
                a = str(s.get("action") or "")
                if w and a:
                    seen.add((w, a))
        except Exception:
            pass
    if FEEDBACK_FILE.exists():
        try:
            for ln in FEEDBACK_FILE.read_text(encoding="utf-8-sig").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                w = str(r.get("weapon") or "")
                a = str(r.get("action") or "")
                if w and a:
                    seen.add((w, a))
        except Exception:
            pass
    return sorted(seen)


def _today_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).date().isoformat()


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def build_snapshot() -> dict[str, Any]:
    """聚合当前冷冻全景（只读 · 不落盘）."""
    # 延迟导入避免循环
    from scripts.firewall import immune_learner as _il  # type: ignore

    frozen: list[dict[str, Any]] = []
    thawing: list[dict[str, Any]] = []
    cold: list[dict[str, Any]] = []

    for weapon, action in _collect_pairs():
        cd = _il._derive_cooldown(weapon, action)
        row: dict[str, Any] = {"weapon": weapon, "action": action}
        row.update(cd)
        if cd.get("frozen"):
            frozen.append(row)
        elif int(cd.get("late_accepts") or 0) > 0:
            thawing.append(row)
        else:
            cold.append(row)

    return {
        "date": _today_iso(),
        "generated_at": _now_iso(),
        "total_pairs": len(frozen) + len(thawing) + len(cold),
        "frozen_count": len(frozen),
        "thawing_count": len(thawing),
        "cold_count": len(cold),
        "frozen": frozen,
        "thawing": thawing,
        "cold": cold,
    }


def write_today(snap: dict[str, Any] | None = None) -> Path:
    if snap is None:
        snap = build_snapshot()
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    p = DAILY_DIR / f"{snap['date']}.json"
    p.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def read_recent(n: int = 7) -> list[dict[str, Any]]:
    """v1.0 · G22 · 读末 N 天日报（UI 摘要条透出）."""
    if not DAILY_DIR.exists():
        return []
    files = sorted([p for p in DAILY_DIR.glob("*.json") if p.is_file()])
    out: list[dict[str, Any]] = []
    for p in files[-max(1, int(n)) :]:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8-sig")))
        except Exception:
            continue
    return out


def _cli() -> int:
    ap = argparse.ArgumentParser(description="v1.0 · G22 · 免疫冷冻日报")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--snapshot", action="store_true", help="只算不落盘")
    ap.add_argument("--recent", type=int, default=0, help="读末 N 天")
    args = ap.parse_args()

    if args.recent > 0:
        rows = read_recent(args.recent)
        print(
            json.dumps(rows, ensure_ascii=False, indent=2)
            if args.json
            else "\n".join(
                f"{r['date']} frozen={r['frozen_count']} thawing={r['thawing_count']} cold={r['cold_count']}"
                for r in rows
            )
        )
        return 0

    snap = build_snapshot()
    if not args.snapshot:
        p = write_today(snap)
        snap["_written_to"] = str(p.relative_to(_ROOT))

    if args.json:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
    else:
        print(
            f"[{snap['date']}] total={snap['total_pairs']} "
            f"frozen={snap['frozen_count']} thawing={snap['thawing_count']} "
            f"cold={snap['cold_count']}"
        )
        for r in snap["frozen"]:
            print(
                f"  ❄ {r['weapon']}::{r['action']} remaining_sec={r.get('remaining_sec')} reject_14d={r.get('reject_14d')}"
            )
        for r in snap["thawing"]:
            print(
                f"  ☼ {r['weapon']}::{r['action']} late_accepts={r.get('late_accepts')} eff_cd={r.get('effective_cooldown_days')}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
