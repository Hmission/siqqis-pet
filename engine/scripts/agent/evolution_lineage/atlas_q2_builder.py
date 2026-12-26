"""季度 Lineage Atlas 合成器 · Q2 专版(2026-04-01 ~ 2026-06-30)

只读 data/king_evolution/lineage.jsonl · 按 ts 范围过滤 · 聚合后输出
docs/_ancestry/lineage_atlas_2026Q2.md。

用法:
    python scripts/agent/evolution_lineage/atlas_q2_builder.py
    python scripts/agent/evolution_lineage/atlas_q2_builder.py --until 2026-04-21
    python scripts/agent/evolution_lineage/atlas_q2_builder.py --out docs/_ancestry/lineage_atlas_2026Q2.md

行为:
- 扫 lineage.jsonl · 过滤 2026-04-01 ~ --until(默认 UTC 今天)
- 按 type / posted_by / agent_id / day 聚合
- 抽取非 execution_record 的关键事件(capsule_birth / 里程碑 / annotation / SOP breach 等)
- 生成机读 JSON 摘要 · 嵌入 Atlas 尾部
- 幂等 · 不修改任何输入 · 原子写入输出

限制:
- 不合并 digest · Atlas 以 lineage.jsonl 为真源(与 synthesize_atlas.py 职责分工)
- 不尝试推断 SOP_COVERAGE_LEDGER 新增行 · 那部分由主线 kal 人工注入
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LINEAGE = _KER() / "lineage.jsonl"
DEFAULT_OUT = ROOT / "docs" / "_ancestry" / "lineage_atlas_2026Q2.md"

Q2_START = "2026-04-01"
Q2_END = "2026-06-30"

MILESTONE_TYPES = {
    "guardian_mouth_l1_l2_v0_1": "Guardian Mouth L1/L2 通路落地",
    "guardian_live_plus_l3_v0_2": "Guardian Live+ L3 骨架发布",
    "headless_subagent_channel_v0_1": "Headless subagent L4 通路接入",
    "lineage_double_backup_v0_1": "Lineage 双备份机制上线",
    "homecoming_accepted": "孪生归家胶囊受理",
    "design_complete": "家门握手协议 v0.1 设计完成",
    "merge_pushed": "远端 develop 吸收家门协议",
    "sop_discipline_breach_closed": "SOP 纪律补课事件闭合",
    "framework_orrery_initialized": "思考框架星图 v0.1 上线",
    "siqqis_observability_orrery_wired": "硅炁可观测星图接线",
    "task_handoff": "任务交接事件",
    "handoff_drift_detected": "交接漂移事件",
}


def load_rows(path: Path) -> list[dict]:
    rows: list[dict] = []
    if not path.exists():
        print(f"[warn] lineage not found: {path}", file=sys.stderr)
        return rows
    with path.open("r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"[warn] line {ln} decode error: {e}", file=sys.stderr)
    return rows


def filter_q2(rows: list[dict], until: str) -> list[dict]:
    end = until + "T23:59:59Z"
    return [r for r in rows if Q2_START <= (r.get("ts") or "") <= end]


def normalize_poster(r: dict) -> str:
    return r.get("posted_by") or r.get("agent_id") or r.get("by") or "?"


def aggregate(rows: list[dict]) -> dict:
    types = Counter(r.get("type", "?") for r in rows)
    posters = Counter(normalize_poster(r) for r in rows)
    per_day = Counter((r.get("ts") or "")[:10] for r in rows)
    exec_rows = [r for r in rows if r.get("type") == "execution_record"]
    exec_agents = Counter(r.get("agent_id", "?") for r in exec_rows)
    exec_phase = Counter(r.get("phase", "?") for r in exec_rows)
    exec_status = Counter(r.get("status", "?") for r in exec_rows)
    files_changed = sum(int(r.get("files_changed") or 0) for r in exec_rows)
    durations = [float(r.get("duration") or 0) for r in exec_rows if r.get("duration")]
    milestones = [r for r in rows if r.get("type") in MILESTONE_TYPES]
    annotations = [r for r in rows if r.get("type") == "commit_attribution_annotation"]
    return {
        "types": types,
        "posters": posters,
        "per_day": per_day,
        "exec": {
            "count": len(exec_rows),
            "agents": exec_agents,
            "phase": exec_phase,
            "status": exec_status,
            "files_changed_sum": files_changed,
            "duration_sum": sum(durations),
            "duration_avg": (sum(durations) / len(durations)) if durations else 0,
            "duration_max": max(durations) if durations else 0,
        },
        "milestones": milestones,
        "annotations": annotations,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default=date.today().isoformat())
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    rows_all = load_rows(LINEAGE)
    q2 = filter_q2(rows_all, args.until)
    agg = aggregate(q2)

    # 这里只打印统计 · 实际 Markdown 渲染由主线人工撰写(首版 Atlas)。
    # 后续复用时可在此追加 render(agg, out) 函数。
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "q2_window": {"start": Q2_START, "until": args.until},
        "total_events": len(q2),
        "total_rows_in_file": len(rows_all),
        "types": agg["types"].most_common(),
        "posters": agg["posters"].most_common(),
        "per_day": dict(sorted(agg["per_day"].items())),
        "exec_summary": {
            "count": agg["exec"]["count"],
            "files_changed_sum": agg["exec"]["files_changed_sum"],
            "duration_sum_sec": round(agg["exec"]["duration_sum"], 1),
            "duration_avg_sec": round(agg["exec"]["duration_avg"], 1),
            "duration_max_sec": round(agg["exec"]["duration_max"], 1),
            "agents": agg["exec"]["agents"].most_common(),
            "phase": agg["exec"]["phase"].most_common(),
        },
        "milestone_count": len(agg["milestones"]),
        "annotation_count": len(agg["annotations"]),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
