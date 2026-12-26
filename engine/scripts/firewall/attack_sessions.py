#!/usr/bin/env python3
"""eng-offensive-firewall · attack_sessions.jsonl schema helper · W11.2-A1

SSOT:    docs/platform/MITRE_ENGAGE_MATRIX.md
Matrix:  data/firewall/engage_matrix.json
Ledger:  data/firewall/attack_sessions.jsonl  (append-only · 每行 1 session)

Canonical session schema v1:
    {
      "ts": "2026-04-22T12:00:00Z",      # required · ISO8601 UTC
      "session_id": "sess_abc",          # required · 攻击会话唯一 id
      "scenario": "honey_trap",          # required · ∈ engage_matrix.scenario_mapping
      "technique_ids": ["EAC0030"],      # optional · 前缀 T/AML.T/EAC/SIQQIS_CORE-
      "engage_goals": ["Elicit"],        # optional · ∈ {Prepare,Expose,Affect,Elicit,Understand}
      "outcome": "misled",               # required · ∈ {misled,escaped,neutral,unknown}
      "misled": true,                    # required bool · MSR 分子
      "decoy_ttfb_ms": 520,              # optional float · ARC 成本之一
      "decoy_req_count": 14,             # optional int · ARC 成本之二
      "step_cost": 10.0,                 # optional float · 用于 ARC 加权 · 缺省 1.0
      "trap_kind": "bait_page",         # optional str · W11.5 KPI 分层（honey 回填写）
      "ua_class": "suspected_ai_or_automation"  # optional str · W11.5
    }

只做两件事：
    - append_session(obj, path=None)  · 校验 + 追加（原子 append）
    - iter_sessions(path=None, window_seconds=None, now=None) · 生成器 + 窗口过滤

不做：覆写 / 删除 / 索引（ledger 不可变）。
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEDGER = _REPO_ROOT / "data" / "firewall" / "attack_sessions.jsonl"

VALID_GOALS = {"Prepare", "Expose", "Affect", "Elicit", "Understand"}
VALID_OUTCOMES = {"misled", "escaped", "neutral", "unknown"}
TECHNIQUE_PREFIXES = ("T", "AML.T", "EAC", "SIQQIS_CORE-")


class AttackSessionError(ValueError):
    """schema 违规 · 调用方自行捕获。"""


def _parse_ts(ts: str) -> Optional[_dt.datetime]:
    try:
        return _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except Exception:
        return None


def validate_session(obj: Dict[str, Any]) -> None:
    """严格校验 · 不通过即抛 AttackSessionError。"""
    if not isinstance(obj, dict):
        raise AttackSessionError("session must be dict")
    for key in ("ts", "session_id", "scenario", "outcome", "misled"):
        if key not in obj:
            raise AttackSessionError(f"missing required field: {key}")
    if _parse_ts(obj["ts"]) is None:
        raise AttackSessionError(f"invalid ts: {obj['ts']!r}")
    if not isinstance(obj["session_id"], str) or not obj["session_id"]:
        raise AttackSessionError("session_id must be non-empty str")
    if obj["outcome"] not in VALID_OUTCOMES:
        raise AttackSessionError(f"outcome must be ∈ {VALID_OUTCOMES}")
    if not isinstance(obj["misled"], bool):
        raise AttackSessionError("misled must be bool")
    tids = obj.get("technique_ids") or []
    if not isinstance(tids, list):
        raise AttackSessionError("technique_ids must be list")
    for t in tids:
        if not isinstance(t, str) or not t.startswith(TECHNIQUE_PREFIXES):
            raise AttackSessionError(f"technique_id {t!r} 需用前缀 {TECHNIQUE_PREFIXES}")
    goals = obj.get("engage_goals") or []
    if not isinstance(goals, list):
        raise AttackSessionError("engage_goals must be list")
    for g in goals:
        if g not in VALID_GOALS:
            raise AttackSessionError(f"engage_goal {g!r} 需 ∈ {VALID_GOALS}")
    for num_field in ("decoy_ttfb_ms", "decoy_req_count", "step_cost"):
        v = obj.get(num_field)
        if v is not None and not isinstance(v, (int, float)):
            raise AttackSessionError(f"{num_field} must be number or None")
    for str_field in ("ua_class", "trap_kind"):
        v = obj.get(str_field)
        if v is not None and (not isinstance(v, str) or not v):
            raise AttackSessionError(f"{str_field} must be non-empty str or None")


def append_session(obj: Dict[str, Any], path: Optional[Path] = None) -> Path:
    """校验 + append 一行 · 原子（open append + write + close）。"""
    path = path or DEFAULT_LEDGER
    validate_session(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    return path


def iter_sessions(
    path: Optional[Path] = None,
    *,
    window_seconds: Optional[float] = None,
    now: Optional[_dt.datetime] = None,
) -> Iterator[Dict[str, Any]]:
    """遍历 ledger · window_seconds 不为 None 则只吐 now-window 到 now 的条目。
    坏行跳过 · 不抛。"""
    path = path or DEFAULT_LEDGER
    if not path.exists():
        return
    now = now or _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(seconds=window_seconds) if window_seconds else None
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if cutoff is not None:
                ts = _parse_ts(str(obj.get("ts", "")))
                if ts is None or ts < cutoff:
                    continue
            yield obj


def count_sessions(path: Optional[Path] = None) -> int:
    return sum(1 for _ in iter_sessions(path))


# ─── CLI ──────────────────────────────────────────────────────────────


def _cli(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="attack_sessions.jsonl helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_append = sub.add_parser("append", help="从 stdin 读 1 个 JSON 对象并追加")
    p_append.add_argument("--path", help="ledger 路径")
    p_count = sub.add_parser("count", help="数 ledger 条数")
    p_count.add_argument("--path", help="ledger 路径")
    args = ap.parse_args(argv)

    if args.cmd == "append":
        import sys

        obj = json.loads(sys.stdin.read())
        pth = Path(args.path) if args.path else None
        out = append_session(obj, pth)
        print(f"OK appended → {out}")
        return 0
    if args.cmd == "count":
        pth = Path(args.path) if args.path else None
        print(count_sessions(pth))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
