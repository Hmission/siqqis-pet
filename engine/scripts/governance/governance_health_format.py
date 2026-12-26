"""治理健康检查的文本报告格式化。

从 governance_health_check.py 拆出，保持行为一致。外部只调用
`format_text_report(report)`。
"""

from __future__ import annotations

from typing import Dict


def format_text_report(report: Dict) -> str:
    """生成人类可读的文本报告。"""
    lines = []
    lines.append(f"=== 治理健康检查 ({report['mode']}) ===")
    lines.append(f"时间: {report['timestamp']}")
    lines.append(f"评分: {report['governance_score']}/100")
    lines.append(f"通过: {report['passed']}/{report['total_checks']}  耗时: {report['duration_seconds']}s")
    lines.append("")

    for check in report.get("checks", []):
        name = check.get("check", "unknown")
        status = check.get("status", "?")
        icon = {"pass": "✅", "fail": "❌", "error": "❌", "warn": "⚠️", "skip": "⏸"}.get(status, "⚠️")
        kind_suffix = f" [{check.get('skip_kind')}]" if status == "skip" else ""
        lines.append(f"  {icon} {name}: {status}{kind_suffix}")

        if status == "skip" and check.get("skip_kind") in ("missing", "unmeasured"):
            reason = check.get("message") or check.get("detail") or check.get("reason") or ""
            if reason:
                lines.append(f"      {reason}")

        if name == "file_lines" and check.get("violations"):
            for v in check["violations"][:5]:
                lines.append(f"      {v['path']}: {v['lines']} 行 ({v['level']})")
        elif name == "session_memory" and check.get("violations"):
            for v in check["violations"]:
                lines.append(f"      {v['file']}: {v['lines']} 行 (上限 {v['limit']})")
        elif name == "uncommitted_changes":
            lines.append(f"      {check.get('count', 0)} 个文件未提交 (阈值 {check.get('threshold', 20)})")
        elif name == "doc_registration" and check.get("unregistered"):
            for doc in check["unregistered"][:5]:
                lines.append(f"      未登记: {doc}")
            total = check.get("total_unregistered", 0)
            if total > 5:
                lines.append(f"      ... 还有 {total - 5} 个")
        elif name == "test_server_health":
            lines.append(f"      {'运行中' if check.get('healthy') else '未运行'}")
        elif name == "log_health":
            lines.append(f"      扫描 {check.get('scanned', 0)} 个日志文件")
            sj = check.get("server_jsonl") or {}
            if sj.get("files_count", 0):
                lines.append(
                    f"      server_jsonl: {sj.get('files_count')} 个, 合计 {sj.get('total_mb', 0)}MB "
                    f"(阈 warn {sj.get('warn_mb_policy')} / max {sj.get('max_mb_policy')} MB)"
                )
            for v in check.get("violations", [])[:5]:
                reason = v.get("reason", "")
                if reason in ("over_max", "over_warn", "over_max_server_jsonl", "over_warn_server_jsonl"):
                    lines.append(f"      {v['file']}: {v['size_mb']}MB ({v['level']})")
                elif reason == "stale":
                    lines.append(f"      {v['file']}: {v.get('hours_stale', '?')}h 未更新")
            if check.get("alerts_written", 0):
                lines.append(f"      已写入 {check['alerts_written']} 条告警到 log_alerts.jsonl")
        elif name == "manifest_711":
            lines.append(f"      覆盖率: {check.get('manifest_coverage', 'N/A')}")
            lines.append(f"      711能力: {check.get('capabilities_score', 'N/A')}")
            if check.get("missing_modules"):
                lines.append(f"      缺失: {', '.join(check['missing_modules'][:5])}")
        elif name == "decoupling_metrics":
            lines.append(f"      综合解耦分: {check.get('overall_score', 0)}/100")
            lines.append(
                f"      契约/反向依赖/行数/门面/MCP: {check.get('contract_coverage', 0)}%/{check.get('reverse_deps_violations', 0)}违/{check.get('file_compliance', 0)}%/{check.get('facade_coverage', 0)}%/{check.get('mcp_coverage', 0)}%"
            )
        elif name == "chain_completeness":
            # W6b：旧版读 executed_traces_7d / total_chains / details —— 该检查从未产出这三个键，
            # 于是 59.5% 被渲染成「(0 traces / 0 chains)」假零。改为读真实产物：
            # executed_trace_ids(list) / mother_chain_count(分母=母仓可执行链) / message。
            # 缺字段一律显式「-」，不拿 0 冒充未测。
            lines.append(f"      {check.get('message') or check.get('details') or ''}")
            if status != "skip":
                traces = check.get("executed_trace_ids")
                n_traces = (
                    len(traces)
                    if isinstance(traces, (list, tuple, set))
                    else check.get("executed_traces_7d")
                )
                denom = check.get("mother_chain_count")
                if denom is None:
                    denom = check.get("total_chains")
                if denom is None:
                    map_count = check.get("chain_map_count")
                    excluded = (check.get("excluded_non_mother_chains") or {}).get("count")
                    if isinstance(map_count, int) and isinstance(excluded, int):
                        denom = map_count - excluded
                lines.append(
                    f"      覆盖率: {check.get('coverage_pct', 0)}% "
                    f"({n_traces if isinstance(n_traces, int) else '-'} traces / "
                    f"{denom if isinstance(denom, int) else '-'} chains)"
                )
        elif name == "chain_continuity":
            lines.append(f"      {check.get('details', '')}")
            lines.append(f"      断裂: {check.get('breaks', 0)} / 总条目: {check.get('total_entries', 0)}")
            bb = check.get("break_buckets") or {}
            if bb and check.get("breaks", 0):
                lines.append(f"      根因桶: {bb}")
        elif name == "chain_execution_stability":
            lines.append(f"      {check.get('message', '')}")
            mcr = check.get("missing_core_reasons") or []
            if mcr:
                lines.append(f"      缺核明细: {', '.join(str(x) for x in mcr[:8])}")
            lines.append(
                f"      rollout={check.get('rollout_phase', 'disabled')} "
                f"embodied_missing={check.get('embodied_missing_core', 0)} "
                f"feedback_24h={check.get('feedback_recent_count', 0)} "
                f"rollback={'yes' if check.get('rollback_required') else 'no'}"
            )
        elif name == "feedback_system":
            lines.append(f"      {check.get('detail', '')}")
        elif name == "rule_versions":
            lines.append(f"      {check.get('detail', '')} ({check.get('coverage_pct', 0)}%)")
        elif name == "rule_conflicts":
            lines.append(f"      {check.get('detail', '')}")
        elif name == "pin_registry":
            detail = check.get("detail", {})
            if isinstance(detail, dict):
                lines.append(f"      hash={detail.get('hash', '?')}, node_count={detail.get('node_count', 0)}")
            else:
                lines.append(f"      {detail}")
            if check.get("status") == "warn":
                lines.append(f"      ⚠️ {check.get('message', '')}")
        elif name == "agent_sovereignty":
            lines.append(f"      {check.get('detail', '')}")
            if check.get("passed_steps"):
                lines.append(f"      通过: {', '.join(check['passed_steps'])}")
            if check.get("failures"):
                for item in check["failures"][:3]:
                    lines.append(f"      失败: {item.get('step')} -> {item.get('reason')}")
            if check.get("spec"):
                lines.append(f"      规范: {check['spec']}")
        elif name == "memory_bus_health":
            if check.get("issues"):
                for iss in check["issues"]:
                    lines.append(f"      {iss}")
            else:
                lines.append(f"      检查 {check.get('sources_checked', 0)} 个数据源，全部正常")
        elif name == "evaluation_surface_matrix":
            lines.append(
                f"      version={check.get('doc_version', 'unknown')} "
                f"task_types={check.get('task_types_total', 0)} "
                f"path={check.get('path', '')}"
            )
            if check.get("status") != "pass":
                if check.get("missing_sections"):
                    lines.append(f"      缺 section: {', '.join(check['missing_sections'][:4])}")
                if check.get("missing_task_types"):
                    lines.append(f"      缺 task_type: {', '.join(check['missing_task_types'][:6])}")
                if check.get("missing_references"):
                    lines.append(f"      缺 reference: {', '.join(check['missing_references'][:6])}")
                if check.get("missing_entrypoints"):
                    lines.append(f"      缺 entrypoint: {', '.join(check['missing_entrypoints'][:3])}")
        elif name == "task_handle_contract":
            lines.append(
                f"      version={check.get('doc_version', 'unknown')} "
                f"layers={check.get('layer_count', 0)} "
                f"path={check.get('path', '')}"
            )
            if check.get("status") != "pass":
                if check.get("missing_sections"):
                    lines.append(f"      缺 section: {', '.join(check['missing_sections'][:4])}")
                if check.get("missing_layers"):
                    lines.append(f"      缺 layer: {', '.join(check['missing_layers'][:4])}")
                if check.get("missing_references"):
                    lines.append(f"      缺 reference: {', '.join(check['missing_references'][:6])}")
        elif name == "main_bridge_index_sampling":
            lines.append(
                f"      version={check.get('doc_version', 'unknown')} "
                f"indices={check.get('indices_total', 0)} "
                f"path={check.get('path', '')}"
            )
            if check.get("live_missing_indices"):
                lines.append(f"      live sample 为空: {', '.join(check['live_missing_indices'][:4])}")
        elif name == "nine_chain_scores":
            if check.get("weak_chains"):
                for w in check["weak_chains"][:5]:
                    lines.append(f"      {w.get('chain', '?')}: {w.get('score', 0)}%")
            else:
                lines.append(f"      {check.get('chain_count', 0)} 条链，阈值 {check.get('threshold', 60)}%")
        elif name == "cross_chain_bridge":
            if check.get("weak_bridges"):
                for w in check["weak_bridges"][:5]:
                    lines.append(f"      {w.get('bridge', '?')}: {w.get('health', 0)}%")
            else:
                lines.append(f"      {check.get('bridge_count', 0)} 座跨链桥，阈值 {check.get('threshold', 60)}%")

    gap_lines = []
    for gap in report.get("capability_gaps") or []:
        gap_lines.append(f"  - 能力缺口 [{gap.get('check')}]：{gap.get('reason', '')}")
    for gap in report.get("measurement_gaps") or []:
        gap_lines.append(f"  - 测量欠账 [{gap.get('check')}]：{gap.get('reason', '')}")
    sb = report.get("skip_breakdown") or {}
    if gap_lines:
        lines.append("")
        lines.append(
            "读数缺口（不计分，但不静默）："
            f"not_applicable={sb.get('not_applicable', 0)} "
            f"missing={sb.get('missing', 0)} unmeasured={sb.get('unmeasured', 0)} "
            f"undeclared={sb.get('undeclared', 0)}"
        )
        lines.extend(gap_lines)

    lines.append("")
    return "\n".join(lines)
