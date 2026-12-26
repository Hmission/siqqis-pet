"""
治理深化引擎 — E17-E21 八大板块对齐

E17: 新能力接入检查清单（执行者→监督者→审计者三角）
E18: 32B定期审计任务调度
E19: 纪检升级（违规追踪+问责建议）
E20: 程序化督查考核（排名+通报+趋势）
E21: 执行链下沉（识别可程序化的智能体工作）

用法:
  python scripts/governance/governance_deepening.py --onboarding-check   # E17 新能力检查
  python scripts/governance/governance_deepening.py --audit-schedule      # E18 审计计划
  python scripts/governance/governance_deepening.py --discipline-check    # E19 纪检
  python scripts/governance/governance_deepening.py --assessment          # E20 督查考核
  python scripts/governance/governance_deepening.py --chain-analysis      # E21 执行链分析
  python scripts/governance/governance_deepening.py --full                # 全量
"""

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


# ─── E17: 新能力接入检查清单 ──────────────────────────────


def onboarding_check() -> dict:
    """检查每个脚本/能力是否有完整的三角：执行者→监督者→审计者。"""
    scripts_dir = BASE_DIR / "scripts"
    capability_map = {}

    for py in sorted(scripts_dir.glob("*.py")):
        content = py.read_text(encoding="utf-8", errors="replace")[:500]

        has_cli = "argparse" in content or "if __name__" in content
        has_test = False
        test_candidates = [
            BASE_DIR / "tests" / f"test_{py.name}",
            BASE_DIR / "tests" / "platform" / f"test_{py.name}",
        ]
        for tc in test_candidates:
            if tc.exists():
                has_test = True
                break

        has_governance_hook = py.name in [
            "build_all_indexes.py",
            "doc_governance_sync.py",
            "dna_consistency_check.py",
            "cache_expiry.py",
        ]

        is_called_by_router = False
        router_path = BASE_DIR / "scripts" / "agent_router.py"
        if router_path.exists():
            router_content = router_path.read_text(encoding="utf-8", errors="replace")
            if py.name in router_content:
                is_called_by_router = True

        capability_map[py.name] = {
            "has_cli": has_cli,
            "has_test": has_test,
            "has_governance_hook": has_governance_hook,
            "called_by_router": is_called_by_router,
            "triangle_complete": has_cli and (has_test or has_governance_hook),
        }

    incomplete = {k: v for k, v in capability_map.items() if not v["triangle_complete"]}
    orphans = {k: v for k, v in capability_map.items() if not v["called_by_router"] and not v["has_governance_hook"]}

    return {
        "total_scripts": len(capability_map),
        "triangle_complete": sum(1 for v in capability_map.values() if v["triangle_complete"]),
        "incomplete_count": len(incomplete),
        "orphan_count": len(orphans),
        "incomplete_scripts": list(incomplete.keys())[:15],
        "orphan_scripts": list(orphans.keys())[:15],
    }


# ─── E18: 32B定期审计任务 ─────────────────────────────


def audit_schedule() -> dict:
    """生成32B审计任务计划（基于当前治理状态）。"""
    tasks = []

    doc_script = BASE_DIR / "scripts" / "doc_governance.py"
    if doc_script.exists():
        tasks.append(
            {
                "id": "AUDIT-DOC-DFORMAT",
                "name": "D-FORMAT合规审计",
                "model": "32b",
                "frequency": "daily",
                "command": f"python {doc_script} --fix-dformat",
                "description": "32B检查所有文档的D-FORMAT头合规性",
            }
        )

    code_script = BASE_DIR / "scripts" / "code_governance.py"
    if code_script.exists():
        tasks.append(
            {
                "id": "AUDIT-CODE-HYGIENE",
                "name": "代码卫生审计",
                "model": "32b",
                "frequency": "daily",
                "command": f"python {code_script} --self-describe",
                "description": "32B检查代码文件自描述头完整性",
            }
        )

    rule_script = BASE_DIR / "scripts" / "rule_conflict_detector.py"
    if rule_script.exists():
        tasks.append(
            {
                "id": "AUDIT-RULE-CONFLICT",
                "name": "规则冲突审计",
                "model": "32b",
                "frequency": "weekly",
                "command": f"python {rule_script} --json",
                "description": "32B检查.mdc规则间的冲突和矛盾",
            }
        )

    dna_script = BASE_DIR / "scripts" / "dna_consistency_check.py"
    if dna_script.exists():
        tasks.append(
            {
                "id": "AUDIT-DNA-CONSISTENCY",
                "name": "DNA一致性审计",
                "model": "32b",
                "frequency": "daily",
                "command": f"python {dna_script} --json",
                "description": "32B检查核心文档版本和依赖一致性",
            }
        )

    return {"audit_tasks": tasks, "total": len(tasks)}


# ─── E19: 纪检 ──────────────────────────────────────


