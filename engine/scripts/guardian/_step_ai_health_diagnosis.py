"""Guardian AI 健康诊断 — EXP-034 L3-1 (2026-06-19)

每个 tick 完成后调用 cerebellum (DeepSeek V4 Flash) 分析系统体征摘要，
输出结构化健康诊断结果。

逻辑:
  guardian tick → 收集摘要(heartbeat+remote+daemon+service_health)
                → 调用 cerebellum 分析
                → 结果写入 tick record + outbox (如严重)

成本: 零（cerebellum 免费 DeepSeek V4 Flash）
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from scripts.guardian._guardian_common import _now_iso
from scripts.guardian._steps_outbox import SeverityLevel, _build_alert, _write_pending_files

# ── prompt 模板 ──────────────────────────────────────────────────────────────
_DIAGNOSIS_SYSTEM_PROMPT = """你是 OneTake MVP 系统的 AI 运维诊断专家（小脑 cerebellum）。
你的任务是分析 Guardian 守护进程采集的系统体征数据，输出结构化的健康诊断。

规则:
1. 只基于提供的体征数据做出判断，不要主观臆测
2. 如果所有体征正常，severity 应为 "normal"
3. 如果存在异常但系统仍可运行，severity 应为 "important"
4. 如果核心服务不可用，severity 应为 "critical"
5. root_cause_hypothesis 应为简短的一句话根因假设
6. recommended_actions 应为 1-3 条可操作建议
7. affected_modules 应为可能受影响的模块名列表

输出格式（仅 JSON，不要 markdown 代码块）:
{
  "severity": "normal|important|critical",
  "summary": "一句话摘要",
  "root_cause_hypothesis": "根因假设",
  "recommended_actions": ["建议1", "建议2"],
  "affected_modules": ["模块名1", "模块名2"],
  "confidence": 0.0-1.0
}"""

_DIAGNOSIS_PROMPT_TEMPLATE = """请分析以下 OneTake MVP 系统体征数据并输出诊断 JSON:

【时间】{tick_time}

【心跳汇总】
- 心跳 tick 数: {hb_total}
- 最后一次脉冲距现在: {hb_age_sec} 秒
- 呼吸记录数（近窗心跳计数）: {breathing_count}
- LLM 运行时: {llm_runtime_status}

【远端保活】
{remote_heartbeat_block}

【Daemon 守护】
{daemon_block}

【服务健康】
{service_health_block}

【上下文】
- 当前 Guardian 模式: {mode}
- 累计 tick 数: {tick_count}

