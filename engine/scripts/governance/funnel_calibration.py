#!/usr/bin/env python3
"""funnel_calibration.py — 用 funnel 自身口径的观测分布校准搜索阈值。

背景：`config/funnel_policy.json` 的 search_limit 当前是过渡值（标 `_calibration: pending`）。
本工具把它推进到「有分布依据」的状态，而不是让谁再拍一次数。

量法（关键，三段都不能省）
────────────────────────
1. **按 (sid, level) 取 max(search_count) = 一次会话在该档最多搜多深。**
   不用「每次调用时的快照」取分位——那被早期低计数稀释，分位会系统性偏低。
2. **只认 funnel 自己口径**（`search_codebase` / `searchcodebase`）。
   不用 `search-depth-guard` 的分布——它管本地+外部搜索，工具集不同，
   拿它的分布定 funnel 阈值＝量具量错对象。
3. **样本不足即 INPUT_BAD。** 少于 `--min-sessions` 个会话样本时拒绝出建议、
   拒绝 `--apply`——没有分布的「校准」还是拍数，只是换了件外衣。

分位取值：p95，向上取整，下限 1。
   覆盖 95% 会话的实际搜索深度；超出者被拦是设计意图（超深搜索应先走 KG
   或交回主会话），不是误伤。

用法：
  python scripts/governance/funnel_calibration.py                  # 只报读数与建议
  python scripts/governance/funnel_calibration.py --min-sessions 20
  python scripts/governance/funnel_calibration.py --apply           # 样本足够才写回配置

退出码：0=读数成功（未改配置） / 1=写回失败 / 2=INPUT_BAD（日志缺失/样本不足/形状错）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

for _s in (__import__("sys").stdout, __import__("sys").stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")
import sys  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
LOG_PATH = ROOT / "logs" / "funnel_enforce.jsonl"
POLICY_PATH = ROOT / "config" / "funnel_policy.json"
POLICY_SCHEMA = "siqqis_core.funnel_policy.v1"
SEARCH_TOOLS = {"search_codebase", "searchcodebase"}
CALIBRATED_LEVELS = (2, 3)  # L1 不限，无需校准
INPUT_BAD = 2


def read_samples() -> tuple[dict[int, dict[str, int]], str]:
    """返回 {level: {sid: max_search_count}}。日志缺失/全空 → 病因，不兜底空分布。"""
    if not LOG_PATH.is_file():
        return {}, f"观测日志不存在: {LOG_PATH}（先让 funnel-enforce-guard 跑一段时间攒样本）"
    per: dict[int, dict[str, int]] = {}
    rows = 0
    for line in LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        rows += 1
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        tool = str(d.get("tool") or "").lower()
        if tool not in SEARCH_TOOLS:
            continue
        sid = str(d.get("sid") or "").strip()
        if not sid:
            continue  # 早期无 sid 的行不能归会话，跳过而非猜
        try:
            level = int(d.get("level"))
            cnt = int(d.get("search_count"))
        except (TypeError, ValueError):
            continue
        bucket = per.setdefault(level, {})
        bucket[sid] = max(bucket.get(sid, 0), cnt)
    if rows == 0:
        return {}, "观测日志为空"
    return per, ""


def _pct(vals: list[int], p: float) -> int:
    """最近秩法（nearest-rank）：返回使「至少 p 比例样本 ≤ 该值」成立的最小样本值。

    21 样本的 p95 → 19（覆盖 20/21=95.2%），不是最大值。
    要覆盖尾部就取 p99 或 max，本工具用 p95 是刻意的：超深搜索应先走 KG 或交回主会话。
    """
    if not vals:
        return 0
    s = sorted(vals)
    return s[min(len(s) - 1, int(len(s) * p))]


def summarize(per: dict[int, dict[str, int]]) -> dict:
    out = {}
    for level in CALIBRATED_LEVELS:
        depths = list((per.get(level) or {}).values())
        n = len(depths)
        if not n:
            out[level] = {"sessions": 0, "state": "insufficient"}
            continue
        out[level] = {
            "sessions": n,
            "max": max(depths),
            "p50": _pct(depths, 0.50),
            "p90": _pct(depths, 0.90),
            "p95": _pct(depths, 0.95),
            "p99": _pct(depths, 0.99),
            "proposed_limit": max(1, math.ceil(_pct(depths, 0.95))),
        }
    return out


def _atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp_fcal")
    os.close(fd)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def apply_calibration(summary: dict, min_sessions: int) -> int:
    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    if str(policy.get("schema") or "") != POLICY_SCHEMA:
        print(f"[INPUT_BAD] 策略真源 schema 不符")
        return INPUT_BAD
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    basis = policy.setdefault("_basis", [])
    changed = []
    for level in CALIBRATED_LEVELS:
        s = summary.get(level) or {}
        if int(s.get("sessions") or 0) < min_sessions:
            print(f"[INPUT_BAD] L{level} 样本 {s.get('sessions')} < {min_sessions} → 拒绝校准（不拍数）")
            return INPUT_BAD
        new_limit = int(s["proposed_limit"])
        old = (policy.get("levels") or {}).get(str(level), {}).get("search_limit")
        if new_limit == old:
            continue
        policy["levels"][str(level)]["search_limit"] = new_limit
        basis.append({"date": stamp,
                      "change": f"L{level} search_limit {old} → {new_limit}",
                      "reason": f"按 funnel 自身口径（search_codebase）会话深度 p95 校准，n={s['sessions']} 会话"})
        changed.append(f"L{level}:{old}→{new_limit}")
    policy["_calibration"] = f"calibrated:{stamp} n={ {lv: (summary.get(lv) or {}).get('sessions') for lv in CALIBRATED_LEVELS} }"
    _atomic_write(POLICY_PATH, json.dumps(policy, ensure_ascii=False, indent=2) + "\n")
    print(f"[apply] 已写回 {POLICY_PATH.name}｜变更 {changed or '无（与 p95 一致）'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按 funnel 自身口径的会话深度分布校准搜索阈值")
    ap.add_argument("--min-sessions", type=int, default=20)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    per, err = read_samples()
    if err:
        print(f"[INPUT_BAD] {err}")
        return INPUT_BAD
    summary = summarize(per)
    print(f"[calibration] 样本：L2={summary[2].get('sessions', 0)} 会话 / L3={summary[3].get('sessions', 0)} 会话"
          f"（门槛 {args.min_sessions}）")
    for level in CALIBRATED_LEVELS:
        s = summary[level]
        if s.get("state") == "insufficient":
            print(f"  L{level}: 无样本 → 不出建议")
        else:
            print(f"  L{level}: n={s['sessions']} max={s['max']} p50={s['p50']} p90={s['p90']} "
                  f"p95={s['p95']} p99={s['p99']} → 建议 limit={s['proposed_limit']}")
    short = [lv for lv in CALIBRATED_LEVELS if int(summary[lv].get("sessions") or 0) < args.min_sessions]
    if short:
        print(f"[INPUT_BAD] L{short} 样本不足门槛 {args.min_sessions} → 只报读数，不出建议、不改配置")
        return INPUT_BAD
    if not args.apply:
        print("[calibration] 只读模式；样本充足。加 --apply 写回配置（会追加 _basis 修订记录）")
        return 0
    return apply_calibration(summary, args.min_sessions)


if __name__ == "__main__":
    sys.exit(main())