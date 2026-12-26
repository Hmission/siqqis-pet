"""
导出九链低分治理台账。

用途：
- 统一输出当前九链分数、低分子能力、治理建议
- 复核近 30 天新链路是否已由现有能力节点承接
- 为硅炁页面/API/治理巡检提供同一份低分治理清单
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.env_bootstrap import bootstrap

bootstrap(verbose=False)

from siqqis_core.services.kernel_orrery_service import build_capability_genome, compute_chain_scores_ssot

LATEST_CHECK_PATH = BASE_DIR / "data" / "governance" / "latest_check.json"
# ADR-0376 L2：这个「字段级挂接矩阵」实测不存在且仓内无生产者（genome 节点也不携带
# 文件路径 → 无源可导，补生产者等于手编）。2026-09-06 走「退役指针」路线：不再隐默
# 读它，而是在台账里显式开一牌 unavailable（带原因与所需前提），以免空列表被误读成
# 「新链路均未形成压力」。详 docs/platform/NINE_CHAIN_GOVERNANCE_FULL_DIMENSION_SSOT.md §0。
AUDIT_PATH = BASE_DIR / "data" / "governance" / "recent_chain_nine_chain_audit.json"
DEFAULT_OUTPUT = BASE_DIR / "data" / "governance" / "nine_chain_low_score_ledger.json"

CAPABILITY_GUIDANCE: dict[str, dict[str, str]] = {
    "git_governance": {
        "data_source": "data/governance/latest_check.json :: uncommitted_changes.count",
        "governable_by": "治理 dirty worktree、分批提交、收敛无关改动",
        "planned_action": "把未提交文件数降到治理阈值以下，再复跑 governance_health_check",
    },
    "cicd_pipeline": {
        "data_source": "仓库根目录 .github/workflows 是否存在",
        "governable_by": "补最小可运行 GitHub Actions workflow",
        "planned_action": "增加最小 CI 并跑九链治理相关 smoke tests",
    },
    "code_quality": {
        "data_source": "data/governance/latest_check.json :: file_lines.violations",
        "governable_by": "控制超长文件、分解大模块",
        "planned_action": "优先消化 block/warn 文件，避免继续侵蚀开发链",
    },
    "test_coverage": {
        "data_source": "latest 711 modules[].scores.self_verify",
        "governable_by": "补齐 self_verify 与关键回归",
        "planned_action": "核对 711 覆盖是否真实，补 targeted tests 而非堆低价值用例",
    },
    "gate_enforcement": {
        "data_source": "data/governance/latest_check.json :: passed/failed checks",
        "governable_by": "逐项收敛 fail 的治理检查",
        "planned_action": "优先清零 fail 项，再观察治理链回升",
    },
    "eight_dim_eval": {
        "data_source": "data/governance/latest_check.json :: governance_score",
        "governable_by": "收敛失败项与长期 warn",
        "planned_action": "以治理总分为镜像，不直接调算法",
    },
    "auto_repair": {
        "data_source": "由治理检查通过率推导",
        "governable_by": "让 failed checks 减少，自动修复项自然回升",
        "planned_action": "不单独造分，跟随 gate_enforcement 治理",
    },
    "trend_tracking": {
        "data_source": "data/governance/metrics_history.jsonl 的新鲜度与样本量",
        "governable_by": "持续写入治理趋势样本",
        "planned_action": "保证 metrics_history 持续更新，避免治理链停留在低样本态",
    },
    "auto_policy": {
        "data_source": "metrics_history 样本量阈值",
        "governable_by": "补齐趋势样本",
        "planned_action": "达到 >=10 个有效趋势样本，避免长期维持保底分",
    },
    "pipeline_engine": {
        "data_source": "运行时执行样本、业务链健康信号",
        "governable_by": "补执行样本或把新链路真实信号接入 compute_node_health",
        "planned_action": "判断是样本不足还是信号未接线，再做薄接线",
    },
    "vace_integration": {
        "data_source": "创编/审校链路存在性探针",
        "governable_by": "补真实运行信号，而非只看页面存在性",
        "planned_action": "若近期 VACE 能力已接入，补运行态信号进入 health_map",
    },
    "delivery": {
        "data_source": "data/assets/review_editing/projects/*.json 样本数",
        "governable_by": "补交付项目样本与回流信号",
        "planned_action": "确认交付样本是否长期偏弱，并补回流记录",
    },
    "token_economy": {
        "data_source": "data/model_usage_unified.jsonl + data/cost/dispatch/costs/*.jsonl",
        "governable_by": "补 token/cost 样本链路",
        "planned_action": "让 token 计量覆盖真实调用，而不是长期停在无样本保底",
    },
    "network_infra": {
        "data_source": "本地 8000/8001/8099 端口探测",
        "governable_by": "复核服务开放策略与运行基线",
        "planned_action": "明确哪些端口必须常开，避免环境问题长期拉低 infra",
    },
    "audit_log": {
        "data_source": "data/log_index.json + log_alerts size_block/stale",
        "governable_by": "治理日志超限与陈旧文件",
        "planned_action": "清理 oversized/stale log，恢复 audit freshness",
    },
    "session_memory": {
        "data_source": "docs/_cursor_session/<today>.md 新鲜度",
        "governable_by": "保持 session memory 当日落盘",
        "planned_action": "把会话记忆写盘纳入治理节奏",
    },
    "system_state": {
        "data_source": "data/agent_inbox/system_state.json 新鲜度",
        "governable_by": "保持 system_state 按时刷新",
        "planned_action": "避免 system_state 长时间陈旧造成可观测链虚低",
    },
    "sos_visualization": {
        "data_source": "human_review/web_ui/static/js/siqqis_kernel_feed.js 存在性",
        "governable_by": "保持可视化资产与接口同步",
        "planned_action": "仅在资产/接口失配时修复，不单独调分",
    },
    "king_daemon": {
        "data_source": "data/king_evolution/retrospective_state.json",
        "governable_by": "按节奏完成复盘，避免逾期",
        "planned_action": "把复盘逾期纳入信任链日常治理",
    },
    "cognitive_adaptive": {
        "data_source": "memory_bus_health 检查",
        "governable_by": "收敛过期维度与记忆总线陈旧问题",
        "planned_action": "优先处理 memory_bus_health 的 stale dimensions",
    },
}

CHAIN_PRIORITIES = (
    (70.0, "P0"),
    (80.0, "P1"),
    (90.0, "P2"),
    (101.0, "P3"),
)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _priority(score: float | None) -> str:
    if score is None:
        return "P0"
    for upper, label in CHAIN_PRIORITIES:
        if score < upper:
            return label
    return "P3"


def _default_guidance(node_id: str, alert: str | None) -> dict[str, str]:
    return {
        "data_source": "build_capability_genome()/compute_node_health() 聚合结果",
        "governable_by": "补真实运行信号或治理告警源",
        "planned_action": alert or f"复核 {node_id} 的健康信号来源与巡检闭环",
    }


def _load_chain_audit() -> list[dict[str, Any]]:
    """读挂接矩阵；不存在则返回空列表（调用方必须自己开牌，不得把空当结论）。"""
    data = _read_json(AUDIT_PATH)
    chains = data.get("chains")
    return chains if isinstance(chains, list) else []


def _extract_failed_checks(latest_check: dict[str, Any]) -> list[str]:
    checks = latest_check.get("checks")
    if not isinstance(checks, list):
        return []
    return [str(c.get("check")) for c in checks if isinstance(c, dict) and c.get("status") == "fail"]


def build_low_score_ledger() -> dict[str, Any]:
    genome = build_capability_genome()
    chain_scores = compute_chain_scores_ssot(genome)
    latest_check = _read_json(LATEST_CHECK_PATH)
    failed_checks = _extract_failed_checks(latest_check)
    node_map = {str(node["id"]): node for node in genome.get("nodes", []) if isinstance(node, dict) and node.get("id")}

    chain_rows: list[dict[str, Any]] = []
    for chain_id, chain_row in sorted(
        chain_scores.items(), key=lambda item: (item[1].get("score") is None, item[1].get("score") or 0)
    ):
        capabilities = [
            node
            for node in genome.get("nodes", [])
            if isinstance(node, dict)
            and node.get("group") == chain_id
            and not str(node.get("id", "")).startswith("chain_")
        ]
        capabilities_sorted = sorted(
            capabilities,
            key=lambda node: (node.get("health") is None, node.get("health") if node.get("health") is not None else 99),
        )
        capability_rows = []
        for node in capabilities_sorted:
            node_id = str(node["id"])
            guidance = CAPABILITY_GUIDANCE.get(node_id) or _default_guidance(node_id, node.get("alert"))
            capability_rows.append(
                {
                    "capability_id": node_id,
                    "name": node.get("name"),
                    "status": node.get("status"),
                    "health": node.get("health"),
                    "pulse": node.get("pulse"),
                    "blind": bool(node.get("blind")),
                    "alert": node.get("alert"),
                    **guidance,
                }
            )

        score = chain_row.get("score")
        top_risks = [
            row["capability_id"]
            for row in capability_rows
            if isinstance(row.get("health"), (int, float)) and row["health"] < 0.8
        ][:3]
        chain_rows.append(
            {
                "chain_id": chain_id,
                "score": score,
                "blind": bool(chain_row.get("blind")),
                "priority": _priority(score),
                "top_risks": top_risks,
                "capabilities": capability_rows,
            }
        )

    recent_chain_reviews = []
    for entry in _load_chain_audit():
        anchors = []
        weak_anchor_count = 0
        missing_anchor_count = 0
        for capability_id in entry.get("genome_capability_anchors") or []:
            node = node_map.get(str(capability_id))
            if not node:
                missing_anchor_count += 1
                anchors.append(
                    {
                        "capability_id": capability_id,
                        "exists": False,
                        "health": None,
                        "alert": "missing_genome_anchor",
                    }
                )
                continue
            health = node.get("health")
            if isinstance(health, (int, float)) and health < 0.8:
                weak_anchor_count += 1
            anchors.append(
                {
                    "capability_id": capability_id,
                    "exists": True,
                    "health": health,
                    "alert": node.get("alert"),
                }
            )

        if missing_anchor_count > 0:
            status = "missing_anchor"
            action = "先修正审计映射或补 genome 锚点，再讨论评分"
        elif weak_anchor_count > 0:
            status = "anchored_but_weak"
            action = "保持九链/六桥定义不变，优先补 compute_node_health 的真实业务信号"
        else:
            status = "anchored"
            action = "现有锚点已承接，维持聚合表达即可"

        recent_chain_reviews.append(
            {
                "chain_id": entry.get("chain_id"),
                "title": entry.get("title"),
                "primary_nine_chain": entry.get("primary_nine_chain"),
                "status": status,
                "anchor_snapshot": anchors,
                "recommended_action": action,
            }
        )

    summary_rows = [
        {
            "chain_id": row["chain_id"],
            "score": row["score"],
            "priority": row["priority"],
            "top_risks": row["top_risks"],
        }
        for row in chain_rows
    ]

    return {
        "schema_version": "nine_chain_low_score_ledger.v1",
        "generated_at": _iso_now(),
        "sources": {
            "genome": "siqqis_core.services.kernel_orrery_service.build_capability_genome",
            "chain_scores": "siqqis_core.services.kernel_orrery_service.compute_chain_scores_ssot",
            "latest_check": str(LATEST_CHECK_PATH.relative_to(BASE_DIR)).replace("\\", "/"),
            "recent_chain_audit": {
                "path": str(AUDIT_PATH.relative_to(BASE_DIR)).replace("\\", "/"),
                "exists": AUDIT_PATH.exists(),
                "status": "ok" if AUDIT_PATH.exists() else "unavailable_no_producer",
                "note": "字段级挂接矩阵无生产者且无源可导（ADR-0376 L2）；补齐前提=先给 genome 能力节点声明证据文件路径",
            },
        },
        "summary": {
            "governance_score": latest_check.get("governance_score"),
            "failed_checks": failed_checks,
            "lowest_chains": summary_rows[:5],
        },
        "chains": chain_rows,
        "recent_chain_signal_wiring_review": recent_chain_reviews,
        # 空列表不等于「新链路都没形成压力」——必须同时开牌说明为何空。
        "recent_chain_signal_wiring_review_status": (
            "ok" if recent_chain_reviews else {
                "status": "unavailable",
                "reason": "挂接矩阵不存在且无生产者（见 sources.recent_chain_audit）→ 本轮无法判定近 30 天新链路是否对锚点形成真实压力",
                "must_not_be_read_as": "不等于「新链路都没压力」",
            }
        ),
        "verification_sop": [
            "python scripts/governance/governance_health_check.py --full",
            "python scripts/governance/export_nine_chain_low_score_ledger.py --pretty",
            "pytest tests/dashboard/test_siqqis_evolution_history_chain_scores.py tests/platform/test_governance_cross_chain_bridge_health.py tests/platform/test_nine_chain_audit_consistency.py tests/platform/test_nine_chain_low_score_ledger.py -q",
            "GET /api/siqqis/evolution/history",
            "GET /api/siqqis/genome",
            "GET /api/siqqis/execution-stability",
            "GET /api/siqqis_core/patrol/status",
            "http://localhost:8001/settings/siqqis",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export nine-chain low-score governance ledger")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON")
    args = parser.parse_args()

    ledger = build_low_score_ledger()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2 if args.pretty else None) + ("\n" if args.pretty else ""),
        encoding="utf-8",
    )
    print(str(args.output.relative_to(BASE_DIR)).replace("\\", "/"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
