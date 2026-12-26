"""SIQQIS_CORE 自进化主闭环编排器（P3.1）。

将散落的各段串成完整闭环：
  感知(gate perception) → 评估(governance_check) → 建议(evolution_suggest)
  → 审批(大王) → 执行 → 验证(spot_check) → 积累(lineage) → 评分变化(711)
  → 回写(knowledge_graph/rules)

可独立运行诊断，也可被 daemon 周期调用。

用法：
  python scripts/agent/evolution_main_loop.py --status     # 闭环状态
  python scripts/agent/evolution_main_loop.py --cycle      # 运行一轮闭环检查
  python scripts/agent/evolution_main_loop.py --json       # 输出 JSON 报告
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# C11 修复（2026-09-19）：get_data_root 前先 bootstrap，防 env 未注入时静默回退本地路径
from utils.env_bootstrap import bootstrap as _env_bootstrap  # noqa: E402

_env_bootstrap(verbose=False)


EVOLUTION_STAGES = [
    "perceive",  # gate perception 收集态势
    "evaluate",  # governance_health_check 评估
    "suggest",  # daemon evolution_suggest 生成建议
    "approve",  # 大王审批
    "execute",  # 建议执行
    "verify",  # spot_check 验证
    "accumulate",  # lineage 积累
    "score",  # 711_maturity 评分变化
    "writeback",  # knowledge_graph/rules 回写
]


def check_stage_health() -> dict[str, dict]:
    """Check each stage of the evolution main loop."""
    stages = {}

    # 1. perceive: gate perception
    stages["perceive"] = _check_perceive()
    # 2. evaluate: governance_health_check
    stages["evaluate"] = _check_evaluate()
    # 3. suggest: evolution suggest
    stages["suggest"] = _check_suggest()
    # 4. approve: lineage entries with accept/reject
    stages["approve"] = _check_approve()
    # 5. execute: applied lineage entries
    stages["execute"] = _check_execute()
    # 6. verify: spot_check traces
    stages["verify"] = _check_verify()
    # 7. accumulate: lineage file
    stages["accumulate"] = _check_accumulate()
    # 8. score: 711 maturity scores
    stages["score"] = _check_score()
    # 9. writeback: rule/knowledge changes
    stages["writeback"] = _check_writeback()

    return stages


def _check_perceive() -> dict:
    from utils.storage_roots import get_king_evolution_root as _gk
    # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 BASE_DIR / "data" / "king_evolution"
    path = _gk() / "kernel_judgment.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {"status": "active", "detail": f"governance_score={data.get('governance_score', '?')}"}
        except Exception:
            pass
    return {"status": "weak", "detail": "kernel_judgment.json 缺失或不可读"}


def _check_evaluate() -> dict:
    path = BASE_DIR / "data" / "governance" / "latest_check.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            ts = data.get("timestamp", "")
            score = data.get("governance_score", 0)
            return {"status": "active", "detail": f"score={score}, last={ts[:19]}"}
        except Exception:
            pass
    return {"status": "broken", "detail": "latest_check.json 缺失"}


def _check_suggest() -> dict:
    from scripts.agent.evolution_lineage import _read_all

    entries = _read_all()
    pending = [e for e in entries if e.get("status") == "pending"]
    return {
        "status": "active" if entries else "empty",
        "detail": f"total={len(entries)}, pending={len(pending)}",
    }


def _check_approve() -> dict:
    from scripts.agent.evolution_lineage import _read_all

    entries = _read_all()
    # 应用后 status 变为 applied/evaluated，不能只看 status==accepted
    ever_accepted = sum(1 for e in entries if e.get("accepted") is True)
    rejected = sum(1 for e in entries if e.get("accepted") is False)
    if ever_accepted + rejected > 0:
        return {"status": "active", "detail": f"accepted={ever_accepted}, rejected={rejected}"}
    return {"status": "empty", "detail": "无审批记录"}


def _check_execute() -> dict:
    from scripts.agent.evolution_lineage import _read_all

    entries = _read_all()
    applied = sum(1 for e in entries if e.get("applied_at") or e.get("status") in ("applied", "evaluated"))
    if applied > 0:
        return {"status": "active", "detail": f"applied_or_evaluated={applied}"}
    return {"status": "empty", "detail": "无已执行建议"}


def _check_verify() -> dict:
    spot_check_log = BASE_DIR / "data" / "governance" / "spot_check_traces.jsonl"
    feedback_log = BASE_DIR / "siqqis_core" / "feedback_events.jsonl"

    if spot_check_log.exists():
        try:
            lines = spot_check_log.read_text(encoding="utf-8").strip().split("\n")
            valid = [l for l in lines if l.strip()]
            if valid:
                last = json.loads(valid[-1])
                overall = last.get("overall", "?")
                ts = last.get("timestamp", "")[:16]
                return {
                    "status": "active",
                    "detail": f"{len(valid)} traces, last={overall}@{ts}",
                    "evidence": spot_check_log.name,
                }
        except Exception:
            return {"status": "active", "detail": f"found: {spot_check_log.name}"}

    if feedback_log.exists():
        return {"status": "weak", "detail": f"仅有 feedback_events，无 spot_check traces"}

    return {"status": "weak", "detail": "spot_check 痕迹不存在"}


def _check_accumulate() -> dict:
    # 2026-09-17 P1 修：旧读手走 get_king_evolution_root()（热根 _hot_data/...），而 lineage 写手
    # evolution_lineage.py 当时走 get_data_root()（冷根 data/...）→ 同账本两地址，实账户 21 条
    # （accepted=14、当日仍在写）被判“不存在（D8 断链）”。
    # 今日收口：写手已按 ADR-0380（king_evolution 域真身=热根）迁回热根、存量 21 条已迁入；
    # 本读手取写手自己的 LINEAGE_FILE 常量，两端自动同根（本文件 approve/execute 段已 import 同模块）。
    from scripts.agent.evolution_lineage import LINEAGE_FILE as _lineage_file

    lineage_path = Path(_lineage_file)
    if lineage_path.exists():
        try:
            lines = lineage_path.read_text(encoding="utf-8").strip().split("\n")
            return {"status": "active", "detail": f"{len(lines)} entries"}
        except Exception:
            pass
    return {"status": "broken", "detail": "lineage.jsonl 不存在（D8 断链）"}


def _check_score() -> dict:
    path = BASE_DIR / "data" / "governance" / "711_maturity_scores.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            avg = data.get("average_percentage", 0)
            return {"status": "active", "detail": f"avg={avg}%"}
        except Exception:
            pass
    return {"status": "broken", "detail": "711 分数文件缺失"}


def _check_writeback() -> dict:
    metrics_history = BASE_DIR / "data" / "governance" / "governance_metrics_history.jsonl"
    if metrics_history.exists():
        try:
            lines = metrics_history.read_text(encoding="utf-8").strip().split("\n")
            if len(lines) > 1:
                return {"status": "active", "detail": f"{len(lines)} history entries"}
        except Exception:
            pass
    return {"status": "weak", "detail": "回写证据不足"}


def compute_loop_health(stages: dict[str, dict]) -> dict:
    """Compute overall evolution loop health."""
    total = len(stages)
    active = sum(1 for s in stages.values() if s["status"] == "active")
    broken = sum(1 for s in stages.values() if s["status"] == "broken")
    weak = sum(1 for s in stages.values() if s["status"] in ("weak", "empty"))

    if broken > 0:
        overall = "broken"
    elif weak > total * 0.5:
        overall = "weak"
    elif active >= total * 0.7:
        overall = "healthy"
    else:
        overall = "partial"

    completeness_pct = round(active / total * 100, 1) if total > 0 else 0

    breakpoints = []
    for i, stage_name in enumerate(EVOLUTION_STAGES):
        if stage_name in stages and stages[stage_name]["status"] in ("broken", "empty"):
            breakpoints.append(stage_name)

    empty = sum(1 for s in stages.values() if s["status"] == "empty")

    return {
        "overall": overall,
        "active_stages": active,
        "active_count": active,
        "weak_count": weak,
        "empty_count": empty,
        "total_stages": total,
        "completeness_pct": completeness_pct,
        "broken_stages": [s for s, d in stages.items() if d["status"] == "broken"],
        "weak_stages": [s for s, d in stages.items() if d["status"] in ("weak", "empty")],
        "breakpoints": breakpoints,
    }


def generate_report() -> dict:
    stages = check_stage_health()
    health = compute_loop_health(stages)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "loop_health": health,
        "stages": stages,
        "evolution_stages_order": EVOLUTION_STAGES,
    }


def main():
    parser = argparse.ArgumentParser(description="自进化主闭环编排器")
    parser.add_argument("--status", action="store_true", help="显示闭环状态")
    parser.add_argument("--cycle", action="store_true", help="运行一轮闭环检查")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    report = generate_report()

    if args.json:
        output_path = BASE_DIR / "data" / "governance" / "evolution_loop_health.json"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"报告已写入: {output_path}")

    health = report["loop_health"]
    print(f"\n自进化主闭环状态: {health['overall'].upper()}")
    print(f"  闭合度: {health['completeness_pct']}% ({health['active_stages']}/{health['total_stages']})")
    if health["broken_stages"]:
        print(f"  断裂: {', '.join(health['broken_stages'])}")
    if health["weak_stages"]:
        print(f"  薄弱: {', '.join(health['weak_stages'])}")
    print()
    for stage in EVOLUTION_STAGES:
        info = report["stages"].get(stage, {})
        status = info.get("status", "?")
        icon = {"active": "+", "weak": "~", "empty": ".", "broken": "X"}.get(status, "?")
        print(f"  [{icon}] {stage:12s} | {status:7s} | {info.get('detail', '')}")


if __name__ == "__main__":
    main()
