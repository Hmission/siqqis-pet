"""
硅炁智能体路由器 v3.3 — 程序化路由/回归/编排/移交/纠错/治理门禁/按需详情/并行执行。

命令：
  gate                                 门禁检查（LLM第一个tool_call必须是这个）
  route   --agent <id> [--context <text>] [--chain a,b,c] [--parallel] [--verbose]  路由+上下文+编排+并行（context 建议含 goal/success_criteria/evidence/non_goals/risk，见 docs/platform/SIQQIS_TASK_ENTRY_EPEV_AND_SUCCESS_CRITERIA.md §二）
  return  [--status success|failed|partial] [--validation passed|failed|needs_review] [--growth-category <kind>] [--evidence-ref <ref>] [--activation-id <id>] [--compact|--verbose]  回归（成长须显式验证与证据，compact 只缩终端）
  handoff --to <id> [--reason <text>] [--from-activation <id>]  专工间协作移交（保留上下文）
  inspect --target impact|large-files|preflight  按需查询详情（精简输出的补充入口）
  cancel [--activation-id <id>]        取消当前路由（纠错，不触发治理，清除门禁）
  status  [--verbose]                  查看当前路由状态（默认精简；verbose 含全量目录与历史）
  list                                 输出路由表（唯一真相源）

v3:   拆分为 4 模块（registry/state/governance/main），降低单文件复杂度。
v3.1: 治理门禁（governance_pending）+ 条件包含精简输出 + inspect 按需查询。
v3.2: gate 子命令——LLM 防绕过门禁检查点。
v3.3: 并行执行支持——active_agents 状态模型 + --parallel 路由 + 并行槽位管理(max=3)。
v3.4: KI-01 大文件拆分——cmd_* → agent_router_commands.py, 感知 → agent_router_perception.py。

修改前置条件:
- 读 .cursor/rules/persona.mdc 了解路由协议（gate→route→return 三阶段）
- 查 scripts/agent/agent_router_registry.py 路由表定义
- 查 scripts/agent/agent_router_hooks.py 钩子注册表

修改约束:
- PowerShell 环境: 禁用 heredoc / && 链式命令（pitfall#1/#2）
- gate→route→return 三阶段协议不可破坏，顺序不可跳过
- --trace 参数有 PowerShell 解析问题，用 --trace-file 替代（pitfall#21）
- route 输出 cognitive_context 时自动写 breadcrumb（pitfall#23），勿删除此逻辑
- 新增 hook 必须注册到 agent_router_hooks.py，禁止在本文件内硬编码
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys

# 管道场景下避免 stdout 块缓冲导致下游截断（PowerShell pipe）
os.environ.setdefault("PYTHONUNBUFFERED", "1")

# Windows 终端 UTF-8 输出
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(
        sys.stdout.buffer,
        encoding="utf-8",
        errors="replace",
        write_through=True,
    )
else:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(write_through=True)
        except Exception:
            pass

# ── 确保项目根在 sys.path ────────────────────────────
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_BASE)

# ── 子模块导入 ───────────────────────────────────────
from scripts.agent.agent_router_commands import (
    cmd_route,
    cmd_return,
    cmd_handoff,
    cmd_cancel,
    cmd_gate,
    cmd_status,
    cmd_list,
    cmd_stats,
    cmd_inspect,
    cmd_next_task,
    cmd_retro_done,
    cmd_govern_memory,
    runtime_gate,  # noqa: F401 — 供外部 import 使用
    cmd_route_intent,
)
from scripts.agent.agent_router_state import append_log, now
from scripts.agent.agent_router_stdout import COMPACT_STDOUT_ENV
from scripts.agent.verified_growth import ALLOWED_CATEGORIES

# 自动注册所有 return 钩子
try:
    import scripts.hooks  # noqa: F401
except ImportError:
    pass


# ============================================================
# CLI 入口
# ============================================================
def _merge_return_cli_evidence(trace_data, *, validation=None, categories=None, evidence_refs=None, summary=None):
    """Merge explicit CLI evidence before cmd_return; never infer validation from status."""
    if not any(value is not None for value in (validation, categories, evidence_refs, summary)):
        return trace_data
    if trace_data is not None and not isinstance(trace_data, dict):
        raise ValueError("验证/成长参数需要对象形式的 trace JSON")
    trace_data = dict(trace_data or {})
    if validation is not None:
        previous = trace_data.get("validation")
        trace_data["validation"] = {**previous, "status": validation} if isinstance(previous, dict) else validation
    if any(value is not None for value in (categories, evidence_refs, summary)):
        previous = trace_data.get("growth_evidence")
        if previous is not None and not isinstance(previous, dict):
            raise ValueError("trace.growth_evidence 必须是对象")
        evidence = dict(previous or {})
        for key, values in (("categories", categories), ("evidence_refs", evidence_refs)):
            existing = evidence.get(key, [])
            if not isinstance(existing, list):
                raise ValueError(f"trace.growth_evidence.{key} 必须是列表")
            merged = []
            for value in existing + list(values or []):
                value = str(value).strip()
                if key == "categories":
                    value = value.lower()
                    if value and value not in ALLOWED_CATEGORIES:
                        raise ValueError(f"未知成长类别: {value}")
                if value and value not in merged:
                    merged.append(value)
            evidence[key] = merged
        missing = [flag for key, flag in (("categories", "--growth-category"), ("evidence_refs", "--evidence-ref")) if not evidence[key]]
        if missing:
            raise ValueError("成长证据不完整，缺少 " + " 和 ".join(missing) + "；尚未执行 return")
        if summary is not None:
            evidence["summary"] = summary.strip()
        trace_data["growth_evidence"] = evidence
    return trace_data


def main():
    parser = argparse.ArgumentParser(description="硅炁智能体路由器")
    sub = parser.add_subparsers(dest="command")

    # route
    route_p = sub.add_parser("route", help="路由到目标智能体")
    route_p.add_argument("--agent", required=True, help="智能体ID")
    route_p.add_argument(
        "--context",
        default=None,
        help=(
            "任务上下文（JSON 字符串或自然语言）。前置验收建议包含：goal、success_criteria、"
            "evidence、non_goals、risk；模板与口径见 docs/platform/SIQQIS_TASK_ENTRY_EPEV_AND_SUCCESS_CRITERIA.md §二"
        ),
    )
    route_p.add_argument("--chain", default=None, help="编排队列（逗号分隔的智能体ID）")
    route_p.add_argument(
        "--parallel", action="store_true", default=False, help="并行模式：不回归已有智能体，添加并行任务"
    )
    route_p.add_argument(
        "--verbose", action="store_true", default=False, help="stdout 输出完整路由附包（默认仅主包+摘要）"
    )
    route_p.add_argument(
        "--rich-context",
        action="store_true",
        default=True,
        help="默认开启重型上下文富化（图谱/RAG/记忆包/稳定性附包）；使用 --fast 降级为轻量路由",
    )
    route_p.add_argument(
        "--fast",
        action="store_true",
        default=True,
        dest="fast",
        help="降级为轻量程序化路由：跳过图谱/RAG/记忆包/稳定性附包（默认开启）",
    )
    route_p.add_argument(
        "--full",
        action="store_false",
        dest="fast",
        help="完整路由：执行图谱/RAG/记忆包/稳定性附包等所有重型上下文富化（覆盖 --fast）",
    )
    # v0.9.1 · SOP §K.8 补救: 开工自动 claim · 防 worker 抢占
    route_p.add_argument(
        "--claim-paths",
        default=None,
        nargs="+",
        dest="claim_paths",
        help="显式 claim 本次 route 要改的路径 (空格分隔多条) · 覆盖 agent 默认前缀 · 让 §K git commit mutex 生效",
    )
    route_p.add_argument(
        "--claim-ttl",
        default=7200,
        type=int,
        dest="claim_ttl_seconds",
        help="claim 有效期秒 (默认 7200=2h) · TTL 到期自动失效 · 防 agent 崩溃遗留死锁",
    )

    # return
    return_p = sub.add_parser("return", help="回归硅炁")
    return_p.add_argument("--status", default="success", choices=["success", "failed", "partial"])
    return_p.add_argument("--source", default="task", choices=["task", "governance"])
    return_p.add_argument("--feedback", default=None, help="大王反馈")
    return_p.add_argument("--trace", default=None, help="执行追踪摘要（JSON字符串）")
    return_p.add_argument(
        "--trace-file", default=None, dest="trace_file", help="从文件读取trace JSON（PowerShell下替代--trace）"
    )
    return_p.add_argument("--validation", choices=["passed", "failed", "needs_review"], help="显式验证结果；success 不自动视为 passed")
    return_p.add_argument("--growth-category", action="append", choices=sorted(ALLOWED_CATEGORIES), help="已验证成长类别，可重复；须同时提供证据引用")
    return_p.add_argument("--evidence-ref", action="append", help="成长证据文件/命令结果引用，可重复")
    return_p.add_argument("--growth-summary", help="成长摘要；与现有 trace.growth_evidence 合并")
    return_p.add_argument(
        "--phase", default=None, choices=["recon", "exec", "qc", "fix", "governance"], help="执行阶段（结构化链路日志）"
    )
    return_p.add_argument("--confidence", default=None, type=float, help="置信度0-1（结构化链路日志）")
    return_p.add_argument(
        "--next-suggestion", default=None, dest="next_suggestion", help="建议下一步（结构化链路日志）"
    )
    # ADR-0376 L15：决策上报口。此前 `chain_logs.decisions` 在 227 行里 0 次出现（实测），
    # 因为下游 session_evolve_step 等的「大王决策短语 → king_anchors(D7)」判据依赖这个字段，
    # 而写入方 chain_logger.write_entry(decisions=…) 一直没有宿主入口 → D7 实质无采集通道。
    return_p.add_argument(
        "--decision",
        action="append",
        default=None,
        dest="decisions",
        help="本轮关键决策一条（可重复·最多 10 条）·写入 chain_logs.decisions 并供 D7 边界采集",
    )
    return_p.add_argument("--agent", default=None, dest="return_agent", help="并行模式下指定回归的智能体ID")
    return_p.add_argument("--activation-id", default=None, dest="activation_id", help="指定回归的 activation_id")
    return_p.add_argument(
        "--verbose", action="store_true", default=False, help="stdout 输出完整 return 附包（默认仅主包+摘要）"
    )
    return_p.add_argument("--fast", action="store_true", default=True, help="快速回归：跳过变更扫描/图谱/钩子/记忆总线等重操作（默认开启）")
    return_p.add_argument("--full", action="store_false", dest="fast", help="完整回归：执行所有变更扫描/图谱/钩子/记忆总线等重操作（覆盖 --fast）")

    # handoff
    handoff_p = sub.add_parser("handoff", help="协作移交")
    handoff_p.add_argument("--to", required=True, dest="to_agent", help="目标智能体ID")
    handoff_p.add_argument("--reason", default="", help="移交原因")
    handoff_p.add_argument(
        "--from-activation", default=None, dest="from_activation_id", help="指定被移交的 activation_id"
    )

    # inspect
    inspect_p = sub.add_parser("inspect", help="按需查询详情")
    inspect_p.add_argument(
        "--target",
        required=True,
        choices=["impact", "large-files", "preflight", "hooks"],
        help="查询目标：impact=影响文件 | large-files=大文件列表 | preflight=模块依赖 | hooks=完整hook结果",
    )

    # rollback
    rollback_p = sub.add_parser("rollback", help="回滚指定 checkpoint 的变更")
    rollback_p.add_argument("--trace", required=True, help="要回滚的 trace_id")

    # next (DAG感知路由)
    next_p = sub.add_parser("next", help="从任务图谱取下一任务并自动路由")
    next_p.add_argument("--graph-id", default=None, help="指定图谱ID（默认取最新活跃图谱）")

    # route-intent (v4 · 意图分析路由)
    intent_p = sub.add_parser("route-intent", help="自然语言意图分类自动路由（v4 新命令）")
    intent_p.add_argument("text", nargs="+", help="自然语言任务描述")
    intent_p.add_argument(
        "--context",
        default=None,
        help="额外任务上下文（JSON 字符串或自然语言）。前置验收建议包含：goal、success_criteria、evidence、non_goals、risk",
    )
    intent_p.add_argument("--verbose", action="store_true", default=False, help="stdout 输出完整路由附包")

    # gate / cancel / status / list / stats / retro-done / govern-memory
    gate_p = sub.add_parser("gate", help="门禁检查（LLM第一个tool_call必须是这个）")
    gate_p.add_argument("--verbose", action="store_true", default=False, help="输出完整观测附包（默认仅返回精简主包）")
    gate_p.add_argument(
        "--rich-context",
        action="store_true",
        default=False,
        help="显式开启完整门禁富化（完整 perception/长链/稳定性附包）；默认走轻量门禁",
    )
    cancel_p = sub.add_parser("cancel", help="取消当前路由")
    cancel_p.add_argument("--activation-id", default=None, dest="activation_id", help="指定取消的 activation_id")
    status_p = sub.add_parser("status", help="查看路由状态")
    status_p.add_argument(
        "--verbose", action="store_true", default=False, help="输出完整状态（含全量智能体目录与历史）"
    )
    sub.add_parser("list", help="输出路由表")
    sub.add_parser("stats", help="路由统计仪表盘")
    sub.add_parser("retro-done", help="标记复盘完成，更新复盘状态")
    govern_p = sub.add_parser("govern-memory", help="历史 session 从 chain_log 回填 auto-log 行（SSOT）")
    govern_p.add_argument("--dry-run", action="store_true", help="仅输出统计与 diff 预览，不写文件")
    govern_p.add_argument("--since", default=None, help="只处理文件名>=YYYY-MM-DD 的 session 文件")

    for lifecycle_parser in (gate_p, route_p, return_p):
        lifecycle_parser.add_argument("--compact", action="store_true", help="仅缩小终端输出，保留权限/主权/侦察/返回义务/警告和完整包路径；verbose 优先")

    args = parser.parse_args()
    if getattr(args, "compact", False):
        os.environ[COMPACT_STDOUT_ENV] = "1"
    if args.command == "route":
        chain = args.chain.split(",") if args.chain else None
        cmd_route(
            args.agent,
            context=args.context,
            chain=chain,
            parallel=args.parallel,
            verbose=getattr(args, "verbose", False),
            rich_context=not getattr(args, "fast", False) and getattr(args, "rich_context", True),
            claim_paths=getattr(args, "claim_paths", None),
            claim_ttl_seconds=getattr(args, "claim_ttl_seconds", 7200),
        )
    elif args.command == "return":
        trace_data = None
        trace_file = getattr(args, "trace_file", None)
        if trace_file:
            try:
                with open(trace_file, "r", encoding="utf-8") as _tf:
                    trace_data = json.load(_tf)
            except Exception as _e:
                print(
                    json.dumps({"warning": f"--trace-file 读取失败: {_e}, 继续执行"}, ensure_ascii=False),
                    flush=True,
                )
        if not trace_data and hasattr(args, "trace") and args.trace:
            try:
                trace_data = json.loads(args.trace)
            except json.JSONDecodeError:
                trace_data = {"summary": args.trace}
        if not trace_data:
            trace_data = {}
        if getattr(args, "phase", None):
            trace_data["phase"] = args.phase
        if getattr(args, "confidence", None) is not None:
            trace_data["confidence"] = args.confidence
        if getattr(args, "next_suggestion", None):
            trace_data["next_suggestion"] = args.next_suggestion
        # 只收非空字符串：blank 会占掉 chain_logger 的 10 条配额
        _decisions = [str(d).strip() for d in (getattr(args, "decisions", None) or []) if str(d).strip()]
        if _decisions:
            trace_data["decisions"] = _decisions[:10]
        try:
            trace_data = _merge_return_cli_evidence(
                trace_data,
                validation=args.validation,
                categories=args.growth_category,
                evidence_refs=args.evidence_ref,
                summary=args.growth_summary,
            )
        except ValueError as exc:
            return_p.error(str(exc))
        if not trace_data:
            trace_data = None
        cmd_return(
            status=args.status,
            source=args.source,
            trace=trace_data,
            return_agent=getattr(args, "return_agent", None),
            activation_id=getattr(args, "activation_id", None),
            verbose=getattr(args, "verbose", False),
            fast=getattr(args, "fast", False),
        )
        if hasattr(args, "feedback") and args.feedback:
            append_log(
                {
                    "timestamp": now(),
                    "event": "human_feedback",
                    "feedback": args.feedback,
                }
            )
    elif args.command == "handoff":
        cmd_handoff(args.to_agent, reason=args.reason, from_activation_id=getattr(args, "from_activation_id", None))
    elif args.command == "rollback":
        from scripts.hooks.checkpoint import rollback, list_checkpoints

        if args.trace == "list":
            print(json.dumps(list_checkpoints(), ensure_ascii=False, indent=2), flush=True)
        else:
            print(json.dumps(rollback(args.trace), ensure_ascii=False, indent=2), flush=True)
    elif args.command == "inspect":
        cmd_inspect(args.target)
    elif args.command == "gate":
        cmd_gate(
            verbose=getattr(args, "verbose", False),
            rich_context=not getattr(args, "fast", False) and getattr(args, "rich_context", True),
        )
    elif args.command == "cancel":
        cmd_cancel(activation_id=getattr(args, "activation_id", None))
    elif args.command == "status":
        cmd_status(verbose=getattr(args, "verbose", False))
    elif args.command == "list":
        cmd_list()
    elif args.command == "stats":
        cmd_stats()
    elif args.command == "retro-done":
        cmd_retro_done()
    elif args.command == "next":
        cmd_next_task(graph_id=args.graph_id)
    elif args.command == "route-intent":
        cmd_route_intent(
            text=" ".join(args.text),
            context=args.context,
            verbose=getattr(args, "verbose", False),
        )
    elif args.command == "govern-memory":
        cmd_govern_memory(
            dry_run=getattr(args, "dry_run", False),
            since=getattr(args, "since", None),
        )
    else:
        parser.print_help()
        sys.exit(1)

    # ── A2 · 路由三阶段收尾自动刷 session_mind（不阻塞主链） ──
    # gate/route/return/handoff/cancel/next 这些会改变 epoch（task_context+current_agent）的
    # 命令执行完毕后，自动写一次 active_snapshot，trigger=router_<cmd>。
    # list/status/stats/inspect/rollback 仅读，不触发（避免噪音）。
    _auto_refresh_triggers = {"gate", "route", "return", "handoff", "cancel", "next", "route-intent"}
    if getattr(args, "command", None) in _auto_refresh_triggers:
        try:
            from scripts.agent.session_mind_snapshot import write_snapshot

            write_snapshot(
                refresh_bridge=False,  # router 场景下 bridge 刚被 cmd_* 摸过，避免二次抖动
                trigger=f"router_{args.command}",
            )
        except Exception:
            pass
        # ── 守卫 TTL 自动刷新 — 解决门禁锁死问题 ──
        try:
            from scripts.governance.guard_refresh import refresh_session
            from scripts.agent.agent_router_state import get_session_id

            _sid = get_session_id()
            if _sid and _sid != "unknown":
                refresh_session(_sid)
        except Exception:
            pass


if __name__ == "__main__":
    main()
