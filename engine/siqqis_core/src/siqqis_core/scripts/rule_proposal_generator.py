# D-FORMAT:v1
"""
规则修订提案生成器 — 基于反馈分析结果生成具体的规则修订提案（含 old_content/new_content diff 级提案）。

Usage:
    # 程序化调用
    from siqqis_core.scripts.rule_proposal_generator import RuleProposalGenerator
    gen = RuleProposalGenerator()
    proposals = gen.generate_proposals(days=30)
    preview_md = gen.preview(days=30)

    # 命令行（项目根目录执行）
    python siqqis_core/src/siqqis_core/scripts/rule_proposal_generator.py preview --days 30
    python siqqis_core/src/siqqis_core/scripts/rule_proposal_generator.py generate --days 30
    python siqqis_core/src/siqqis_core/scripts/rule_proposal_generator.py generate --days 30 --submit

修改前置条件:
- Wave 42/45 完成：FeedbackAnalyzer.generate_revision_suggestions、SiqqisCoreDataService.save_proposal 可用
- 读 docs/platform/SIQQIS_SELF_PROGRAMMING_LOOP_PLAN.md

修改约束:
- 新脚本进 siqqis_core/src/siqqis_core/scripts/
- 不直接修改规则文件，只生成提案
"""

from __future__ import annotations

import json
import logging
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

# 项目根：从 siqqis_core/src/siqqis_core/scripts 向上 4 级到 OneTakeMVP
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent.parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

logger = logging.getLogger(__name__)

# 版本号正则
_RULE_VERSION_RE = re.compile(r"<!--\s*RULE_VERSION:([\d.]+)\s*-->")
_SKILL_VERSION_RE = re.compile(r'version:\s*["\']?([\d.]+)["\']?')


def _get_data_service():
    """延迟导入 SiqqisCoreDataService，避免循环依赖。"""
    from siqqis_core.data_service import SiqqisCoreDataService

    return SiqqisCoreDataService()


def _get_analyzer():
    """延迟导入 FeedbackAnalyzer，兼容脚本直接运行与 -m 模块运行。"""
    try:
        from siqqis_core.scripts.feedback_analyzer import FeedbackAnalyzer
    except ImportError:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "feedback_analyzer",
            _SCRIPT_DIR / "feedback_analyzer.py",
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        FeedbackAnalyzer = mod.FeedbackAnalyzer
    return FeedbackAnalyzer()


