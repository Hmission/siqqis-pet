#!/usr/bin/env python3
"""W13 · P1 候选引擎 ADR 审阅到期提醒

SSOT: docs/sop/ENGINE_PROMOTION_OBSERVATION_SOP.md
扫描: docs/adr/ADR-*-promotion-thresholds.md
提取: 正文里形如 `- [ ] YYYY-MM-DD · 回审` 的日期锚点（ADR 观察期约定格式）
触发: (review_at - today) ≤ 7d 或 today > review_at 视为 due
产出:
    - stdout JSON · guardian _step 消费
    - data/governance/p1_review_reminders.json · 单份最新快照

决策闭环：SOP §2 · 大王审阅 → 升 P0 或继续观察。
本脚本只负责"提醒"，不动 ADR。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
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

ROOT = Path(__file__).resolve().parents[2]
ADR_DIR = ROOT / "docs" / "adr"
OUT_DIR = ROOT / "data" / "governance"
OUT_FILE = OUT_DIR / "p1_review_reminders.json"

# 正文抓 `- [ ] 2026-05-22 · 回审…` / `- [ ] 2026-05-22 - review…`
_REVIEW_RE = re.compile(
    r"-\s*\[[ xX]\]\s*(\d{4}-\d{2}-\d{2})\s*[·•\-]\s*(回审|review)",
    re.IGNORECASE,
)
_ENGINE_RE = re.compile(r"^engine_candidate:\s*(\S+)", re.MULTILINE)
_STATUS_RE = re.compile(r"^status:\s*(\S+)", re.MULTILINE)

REMIND_WINDOW_DAYS = 7


def _find_adrs() -> List[Path]:
    if not ADR_DIR.exists():
        return []
    return sorted(ADR_DIR.glob("ADR-*-promotion-thresholds.md"))


def _parse_adr(path: Path, today: _dt.date) -> Optional[Dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None

    m_eng = _ENGINE_RE.search(text)
    m_stt = _STATUS_RE.search(text)
    engine = m_eng.group(1).strip() if m_eng else path.stem
    status = m_stt.group(1).strip() if m_stt else "unknown"

    # 找所有 review 日期 · 取最近一个未来或刚过去的
    dates: List[_dt.date] = []
    for m in _REVIEW_RE.finditer(text):
        try:
            d = _dt.date.fromisoformat(m.group(1))
            dates.append(d)
        except ValueError:
            continue
    if not dates:
        return None

    # 选离 today 最近的日期（优先未来，若全过期选最晚的）
    future = [d for d in dates if d >= today]
    chosen = min(future) if future else max(dates)
    days_delta = (chosen - today).days

    due = days_delta <= REMIND_WINDOW_DAYS  # 7 天内（含已过期）
    overdue = days_delta < 0

    try:
        rel = str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        rel = str(path).replace("\\", "/")
    return {
        "adr_path": rel,
        "adr_id": path.stem,
        "engine_candidate": engine,
        "status": status,
        "review_at": chosen.isoformat(),
        "days_until_review": days_delta,
        "due": due,
        "overdue": overdue,
        "all_review_dates": sorted(d.isoformat() for d in dates),
    }


def scan(today: Optional[_dt.date] = None, adr_dir: Optional[Path] = None) -> Dict[str, Any]:
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    paths = sorted((adr_dir or ADR_DIR).glob("ADR-*-promotion-thresholds.md")) if (adr_dir or ADR_DIR).exists() else []

    items: List[Dict[str, Any]] = []
    for p in paths:
        item = _parse_adr(p, today)
        if item is not None:
            items.append(item)

    due_items = [x for x in items if x["due"]]
    overdue_items = [x for x in items if x["overdue"]]

    return {
        "generated_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "today": today.isoformat(),
        "remind_window_days": REMIND_WINDOW_DAYS,
        "total_adrs": len(items),
        "due_count": len(due_items),
        "overdue_count": len(overdue_items),
        "due": due_items,
        "all": items,
    }


def write_snapshot(result: Dict[str, Any], out_file: Optional[Path] = None) -> Path:
    out_file = out_file or OUT_FILE
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_file


def _cli(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="P1 engine ADR 审阅到期提醒")
    ap.add_argument("--today", help="覆盖 today · 格式 YYYY-MM-DD · 仅测试用")
    ap.add_argument("--dry-run", action="store_true", help="只打印 · 不写盘")
    ap.add_argument("--quiet", action="store_true", help="guardian 契约 · 精简输出")
    args = ap.parse_args(argv)

    today = _dt.date.fromisoformat(args.today) if args.today else None
    result = scan(today=today)

    if args.dry_run:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    path = write_snapshot(result)
    if args.quiet:
        summary = "·".join(f"{x['adr_id']}:{x['days_until_review']}d" for x in result["due"]) or "none"
        print(
            f"[p1_review] total={result['total_adrs']} due={result['due_count']} "
            f"overdue={result['overdue_count']} · {summary} · → {path}"
        )
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        print(f"\nOK wrote → {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