请分析并输出诊断 JSON。"""


def _extract_int(d: dict[str, Any], key: str, default: int = 0) -> int:
    v = d.get(key)
    if v is None:
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _collect_vitals(record: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """从 tick record 收集体征摘要。

    2026-09-19 字段映射修复（AI 诊断误报根治）：与实际 tick record 结构对齐——
    heartbeat 实际字段为 ts/pid/tick/llm_runtime（无 total/age_sec）；breathing 为
    recent_hb_count（无 count）；daemon_guard 每 5 tick 执行（skip 形态必须显式说明，
    否则全 '?' 会被 LLM 判"数据缺失"误报 important）；service_health 为
    services/monitor_alive/ssot_services_*（无 total/up/down），无 NSSM 形态下 SSOT=0 合法。
    """
    steps = record.get("steps", {})

    # heartbeat（实际字段：ts/pid/tick/mode/host/llm_runtime）
    hb = steps.get("heartbeat") or {}
    hb_total = _extract_int(hb, "tick", 0)
    hb_age_sec = -1
    try:
        hb_ts = datetime.fromisoformat(str(hb.get("ts") or "").replace("Z", "+00:00"))
        hb_age_sec = max(0, int((datetime.now(timezone.utc) - hb_ts).total_seconds()))
    except (ValueError, TypeError):
        pass
    llm_rt = hb.get("llm_runtime") or {}
    llm_runtime_status = (
        f"{llm_rt.get('status', '?')} ({llm_rt.get('model', '?')})" if llm_rt else "未采集"
    )

    # breathing（实际字段：recent_hb_count/notes）
    breathing = steps.get("breathing") or {}
    breathing_count = _extract_int(breathing, "recent_hb_count", 0)

    # remote_heartbeat（skip 可带 reason：disabled=已停用 / 其他=节律控制）
    rh = steps.get("remote_heartbeat") or {}
    if rh.get("skip"):
        if str(rh.get("reason")) == "disabled":
            remote_block = "- 本 tick 跳过（已停用：无远端纯本地定调 2026-09-18）"
        else:
            remote_block = "- 本 tick 跳过（节律控制）"
    elif rh.get("ok"):
        remote_block = (
            f"- 状态: 正常\n"
            f"- config_id: `{rh.get('config_id', '?')}`\n"
            f"- 延迟: {rh.get('latency_ms', '?')}ms\n"
            f"- 模型: {rh.get('model', '?')}"
        )
    else:
        remote_block = (
            f"- 状态: **失败**\n"
            f"- config_id: `{rh.get('config_id', '?')}`\n"
            f"- 错误: {rh.get('reason', rh.get('error', 'unknown'))}"
        )

    # daemon_guard（每 5 tick 执行：skip 形态显式说明，不得输出全 '?'）
    dg = steps.get("daemon_guard") or {}
    if dg.get("skip"):
        daemon_block = f"- 本 tick 跳过（节流: {dg.get('reason', 'unknown')}）"
    else:
        daemon_block = (
            f"- 心跳文件年龄: {dg.get('hb_age_s', '?')}s\n"
            f"- PID 存活: {dg.get('pid_alive', '?')}\n"
            f"- 判定: {dg.get('verdict', '?')}\n"
            f"- 操作: {dg.get('action', 'none')}"
        )
        revive = dg.get("revive") or {}
        if revive:
            daemon_block += f"\n- 复活: started={revive.get('started')}, pid={revive.get('pid')}"

    # service_health（实际：services/monitor_alive/ssot_services_*；无 NSSM 形态 SSOT=0 合法）
    sh = steps.get("service_health") or {}
    loaded = sh.get("ssot_services_loaded", "?")
    alive = sh.get("ssot_services_alive", "?")
    down = sh.get("ssot_services_down", "?")
    svc_block = (
        f"- SSOT 声明服务: loaded={loaded} / alive={alive} / down={down}\n"
        f"- 该形态下 SSOT=0 为合法基线（deployed_services.json 未声明 NSSM 服务，非异常）\n"
        f"- 生命周期 monitor_alive: {sh.get('monitor_alive', '?')}"
    )
    svc_list = sh.get("services") or {}
    down_names = [
        k for k, v in svc_list.items()
        if isinstance(v, dict) and not v.get("alive", True)
    ]
    if down_names:
        svc_block += f"\n- 异常服务: {', '.join(sorted(down_names))}"

    return {
        "hb_total": hb_total,
        "hb_age_sec": hb_age_sec,
        "breathing_count": breathing_count,
        "llm_runtime_status": llm_runtime_status,
        "remote_heartbeat_block": remote_block,
        "daemon_block": daemon_block,
        "service_health_block": svc_block,
        "mode": ctx.get("mode") or hb.get("mode") or "?",
        "tick_count": ctx.get("tick_no") or record.get("tick") or hb.get("tick") or "?",
    }


def _parse_diagnosis(content: str) -> dict[str, Any]:
    """从 LLM 返回的文本中提取诊断 JSON。"""
    # 尝试直接解析
    try:
        return json.loads(content.strip())
    except json.JSONDecodeError:
        pass

    # 尝试提取被 markdown 代码块包裹的 JSON
    import re

    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", content, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass

    # 尝试找到第一个 { 和最后一个 }
    start = content.find("{")
    end = content.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError:
            pass

    return {"severity": "normal", "summary": "诊断解析失败", "parse_error": True}


def _run_kg_blast(modules: list[str]) -> list[dict[str, Any]]:
    """对受影响的模块列表执行 KG 6D 爆破分析 (L3-2)。

    每个模块调用 kg_blast_radius.run_blast_radius() 获取影响链。
    最多分析前 3 个模块，单个模块超时 15 秒。
    """
    results: list[dict[str, Any]] = []
    for mod in modules[:3]:
        try:
            from scripts.search.kg_blast_radius import run_blast_radius

            blast = run_blast_radius(mod, dims=["chain", "cluster", "policy"], tier="lite")
            summary = {
                "target": blast.get("_target", mod),
                "matched_nodes": len(blast.get("_matched_nodes", [])),
                "chain": {
                    "calls_up": blast.get("chain", {}).get("calls_up", [])[:10],
                    "calls_down": blast.get("chain", {}).get("calls_down", [])[:10],
                },
                "cluster": {
                    "members": blast.get("cluster", {}).get("members", [])[:10],
                },
                "policy": blast.get("policy", {}),
            }
            results.append(summary)
        except Exception as e:
            results.append({"target": mod, "error": str(e)})
    return results


def step_ai_health_diagnosis(
    ctx: dict[str, Any], record: dict[str, Any]
) -> dict[str, Any]:
    """AI 健康诊断步骤 — 收集体征 → 调用 cerebellum → 输出诊断。

    在 run_one_tick 末尾调用，需在 heartbeat/remote/daemon/service_health 之后。
    """
    result: dict[str, Any] = {
        "called": False,
        "severity": "normal",
        "diagnosis": None,
    }

    cfg = ctx.get("cfg") or {}
    ai_cfg = cfg.get("ai_health_diagnosis") or {}
    if not ai_cfg.get("enabled", True):
        result["skip"] = True
        result["reason"] = "disabled"
        return result

    # 收集体征
    vitals = _collect_vitals(record, ctx)
    prompt = _DIAGNOSIS_PROMPT_TEMPLATE.format(
        tick_time=_now_iso(),
        **vitals,
    )

    # 调用 cerebellum
    try:
        from services.local_llm_client import call_sub_brain_sync, LLMResult

        llm_result: LLMResult = call_sub_brain_sync(
            prompt=prompt,
            system_prompt=_DIAGNOSIS_SYSTEM_PROMPT,
            max_tokens=1024,
            temperature=0.1,
            timeout=45,
            usage_log_extra={
                "task_type": "guardian_ai_health_diagnosis",
                "source": "guardian_loop",
            },
        )
    except Exception as e:
        result["error"] = f"cerebellum 调用异常: {e}"
        return result

    result["called"] = True
    result["latency_ms"] = llm_result.latency_ms
    result["model"] = llm_result.model
    result["tokens"] = llm_result.tokens_input + llm_result.tokens_output

    if not llm_result.ok:
        result["error"] = llm_result.error
        result["severity"] = "normal"  # 诊断失败不影响主循环
        return result

    # 解析诊断结果
    diagnosis = _parse_diagnosis(llm_result.content)
    result["diagnosis"] = diagnosis
    result["severity"] = diagnosis.get("severity", "normal")
    sev = diagnosis.get("severity", "normal")

    # ── L3-2: KG 爆破分析 (受影响的模块) ─────────────────────────────────
    kg_blasts: list[dict[str, Any]] = []
    affected = diagnosis.get("affected_modules", [])
    if sev in ("critical", "important") and affected:
        kg_blasts = _run_kg_blast(affected[:3])  # 最多分析 3 个模块
        result["kg_blasts"] = kg_blasts

    # 如果诊断严重，生成告警并推送到 outbox
    if sev in ("critical", "important"):
        title = f"AI 健康诊断: {diagnosis.get('summary', '系统异常')}"
        body_lines = [
            f"## AI 健康诊断报告",
            f"",
            f"**严重等级**: {sev.upper()}",
            f"**摘要**: {diagnosis.get('summary', '无')}",
            f"**根因假设**: {diagnosis.get('root_cause_hypothesis', '未知')}",
            f"**置信度**: {diagnosis.get('confidence', '?')}",
            f"",
            f"### 建议操作",
        ]
        for act in diagnosis.get("recommended_actions", [])[:5]:
            body_lines.append(f"- {act}")

        affected = diagnosis.get("affected_modules", [])
        if affected:
            body_lines.append("")
            body_lines.append("### 受影响模块")
            for mod in affected:
                body_lines.append(f"- `{mod}`")

        # L3-2: 追加 KG 爆破结果
        if kg_blasts:
            body_lines.append("")
            body_lines.append("### KG 影响链分析 (6D Blast)")
            for blast in kg_blasts:
                target = blast.get("target", "?")
                matched = blast.get("matched_nodes", 0)
                chain = blast.get("chain", {})
                cluster = blast.get("cluster", {})
                calls_up = len(chain.get("calls_up", []) or [])
                calls_down = len(chain.get("calls_down", []) or [])
                members = len(cluster.get("members", []) or [])
                body_lines.append(
                    f"- `{target}`: 匹配 {matched} 节点, "
                    f"上游 {calls_up} 调用者, 下游 {calls_down} 被调用者, "
                    f"同簇 {members} 成员"
                )
                # 风险等级
                risk = blast.get("policy", {}).get("overall_risk", "unknown")
                body_lines.append(f"  - 风险: {risk}")

        body = "\n".join(body_lines)
        alert_severity = (
            SeverityLevel.CRITICAL if sev == "critical" else SeverityLevel.IMPORTANT
        )
        alert_priority = "urgent" if sev == "critical" else "important"

        alert = _build_alert(
            "guardian_ai_diagnosis",
            title,
            body,
            priority=alert_priority,
            severity=alert_severity,
        )
        _write_pending_files([alert])
        result["alert_posted"] = True

    return result
