"""
治理检查报告 → anomaly_patterns.jsonl 积累（Phase 3-Preview，不自动执行修复）。
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ANOMALY_PATH = PROJECT_ROOT / "data" / "governance" / "anomaly_patterns.jsonl"
HEALING_PATH = PROJECT_ROOT / "data" / "governance" / "healing_playbook.jsonl"
MAX_ANOMALY_LINES = 5000  # 超过此上限尾截断，防止无界增长
DEDUP_WINDOW_MINUTES = 5   # 同 check 在此窗口内去重


def append_anomalies_from_governance_report(report: dict[str, Any]) -> dict[str, Any]:
    """将 fail/error 检查项追加为异常模式样本（仅 full 模式，避免 quick 高频刷屏）。"""
    if str(report.get("mode", "")).lower() != "full":
        return {"anomalies_appended": 0, "skipped": "not_full_mode"}
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    n = 0

    # 读取最近 DEDUP_WINDOW 内的记录用于去重
    recent_checks: set[str] = set()
    if ANOMALY_PATH.exists():
        try:
            from datetime import timedelta
            window_cutoff = (datetime.now(timezone.utc) - timedelta(minutes=DEDUP_WINDOW_MINUTES)).isoformat().replace("+00:00", "Z")
            with open(ANOMALY_PATH, "r", encoding="utf-8") as f:
                lines = f.readlines()[-200:]
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                        if rec.get("ts", "") >= window_cutoff:
                            recent_checks.add(rec.get("check", ""))
                    except json.JSONDecodeError:
                        continue
        except (OSError, ValueError):
            pass

    for chk in (report.get("checks") or [])[:40]:
        st = chk.get("status")
        if st not in ("fail", "error"):
            continue
        check_name = chk.get("check", "")
        if check_name in recent_checks:
            continue
        rec = {
            "ts": ts,
            "governance_score": report.get("governance_score"),
            "check": check_name,
            "status": st,
            "detail_excerpt": str(chk)[:1200],
        }
        ANOMALY_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(ANOMALY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        n += 1
        recent_checks.add(check_name)

    _trim_if_needed()
    promoted = _maybe_promote_healing_playbook()
    return {"anomalies_appended": n, "healing_promoted": promoted}


def _trim_if_needed() -> None:
    """尾截断：保留最近 MAX_ANOMALY_LINES 行。"""
    if not ANOMALY_PATH.exists():
        return
    try:
        lines = ANOMALY_PATH.read_text(encoding="utf-8").splitlines()
        if len(lines) <= MAX_ANOMALY_LINES:
            return
        trimmed = lines[-MAX_ANOMALY_LINES:]
        ANOMALY_PATH.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
    except OSError:
        pass


def _maybe_promote_healing_playbook() -> int:
    """同类 anomaly check 名称出现 >=5 次时写入 healing_playbook 一条（仅手册，不执行）。"""
    if not ANOMALY_PATH.exists():
        return 0
    lines = [ln.strip() for ln in ANOMALY_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    names: Counter[str] = Counter()
    for ln in lines[-400:]:
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        cname = str(o.get("check") or "unknown")
        names[cname] += 1
    promoted = 0
    existing: set[str] = set()
    if HEALING_PATH.exists():
        for ln in HEALING_PATH.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                ex = json.loads(ln)
                existing.add(str(ex.get("check")))
            except json.JSONDecodeError:
                continue
    for name, cnt in names.items():
        if cnt < 5 or name in existing:
            continue
        rec = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "check": name,
            "observed_samples": cnt,
            "action": "manual_review_required",
            "note": "达样本阈值，请人工补充修复动作后再考虑自动化",
        }
        HEALING_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(HEALING_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        promoted += 1
    return promoted
