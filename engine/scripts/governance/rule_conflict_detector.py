"""
规则冲突自动检测 — 扫描.mdc规则文件和SKILL.md，检测潜在矛盾

检测类型：
1. 关键词冲突：同一触发词被多条规则声明
2. 指令矛盾：相反的指令出现在不同规则中（如"禁止X" vs "必须X"）
3. 优先级不明：多条规则都声明alwaysApply
4. 智能体职责重叠：技能描述有重大重叠

用法:
  python scripts/governance/rule_conflict_detector.py                # 全量扫描
  python scripts/governance/rule_conflict_detector.py --json          # JSON输出
  python scripts/governance/rule_conflict_detector.py --focus git     # 只看含关键词的规则
"""

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Set
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
RULES_DIR = BASE_DIR / ".cursor" / "rules"
SKILLS_DIR = BASE_DIR / ".cursor" / "skills"


def load_rules() -> List[Dict]:
    """加载所有.mdc规则文件。"""
    rules = []
    if not RULES_DIR.exists():
        return rules

    for f in sorted(RULES_DIR.glob("*.mdc")):
        content = f.read_text(encoding="utf-8", errors="replace")
        meta = {"file": f.name, "path": str(f.relative_to(BASE_DIR))}

        fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
        if fm_match:
            fm = fm_match.group(1)
            for line in fm.split("\n"):
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"')
            content = content[fm_match.end() :]

        meta["body"] = content
        meta["triggers"] = _extract_triggers(meta.get("description", "") + " " + content)
        meta["directives"] = _extract_directives(content)
        rules.append(meta)

    return rules


def load_skills() -> List[Dict]:
    """加载所有SKILL.md文件。"""
    skills = []
    if not SKILLS_DIR.exists():
        return skills

    for skill_dir in sorted(SKILLS_DIR.iterdir()):
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.exists():
            continue

        content = skill_file.read_text(encoding="utf-8", errors="replace")
        skills.append(
            {
                "file": f"{skill_dir.name}/SKILL.md",
                "path": str(skill_file.relative_to(BASE_DIR)),
                "agent_id": skill_dir.name,
                "body": content[:2000],
                "keywords": _extract_keywords(content),
            }
        )

    return skills


def _extract_triggers(text: str) -> Set[str]:
    """提取触发词（中文引号内的词、或明确标注的触发词）。"""
    triggers = set()
    # 按行处理，跳过 D-格式和 HTML 注释行（防 D-FORMAT boilerplate 误匹配）
    lines = text.split("\n")
    clean_lines = []
    for line in lines:
        stripped = line.strip()
        if (stripped.startswith("<!--") and "D-FORMAT" in stripped) or stripped.startswith("<!-- D-FORMAT"):
            continue
        if stripped.startswith("<!--") and stripped.endswith("-->"):
            continue
        clean_lines.append(line)
    clean_text = "\n".join(clean_lines)
    patterns = [
        r"[「「]([^」」]+)[」」]",
        r"触发词[：:]\s*(.+?)(?:\n|$)",
    ]
    for p in patterns:
        for m in re.finditer(p, clean_text):
            words = re.split(r"[、,/|]", m.group(1))
            for w in words:
                w = w.strip()
                if not w:
                    continue
                # 过滤 D-格式 boilerplate（压缩后标记、本文档已为 等元标记）
                if any(kw in w for kw in ("D格式", "本文档已为", "压缩后标记", "governance_policy.json")):
                    continue
                # 过滤过于通用的触发词（出现在3+规则中不可避免）
                if w in ("执行", "我是谁"):
                    continue
                triggers.add(w)
    return triggers


def _extract_directives(text: str) -> List[str]:
    """提取指令性语句（禁止/必须/不得/always/never等）。"""
    directives = []
    for line in text.split("\n"):
        line = line.strip()
        if re.search(r"(禁止|必须|不得|不允许|强制|MUST|NEVER|ALWAYS|REQUIRED)", line, re.IGNORECASE):
            directives.append(line[:150])
    return directives


def _extract_keywords(text: str) -> Set[str]:
    """从技能描述中提取关键词。"""
    kw = set()
    for m in re.finditer(r"[\u4e00-\u9fff]{2,6}", text[:1000]):
        kw.add(m.group())
    return kw


def _extract_domain(filename: str) -> str:
    """从规则文件名提取域前缀: browser-debug.mdc → browser, git-workflow.mdc → git。"""
    base = filename.replace(".mdc", "")
    parts = base.split("-")
    return parts[0] if len(parts) > 1 else base


def detect_trigger_conflicts(rules: List[Dict]) -> List[Dict]:
    """检测触发词冲突。同域规则共享触发词降级为 info（设计预期），跨域保持 warn。"""
    trigger_map = defaultdict(list)
    for r in rules:
        for t in r["triggers"]:
            trigger_map[t].append(r["file"])

    conflicts = []
    for trigger, files in trigger_map.items():
        if len(files) > 1:
            domains = set(_extract_domain(f) for f in files)
            # 同域规则共享触发词是设计预期（如 browser-debug + browser-mcp-lease）
            severity = "info" if len(domains) == 1 else "warn"
            conflicts.append(
                {
                    "type": "trigger_conflict",
                    "trigger": trigger,
                    "files": files,
                    "severity": severity,
                    "cross_domain": len(domains) > 1,
                }
            )
    return conflicts


