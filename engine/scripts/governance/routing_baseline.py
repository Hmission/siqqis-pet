#!/usr/bin/env python3
"""routing_baseline.py — 母仓意图→检索命中基准量具（W4.2）。

为什么需要：母仓此前无「首命令命中率 / 平均检索轮数」的可重跑量具，
于是「漏斗好不好」只能靠感觉。本件把它变成读数。

量法（取 manju routing_baseline 机制，意图内容母仓自定，不迁其业务）：
  · 20 条真实意图 × 三档说法：A 自然整句 / B 朴素名词 / C 仓内行话
  · **expect 跑前定死**（本文件 INTENTS 常量），禁事后凑分
  · hit@5 = 首投口径；rank@1；misselect = 命中但 rank>1（排序问题信号）
  · **轮数 = 首个命中的升阶档序号**（1=lite / 2=auto升阶 / 3=全量），全 miss 记 4
  · ladder_bytes = 累计 stdout 字节；第 4 轮被迫读全文**未量**，如实标注不计
  · 分诊：lost_to_ranking（命中但排序靠后）vs not_findable（词表/索引缺口）

读数纪律（manju 11-23 收口档）：
  本件产出是**模型值 / 乐观下界**，**不是 token／credits 真值**，不得替代效率判据。
  每项标 measured / unavailable / blocked。查不到就是查不到，不兜底、不降阈凑绿。

用法：
  python scripts/governance/routing_baseline.py --out data/_tmp_probe/routing.json
  python scripts/governance/routing_baseline.py --tiers 1        # 只跑首投（快）
  python scripts/governance/routing_baseline.py --check-targets  # 只核 expect 目标在盘
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KG_LITE = ROOT / "scripts" / "search" / "kg_query.py"
KG_AUTO = ROOT / "scripts" / "search" / "knowledge_graph_query.py"

# expect 跑前定死。target 必须是盘上真实件，否则量具看不见对象（--check-targets 先核）。
INTENTS: list[dict[str, Any]] = [
    {"id": "R01", "target": "scripts/agent/sync_registry_to_mirrors.py",
     "A": "母仓的专工注册表怎么同步到别的仓", "B": "注册表分发", "C": "sync_registry MIRRORS"},
    {"id": "R02", "target": "scripts/agent/capability_scanner.py",
     "A": "能力清单是怎么扫出来的", "B": "能力扫描器", "C": "__siqqis_core_manifest__ 扫描"},
    {"id": "R03", "target": "config/skill_tree_dimensions.json",
     "A": "技能树的维度定义在哪", "B": "维度真源", "C": "skill_tree_dimensions"},
    {"id": "R04", "target": "scripts/agent/export_ide_assets.py",
     "A": "技能怎么投影到各个宿主", "B": "IDE资产投影", "C": "export_ide_assets 单源多投影"},
    {"id": "R05", "target": "utils/repo_identity.py",
     "A": "怎么判断一个路径属于哪个仓", "B": "仓身份", "C": "repo_id_for_path"},
    {"id": "R06", "target": "scripts/agent/qoder_ledger_bridge.py",
     "A": "宿主会话怎么变成经验台账", "B": "台账桥", "C": "ledger_bridge 物化"},
    {"id": "R07", "target": "scripts/guardian/_steps_sharingan.py",
     "A": "沉淀链是谁在定时跑", "B": "沉淀调度", "C": "_steps_sharingan 168h"},
    {"id": "R08", "target": "scripts/agent/agent_router.py",
     "A": "专工的门禁路由在哪", "B": "门禁路由", "C": "agent_router gate route return"},
    {"id": "R09", "target": "scripts/hooks/validate_compass_registry.py",
     "A": "指南针注册表谁来校验", "B": "指南针校验", "C": "validate_compass_registry"},
    {"id": "R10", "target": ".qoder/hooks/search-depth-precheck.py",
     "A": "搜索次数超限是谁拦的", "B": "搜索配额闸", "C": "search-depth-precheck HB1"},
    {"id": "R11", "target": ".qoder/hooks/funnel-enforce-guard.py",
     "A": "漏斗层级怎么强制", "B": "漏斗层级闸", "C": "funnel_level L3"},
    {"id": "R12", "target": "scripts/governance/doc_root_guard.py",
     "A": "docs根目录能放哪些文件", "B": "文档根白名单", "C": "doc_root_guard --hook"},
    {"id": "R13", "target": "scripts/governance/doc_legacy_baseline.py",
     "A": "文档存量违规怎么分批收敛", "B": "文档存量基线", "C": "doc_legacy_baseline 新件零容忍"},
    {"id": "R14", "target": "scripts/agent/sharingan_register.py",
     "A": "批准的技能怎么安装登记", "B": "技能自登记", "C": "sharingan_register embryo"},
    {"id": "R15", "target": "scripts/agent/task_planner.py",
     "A": "任务依赖图怎么管", "B": "任务DAG", "C": "task_planner TASK_GRAPH_DIR"},
    {"id": "R16", "target": "scripts/governance/efficiency_tracker.py",
     "A": "成本效率质量记分卡在哪", "B": "效率记分卡", "C": "efficiency_tracker EFF-02"},
    {"id": "R17", "target": "services/startup_recovery_manager.py",
     "A": "启动恢复是谁拉起来的", "B": "启动恢复", "C": "startup_recovery heartbeat"},
    {"id": "R18", "target": "scripts/governance/check_repo_registry.py",
     "A": "仓库注册表自身怎么体检", "B": "注册表校验", "C": "check_repo_registry engine_source"},
    {"id": "R19", "target": "scripts/agent/transcript_archive.py",
     "A": "转录怎么分层归档压缩", "B": "转录归档", "C": "transcript_archive hot warm cold"},
    {"id": "R20", "target": "scripts/governance/mind_anchor.py",
     "A": "每轮的心智锚点怎么落盘", "B": "心智锚点", "C": "mind_anchor 五要素"},
]

TIERS = {1: KG_LITE, 2: KG_AUTO}
MISS_ROUND = 4          # 全 miss 记 4（与 manju 同口径）
TOP_N = 5


def check_targets() -> list[str]:
    """量具必须真能看见被测对象：expect 目标不在盘 → 该条基准无效，如实报。"""
    return [i["target"] for i in INTENTS if not (ROOT / i["target"]).exists()]


def _query(tool: Path, term: str, timeout: int) -> tuple[int, str, float]:
    t0 = time.perf_counter()
    try:
        r = subprocess.run([sys.executable, str(tool), "--node", term],
                           cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or ""), time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return -1, "", time.perf_counter() - t0
    except (OSError, subprocess.SubprocessError) as e:
        return -2, f"{type(e).__name__}: {e}", time.perf_counter() - t0


def _rank_of(output: str, target: str) -> int | None:
    """在检索输出里找 target 的名次（按出现顺序的行号计）。找不到返回 None，不猜。"""
    needle = target.replace("\\", "/")
    base = needle.rsplit("/", 1)[-1]
    hits: list[int] = []
    for n, line in enumerate(output.splitlines(), start=1):
        low = line.replace("\\", "/")
        if needle in low or (base and base in low):
            hits.append(n)
    return hits[0] if hits else None


def measure(tiers: list[int], timeout: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for intent in INTENTS:
        for axis in ("A", "B", "C"):
            term = intent[axis]
            ladder_bytes = 0
            rank = None
            hit_tier = None
            tier_trace = []
            for t in tiers:
                tool = TIERS.get(t)
                if tool is None or not tool.exists():
                    tier_trace.append({"tier": t, "state": "unavailable", "reason": "量具不在盘"})
                    continue
                rc, out, dt = _query(tool, term, timeout)
                ladder_bytes += len(out.encode("utf-8", errors="replace"))
                r = _rank_of(out, intent["target"])
                tier_trace.append({"tier": t, "rc": rc, "rank": r, "bytes": len(out.encode("utf-8", errors="replace")),
                                   "seconds": round(dt, 3)})
                if r is not None:
                    rank, hit_tier = r, t
                    break
            rows.append({
                "intent": intent["id"], "axis": axis, "term": term, "target": intent["target"],
                "hit_at_5": rank is not None and rank <= TOP_N,
                "rank": rank, "rounds": hit_tier if hit_tier else MISS_ROUND,
                "misselect": rank is not None and rank > 1,
                "ladder_bytes": ladder_bytes,
                "tiers": tier_trace,
                "state": "measured",
            })
    return {"rows": rows}


def summarize(data: dict[str, Any], tiers: list[int]) -> dict[str, Any]:
    rows = data["rows"]
    out: dict[str, Any] = {
        "_type": "routing_baseline",
        "_reading_class": "model_value_optimistic_lower_bound",
        "_not": "本读数不是 token/credits 真值，不得替代效率判据（manju 11-23 收口档口径）",
        "tiers_run": tiers,
        "intents": len(INTENTS),
        "axes": ["A_natural", "B_plain", "C_jargon"],
        "round4_full_read_bytes": "unavailable（被迫读全文的字节未量，不计入 ladder_bytes）",
    }
    for axis in ("A", "B", "C"):
        sub = [r for r in rows if r["axis"] == axis]
        n = len(sub) or 1
        hit = sum(1 for r in sub if r["hit_at_5"])
        out[axis] = {
            "hit_at_5": f"{hit}/{len(sub)}",
            "hit_rate": round(hit / n, 4),
            "rank_at_1": sum(1 for r in sub if r["rank"] == 1),
            "misselect": sum(1 for r in sub if r["misselect"]),
            "not_findable": sum(1 for r in sub if r["rank"] is None),
            "avg_ladder_bytes": round(sum(r["ladder_bytes"] for r in sub) / n, 1),
        }
    alln = len(rows) or 1
    out["overall"] = {
        "avg_rounds": round(sum(r["rounds"] for r in rows) / alln, 3),
        "round_distribution": {str(k): sum(1 for r in rows if r["rounds"] == k) for k in (1, 2, 3, 4)},
        "total_ladder_bytes": sum(r["ladder_bytes"] for r in rows),
        "lost_to_ranking": sorted({r["intent"] for r in rows if r["misselect"]}),
        "not_findable": sorted({r["intent"] for r in rows if r["rank"] is None}),
    }
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="母仓意图→检索命中基准（模型值，非 token 真值）")
    ap.add_argument("--out", help="读数落盘路径（JSON）")
    ap.add_argument("--tiers", default="1,2", help="跑哪些升阶档，逗号分隔（1=lite,2=auto升阶）")
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--check-targets", action="store_true", help="只核 expect 目标在盘")
    args = ap.parse_args(argv)

    missing = check_targets()
    if missing:
        print(f"[INPUT_BAD] {len(missing)} 个 expect 目标不在盘 → 量具看不见对象，基准无效:")
        for m in missing:
            print("  MISS", m)
        return 2
    if args.check_targets:
        print(f"[ok] {len(INTENTS)} 个 expect 目标全部在盘")
        return 0

    tiers = [int(x) for x in args.tiers.split(",") if x.strip()]
    data = measure(tiers, args.timeout)
    summary = summarize(data, tiers)
    summary["detail"] = data["rows"]
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        p = Path(args.out)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"[out] {p}")
    brief = {k: v for k, v in summary.items() if k != "detail"}
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())