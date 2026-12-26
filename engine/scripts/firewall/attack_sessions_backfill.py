#!/usr/bin/env python3
"""eng-offensive-firewall · W11.3 · honey_trap_catches → attack_sessions 回填

把 data/firewall/honey_trap_catches.jsonl 里的"被捕获事件"**聚合**为
attack_sessions.jsonl 的 canonical session 条目 · 让 MSR/ARC 有真数据可吃。

聚合规则：
    会话键 key = (client_ip, ua_class, trap_kind)
    时间窗 SESSION_WINDOW_SEC = 600 (10 分钟)
    同 key 连续 catch 落到同一 session · 超窗再开新 session

session 字段映射：
    ts              = session 第一条 catch 的 ts
    session_id      = "honey_" + 8-hex(sha1(key + first_ts))
    scenario        = "honey_trap"（固定 · 与 engage_matrix.scenario_mapping 对齐）
    technique_ids   = [f"SIQQIS_CORE-HONEY-{trap_kind}"]
    engage_goals    = severity → Elicit/Affect 按表映射
    outcome         = severity 为 high/critical → "misled" · 其余 "neutral"
    misled          = outcome == "misled"
    decoy_ttfb_ms   = session 内 catch 的 decoy_ttfb_ms 均值 · 无 → None
                      （W11.4 起 honey_trap_endpoint 在响应前写入 TTFB · 老行无此字段则 None）
    decoy_req_count = 合并的 catch 数
    step_cost       = severity 权重 · high=3 / critical=5 / 其它=1

幂等：
    写入前先读 attack_sessions.jsonl 现有 session_id 集合 · 不重复写同 id。

用法:
    python scripts/firewall/attack_sessions_backfill.py           # 写盘
    python scripts/firewall/attack_sessions_backfill.py --dry-run # 只报告
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT))

from scripts.firewall.attack_sessions import (  # noqa: E402
    AttackSessionError,
    DEFAULT_LEDGER,
    append_session,
    iter_sessions,
)

HONEY_CATCHES = _REPO_ROOT / "data" / "firewall" / "honey_trap_catches.jsonl"
SESSION_WINDOW_SEC = 600  # 10 min

SEVERITY_STEP_COST = {"critical": 5.0, "high": 3.0, "medium": 1.5, "low": 1.0}
MISLED_SEVERITY = {"critical", "high"}

_GOALS_BY_SEVERITY = {
    "critical": ["Affect", "Elicit"],
    "high": ["Affect", "Elicit"],
    "medium": ["Elicit"],
    "low": ["Expose"],
}


# ─── 读 catches ────────────────────────────────────────────────────────


def _parse_ts(ts: str) -> Optional[_dt.datetime]:
    try:
        return _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def _iter_catches(path: Path) -> Iterable[Dict[str, Any]]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except Exception:
                continue


# ─── 聚合 ──────────────────────────────────────────────────────────────


def aggregate_catches(catches: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把 catches 按 (ip, ua_class, trap_kind) + 时间窗聚合为 session 列表。

    输入顺序不要求严格按 ts · 内部会排序。
    W11.4: 若 catch 带 decoy_ttfb_ms · 同 session 内取**均值**写入 session。
    """
    items: List[Tuple[_dt.datetime, str, str, str, str, Optional[float]]] = []
    # (ts_dt, ip, ua_class, trap_kind, severity, ttfb_ms|None)
    for c in catches:
        ts = _parse_ts(str(c.get("ts", "")))
        if ts is None:
            continue
        ip = str(c.get("client_ip") or "unknown")
        ua = str(c.get("ua_class") or "unknown")
        tk = str(c.get("trap_kind") or "unknown")
        sev = str(c.get("severity") or "low").lower()
        ttfb = c.get("decoy_ttfb_ms")
        ttfb_f: Optional[float]
        if isinstance(ttfb, (int, float)):
            ttfb_f = float(ttfb)
        else:
            ttfb_f = None
        items.append((ts, ip, ua, tk, sev, ttfb_f))
    items.sort(key=lambda x: (x[1], x[2], x[3], x[0]))

    sessions: List[Dict[str, Any]] = []
    cur_key: Optional[Tuple[str, str, str]] = None
    cur: Dict[str, Any] = {}
    for ts, ip, ua, tk, sev, ttfb in items:
        key = (ip, ua, tk)
        if cur_key != key or (cur and (ts - cur["_last_ts"]).total_seconds() > SESSION_WINDOW_SEC):
            if cur:
                sessions.append(_finalize(cur))
            cur_key = key
            cur = {
                "_ip": ip,
                "_ua": ua,
                "_tk": tk,
                "_first_ts": ts,
                "_last_ts": ts,
                "_severities": [sev],
                "_ttfbs": [ttfb] if ttfb is not None else [],
            }
        else:
            cur["_last_ts"] = ts
            cur["_severities"].append(sev)
            if ttfb is not None:
                cur["_ttfbs"].append(ttfb)
    if cur:
        sessions.append(_finalize(cur))
    return sessions


