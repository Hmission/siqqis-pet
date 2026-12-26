"""SIQQIS_CORE 技能自动提取引擎（P3.2 自编程）。

从高频 return 模式、pitfall 集合、成功链路模式中自动提取候选 SKILL.md。
生成后需大王审批，审批通过后写入 .cursor/skills/。

用法：
  python scripts/agent/skill_auto_generator.py --scan        # 扫描候选技能
  python scripts/agent/skill_auto_generator.py --generate    # 生成候选 SKILL.md
  python scripts/agent/skill_auto_generator.py --json        # JSON 报告
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

ROUTING_LOG = _KER() / "agent_routing_log.jsonl"
PITFALLS_FILE = BASE_DIR / "data" / "agent_memory" / "pitfalls.json"  # ADR-0383 C6: 唯一真身
CHAIN_LOGS_DIR = BASE_DIR / "data" / "chain_logs"
SKILLS_DIR = BASE_DIR / ".cursor" / "skills"
CANDIDATES_DIR = BASE_DIR / "data" / "skill_candidates"
OUTPUT_FILE = BASE_DIR / "data" / "governance" / "skill_extraction_report.json"


def scan_routing_patterns() -> list[dict]:
    """Scan routing log for high-frequency patterns."""
    patterns = []
    if not ROUTING_LOG.exists():
        return patterns

    agent_task_counter: dict[str, Counter] = defaultdict(Counter)
    agent_success: dict[str, int] = defaultdict(int)
    agent_total: dict[str, int] = defaultdict(int)

    try:
        for line in ROUTING_LOG.read_text(encoding="utf-8").strip().split("\n"):
            if not line.strip():
                continue
            try:
                evt = json.loads(line)
                agent = evt.get("agent", "")
                event_type = evt.get("event", "")
                context = evt.get("task_context", "") or evt.get("context", "")

                if event_type == "route" and agent:
                    agent_total[agent] += 1
                    if context:
                        words = [w.strip() for w in context.split() if len(w.strip()) > 2]
                        for w in words[:5]:
                            agent_task_counter[agent][w] += 1

                elif event_type == "return" and agent:
                    agent_success[agent] += 1
            except json.JSONDecodeError:
                continue
    except Exception:
        pass

    for agent, counter in agent_task_counter.items():
        top_tasks = counter.most_common(5)
        success_rate = agent_success.get(agent, 0) / max(agent_total.get(agent, 1), 1)
        if top_tasks:
            patterns.append(
                {
                    "agent": agent,
                    "total_routes": agent_total.get(agent, 0),
                    "success_rate": round(success_rate, 2),
                    "top_task_keywords": [t[0] for t in top_tasks],
                    "frequency": dict(top_tasks),
                }
            )

    return patterns


def scan_pitfall_patterns() -> list[dict]:
    """Scan pitfall KB for recurring categories.

    ADR-0383 C6：唯一真身是 `data/agent_memory/pitfalls.json`（array[dict]，分类字段为
    **domain 数组**）。旧实现双重缺陷：① 读不存在的 `data/pitfall_kb/` 目录并静默
    `return []`（读失败与空态同形 → 坑模式扇描永久空转）；② 即使路径对，取的也是
    不存在的 `category` 字段（实际字段名是 domain），统计恒为 unknown。
    """
    pitfalls = []
    if not PITFALLS_FILE.exists():
        return pitfalls

    try:
        data = json.loads(PITFALLS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return pitfalls

    items = data if isinstance(data, list) else (data.get("pitfalls") or [])

    category_counter = Counter()
    for item in items:
        if not isinstance(item, dict):
            continue
        domains = item.get("domain")
        if isinstance(domains, str):
            domains = [d.strip() for d in domains.split(",") if d.strip()]
        if not isinstance(domains, list) or not domains:
            domains = [item.get("pitfall_type") or "unknown"]
        for dom in domains:
            category_counter[str(dom)] += 1

    for cat, count in category_counter.most_common(10):
        if count >= 2:
            pitfalls.append({"category": cat, "count": count})

    return pitfalls


def scan_existing_skills() -> list[str]:
    """List existing skills to avoid duplicates."""
    existing = []
    if SKILLS_DIR.exists():
        for skill_dir in SKILLS_DIR.iterdir():
            if skill_dir.is_dir() and (skill_dir / "SKILL.md").exists():
                existing.append(skill_dir.name)
    return existing


def generate_skill_candidates() -> list[dict]:
    """Generate skill candidates from patterns and gaps."""
    routing_patterns = scan_routing_patterns()
    pitfall_patterns = scan_pitfall_patterns()
    existing = set(scan_existing_skills())

    candidates = []

    for pattern in routing_patterns:
        agent = pattern["agent"]
        if pattern["total_routes"] >= 5 and pattern["success_rate"] >= 0.5:
            skill_name = f"auto-{agent}-patterns"
            if skill_name not in existing:
                candidates.append(
                    {
                        "skill_name": skill_name,
                        "source": "routing_patterns",
                        "agent": agent,
                        "description": f"基于 {agent} 的高频成功模式自动提取",
                        "keywords": pattern["top_task_keywords"],
                        "confidence": pattern["success_rate"],
                        "evidence": f"{pattern['total_routes']} routes, {pattern['success_rate']*100:.0f}% success",
                    }
                )

    for pitfall in pitfall_patterns:
        skill_name = f"auto-pitfall-{pitfall['category']}"
        if skill_name not in existing and pitfall["count"] >= 3:
            candidates.append(
                {
                    "skill_name": skill_name,
                    "source": "pitfall_patterns",
                    "description": f"基于 {pitfall['category']} 类坑洞的防护技能",
                    "keywords": [pitfall["category"]],
                    "confidence": min(pitfall["count"] / 10, 1.0),
                    "evidence": f"{pitfall['count']} pitfalls in category",
                }
            )

    return candidates


def generate_skill_markdown(candidate: dict) -> str:
    """Generate SKILL.md content for a candidate."""
    name = candidate["skill_name"]
    desc = candidate["description"]
    keywords = candidate.get("keywords", [])
    source = candidate.get("source", "unknown")

    return f"""# {name}

