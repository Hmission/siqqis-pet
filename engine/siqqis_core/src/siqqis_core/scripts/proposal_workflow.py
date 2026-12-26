# D-FORMAT:v1
"""
规则修订提案审批工作流 — 列出/审批/拒绝提案，审批通过后写入规则文件。

Usage:
    # 命令行（项目根目录执行）
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py list
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py preview <id>
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py approve <id>
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py reject <id> --reason "xxx"
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py batch-approve <id1> <id2> ...
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py batch-reject <id1> <id2> ... --reason "xxx"
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py apply <id>
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py apply <id> --dry-run
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py apply-all
    python siqqis_core/src/siqqis_core/scripts/proposal_workflow.py apply-all --dry-run

修改前置条件:
- Wave 45.1 完成：RuleProposalGenerator、SiqqisCoreDataService.save_proposal/get_proposals/update_proposal_status/save_changelog 可用
- 读 docs/platform/SIQQIS_SELF_PROGRAMMING_LOOP_PLAN.md

修改约束:
- 只允许写 .cursor/rules/*.mdc 和 .cursor/skills/*/SKILL.md
- 新脚本进 siqqis_core/src/siqqis_core/scripts/
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# 项目根：从 siqqis_core/src/siqqis_core/scripts 向上 4 级到 OneTakeMVP
_SCRIPT_DIR = Path(__file__).resolve().parent
_BASE_DIR = _SCRIPT_DIR.parent.parent.parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

logger = logging.getLogger(__name__)

# 版本号正则（与 rule_proposal_generator 一致）
_RULE_VERSION_RE = re.compile(r"<!--\s*RULE_VERSION:([\d.]+)\s*-->")
_SKILL_VERSION_RE = re.compile(r'version:\s*["\']?([\d.]+)["\']?')

# 允许写入的路径前缀
_ALLOWED_RULES = ".cursor/rules/"
_ALLOWED_SKILLS = ".cursor/skills/"
_ALLOWED_AUTOMATION = "config/automation_rules.json"


def _get_data_service():
    """延迟导入 SiqqisCoreDataService，避免循环依赖。"""
    from siqqis_core.data_service import SiqqisCoreDataService

    return SiqqisCoreDataService()


def _bump_version(current: str, suggestion_type: str) -> str:
    """递增版本号（与 RuleProposalGenerator._bump_version 一致）。
    - strengthen/clarify/relax → patch (+0.0.1)
    - merge/deprecate → minor (+0.1.0)
    """
    parts = current.split(".")
    major = int(parts[0]) if len(parts) > 0 and parts[0].isdigit() else 1
    minor = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    patch = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0

    if suggestion_type in ("merge", "deprecate"):
        minor += 1
        patch = 0
    else:
        patch += 1

    return f"{major}.{minor}.{patch}"


def _snapshot_governance_score() -> Any:
    p = _BASE_DIR / "data" / "governance" / "latest_check.json"
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data.get("governance_score")
    except (json.JSONDecodeError, OSError):
        return None


def _run_governance_quick_json() -> dict[str, Any]:
    """执行 governance_health_check --quick --json，返回报告 dict。"""
    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(_BASE_DIR / "scripts" / "governance" / "governance_health_check.py"),
                "--quick",
                "--json",
            ],
            cwd=str(_BASE_DIR),
            capture_output=True,
            text=True,
            timeout=120,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0 and not (proc.stdout or "").strip():
            return {"error": proc.stderr[:300], "exit_code": proc.returncode}
        raw = (proc.stdout or "").strip()
        if raw:
            return json.loads(raw)
    except Exception as e:
        return {"error": str(e)}
    return {}


def _append_proposal_apply_verify(
    proposal_id: str,
    before: Any,
    after: Any,
    report_excerpt: dict[str, Any],
) -> None:
    path = _BASE_DIR / "data" / "governance" / "proposal_apply_verify.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "proposal_id": proposal_id,
        "governance_score_before": before,
        "governance_score_after": after,
        "delta": (after - before) if isinstance(after, (int, float)) and isinstance(before, (int, float)) else None,
        "quick_report_mode": report_excerpt.get("mode"),
        "quick_total_checks": report_excerpt.get("total_checks"),
    }
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def _verify_after_rule_apply(
    proposal_id: str,
    governance_score_before: Any | None = None,
) -> dict[str, Any]:
    """apply 后跑 quick 治理检查，落盘验证轨迹（711 闭环：执行→验证）。"""
    before = governance_score_before if governance_score_before is not None else _snapshot_governance_score()
    report = _run_governance_quick_json()
    after = report.get("governance_score")
    if after is None:
        after = _snapshot_governance_score()
    excerpt = {
        "mode": report.get("mode"),
        "total_checks": report.get("total_checks"),
        "governance_score": report.get("governance_score"),
    }
    _append_proposal_apply_verify(proposal_id, before, after, excerpt)

    try:
        from utils.reward_signal import record_reward_signal

        record_reward_signal(
            governance_score=int(after) if after is not None else 0,
            governance_score_prev=int(before) if before is not None else None,
            source="proposal_workflow",
            trigger="proposal_apply",
            proposal_id=proposal_id,
        )
    except Exception:
        pass

    _check_and_generate_rollback(proposal_id, before, after)

    return {"governance_score_before": before, "governance_score_after": after, "quick_excerpt": excerpt}


_ROLLBACK_THRESHOLD = -5


def _check_and_generate_rollback(
    proposal_id: str,
    score_before: Any,
    score_after: Any,
) -> None:
    """If governance_score dropped beyond threshold, auto-generate a rollback proposal."""
    try:
        b = int(score_before) if score_before is not None else None
        a = int(score_after) if score_after is not None else None
        if b is None or a is None:
            return
        delta = a - b
        if delta >= _ROLLBACK_THRESHOLD:
            return

        svc = _get_data_service()
        rows = svc.get_proposals(proposal_id=proposal_id, limit=1)
        if not rows:
            return
        original = rows[0]
        prop = original.get("proposal") or {}
        old_content = prop.get("old_content", "")
        new_content = prop.get("new_content", "")
        file_path = original.get("file_path", "")
        if not old_content or not new_content or not file_path:
            return

        import uuid

        rollback_id = f"rollback-{uuid.uuid4().hex[:12]}"
        rollback_proposal = {
            "type": prop.get("type", "rule_proposal"),
            "suggestion_type": "rollback",
            "old_content": new_content,
            "new_content": old_content,
            "old_version": prop.get("new_version", ""),
            "changes_summary": (
                f"自动回滚：提案 {proposal_id[:8]} apply 后治理分从 {b} 降至 {a} "
                f"(delta={delta})，超过阈值 {_ROLLBACK_THRESHOLD}"
            ),
        }
        svc.save_proposal(
            proposal_id=rollback_id,
            file_path=file_path,
            proposal=rollback_proposal,
            feedback_source="auto_rollback_generator",
        )
        logger.info(
            "自动生成回滚提案 %s (原提案 %s, 治理分 %d→%d)",
            rollback_id,
            proposal_id,
            b,
            a,
        )

        rollback_log_path = _BASE_DIR / "data" / "governance" / "proposal_rollback_log.jsonl"
        rollback_log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "original_proposal_id": proposal_id,
            "rollback_proposal_id": rollback_id,
            "score_before": b,
            "score_after": a,
            "delta": delta,
            "file_path": file_path,
        }
        with open(rollback_log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.warning("自动回滚提案生成失败: %s", e)


def _trigger_pitfall_collector() -> None:
    """Wave 45.5: 应用提案成功后触发 pitfall_collector 扫描。"""
    try:
        subprocess.run(
            [sys.executable, str(_BASE_DIR / "scripts" / "agent" / "pitfall_collector.py")],
            cwd=str(_BASE_DIR),
            timeout=30,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except Exception as e:
        logger.debug("pitfall_collector 触发失败（忽略）: %s", e)


class ProposalWorkflow:
    """规则修订提案审批工作流。"""

    def __init__(self, data_service=None):
        """默认使用 SiqqisCoreDataService()。"""
        self._svc = data_service if data_service is not None else _get_data_service()

    def list_pending(self) -> list[dict]:
        """列出所有待审批提案。"""
        return self._svc.get_proposals(status="pending", limit=100)

    def approve(self, proposal_id: str) -> dict:
        """审批通过提案。调用 update_proposal_status(proposal_id, "approved")。返回提案详情。"""
        rows = self._svc.get_proposals(proposal_id=proposal_id, limit=1)
        if not rows:
            raise ValueError(f"提案不存在: {proposal_id}")
        self._svc.update_proposal_status(proposal_id, "approved")
        return rows[0]

    def reject(self, proposal_id: str, reason: str = "") -> dict:
        """拒绝提案。调用 update_proposal_status(proposal_id, "rejected")。"""
        rows = self._svc.get_proposals(proposal_id=proposal_id, limit=1)
        if not rows:
            raise ValueError(f"提案不存在: {proposal_id}")
        self._svc.update_proposal_status(proposal_id, "rejected")
        return rows[0]

    def batch_approve(self, proposal_ids: list[str]) -> list[dict]:
        """批量审批。"""
        results = []
        for pid in proposal_ids:
            try:
                results.append(self.approve(pid))
            except Exception as e:
                results.append({"proposal_id": pid, "error": str(e)})
        return results

    def batch_reject(self, proposal_ids: list[str], reason: str = "") -> list[dict]:
        """批量拒绝。"""
        results = []
        for pid in proposal_ids:
            try:
                results.append(self.reject(pid, reason))
            except Exception as e:
                results.append({"proposal_id": pid, "error": str(e)})
        return results

    def preview(self, proposal_id: str) -> str:
        """查看提案详情（markdown 格式），包含 old_content/new_content diff；automation 类型展示专用字段。"""
        rows = self._svc.get_proposals(proposal_id=proposal_id, limit=1)
        if not rows:
            return f"# 提案 {proposal_id}\n\n未找到该提案。\n"

        p = rows[0]
        prop = p.get("proposal") or {}
        file_path = p.get("file_path", "")
        status = p.get("status", "")

        if prop.get("type") == "automation":
            trigger = prop.get("trigger") or {}
            lines = [
                f"# 提案 {proposal_id} [Automation]",
                "",
                f"- **文件**: {file_path}",
                f"- **状态**: {status}",
                f"- **触发条件**: {trigger.get('source', '-')}",
                f"- **目标智能体**: {prop.get('agent_id', '-')}",
                f"- **历史证据数**: {prop.get('evidence_count', 0)}",
                f"- **置信度**: {prop.get('confidence', 0):.2f}",
                f"- **说明**: {prop.get('instruction_template', '')[:200]}",
            ]
            return "\n".join(lines)

        lines = [
            f"# 提案 {proposal_id}",
            "",
            f"- **文件**: {file_path}",
            f"- **状态**: {status}",
            f"- **原因**: {prop.get('reason', '')[:200]}",
            "",
            "## old_content",
            "```",
            (prop.get("old_content") or "")[:800],
            "```",
            "",
            "## new_content",
            "```",
            (prop.get("new_content") or "")[:800],
            "```",
        ]
        return "\n".join(lines)

    def _get_proposal(self, proposal_id: str) -> Optional[dict]:
        """按 ID 获取单条提案。"""
        rows = self._svc.get_proposals(proposal_id=proposal_id, limit=1)
        return rows[0] if rows else None

    def _resolve_path(self, file_path: str) -> Path:
        """将相对路径解析为绝对路径。"""
        p = Path(file_path)
        if not p.is_absolute():
            p = _BASE_DIR / p
        return p.resolve()

    def _assert_allowed_path(self, file_path: str) -> None:
        """校验路径在允许写入范围内。"""
        norm = file_path.replace("\\", "/")
        if norm.startswith(_ALLOWED_RULES) or norm.startswith(_ALLOWED_SKILLS):
            return
        if norm == _ALLOWED_AUTOMATION or norm.endswith("/automation_rules.json"):
            return
        raise PermissionError(
            f"禁止写入路径: {file_path}，仅允许 .cursor/rules/*.mdc、.cursor/skills/*/SKILL.md、config/automation_rules.json"
        )

    def _apply_automation_proposal(self, proposal_id: str, p: dict, dry_run: bool, trigger_pitfall: bool) -> dict:
        """Wave 50: 应用 type=automation 提案，追加到 config/automation_rules.json。"""
        prop = p.get("proposal") or {}
        full_path = _BASE_DIR / "config" / "automation_rules.json"
        full_path.parent.mkdir(parents=True, exist_ok=True)
        if not full_path.exists():
            full_path.write_text("[]", encoding="utf-8")

        rule_entry = {
            "trigger": prop.get("trigger", {}),
            "agent_id": prop.get("agent_id", ""),
            "instruction_template": prop.get("instruction_template", ""),
            "confidence": prop.get("confidence", 0.8),
            "evidence_count": prop.get("evidence_count", 0),
        }
        rules = json.loads(full_path.read_text(encoding="utf-8"))
        if not isinstance(rules, list):
            rules = []
        rules.append(rule_entry)
        changelog_id = None
        if not dry_run:
            score_before = _snapshot_governance_score()
            full_path.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
            changelog_id = self._svc.save_changelog(
                file_path="config/automation_rules.json",
                old_version=str(len(rules) - 1),
                new_version=str(len(rules)),
                changes_summary=f"automation: {rule_entry.get('agent_id', '')}",
                author="proposal_workflow",
                proposal_id=proposal_id,
            )
            if trigger_pitfall:
                _trigger_pitfall_collector()
            verify = _verify_after_rule_apply(proposal_id, governance_score_before=score_before)
        else:
            verify = {}
        return {
            "file_path": "config/automation_rules.json",
            "old_version": str(len(rules) - 1),
            "new_version": str(len(rules)),
            "changes_applied": True,
            "changelog_id": changelog_id,
            "dry_run": dry_run,
            "verify": verify,
        }

    def apply_approved(self, proposal_id: str, dry_run: bool = False, trigger_pitfall: bool = True) -> dict:
        """将已审批提案写入规则文件。

        1. 获取提案，验证 status == "approved"
        2. 读取目标规则文件
        3. 在文件中找到 old_content 对应的段落
        4. 替换为 new_content
        5. 更新版本号（RULE_VERSION 或 version 字段）
        6. 写入文件（除非 dry_run）
        7. 调用 save_changelog() 记录
        8. 返回 {"file_path", "old_version", "new_version", "changes_applied", "changelog_id"}
        """
        p = self._get_proposal(proposal_id)
        if not p:
            raise ValueError(f"提案不存在: {proposal_id}")
        if p.get("status") != "approved":
            raise ValueError(f"提案状态非 approved，无法应用: {proposal_id} status={p.get('status')}")

        prop = p.get("proposal") or {}
        file_path = p.get("file_path", "")
        proposal_type = prop.get("type", "")
        self._assert_allowed_path(file_path)

        # Wave 50: type=automation 写入 config/automation_rules.json
        if proposal_type == "automation":
            return self._apply_automation_proposal(proposal_id, p, dry_run, trigger_pitfall)

        full_path = self._resolve_path(file_path)
        if not full_path.exists():
            raise FileNotFoundError(f"规则文件不存在: {full_path}")

        old_content = prop.get("old_content") or ""
        new_content = prop.get("new_content") or ""
        if not old_content.strip():
            raise ValueError(f"提案 old_content 为空，无法安全替换: {proposal_id}")
        suggestion_type = prop.get("suggestion_type", "clarify")
        old_version = prop.get("old_version", "1.0.0")
        new_version = prop.get("new_version") or _bump_version(old_version, suggestion_type)
        changes_summary = prop.get("changes_summary", f"{suggestion_type}")

        text = full_path.read_text(encoding="utf-8")
        if old_content not in text:
            raise ValueError(f"old_content 在文件中未找到，可能文件已变更: {file_path}")

        new_text = text.replace(old_content, new_content, 1)

        # 更新版本号
        if full_path.suffix == ".mdc":
            new_text = _RULE_VERSION_RE.sub(
                f"<!-- RULE_VERSION:{new_version} -->",
                new_text,
                count=1,
            )
        elif full_path.name == "SKILL.md":
            new_text = _SKILL_VERSION_RE.sub(
                f'version: "{new_version}"',
                new_text,
                count=1,
            )

        changes_applied = True
        changelog_id = None
        verify: dict[str, Any] = {}

        if not dry_run:
            score_before = _snapshot_governance_score()
            full_path.write_text(new_text, encoding="utf-8")
            changelog_id = self._svc.save_changelog(
                file_path=file_path,
                old_version=old_version,
                new_version=new_version,
                changes_summary=changes_summary,
                author="proposal_workflow",
                proposal_id=proposal_id,
            )
            if trigger_pitfall:
                _trigger_pitfall_collector()
            verify = _verify_after_rule_apply(proposal_id, governance_score_before=score_before)

        return {
            "file_path": file_path,
            "old_version": old_version,
            "new_version": new_version,
            "changes_applied": changes_applied,
            "changelog_id": changelog_id,
            "dry_run": dry_run,
            "verify": verify,
        }

    def apply_all_approved(self, dry_run: bool = False) -> list[dict]:
        """批量应用所有已审批提案。"""
        rows = self._svc.get_proposals(status="approved", limit=100)
        results = []
        for p in rows:
            pid = p.get("id", "")
            if not pid:
                continue
            try:
                # 批量时仅在最后一次成功应用后触发 pitfall_collector
                results.append(self.apply_approved(pid, dry_run=dry_run, trigger_pitfall=False))
            except Exception as e:
                results.append({"proposal_id": pid, "error": str(e)})
        if not dry_run and any("changelog_id" in r and r["changelog_id"] for r in results):
            _trigger_pitfall_collector()
            _verify_after_rule_apply("batch_apply_all")
        return results


def _main() -> None:
    """命令行入口。"""
    import argparse

    parser = argparse.ArgumentParser(description="规则修订提案审批工作流")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="列出待审批提案")

    prev = sub.add_parser("preview", help="查看提案详情（markdown）")
    prev.add_argument("id", help="提案 ID")

    appr = sub.add_parser("approve", help="审批通过")
    appr.add_argument("id", help="提案 ID")

    rej = sub.add_parser("reject", help="拒绝提案")
    rej.add_argument("id", help="提案 ID")
    rej.add_argument("--reason", default="", help="拒绝原因")

    ba = sub.add_parser("batch-approve", help="批量审批")
    ba.add_argument("ids", nargs="+", help="提案 ID 列表")

    br = sub.add_parser("batch-reject", help="批量拒绝")
    br.add_argument("ids", nargs="+", help="提案 ID 列表")
    br.add_argument("--reason", default="", help="拒绝原因")

    ap = sub.add_parser("apply", help="应用已审批提案")
    ap.add_argument("id", help="提案 ID")
    ap.add_argument("--dry-run", action="store_true", help="仅预览不写入")

    apa = sub.add_parser("apply-all", help="批量应用所有已审批提案")
    apa.add_argument("--dry-run", action="store_true", help="仅预览不写入")

    args = parser.parse_args()
    wf = ProposalWorkflow()

    try:
        if args.cmd == "list":
            items = wf.list_pending()
            for p in items:
                print(f"  {p.get('id', '')} | {p.get('file_path', '')} | {p.get('status', '')}")
            print(f"\n共 {len(items)} 条待审批")

        elif args.cmd == "preview":
            print(wf.preview(args.id))

        elif args.cmd == "approve":
            r = wf.approve(args.id)
            print(f"已审批: {r.get('id', '')} {r.get('file_path', '')}")

        elif args.cmd == "reject":
            r = wf.reject(args.id, args.reason)
            print(f"已拒绝: {r.get('id', '')} {r.get('file_path', '')}")

        elif args.cmd == "batch-approve":
            for r in wf.batch_approve(args.ids):
                if "error" in r:
                    print(f"  [ERR] {r.get('proposal_id', '')}: {r['error']}")
                else:
                    print(f"  [OK] {r.get('id', '')} {r.get('file_path', '')}")

        elif args.cmd == "batch-reject":
            for r in wf.batch_reject(args.ids, args.reason):
                if "error" in r:
                    print(f"  [ERR] {r.get('proposal_id', '')}: {r['error']}")
                else:
                    print(f"  [OK] {r.get('id', '')} {r.get('file_path', '')}")

        elif args.cmd == "apply":
            r = wf.apply_approved(args.id, dry_run=args.dry_run)
            print(
                f"应用{'[dry-run]' if r.get('dry_run') else ''}: {r.get('file_path', '')} {r.get('old_version', '')} -> {r.get('new_version', '')}"
            )

        elif args.cmd == "apply-all":
            for r in wf.apply_all_approved(dry_run=args.dry_run):
                if "error" in r:
                    print(f"  [ERR] {r.get('proposal_id', '')}: {r['error']}")
                else:
                    print(f"  [OK] {r.get('file_path', '')} {r.get('old_version', '')} -> {r.get('new_version', '')}")

        else:
            print(f"未知命令: {args.cmd}")
            sys.exit(1)
    except Exception as e:
        print(f"错误: {e}")
        logger.exception("CLI 执行失败")
        sys.exit(1)


if __name__ == "__main__":
    _main()