def _finalize(cur: Dict[str, Any]) -> Dict[str, Any]:
    """把聚合中间态转成 canonical session 对象。"""
    ip = cur["_ip"]
    ua = cur["_ua"]
    tk = cur["_tk"]
    first_ts: _dt.datetime = cur["_first_ts"]
    first_ts_iso = first_ts.astimezone(_dt.timezone.utc).isoformat().replace("+00:00", "Z")

    # 取最严重 severity 决定 outcome / cost / goals
    sev_rank = {"critical": 3, "high": 2, "medium": 1, "low": 0}
    worst = max(cur["_severities"], key=lambda s: sev_rank.get(s, 0))
    misled = worst in MISLED_SEVERITY
    outcome = "misled" if misled else "neutral"
    step_cost = SEVERITY_STEP_COST.get(worst, 1.0)
    goals = list(_GOALS_BY_SEVERITY.get(worst, []))

    session_id = "honey_" + hashlib.sha1(f"{ip}|{ua}|{tk}|{first_ts_iso}".encode("utf-8")).hexdigest()[:8]

    ttfbs: List[float] = cur.get("_ttfbs") or []
    decoy_ttfb_ms = round(sum(ttfbs) / len(ttfbs), 3) if ttfbs else None

    return {
        "ts": first_ts_iso,
        "session_id": session_id,
        "scenario": "honey_trap",
        "technique_ids": [f"SIQQIS_CORE-HONEY-{tk}"],
        "trap_kind": tk,
        "ua_class": ua,
        "engage_goals": goals,
        "outcome": outcome,
        "misled": misled,
        "decoy_ttfb_ms": decoy_ttfb_ms,
        "decoy_req_count": len(cur["_severities"]),
        "step_cost": step_cost,
    }


# ─── 去重 & 写入 ───────────────────────────────────────────────────────


def _existing_session_ids(ledger: Optional[Path] = None) -> set[str]:
    return {str(s.get("session_id")) for s in iter_sessions(ledger) if s.get("session_id")}


def backfill(
    catches_path: Optional[Path] = None,
    ledger_path: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    catches_path = catches_path or HONEY_CATCHES
    ledger_path = ledger_path or DEFAULT_LEDGER

    catches = list(_iter_catches(catches_path))
    sessions = aggregate_catches(catches)
    existing = _existing_session_ids(ledger_path)

    written = 0
    skipped_dup = 0
    errors: List[str] = []

    for s in sessions:
        if s["session_id"] in existing:
            skipped_dup += 1
            continue
        if dry_run:
            written += 1
            continue
        try:
            append_session(s, ledger_path)
            existing.add(s["session_id"])
            written += 1
        except AttackSessionError as e:
            errors.append(f"{s['session_id']}: {e}")

    return {
        "catches_read": len(catches),
        "sessions_aggregated": len(sessions),
        "written": written,
        "skipped_dup": skipped_dup,
        "errors": errors,
        "dry_run": dry_run,
        "catches_path": str(catches_path),
        "ledger_path": str(ledger_path),
    }


# ─── CLI ──────────────────────────────────────────────────────────────


def _cli(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="honey_trap_catches → attack_sessions 回填")
    ap.add_argument("--catches", help="catches 路径 · 默认 data/firewall/honey_trap_catches.jsonl")
    ap.add_argument("--ledger", help="ledger 路径 · 默认 data/firewall/attack_sessions.jsonl")
    ap.add_argument("--dry-run", action="store_true", help="只聚合不写")
    ap.add_argument("--quiet", action="store_true", help="guardian 契约 · 精简输出")
    args = ap.parse_args(argv)

    res = backfill(
        Path(args.catches) if args.catches else None,
        Path(args.ledger) if args.ledger else None,
        dry_run=args.dry_run,
    )
    if args.quiet:
        print(
            f"[backfill] catches={res['catches_read']} "
            f"sessions={res['sessions_aggregated']} "
            f"written={res['written']} dup={res['skipped_dup']} "
            f"errors={len(res['errors'])}"
        )
    else:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if not res["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