## 定位
{desc}

## 来源
自动提取自 {source}。置信度: {candidate.get('confidence', 0):.0%}

## 触发条件
- 关键词: {', '.join(keywords[:5])}

## 执行步骤
1. 识别当前任务是否匹配此技能模式
2. 加载相关上下文和已知坑洞
3. 按最佳实践路径执行
4. 验证结果并记录

## 证据
{candidate.get('evidence', 'N/A')}

## 状态
- 生成时间: {datetime.now(timezone.utc).isoformat()[:19]}Z
- 审批状态: **待大王审批**
- 来源: {source}
"""


def generate_report() -> dict:
    """Generate full skill extraction report."""
    candidates = generate_skill_candidates()
    existing = scan_existing_skills()
    routing = scan_routing_patterns()
    pitfalls = scan_pitfall_patterns()

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "existing_skills": existing,
        "existing_count": len(existing),
        "candidates": candidates,
        "candidate_count": len(candidates),
        "routing_patterns_scanned": len(routing),
        "pitfall_patterns_scanned": len(pitfalls),
    }


def main():
    parser = argparse.ArgumentParser(description="技能自动提取引擎")
    parser.add_argument("--scan", action="store_true", help="扫描候选技能")
    parser.add_argument("--generate", action="store_true", help="生成候选 SKILL.md")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args()

    report = generate_report()

    if args.json:
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"报告已写入: {OUTPUT_FILE}")

    if args.generate:
        CANDIDATES_DIR.mkdir(parents=True, exist_ok=True)
        for candidate in report["candidates"]:
            md = generate_skill_markdown(candidate)
            out_path = CANDIDATES_DIR / f"{candidate['skill_name']}.md"
            out_path.write_text(md, encoding="utf-8")
            print(f"  生成候选: {out_path}")

    print(f"\n技能提取报告")
    print(f"  现有技能: {report['existing_count']} ({', '.join(report['existing_skills'])})")
    print(f"  候选技能: {report['candidate_count']}")
    for c in report["candidates"]:
        print(f"    - {c['skill_name']} ({c['source']}, 置信度 {c.get('confidence',0):.0%})")


if __name__ == "__main__":
    main()
