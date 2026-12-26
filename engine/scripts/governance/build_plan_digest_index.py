#!/usr/bin/env python3
"""build_plan_digest_index.py — 演进消化索引生成器 · 灵芝·自愈医师 · 2026-09-13 三波

## 为什么要这个 writer
2026-09-08 记忆 `赛博具身观全量链路复查` 明确 P0 规划债：
> "唯一规划债=五官/脊髓/内脏数据源已在 app 别处 fetch 但未桥接具身面"

内脏 = `plan_digest_summary`（天仪 HUD / 具身面消费）。
消费端在 `siqqis_core/src/siqqis_core/services/siqqis/snapshot_core.py:904` 读
`data/governance/plan_digest_index.json`，但该 index **从来没 writer**（NEVER_LANDED）。

## 真数据源（fact · 本轮实测）
`scripts/agent/self_learning_chain.py::cmd_decide` 每次调用会往
`data/sharingan/self_learning/chain_decisions/{ts}_{topic}.json` 写 artifact ·
每个 artifact 含 `digestion_tier` ∈ {digest_now, digest_gated, digest_deferred} ·
`topic_id` · `evidence_refs` · `optional_branch.matched_triggers`。

本 writer **零新数据源** · 只做聚合：扫所有 chain_decisions → 生成 index。

## Schema 与消费端契约（对齐 snapshot_core.py:928-946）
```
{
  "schema_version": "plan_digest_index.v1",
  "updated_at": "2026-09-13T...Z",
  "source_dir": "data/sharingan/self_learning/chain_decisions",
  "entries": [
    {"id","title","digestion_tier","unblock_conditions":[...],"evidence_refs":[...],"created_at"}
  ]
}
```
`digest_gated` 必须有 `unblock_conditions`（`governance_health_misc_checks.py:132` 会校验）·
本 writer 用 `optional_branch.matched_triggers` 作为 unblock 条件；若无则填占位
`["awaiting_new_evidence"]`。

## 用法
    python scripts/governance/build_plan_digest_index.py           # 默认写盘
    python scripts/governance/build_plan_digest_index.py --dry-run # 只打印不落盘
    python scripts/governance/build_plan_digest_index.py --json    # 输出 JSON

## 常驻调度（2026-09-14 已上）
Windows 计划任务 `SIQQIS_PlanDigestIndex` · **每 2 小时**自动跑一次（pythonw.exe 无窗口）。
- 查看：`schtasks /query /tn SIQQIS_PlanDigestIndex /fo LIST /v`
- 手动触发：`schtasks /run /tn SIQQIS_PlanDigestIndex`
- 删除：`schtasks /delete /tn SIQQIS_PlanDigestIndex /f`
- 建任务命令（一次性）：见本行下方“重装”段

实测已验（2026-09-14 02:15）：schtasks /run 后 2 秒内 index mtime 刷新 · LastTaskResult=0 · 下次运行时间 +2h 自动对齐。

不挂 daemon patrol 的取舍（大王定调）：失败域分离——patrol 挂了不影响心跳；index 刷新挂了不影响 daemon；二者各自健康可观测。另多一条好处：index 消失（曾观测到 boot 前无原因不见）自动 2h 内回补。

重装（如需）：
    schtasks /create /f /tn SIQQIS_PlanDigestIndex `
      /tr "\"C:\\Program Files\\Python312\\pythonw.exe\" <母仓>\\scripts\\governance\\build_plan_digest_index.py" `
      /sc HOURLY /mo 2
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = ROOT / "data" / "sharingan" / "self_learning" / "chain_decisions"
OUTPUT_PATH = ROOT / "data" / "governance" / "plan_digest_index.json"
SCHEMA_VERSION = "plan_digest_index.v1"
VALID_TIERS = frozenset({"digest_now", "digest_gated", "digest_deferred"})


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build() -> dict:
    """扫 chain_decisions 生成 index · 不做副作用。"""
    entries = []
    if not SOURCE_DIR.exists():
        return {
            "schema_version": SCHEMA_VERSION,
            "updated_at": _utc_now(),
            "source_dir": str(SOURCE_DIR.relative_to(ROOT)).replace("\\", "/"),
            "entries": [],
            "warning": f"source dir missing: {SOURCE_DIR}",
        }
    for f in sorted(SOURCE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            art = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(art, dict):
            continue
        tier = str(art.get("digestion_tier", "") or "")
        if tier not in VALID_TIERS:
            continue
        # unblock_conditions 派生：优先用 optional_branch.matched_triggers · 兜底占位
        ob = art.get("optional_branch") if isinstance(art.get("optional_branch"), dict) else {}
        ub = [str(x) for x in (ob.get("matched_triggers") or []) if x]
        if tier == "digest_gated" and not ub:
            ub = ["awaiting_new_evidence"]
        evs = [str(x) for x in (art.get("evidence_refs") or []) if x][:8]
        topic = str(art.get("topic_id") or f.stem)
        entries.append({
            "id": topic,
            "title": topic.replace("-", " ")[:80],
            "digestion_tier": tier,
            "unblock_conditions": ub,
            "evidence_refs": evs,
            "diff_judgement": str(art.get("diff_judgement", "") or ""),
            "source_heat": str(art.get("source_heat", "") or ""),
            "created_at": str(art.get("created_at", "") or ""),
            "source_file": f.name,
        })
    counts = {t: 0 for t in VALID_TIERS}
    for e in entries:
        counts[e["digestion_tier"]] += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": _utc_now(),
        "source_dir": str(SOURCE_DIR.relative_to(ROOT)).replace("\\", "/"),
        "counts": counts,
        "entries": entries,
    }


def write_index(idx: dict) -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, OUTPUT_PATH)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印不落盘")
    ap.add_argument("--json", action="store_true", help="stdout 输出 JSON")
    args = ap.parse_args()
    idx = build()
    if args.dry_run:
        if args.json:
            print(json.dumps(idx, ensure_ascii=False, indent=2))
        else:
            print(f"[dry-run] would write {OUTPUT_PATH}")
            print(f"  schema={idx['schema_version']}  entries={len(idx['entries'])}  counts={idx.get('counts')}")
        return 0
    write_index(idx)
    if args.json:
        print(json.dumps({"ok": True, "path": str(OUTPUT_PATH), "counts": idx.get("counts")}, ensure_ascii=False))
    else:
        print(f"[ok] wrote {OUTPUT_PATH}")
        print(f"  schema={idx['schema_version']}  entries={len(idx['entries'])}  counts={idx.get('counts')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