def discipline_check() -> dict:
    """纪检监督：检查规则违反记录和执行质量。"""
    issues = []

    pitfalls_path = BASE_DIR / "data" / "agent_memory" / "pitfalls.json"
    if pitfalls_path.exists():
        try:
            pitfalls = json.loads(pitfalls_path.read_text(encoding="utf-8"))
            if isinstance(pitfalls, list):
                patterns = pitfalls
            else:
                patterns = pitfalls.get("patterns", [])
            high_sev = [p for p in patterns if isinstance(p, dict) and p.get("severity") in ("high", "critical")]
            issues.append(
                {
                    "type": "pitfalls",
                    "total": len(patterns),
                    "high_severity": len(high_sev),
                    "top_issues": [p.get("id", "?") for p in high_sev[:5]],
                }
            )
        except (json.JSONDecodeError, OSError):
            pass

    chain_logs_dir = BASE_DIR / "data" / "chain_logs"
    if chain_logs_dir.exists():
        failed_chains = 0
        total_chains = 0
        for f in sorted(chain_logs_dir.glob("*.jsonl"))[-20:]:
            try:
                for line in f.read_text(encoding="utf-8", errors="replace").strip().split("\n"):
                    if not line.strip():
                        continue
                    entry = json.loads(line)
                    total_chains += 1
                    if entry.get("status") == "failed":
                        failed_chains += 1
            except (json.JSONDecodeError, OSError):
                continue

        if total_chains > 0:
            issues.append(
                {
                    "type": "execution_quality",
                    "total_chains": total_chains,
                    "failed_chains": failed_chains,
                    "failure_rate": round(failed_chains / total_chains * 100, 1),
                }
            )

    thinking_quality_path = BASE_DIR / "data" / "governance" / "thinking_quality.json"
    if thinking_quality_path.exists():
        try:
            tq = json.loads(thinking_quality_path.read_text(encoding="utf-8"))
            issues.append(
                {
                    "type": "thinking_quality",
                    "avg_score": tq.get("average_score", 0),
                    "total_audits": tq.get("total_audits", 0),
                }
            )
        except (json.JSONDecodeError, OSError):
            pass

    return {"discipline_issues": issues, "total_issues": len(issues)}


# ─── E20: 督查考核 ──────────────────────────────────


def assessment() -> dict:
    """程序化督查考核：模块排名+趋势。"""
    maturity_path = BASE_DIR / "data" / "governance" / "711_maturity_scores.json"
    if not maturity_path.exists():
        return {"error": "711_maturity_scores.json not found"}

    try:
        scores = json.loads(maturity_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"error": "parse_failed"}

    modules = scores.get("modules", scores.get("scores", {}))
    rankings = []
    if isinstance(modules, dict):
        for mod_name, mod_data in modules.items():
            if isinstance(mod_data, dict):
                pct = mod_data.get("percent", mod_data.get("score", 0))
                rating = mod_data.get("rating", "?")
            else:
                pct = mod_data if isinstance(mod_data, (int, float)) else 0
                rating = "?"
            rankings.append({"module": mod_name, "percent": pct, "rating": rating})
    elif isinstance(modules, list):
        for item in modules:
            if isinstance(item, dict):
                rankings.append(
                    {
                        "module": item.get("module", item.get("name", "?")),
                        "percent": item.get("percent", item.get("score", 0)),
                        "rating": item.get("rating", "?"),
                    }
                )

    rankings.sort(key=lambda x: x["percent"], reverse=True)

    return {
        "average_percent": scores.get("average_percent", 0),
        "rankings": rankings,
        "top_performers": [r["module"] for r in rankings[:3]],
        "needs_improvement": [r["module"] for r in rankings if r["percent"] < 60],
    }


# ─── E21: 执行链下沉分析 ──────────────────────────────


def chain_analysis() -> dict:
    """分析哪些智能体工作可以下沉到程序层自动执行。"""
    candidates = []

    chain_map_path = BASE_DIR / "data" / "chain_map.json"
    if chain_map_path.exists():
        try:
            chains = json.loads(chain_map_path.read_text(encoding="utf-8"))
            for chain in chains:
                if chain.get("automation_level") in ("full", "high"):
                    candidates.append(
                        {
                            "chain": chain.get("name", "?"),
                            "current_automation": chain.get("automation_level"),
                            "agent": chain.get("primary_agent", "?"),
                            "suggestion": "Already automated or nearly so",
                        }
                    )
                elif chain.get("automation_level") == "medium":
                    candidates.append(
                        {
                            "chain": chain.get("name", "?"),
                            "current_automation": "medium",
                            "agent": chain.get("primary_agent", "?"),
                            "suggestion": "Candidate for further automation",
                        }
                    )
        except (json.JSONDecodeError, OSError):
            pass

    auto_gov_candidates = [
        {"task": "D-FORMAT检查", "current": "MoE deferred", "target": "32B auto-audit"},
        {"task": "缓存过期清理", "current": "daemon periodic", "target": "fully_automated"},
        {"task": "日志轮转", "current": "daemon periodic", "target": "fully_automated"},
        {"task": "告警去重", "current": "log_governance.py", "target": "fully_automated"},
        {"task": "DNA一致性检查", "current": "auto_governance", "target": "fully_automated"},
        {"task": "知识图谱清理", "current": "manual", "target": "daemon periodic"},
        {"task": "向量索引刷新", "current": "build_all_indexes", "target": "hook triggered"},
    ]

    return {
        "chain_candidates": candidates[:10],
        "auto_governance_candidates": auto_gov_candidates,
        "total_candidates": len(candidates) + len(auto_gov_candidates),
    }


def full_deepening() -> dict:
    """全量治理深化。"""
    return {
        "onboarding": onboarding_check(),
        "audit_schedule": audit_schedule(),
        "discipline": discipline_check(),
        "assessment": assessment(),
        "chain_analysis": chain_analysis(),
    }


def main():
    parser = argparse.ArgumentParser(description="Governance Deepening Engine (E17-E21)")
    parser.add_argument("--onboarding-check", action="store_true")
    parser.add_argument("--audit-schedule", action="store_true")
    parser.add_argument("--discipline-check", action="store_true")
    parser.add_argument("--assessment", action="store_true")
    parser.add_argument("--chain-analysis", action="store_true")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()

    if args.onboarding_check:
        result = onboarding_check()
    elif args.audit_schedule:
        result = audit_schedule()
    elif args.discipline_check:
        result = discipline_check()
    elif args.assessment:
        result = assessment()
    elif args.chain_analysis:
        result = chain_analysis()
    elif args.full:
        result = full_deepening()
    else:
        result = full_deepening()

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