class RuleProposalGenerator:
    """基于反馈数据和分析结果，生成具体的规则修订提案。"""

    def __init__(self, data_service=None, analyzer=None):
        """默认使用 SiqqisCoreDataService() 和 FeedbackAnalyzer()。"""
        self._svc = data_service if data_service is not None else _get_data_service()
        self._analyzer = analyzer if analyzer is not None else _get_analyzer()

    def generate_proposals(self, days: int = 30, auto_submit: bool = False) -> list[dict]:
        """从反馈数据生成规则修订提案。

        流程：
        1. 调用 FeedbackAnalyzer.generate_revision_suggestions(days)
        2. 对每个建议，读取对应规则文件当前内容
        3. 根据 suggestion_type 生成具体的修订内容
        4. 组装完整提案
        5. 如果 auto_submit=True，写入 rule_proposals 表

        返回: [
            {
                "proposal_id": str,
                "file_path": str,
                "suggestion_type": str,
                "old_version": str,
                "new_version": str,
                "changes_summary": str,
                "proposal": {
                    "old_content": str,
                    "new_content": str,
                    "reason": str,
                    "confidence": float,
                },
                "priority": str,
                "status": "pending",
            }
        ]
        """
        proposals: List[dict] = []
        try:
            suggestions = self._analyzer.generate_revision_suggestions(days=days)
            for s in suggestions:
                try:
                    p = self._build_proposal(s)
                    if p:
                        proposals.append(p)
                except Exception as e:
                    logger.warning("构建提案失败 file_path=%s: %s", s.get("file_path"), e)

            if auto_submit and proposals:
                for p in proposals:
                    proposal_id = p["proposal_id"]
                    file_path = p["file_path"]
                    proposal_payload = {
                        "old_content": p["proposal"]["old_content"],
                        "new_content": p["proposal"]["new_content"],
                        "reason": p["proposal"]["reason"],
                        "confidence": p["proposal"]["confidence"],
                        "suggestion_type": p["suggestion_type"],
                        "old_version": p["old_version"],
                        "new_version": p["new_version"],
                        "changes_summary": p["changes_summary"],
                        "priority": p["priority"],
                    }
                    sugg = p.get("_suggestion") or {}
                    feedback_source = json.dumps(sugg.get("evidence", {}), ensure_ascii=False)[:500]
                    self._svc.save_proposal(
                        proposal_id=proposal_id,
                        file_path=file_path,
                        proposal=proposal_payload,
                        feedback_source=feedback_source,
                    )
                # 移除内部临时字段
                for p in proposals:
                    p.pop("_suggestion", None)
        except Exception as e:
            logger.exception("generate_proposals(days=%s) 失败: %s", days, e)
        return proposals

    def _build_proposal(self, suggestion: dict) -> Optional[dict]:
        """从单条建议构建完整提案。"""
        file_path = suggestion.get("file_path", "")
        if not file_path:
            return None

        full_path = self._resolve_path(file_path)
        if not full_path.exists():
            logger.warning("规则文件不存在: %s", full_path)
            return None

        suggestion_type = suggestion.get("suggestion_type", "clarify")
        reason = suggestion.get("reason", "")
        confidence = float(suggestion.get("confidence", 0.5))
        priority = suggestion.get("priority", "medium")

        old_version = self._read_rule_version(file_path)
        new_version = self._bump_version(old_version, suggestion_type)

        content_change = self._generate_content_change(file_path, suggestion)
        if not content_change:
            return None

        changes_summary = f"{suggestion_type}: {reason[:80]}{'...' if len(reason) > 80 else ''}"
        proposal_id = uuid.uuid4().hex[:12]

        return {
            "proposal_id": proposal_id,
            "file_path": file_path,
            "suggestion_type": suggestion_type,
            "old_version": old_version,
            "new_version": new_version,
            "changes_summary": changes_summary,
            "proposal": {
                "old_content": content_change["old_content"],
                "new_content": content_change["new_content"],
                "reason": reason,
                "confidence": confidence,
            },
            "priority": priority,
            "status": "pending",
            "_suggestion": suggestion,
        }

    def _resolve_path(self, file_path: str) -> Path:
        """将相对路径解析为绝对路径。"""
        p = Path(file_path)
        if not p.is_absolute():
            p = _PROJECT_ROOT / p
        return p.resolve()

    def _read_rule_version(self, file_path: str) -> str:
        """读取规则文件的当前版本号。"""
        full_path = self._resolve_path(file_path)
        if not full_path.exists():
            return "1.0.0"
        try:
            text = full_path.read_text(encoding="utf-8")
        except Exception:
            return "1.0.0"

        # .mdc: <!-- RULE_VERSION:X.Y.Z -->
        m = _RULE_VERSION_RE.search(text)
        if m:
            return m.group(1).strip()

        # SKILL.md: version: "X.Y.Z"
        m = _SKILL_VERSION_RE.search(text)
        if m:
            return m.group(1).strip()

        return "1.0.0"

    def _bump_version(self, current: str, change_type: str) -> str:
        """递增版本号。
        - strengthen/clarify/relax → patch (+0.0.1)
        - merge/deprecate → minor (+0.1.0)
        """
        parts = current.split(".")
        major = int(parts[0]) if len(parts) > 0 and parts[0].isdigit() else 1
        minor = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        patch = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0

        if change_type in ("merge", "deprecate"):
            minor += 1
            patch = 0
        else:
            patch += 1

        return f"{major}.{minor}.{patch}"

    def _generate_content_change(self, file_path: str, suggestion: dict) -> Optional[dict]:
        """根据建议类型生成具体内容变更。

        - strengthen: 在规则中添加 "⚠ 加强" 注释和更严格的约束
        - clarify: 添加澄清说明
        - merge: 标记为"建议合并到 {target_file}"
        - deprecate: 添加 "⚠ 待弃用" 标记
        - relax: 添加放宽说明

        返回: {"old_content": str, "new_content": str}
        """
        full_path = self._resolve_path(file_path)
        if not full_path.exists():
            return None

        try:
            text = full_path.read_text(encoding="utf-8")
        except Exception:
            return None

        suggestion_type = suggestion.get("suggestion_type", "clarify")
        reason = suggestion.get("reason", "")
        confidence = float(suggestion.get("confidence", 0.5))
        evidence = suggestion.get("evidence", {})

        # 提取相关段落：RULE_VERSION 行或第一个 ## 标题 + 前后 5 行
        old_content, insert_line = self._extract_relevant_section(text, file_path)
        if not old_content:
            return None

        # 根据类型生成 AI 建议注释
        if suggestion_type == "strengthen":
            marker = f"<!-- ⚠️ AI建议加强 | reason: {reason[:80]} | confidence: {confidence} -->"
        elif suggestion_type == "clarify":
            marker = f"<!-- ℹ️ AI建议澄清 | detail: {reason[:80]} -->"
        elif suggestion_type == "merge":
            target = evidence.get("file_b", "") or "目标规则"
            if isinstance(target, str) and not target.startswith(".cursor/"):
                target = f".cursor/rules/{target}" if target.endswith(".mdc") else f".cursor/rules/{target}.mdc"
            marker = f"<!-- 🔀 AI建议合并到 {target} | reason: {reason[:80]} -->"
        elif suggestion_type == "deprecate":
            marker = f"<!-- ⛔ AI建议弃用 | reason: {reason[:80]} -->"
        elif suggestion_type == "relax":
            marker = f"<!-- 📉 AI建议放宽 | detail: {reason[:80]} -->"
        else:
            marker = f"<!-- AI建议 | type: {suggestion_type} | reason: {reason[:80]} -->"

        # 在插入位置后添加新行
        lines = old_content.splitlines()
        new_lines = lines.copy()
        new_lines.insert(insert_line, marker)
        new_content = "\n".join(new_lines)

        return {"old_content": old_content, "new_content": new_content}

    def _extract_relevant_section(self, text: str, file_path: str) -> tuple[str, int]:
        """提取与建议相关的段落（标题行+前后约5行），返回 (内容, 插入行号)。"""
        lines = text.splitlines()
        if not lines:
            return ("", 0)

        # 优先找 RULE_VERSION 行
        for i, line in enumerate(lines):
            if _RULE_VERSION_RE.search(line):
                start = max(0, i - 2)
                end = min(len(lines), i + 6)
                section = "\n".join(lines[start:end])
                insert = i - start + 1  # 在 RULE_VERSION 行后插入
                return (section, insert)

        # 找第一个 ## 标题
        for i, line in enumerate(lines):
            if line.strip().startswith("## "):
                start = max(0, i - 2)
                end = min(len(lines), i + 8)
                section = "\n".join(lines[start:end])
                insert = i - start + 1
                return (section, insert)

        # 兜底：前 15 行
        section = "\n".join(lines[:15])
        return (section, 1)

    def preview(self, days: int = 30) -> str:
        """生成人类可读的提案预览（markdown 格式）。"""
        proposals = self.generate_proposals(days=days, auto_submit=False)
        if not proposals:
            return "# 规则修订提案预览\n\n暂无提案。\n"

        lines = [
            "# 规则修订提案预览",
            "",
            f"共 {len(proposals)} 条提案（基于最近 {days} 天反馈）",
            "",
            "| 提案ID | 文件 | 类型 | 优先级 | 旧版本 | 新版本 | 变更摘要 |",
            "|--------|------|------|--------|--------|--------|----------|",
        ]
        for p in proposals:
            pid = p.get("proposal_id", "")[:8]
            fp = p.get("file_path", "")
            stype = p.get("suggestion_type", "")
            pri = p.get("priority", "")
            old_v = p.get("old_version", "")
            new_v = p.get("new_version", "")
            summary = (p.get("changes_summary", "") or "")[:40].replace("|", " ")
            lines.append(f"| {pid} | {fp} | {stype} | {pri} | {old_v} | {new_v} | {summary} |")

        lines.extend(["", "---", ""])
        for p in proposals:
            lines.append(f"## 提案 {p.get('proposal_id', '')[:8]} - {p.get('file_path', '')}")
            lines.append("")
            lines.append(f"- **类型**: {p.get('suggestion_type', '')}")
            lines.append(f"- **优先级**: {p.get('priority', '')}")
            lines.append(f"- **原因**: {p.get('proposal', {}).get('reason', '')[:200]}")
            lines.append("")
            lines.append("### old_content")
            lines.append("```")
            lines.append((p.get("proposal", {}).get("old_content", ""))[:500])
            lines.append("```")
            lines.append("")
            lines.append("### new_content")
            lines.append("```")
            lines.append((p.get("proposal", {}).get("new_content", ""))[:500])
            lines.append("```")
            lines.append("")

        return "\n".join(lines)


