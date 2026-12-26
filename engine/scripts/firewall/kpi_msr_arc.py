#!/usr/bin/env python3
"""eng-offensive-firewall · MITRE Engage KPI · MSR & ARC · W11.2-A2

公式（与 data/firewall/engage_matrix.json 对齐）：
    MSR  = sum(misled) / max(1, total_sessions)                       · ∈ [0, 1]
    W14: ARC_raw = sum( ttfb_s * decoy_req_count * step_cost * max_goal_weight )
    max_goal_weight = max( engage_matrix.engage_goals[g].weight for g in session.engage_goals ) 或 1.0
    ARC_per_session = ARC_raw / max(1, total_sessions)

语义：
    - MSR ↑ ⇒ 成功诱骗比例更高 ⇒ 攻性防壁更"会演"
    - ARC ↑ ⇒ 每次攻击拉高攻击者成本 ⇒ 攻击者更难"一击即中"
    - 两者不互斥 · 目标是双高

读 data/firewall/attack_sessions.jsonl（append-only ledger · 由 attack_sessions.py 写入）。
不读 attack_log.jsonl · 那是 detector verdict · 语义不同。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

# W11.5 · 分层维度 · 与 backfill 写入的 trap_kind / ua_class 对齐
BREAKDOWN_DIMENSIONS = frozenset({"scenario", "trap_kind", "ua_class"})

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT))

from scripts.firewall.attack_sessions import DEFAULT_LEDGER, iter_sessions  # noqa: E402

_ENGAGE_MATRIX_PATH = _REPO_ROOT / "data" / "firewall" / "engage_matrix.json"
_GOAL_WEIGHTS_CACHE: Dict[str, float] | None = None


def _load_engage_goal_weights() -> Dict[str, float]:
    """从 engage_matrix.json 读各 Goal 的 weight · 失败时返回 MITRE 五档缺省 1..5。"""
    global _GOAL_WEIGHTS_CACHE
    if _GOAL_WEIGHTS_CACHE is not None:
        return _GOAL_WEIGHTS_CACHE
    default = {
        "Prepare": 1.0,
        "Expose": 2.0,
        "Affect": 3.0,
        "Elicit": 4.0,
        "Understand": 5.0,
    }
    if not _ENGAGE_MATRIX_PATH.exists():
        _GOAL_WEIGHTS_CACHE = default
        return _GOAL_WEIGHTS_CACHE
    try:
        data = json.loads(_ENGAGE_MATRIX_PATH.read_text(encoding="utf-8"))
        eg = data.get("engage_goals") or {}
        w: Dict[str, float] = {}
        for name, spec in eg.items():
            if isinstance(spec, dict) and "weight" in spec:
                w[str(name)] = float(spec["weight"])
        _GOAL_WEIGHTS_CACHE = w if w else default
    except Exception:
        _GOAL_WEIGHTS_CACHE = default
    return _GOAL_WEIGHTS_CACHE


def _max_goal_weight(entry: Dict[str, Any]) -> float:
    """W14 · 与会话 engage_goals 列表对齐 · 多 goal 取 max weight · 空则 1.0。"""
    goals = list(entry.get("engage_goals") or [])
    if not goals:
        return 1.0
    weights = _load_engage_goal_weights()
    vals: List[float] = []
    for g in goals:
        gk = str(g)
        vals.append(float(weights.get(gk, 1.0)))
    return max(vals) if vals else 1.0


# ─── core ─────────────────────────────────────────────────────────────


def _arc_contribution(entry: Dict[str, Any]) -> float:
    """单条 session 对 ARC_raw 的贡献 · 缺失字段用安全缺省 · W14 乘 max(engage goal weight)。"""
    ttfb_s = float(entry.get("decoy_ttfb_ms") or 0.0) / 1000.0
    req_count = float(entry.get("decoy_req_count") or 0.0)
    step_cost = float(entry.get("step_cost") or 1.0)
    gw = _max_goal_weight(entry)
    return ttfb_s * req_count * step_cost * gw


def compute_msr(entries: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    entries = list(entries)
    total = len(entries)
    misled = sum(1 for e in entries if bool(e.get("misled")))
    msr = misled / total if total > 0 else 0.0
    return {
        "total_sessions": total,
        "misled_sessions": misled,
        "msr": round(msr, 4),
    }


def compute_arc(entries: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    entries = list(entries)
    total = len(entries)
    raw = sum(_arc_contribution(e) for e in entries)
    per = raw / total if total > 0 else 0.0
    return {
        "total_sessions": total,
        "arc_raw": round(raw, 4),
        "arc_per_session": round(per, 4),
    }


def _dim_key(entry: Dict[str, Any], dim: str) -> str:
    if dim == "scenario":
        return str(entry.get("scenario") or "unknown")
    if dim == "ua_class":
        return str(entry.get("ua_class") or "unknown")
    if dim == "trap_kind":
        if isinstance(entry.get("trap_kind"), str) and entry["trap_kind"]:
            return entry["trap_kind"]
        tids: List[str] = list(entry.get("technique_ids") or [])
        for tid in tids:
            if isinstance(tid, str) and tid.startswith("SIQQIS_CORE-HONEY-"):
                return tid[len("SIQQIS_CORE-HONEY-") :] or "unknown"
        return "unknown"
    return "unknown"


def compute_msr_breakdown(entries: Iterable[Dict[str, Any]], dim: str) -> List[Dict[str, Any]]:
    """按 dim 分组后的 MSR 列表 · 按 key 升序（稳定）· 子组无 session 的 key 不会出现。"""
    if dim not in BREAKDOWN_DIMENSIONS:
        raise ValueError(f"dim must be one of {sorted(BREAKDOWN_DIMENSIONS)}")
    by: Dict[str, List[Dict[str, Any]]] = {}
    for e in entries:
        k = _dim_key(e, dim)
        by.setdefault(k, []).append(e)
    out: List[Dict[str, Any]] = []
    for key in sorted(by.keys()):
        r = compute_msr(by[key])
        out.append(
            {
                "key": key,
                "total_sessions": r["total_sessions"],
                "misled_sessions": r["misled_sessions"],
                "msr": r["msr"],
            }
        )
    return out


def compute_arc_breakdown(entries: Iterable[Dict[str, Any]], dim: str) -> List[Dict[str, Any]]:
    if dim not in BREAKDOWN_DIMENSIONS:
        raise ValueError(f"dim must be one of {sorted(BREAKDOWN_DIMENSIONS)}")
    by: Dict[str, List[Dict[str, Any]]] = {}
    for e in entries:
        k = _dim_key(e, dim)
        by.setdefault(k, []).append(e)
    out: List[Dict[str, Any]] = []
    for key in sorted(by.keys()):
        r = compute_arc(by[key])
        out.append(
            {
                "key": key,
                "total_sessions": r["total_sessions"],
                "arc_raw": r["arc_raw"],
                "arc_per_session": r["arc_per_session"],
            }
        )
    return out


def compute_all(
    path: Optional[Path] = None,
    *,
    window_seconds: Optional[float] = None,
    now: Optional[_dt.datetime] = None,
    breakdown: str | List[str] | None = None,
) -> Dict[str, Any]:
    """产出 {window, msr, arc, generated_at} 合并视图。

    breakdown: 可选 ``scenario`` / ``trap_kind`` / ``ua_class`` 或同元素列表
    W11.5 写入 ``breakdown: { dim: { "msr": [...], "arc": [...] }, ... }``。
    """
    path = path or DEFAULT_LEDGER
    now = now or _dt.datetime.now(_dt.timezone.utc)
    entries = list(iter_sessions(path, window_seconds=window_seconds, now=now))
    base: Dict[str, Any] = {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "ledger_path": str(path),
        "window_seconds": window_seconds,
        "msr": compute_msr(entries),
        "arc": compute_arc(entries),
    }
    if breakdown is None:
        return base
    if isinstance(breakdown, str):
        dims = [breakdown] if breakdown.strip() else []
    else:
        dims = list(breakdown)
    bd: Dict[str, Any] = {}
    for d in dims:
        if d not in BREAKDOWN_DIMENSIONS:
            continue
        bd[d] = {
            "msr": compute_msr_breakdown(entries, d),
            "arc": compute_arc_breakdown(entries, d),
        }
    if bd:
        base["breakdown"] = bd
    return base


# MSR 告警门限（ARD/可调）
MSR_ALERT_LOW = 0.30  # 低于此视为诱骗失效 · alert


def write_weekly_snapshots(
    base_dir: Optional[Path] = None,
    *,
    window_hours: float = 168.0,
    now: Optional[_dt.datetime] = None,
) -> Dict[str, Path]:
    """guardian _step_firewall_kpi_weekly 契约 · 分别写 msr_weekly.json + arc_weekly.json。

    返回 {"msr": <path>, "arc": <path>}。
    msr_weekly.json 附加 `msr_alert` 与 `session_count` 方便 guardian render。
    W11.5 起两文件各带 `breakdown` · 按 scenario / trap_kind / ua_class 分组的 MSR/ARC 行。
    """
    base_dir = base_dir or (_REPO_ROOT / "data" / "firewall")
    base_dir.mkdir(parents=True, exist_ok=True)
    window_seconds = window_hours * 3600.0
    now = now or _dt.datetime.now(_dt.timezone.utc)
    entries = list(iter_sessions(window_seconds=window_seconds, now=now))

    msr = compute_msr(entries)
    arc = compute_arc(entries)
    msr_alert = (msr["total_sessions"] >= 5) and (msr["msr"] < MSR_ALERT_LOW)

    msr_bd: Dict[str, Any] = {}
    arc_bd: Dict[str, Any] = {}
    for d in sorted(BREAKDOWN_DIMENSIONS):
        msr_bd[d] = compute_msr_breakdown(entries, d)
        arc_bd[d] = compute_arc_breakdown(entries, d)

    msr_out = {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "window_hours": window_hours,
        "session_count": msr["total_sessions"],
        "msr": msr["msr"],
        "misled_sessions": msr["misled_sessions"],
        "msr_alert": msr_alert,
        "msr_alert_threshold": MSR_ALERT_LOW,
        "breakdown": msr_bd,
    }
    arc_out = {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "window_hours": window_hours,
        "session_count": arc["total_sessions"],
        "arc_raw": arc["arc_raw"],
        "arc_per_session": arc["arc_per_session"],
        "breakdown": arc_bd,
    }

    msr_path = base_dir / "msr_weekly.json"
    arc_path = base_dir / "arc_weekly.json"
    msr_path.write_text(json.dumps(msr_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    arc_path.write_text(json.dumps(arc_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"msr": msr_path, "arc": arc_path}


def compute_kpi(
    path: Optional[Path] = None,
    *,
    window_hours: float = 168.0,
    now: Optional[_dt.datetime] = None,
) -> dict[str, Any]:
    """供 siqqis _read_or_compute_kpi 缓存回退：与周快照同口径的扁平结果。"""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    path = path or DEFAULT_LEDGER
    window_seconds = window_hours * 3600.0
    entries = list(iter_sessions(path, window_seconds=window_seconds, now=now))
    msr = compute_msr(entries)
    arc = compute_arc(entries)
    msr_alert = (msr["total_sessions"] >= 5) and (msr["msr"] < MSR_ALERT_LOW)
    return {
        "ok": True,
        "window_hours": window_hours,
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "session_count": msr["total_sessions"],
        "misled_count": msr["misled_sessions"],
        "msr": msr["msr"],
        "msr_alert": msr_alert,
        "msr_alert_threshold": MSR_ALERT_LOW,
        "ledger_path": str(path),
        "arc": arc["arc_per_session"],
        "arc_raw": arc["arc_raw"],
        "step_cost_ms": 0.0,
    }


# ─── CLI ──────────────────────────────────────────────────────────────


def _cli(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="MITRE Engage KPI · MSR & ARC")
    ap.add_argument("--path", help="ledger 路径 · 默认 data/firewall/attack_sessions.jsonl")
    ap.add_argument("--window-hours", type=float, default=None, help="窗口小时数 · 默认全量")
    ap.add_argument("--out", help="写出 json 路径 · 不给则 stdout（忽略 --quiet）")
    ap.add_argument(
        "--quiet",
        action="store_true",
        help="guardian 契约模式 · 静默写 data/firewall/{msr,arc}_weekly.json · 窗口固定 168h（除非 --window-hours）",
    )
    args = ap.parse_args(argv)

    if args.quiet:
        window_h = args.window_hours if args.window_hours is not None else 168.0
        paths = write_weekly_snapshots(window_hours=window_h)
        print(f"[kpi_msr_arc] quiet · msr={paths['msr']} arc={paths['arc']}")
        return 0

    window_s = args.window_hours * 3600 if args.window_hours else None
    result = compute_all(
        Path(args.path) if args.path else None,
        window_seconds=window_s,
    )
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(f"OK wrote → {out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
