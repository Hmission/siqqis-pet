#!/usr/bin/env python3
"""W12.2 · P1 引擎晋升观察 · 30 日触发天数证据包

SSOT: docs/sop/ENGINE_PROMOTION_OBSERVATION_SOP.md

读:
  - data/global_workspace/observation.jsonl（ADR-0029 T1/T2/T3 逐 tick）
  - data/skill_library/observation.jsonl（ADR-0030 T1/T2 由 observe_skill_library_need 追加）

出:
  - data/governance/p1_evidence_bundle.json（单份覆盖）

无 LLM · 纯文件 IO。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
GWS_JSONL = ROOT / "data" / "global_workspace" / "observation.jsonl"
SKL_JSONL = ROOT / "data" / "skill_library" / "observation.jsonl"
OUT_FILE = ROOT / "data" / "governance" / "p1_evidence_bundle.json"


def _parse_ts(s: str) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _scan_gws(
    path: Path,
    *,
    window_days: int,
    now: _dt.datetime,
) -> Tuple[Set[str], Set[str], Set[str], int]:
    """返回 (T1 命中日, T2 命中日, T3 命中日, 窗内行数)。"""
    t1: Set[str] = set()
    t2: Set[str] = set()
    t3: Set[str] = set()
    n_lines = 0
    cutoff = now - _dt.timedelta(days=window_days)
    if not path.exists():
        return t1, t2, t3, 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        ts_s = o.get("ts", "")
        ts = _parse_ts(str(ts_s))
        if ts is None or ts < cutoff:
            continue
        n_lines += 1
        day = str(ts_s)[:10]
        t1b = o.get("T1") or {}
        t2b = o.get("T2") or {}
        t3b = o.get("T3") or {}
        if bool(t1b.get("hit")):
            t1.add(day)
        if bool(t2b.get("hit")):
            t2.add(day)
        if bool(t3b.get("hit")):
            t3.add(day)
    return t1, t2, t3, n_lines


def _scan_skl(
    path: Path,
    *,
    window_days: int,
    now: _dt.datetime,
) -> Tuple[Set[str], Set[str], int]:
    t1: Set[str] = set()
    t2: Set[str] = set()
    n_lines = 0
    cutoff = now - _dt.timedelta(days=window_days)
    if not path.exists():
        return t1, t2, 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        ts_s = o.get("ts", "")
        ts = _parse_ts(str(ts_s))
        if ts is None or ts < cutoff:
            continue
        n_lines += 1
        day = str(ts_s)[:10]
        t1b = o.get("T1") or {}
        t2b = o.get("T2") or {}
        if bool(t1b.get("hit")):
            t1.add(day)
        if bool(t2b.get("hit")):
            t2.add(day)
    return t1, t2, n_lines


def compute_bundle(
    window_days: int = 30,
    now: _dt.datetime | None = None,
) -> Dict[str, Any]:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    t1, t2, t3, glines = _scan_gws(GWS_JSONL, window_days=window_days, now=now)
    s1, s2, slines = _scan_skl(SKL_JSONL, window_days=window_days, now=now)
    return {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "window_days": window_days,
        "window_note": f"inclusive: last {window_days}d from {now.date().isoformat()}",
        "global_workspace": {
            "source": "data/global_workspace/observation.jsonl",
            "lines_in_window": glines,
            "T1_trigger_days": len(t1),
            "T2_trigger_days": len(t2),
            "T3_trigger_days": len(t3),
        },
        "skill_library": {
            "source": "data/skill_library/observation.jsonl",
            "lines_in_window": slines,
            "T1_trigger_days": len(s1),
            "T2_trigger_days": len(s2),
        },
    }


def write_bundle(data: Dict[str, Any] | None = None, out: Path | None = None) -> Path:
    out = out or OUT_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    data = data if data is not None else compute_bundle()
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def compute_and_write(**kw: Any) -> Tuple[Path, Dict[str, Any]]:
    d = compute_bundle(**{k: v for k, v in kw.items() if k in ("window_days", "now")})
    p = write_bundle(d)
    return p, d


def _cli() -> int:
    ap = argparse.ArgumentParser(description="P1 证据包 · 30d 触发日统计")
    ap.add_argument("--window-days", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true", help="stdout only · 不写盘")
    args = ap.parse_args()
    d = compute_bundle(window_days=args.window_days)
    txt = json.dumps(d, ensure_ascii=False, indent=2)
    if args.dry_run:
        print(txt)
        return 0
    p = write_bundle(d)
    print(f"[p1_evidence_bundle] → {p}\n{txt}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
