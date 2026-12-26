"""eng-self-heal-medic · 四指标采集（A.4）。

SSOT: docs/platform/SIQQIS_SYSTEM_SELF_HEAL_DESIGN.md §§W9 契约
相关: docs/sop/SYSTEM_SELF_HEAL_SOP.md v0.11 §场景 I「MTTR 仪表 · dashboard 读口」

四个指标（全部派生自 ``data/self_heal/ledger.jsonl``）:

    - MTTR_ms        · 故障恢复的中位耗时（symptom → outcome 的相邻 ts 差 · 单个症状一次触发窗口）
    - success_rate   · (dry_run + ok + tier0_plan) / 总 heal 尝试
    - escalation_rate· escalate / 总尝试  —— 对 Tier-0 不可达或 core-identity 硬拦的 escalate
    - false_heal_rate· 同一 symptom 在 ok/tier0_plan 之后短窗口内（默认 15min）又复发的比例

本模块**纯算法**，无 FastAPI/第三方依赖，便于单独测。API 读口在 ``api.siqqis_self_heal_health_endpoints``。

铁律：
    - 只读 ledger 计算；不写盘
    - 失败容错：ledger 缺失 → 返回全 0 + 提示字段，绝不 raise
    - 时间窗口可配（默认最近 24h · 可通过 ``window_seconds`` 调）
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEDGER = _REPO_ROOT / "data" / "self_heal" / "ledger.jsonl"

SUCCESS_OUTCOMES = {"ok", "dry_run", "tier0_plan"}
# MTTR 计时只承认"真完成" · tier0_plan 只是"计划出炉"不算修复闭环
MTTR_COMPLETE_OUTCOMES = {"ok", "dry_run"}
ESCALATE_OUTCOMES = {"escalate", "escalate_tier1", "gate_missing"}

# 同一 symptom 在 recur_window_seconds 内再次 diagnose/heal 视作 false heal
DEFAULT_RECUR_WINDOW_S = 15 * 60  # 15min
# MTTR 配对窗口：symptom 出现 → 出现同 symptom 的 ok outcome 的最长可接受时间
DEFAULT_MTTR_WINDOW_S = 30 * 60  # 30min


# ─── 数据读取 ────────────────────────────────────────────────────────────


def iter_entries(path: Path | None = None) -> Iterable[Dict[str, Any]]:
    """懒加载 ledger.jsonl。异常行跳过 · 不 raise。"""
    path = path or DEFAULT_LEDGER
    if not path.exists():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            yield entry


def _parse_ts(ts: str) -> Optional[_dt.datetime]:
    if not ts:
        return None
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        return _dt.datetime.fromisoformat(ts)
    except ValueError:
        return None


def _within_window(
    ts: _dt.datetime,
    now: _dt.datetime,
    window_seconds: Optional[float],
) -> bool:
    if window_seconds is None or window_seconds <= 0:
        return True
    return (now - ts).total_seconds() <= window_seconds


# ─── 四个指标 ────────────────────────────────────────────────────────────


def compute_mttr_ms(
    entries: List[Dict[str, Any]],
    *,
    now: Optional[_dt.datetime] = None,
    window_seconds: float = 86400.0,
    pairing_window_s: float = DEFAULT_MTTR_WINDOW_S,
) -> Dict[str, Any]:
    """计算 MTTR 中位/均值（ms）.

    配对规则：同一 ``symptom`` 第一次 diagnose/heal_planned → 下一次 ok/dry_run/tier0_plan 的时间差。
    超出 pairing_window_s 视为未配对。
    """
    now = now or _dt.datetime.now(_dt.timezone.utc)
    # 按 symptom 归桶
    buckets: Dict[str, List[Tuple[_dt.datetime, Dict[str, Any]]]] = {}
    for e in entries:
        ts = _parse_ts(e.get("ts", ""))
        if ts is None:
            continue
        if not _within_window(ts, now, window_seconds):
            continue
        sym = str(e.get("symptom") or "unknown")
        buckets.setdefault(sym, []).append((ts, e))
    for bucket in buckets.values():
        bucket.sort(key=lambda pair: pair[0])

    durations_ms: List[float] = []
    pairs_matched = 0
    for sym, bucket in buckets.items():
        pending_start: Optional[_dt.datetime] = None
        for ts, entry in bucket:
            outcome = str(entry.get("outcome") or "")
            complete = outcome in MTTR_COMPLETE_OUTCOMES
            if pending_start is None:
                # 任何"非完成"记录（escalate / tier0_plan / 空）都算触发
                if not complete:
                    pending_start = ts
                continue
            # 完成 outcome 在窗口内 → 配对
            if complete and (ts - pending_start).total_seconds() <= pairing_window_s:
                durations_ms.append((ts - pending_start).total_seconds() * 1000.0)
                pairs_matched += 1
                pending_start = None
            elif (ts - pending_start).total_seconds() > pairing_window_s:
                # 窗口过期重置
                pending_start = None if complete else ts

    if not durations_ms:
        return {
            "median_ms": 0.0,
            "mean_ms": 0.0,
            "p95_ms": 0.0,
            "pairs_matched": 0,
            "symptoms_seen": len(buckets),
        }
    durations_ms.sort()
    n = len(durations_ms)
    median = durations_ms[n // 2] if n % 2 else 0.5 * (durations_ms[n // 2 - 1] + durations_ms[n // 2])
    mean = sum(durations_ms) / n
    p95_idx = max(0, int(round(0.95 * (n - 1))))
    return {
        "median_ms": round(median, 2),
        "mean_ms": round(mean, 2),
        "p95_ms": round(durations_ms[p95_idx], 2),
        "pairs_matched": pairs_matched,
        "symptoms_seen": len(buckets),
    }


def compute_success_rate(
    entries: List[Dict[str, Any]],
    *,
    now: Optional[_dt.datetime] = None,
    window_seconds: float = 86400.0,
) -> Dict[str, Any]:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    total = 0
    ok = 0
    for e in entries:
        ts = _parse_ts(e.get("ts", ""))
        if ts is None or not _within_window(ts, now, window_seconds):
            continue
        outcome = str(e.get("outcome") or "")
        if outcome in SUCCESS_OUTCOMES:
            total += 1
            ok += 1
        elif outcome in ESCALATE_OUTCOMES:
            total += 1
        elif outcome:
            # 其它明确 outcome 计入分母 · 但不计 success
            total += 1
    rate = (ok / total) if total > 0 else 0.0
    return {"rate": round(rate, 4), "success": ok, "total": total}


def compute_escalation_rate(
    entries: List[Dict[str, Any]],
    *,
    now: Optional[_dt.datetime] = None,
    window_seconds: float = 86400.0,
) -> Dict[str, Any]:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    total = 0
    esc = 0
    for e in entries:
        ts = _parse_ts(e.get("ts", ""))
        if ts is None or not _within_window(ts, now, window_seconds):
            continue
        outcome = str(e.get("outcome") or "")
        if not outcome:
            continue
        total += 1
        if outcome in ESCALATE_OUTCOMES:
            esc += 1
    rate = (esc / total) if total > 0 else 0.0
    return {"rate": round(rate, 4), "escalations": esc, "total": total}


def compute_false_heal_rate(
    entries: List[Dict[str, Any]],
    *,
    now: Optional[_dt.datetime] = None,
    window_seconds: float = 86400.0,
    recur_window_s: float = DEFAULT_RECUR_WINDOW_S,
) -> Dict[str, Any]:
    """按"成功后 15min 内再次出现同 symptom" 作为 false heal 信号。

    分母 = 成功事件；分子 = 成功后 15min 内同 symptom 再次触发。
    """
    now = now or _dt.datetime.now(_dt.timezone.utc)
    buckets: Dict[str, List[Tuple[_dt.datetime, Dict[str, Any]]]] = {}
    for e in entries:
        ts = _parse_ts(e.get("ts", ""))
        if ts is None or not _within_window(ts, now, window_seconds):
            continue
        sym = str(e.get("symptom") or "unknown")
        buckets.setdefault(sym, []).append((ts, e))
    for bucket in buckets.values():
        bucket.sort(key=lambda pair: pair[0])

    total_success = 0
    false_heal = 0
    for sym, bucket in buckets.items():
        for i, (ts, entry) in enumerate(bucket):
            if str(entry.get("outcome") or "") not in SUCCESS_OUTCOMES:
                continue
            total_success += 1
            # 往后找 recur_window_s 内是否有同 symptom 的再次触发（非成功）
            for j in range(i + 1, len(bucket)):
                ts2, entry2 = bucket[j]
                if (ts2 - ts).total_seconds() > recur_window_s:
                    break
                if str(entry2.get("outcome") or "") not in SUCCESS_OUTCOMES:
                    false_heal += 1
                    break
    rate = (false_heal / total_success) if total_success > 0 else 0.0
    return {
        "rate": round(rate, 4),
        "false_heals": false_heal,
        "total_success": total_success,
        "recur_window_s": recur_window_s,
    }


# ─── 聚合读口 ────────────────────────────────────────────────────────────


def compute_all(
    path: Path | None = None,
    *,
    now: Optional[_dt.datetime] = None,
    window_seconds: float = 86400.0,
) -> Dict[str, Any]:
    """一次性产出四指标 + 元信息。API 路由直接包装返回。"""
    path = path or DEFAULT_LEDGER
    entries = list(iter_entries(path))
    now = now or _dt.datetime.now(_dt.timezone.utc)

    mttr = compute_mttr_ms(entries, now=now, window_seconds=window_seconds)
    succ = compute_success_rate(entries, now=now, window_seconds=window_seconds)
    esc = compute_escalation_rate(entries, now=now, window_seconds=window_seconds)
    false_heal = compute_false_heal_rate(entries, now=now, window_seconds=window_seconds)

    return {
        "ok": True,
        "window_seconds": window_seconds,
        "ledger_path": str(path),
        "ledger_exists": path.exists(),
        "total_entries": len(entries),
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "metrics": {
            "MTTR_ms": mttr,
            "success_rate": succ,
            "escalation_rate": esc,
            "false_heal_rate": false_heal,
        },
    }


# ─── CLI ──────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="self-heal metrics · 四指标 CLI 读口")
    parser.add_argument("--ledger", help="ledger 路径（默认 data/self_heal/ledger.jsonl）")
    parser.add_argument("--window", type=float, default=86400.0, help="统计窗口（秒 · 默认 24h）")
    args = parser.parse_args(argv)
    path = Path(args.ledger) if args.ledger else None
    out = compute_all(path=path, window_seconds=args.window)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
