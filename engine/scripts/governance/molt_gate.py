#!/usr/bin/env python3
"""Molt Gate · 器官退化通道 V1（SIQQIS_CYBER_MOLT_PLAN_20260921 P1-1）。

器官生命周期四态（capability_manifest.capabilities[].lifecycle · 星图投影透传）：
  active  · 运行在岗（缺省态）
  dormant · 程序判「无代谢」：无拓扑入边（无人消费/观测）且 truth_source ≥ idle 天无提交，
            或 truth_source 文件本身缺失（最强退场信号）
  decay   · 大王/主体圈定的退场评审中（本工具**只列候选不判 decay**——人裁决）
  removed · 删登记+删文档+删代码三同步后由登记面移除（本工具**不删任何东西**）

蜕皮三课·课一（删链路比加开关彻底）的落地约束：
  · 判定纯程序侧零新采集：拓扑入边（starmap edges.jsonl）+ 真源 git 最后提交时间；
  · 默认 dry-run；--apply 仅写 manifest 的 lifecycle/dormant_since/molt_gate 留痕，
    随后需重建星图投影（build_starmap_projection.py）让 nodes.jsonl 同步；
  · 幂等：非 active 态不再重复报；
  · 负守卫：有入边（被消费/被观测/被依赖）的能力永不入 dormant。

用法：
  python scripts/governance/molt_gate.py                    # dry-run 候选清单
  python scripts/governance/molt_gate.py --idle-days 28
  python scripts/governance/molt_gate.py --apply            # 写 manifest（不含删任何东西）
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "config" / "capability_manifest.json"
EDGES_JSONL = ROOT / "data" / "starmap" / "edges.jsonl"

LIFECYCLE_STATES = ("active", "dormant", "decay", "removed")
DEFAULT_IDLE_DAYS = 28


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _iso_z(dt: _dt.datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _iter_caps(manifest: Dict[str, Any]) -> Iterator[tuple[str, Dict[str, Any]]]:
    for dim_name, dim in (manifest.get("dimensions") or {}).items():
        for cap in dim.get("capabilities") or []:
            yield dim_name, cap


def _load_in_degree() -> Counter:
    """capability ref -> 指向它的边数（被消费/观测/依赖，任何入边都算活性拓扑）。"""
    deg: Counter = Counter()
    if not EDGES_JSONL.exists():
        return deg
    for line in EDGES_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(e.get("to_kind") or "") == "capability" and e.get("to"):
            deg[str(e["to"])] += 1
    return deg


def _git_last_commit_days(rel_path: str) -> Optional[float]:
    """真源最后 git 提交距今天数；从未提交返回 None（调用方走 mtime/缺失分支）。"""
    out = subprocess.run(
        ["git", "log", "-1", "--format=%cI", "--", rel_path],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    line = (out.stdout or "").strip()
    if not line:
        return None
    try:
        dt = _dt.datetime.fromisoformat(line)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return (_utc_now() - dt).total_seconds() / 86400.0


def _mtime_days(abs_path: Path) -> float:
    return (_utc_now() - _dt.datetime.fromtimestamp(abs_path.stat().st_mtime, _dt.timezone.utc)).total_seconds() / 86400.0


def _idle_days_of(rel_path: str) -> tuple[Optional[float], str]:
    """返回 (days, evidence)。file 缺失 = (None, 'truth_source_missing')。"""
    p = ROOT / rel_path if rel_path else None
    if not rel_path or not p.exists():
        return None, "truth_source_missing"
    days = _git_last_commit_days(rel_path)
    if days is None:
        return _mtime_days(p), "mtime(untracked)"
    return days, "git_last_commit"


def scan(idle_days: int = DEFAULT_IDLE_DAYS) -> List[Dict[str, Any]]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    in_deg = _load_in_degree()
    now = _utc_now()
    candidates: List[Dict[str, Any]] = []
    for dim, cap in _iter_caps(manifest):
        lc = str(cap.get("lifecycle") or "active")
        if lc != "active":
            continue  # 幂等：已 dormant/decay/removed 不再报
        ref = str(cap.get("id") or "")
        if not ref:
            continue
        file_rel = str(cap.get("file") or "")
        days, evidence = _idle_days_of(file_rel)
        deg = int(in_deg.get(ref, 0))
        missing = evidence == "truth_source_missing"
        # dormant 判定：无拓扑入边 AND（真源缺失 OR 真源 ≥idle 天无代谢）
        if deg == 0 and (missing or (days is not None and days >= idle_days)):
            candidates.append(
                {
                    "ref": ref,
                    "dimension": dim,
                    "file": file_rel,
                    "in_degree": deg,
                    "idle_days": None if days is None else round(days, 1),
                    "evidence": evidence,
                    "tier": cap.get("tier", ""),
                    "reason": "truth_source_missing" if missing else f"idle>={idle_days}d",
                }
            )
    candidates.sort(key=lambda c: (c["reason"] != "truth_source_missing", -(c["idle_days"] or 0)))
    return candidates


def apply_dormant(candidates: List[Dict[str, Any]]) -> int:
    """写 manifest：候选 capability 置 lifecycle=dormant + dormant_since + molt_gate 留痕。

    本函数不删除任何文件——removed 态是删登记+文档+代码三同步的人工动作（大王裁决）。
    """
    if not candidates:
        return 0
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    refs = {c["ref"] for c in candidates}
    now_z = _iso_z(_utc_now())
    marked = 0
    for _dim, cap in _iter_caps(manifest):
        if str(cap.get("id") or "") in refs and str(cap.get("lifecycle") or "active") == "active":
            cap["lifecycle"] = "dormant"
            cap["dormant_since"] = now_z
            cap["molt_gate"] = {
                "marked_at": now_z,
                "reason": "no_in_edges_and_idle_truth_source",
                "evidence": "starmap_edges+git_last_commit",
                "plan": "SIQQIS_CYBER_MOLT_PLAN_20260921 P1-1",
            }
            marked += 1
    MANIFEST.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return marked


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Molt Gate · 器官退化通道（蜕皮方案 P1-1）")
    ap.add_argument("--idle-days", type=int, default=DEFAULT_IDLE_DAYS)
    ap.add_argument("--apply", action="store_true", help="写 manifest 置 dormant（默认 dry-run）")
    args = ap.parse_args(argv)

    candidates = scan(idle_days=args.idle_days)
    print(f"[molt-gate] dormant candidates: {len(candidates)} (idle>={args.idle_days}d & no in-edges)")
    for c in candidates:
        print(
            f"  [{'MISSING' if c['reason']=='truth_source_missing' else 'IDLE':>7}] "
            f"{c['ref']:<50} dim={c['dimension']:<18} days={c['idle_days']} in_deg={c['in_degree']}"
        )
    if not candidates:
        print("  (none — 器官全部有代谢或有拓扑消费)")
        return 0

    if not args.apply:
        print("\nDRY-RUN only. --apply 写 capability_manifest（lifecycle=dormant），随后重建星图投影。")
        return 0

    marked = apply_dormant(candidates)
    print(f"\nOK marked {marked} capabilities -> dormant (manifest updated)")
    print("NEXT: python siqqis_core/src/siqqis_core/scripts/governance/build_starmap_projection.py  # 重建投影同步 nodes.jsonl")
    print("NOTE: decay/removed 由大王圈定（curator 周报候选），本工具只做程序侧 dormant。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