def detect_directive_conflicts(rules: List[Dict]) -> List[Dict]:
    """检测指令矛盾（简单模式：同一主题的禁止vs必须）。"""
    conflicts = []
    prohibition_map = defaultdict(list)
    requirement_map = defaultdict(list)

    for r in rules:
        for d in r["directives"]:
            key_words = set(re.findall(r"[\u4e00-\u9fff]{2,4}", d))
            if re.search(r"(禁止|不得|不允许|NEVER)", d, re.IGNORECASE):
                for kw in key_words:
                    prohibition_map[kw].append({"file": r["file"], "directive": d})
            elif re.search(r"(必须|强制|MUST|ALWAYS|REQUIRED)", d, re.IGNORECASE):
                for kw in key_words:
                    requirement_map[kw].append({"file": r["file"], "directive": d})

    for kw in set(prohibition_map.keys()) & set(requirement_map.keys()):
        if len(kw) < 2:
            continue
        p_files = {e["file"] for e in prohibition_map[kw]}
        r_files = {e["file"] for e in requirement_map[kw]}
        if p_files != r_files:
            conflicts.append(
                {
                    "type": "directive_conflict",
                    "keyword": kw,
                    "prohibitions": prohibition_map[kw][:3],
                    "requirements": requirement_map[kw][:3],
                    "severity": "warn",
                }
            )

    return conflicts


def detect_always_apply_conflicts(rules: List[Dict]) -> List[Dict]:
    """检测多条alwaysApply规则的潜在优先级问题。"""
    always_rules = [r for r in rules if r.get("alwaysApply", "").lower() == "true"]
    if len(always_rules) <= 1:
        return []

    return [
        {
            "type": "multiple_always_apply",
            "count": len(always_rules),
            "files": [r["file"] for r in always_rules],
            "severity": "info",
        }
    ]


def detect_skill_overlap(skills: List[Dict]) -> List[Dict]:
    """检测技能职责重叠。"""
    conflicts = []
    for i, s1 in enumerate(skills):
        for s2 in skills[i + 1 :]:
            overlap = s1["keywords"] & s2["keywords"]
            if len(overlap) > 5:
                conflicts.append(
                    {
                        "type": "skill_overlap",
                        "agents": [s1["agent_id"], s2["agent_id"]],
                        "overlap_keywords": list(overlap)[:10],
                        "overlap_count": len(overlap),
                        "severity": "info" if len(overlap) < 10 else "warn",
                    }
                )
    return conflicts


def run_full_scan(focus: str = "") -> dict:
    rules = load_rules()
    skills = load_skills()

    if focus:
        rules = [r for r in rules if focus.lower() in r.get("body", "").lower() or focus.lower() in r["file"].lower()]

    all_conflicts = []
    all_conflicts.extend(detect_trigger_conflicts(rules))
    all_conflicts.extend(detect_directive_conflicts(rules))
    all_conflicts.extend(detect_always_apply_conflicts(rules))
    all_conflicts.extend(detect_skill_overlap(skills))

    errors = [c for c in all_conflicts if c.get("severity") == "error"]
    warns = [c for c in all_conflicts if c.get("severity") == "warn"]
    infos = [c for c in all_conflicts if c.get("severity") == "info"]

    return {
        "rules_scanned": len(rules),
        "skills_scanned": len(skills),
        "total_conflicts": len(all_conflicts),
        "errors": len(errors),
        "warnings": len(warns),
        "info": len(infos),
        "conflicts": all_conflicts,
    }


def main():
    parser = argparse.ArgumentParser(description="Rule Conflict Detector")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--focus", type=str, default="", help="Focus on rules containing keyword")
    args = parser.parse_args()

    result = run_full_scan(args.focus)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Rule Conflict Scan: {result['rules_scanned']} rules, {result['skills_scanned']} skills")
        print(f"  Conflicts: {result['errors']} errors, {result['warnings']} warnings, {result['info']} info")
        for c in result["conflicts"]:
            icon = "❌" if c["severity"] == "error" else "⚠️" if c["severity"] == "warn" else "ℹ️"
            if c["type"] == "trigger_conflict":
                print(f"  {icon} Trigger '{c['trigger']}' in: {', '.join(c['files'])}")
            elif c["type"] == "directive_conflict":
                print(f"  {icon} Keyword '{c['keyword']}' has conflicting directives")
            elif c["type"] == "multiple_always_apply":
                print(f"  {icon} {c['count']} rules with alwaysApply: {', '.join(c['files'])}")
            elif c["type"] == "skill_overlap":
                print(f"  {icon} Agents {c['agents']} overlap ({c['overlap_count']} keywords)")


if __name__ == "__main__":
    main()