def generate_automation_proposal(pattern: dict) -> dict:
    """Wave 50: 从 candidate_automation 模式生成 automation 提案。

    输入: mine_automation_patterns 返回的 candidate_automation 条目
    输出: {type, trigger, agent_id, instruction_template, confidence, evidence_count}
    并调用 siqqis_core_data.save_proposal() 写入 SQL。
    """
    import uuid

    trigger_ctx = pattern.get("trigger_context", "default")
    agent_id = pattern.get("agent_id", "unknown")
    total = pattern.get("total", 0)
    success = pattern.get("success", 0)
    success_rate = pattern.get("success_rate", 0.0)

    proposal_id = uuid.uuid4().hex[:12]
    trigger = {"type": "routing_pattern", "source": trigger_ctx}
    instruction_template = f"当触发条件匹配 {trigger_ctx} 时，自动路由到 {agent_id}"
    confidence = min(1.0, success_rate + 0.1)
    evidence_count = total

    out = {
        "type": "automation",
        "trigger": trigger,
        "agent_id": agent_id,
        "instruction_template": instruction_template,
        "confidence": confidence,
        "evidence_count": evidence_count,
    }

    try:
        svc = _get_data_service()
        # automation 提案使用 file_path="config/automation_rules.json" 表示目标写入位置
        proposal_payload = {
            "type": "automation",
            "trigger": trigger,
            "agent_id": agent_id,
            "instruction_template": instruction_template,
            "confidence": confidence,
            "evidence_count": evidence_count,
            "old_content": "",  # automation 无 old_content
            "new_content": json.dumps({"trigger": trigger, "agent_id": agent_id}, ensure_ascii=False),
            "reason": f"路由模式: {trigger_ctx} -> {agent_id}, 成功率 {success_rate:.0%}, 样本 {total}",
            "suggestion_type": "automation",
            "old_version": "0",
            "new_version": "1",
            "changes_summary": f"automation: {trigger_ctx} -> {agent_id}",
            "priority": "medium",
        }
        feedback_source = json.dumps(pattern, ensure_ascii=False)[:500]
        svc.save_proposal(
            proposal_id=proposal_id,
            file_path="config/automation_rules.json",
            proposal=proposal_payload,
            feedback_source=feedback_source,
        )
        out["proposal_id"] = proposal_id
    except Exception as e:
        logger.warning("generate_automation_proposal save_proposal 失败: %s", e)
        out["proposal_id"] = None
        out["save_error"] = str(e)
    return out


def _main() -> None:
    """命令行入口。"""
    import argparse

    parser = argparse.ArgumentParser(description="规则修订提案生成器")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preview", help="生成提案预览（markdown）").add_argument("--days", type=int, default=30)
    gen_parser = sub.add_parser("generate", help="生成提案")
    gen_parser.add_argument("--days", type=int, default=30)
    gen_parser.add_argument("--submit", action="store_true", help="写入 siqqis_core.rule_proposals")

    args = parser.parse_args()
    gen = RuleProposalGenerator()

    try:
        if args.cmd == "preview":
            out = gen.preview(days=args.days)
            print(out)
        elif args.cmd == "generate":
            proposals = gen.generate_proposals(days=args.days, auto_submit=args.submit)
            for p in proposals:
                p.pop("_suggestion", None)
            print(json.dumps({"proposals": proposals, "count": len(proposals)}, ensure_ascii=False, indent=2))
        else:
            print(json.dumps({"error": f"未知命令: {args.cmd}"}, ensure_ascii=False, indent=2))
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False, indent=2))
        logger.exception("CLI 执行失败")
        sys.exit(1)


if __name__ == "__main__":
    _main()
