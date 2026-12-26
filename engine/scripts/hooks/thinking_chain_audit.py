"""
谛听 · 思维链质检钩子 — 每次 return 自动运行。

7维度审计（全部基于已有结构化数据，零遍历）：
  D1 侦察合规  — 面包屑验证 cognitive_map + pitfall 是否真的跑了
  D2 链路完整  — trace 是否结构化、duration 是否异常
  D3 变更质量  — validation/auto_test hook 结果
  D4 错误闭环  — trace.errors 是否非空且被处理
  D5 治理遵从  — governance_hints 是否被消解
  D6 效率趋势  — duration / files_touched 与历史均值比较
  D7 声明 vs 实际 — **ADR-0384 E5 实装**：findings/decisions 里的「实测/已验证/已修复」类断言
                    是否有当轮命令/证据/变更集支撑（GT04 + GT07）
  D8-D10（组织合规/作风落实/路由精度）仍未实装，不计入自评口径

每维度 0.0-1.0 打分，写入 data/governance/thinking_quality.json。
当总分 < 0.6 时在 return 输出中标记 audit_alert。

【ADR-0383 D3 三态纪律】维度无数据时一律返回 None（JSON null）并在聚合中排除，
**禁止用 0.5/0.7 等常量顶替**——常量分会把「没测」演成「中等健康」，并把总分钉在
告警阈值之上（实测：120 次审计里 D3/D5/D6 恒为 0.5/0.7/0.7，总分 0.617 只差 0.017
就永远不告警）。全部维度皆 None 时 total=None，输出 measurement=insufficient，
不得默认健康，也不得计入告警。

【ADR-0383 C6 落点归一】经验沉淀的唯一真身是 `data/agent_memory/pitfalls.json`
（10+ 既有消费者：memory_bus D4 伤疤记忆、subconscious/sources、memory_governance、
nightly_9d_distill、dev_kickoff、skill_tree_scan…）。旧口径 `data/pitfall_kb.json`、
`data/pitfall_kb/`、`data/pitfalls.json` 均为**不存在的别名路径**，勿再写入或引用。
本 hook 不直接写坑库：重复模式的沉淀走谛听人工判定 + `scripts/governance/memory_governance.py`
去重治理通道（避免审计钩子自动写库造成噪声堆积）。

自消减机制（修正后口径）：findings → 谛听判定为可复现坑 → 写入 pitfalls.json
→ recon 时 project_search --pitfall 注入 → 问题不再复现 → 分数上升 → alert 消失。

修改前置条件:
- 读 data/governance/thinking_quality.json 了解历史评分趋势
- 读 data/thinking_breadcrumbs.jsonl 了解面包屑格式和 route_injected 模式

修改约束:
- 7维度(D1-D7)评分范围 0.0-1.0 或 None，新增维度需同步更新 dimensions dict 和文档
- D1: cognitive_map breadcrumb 含 mode=route_injected 视为等效执行（pitfall#23）
- D2: auto_generated trace 保底 0.8，LLM 补 findings/decisions 可达 1.0（pitfall#24）
- D7 已实装（ADR-0384 E5）：声明类断言无当轮证据支撑则判低分；D8-D10 仍**尚未实装**，不得计入自评口径
- 此钩子在每次 agent_router return 时自动执行，性能敏感禁止文件遍历
- 历史评分数据不得回填或改写（改判据不改历史，否则等于伪造复盘完成）
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

BASE = Path(__file__).resolve().parent.parent.parent
QUALITY_FILE = BASE / "data" / "governance" / "thinking_quality.json"
BREADCRUMB_FILE = BASE / "data" / "thinking_breadcrumbs.jsonl"

# ADR-0384 E5（D7）：强断言词与仓内路径抽取
_re_claim = re.compile(r"实测|已验证|已确认|已修复|已落地|已接通|已闭环|验证通过")
_re_path = re.compile(
    r"(?:scripts|tests|utils|config|docs|services|daemon|siqqis_core|\.qoder|\.cursor|\.githooks|\.github)"
    r"/[A-Za-z0-9_.\-/]+\.(?:py|json|md|yml|yaml|js|ts|tsx|sql)"
)


def _read_quality() -> dict:
    if QUALITY_FILE.exists():
        try:
            return json.loads(QUALITY_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {
        "total_audits": 0,
        "dimension_avgs": {},
        "recent_scores": [],
        "alerts_history": [],
        "last_updated": None,
    }


def _write_quality(data: dict) -> None:
    QUALITY_FILE.parent.mkdir(parents=True, exist_ok=True)
    data["last_updated"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    try:
        QUALITY_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _round_or_none(value, ndigits: int = 2):
    """ADR-0383：None 就是 None，不得在任何环节被折叠成数值。"""
    return None if value is None else round(float(value), ndigits)


def _findings_fingerprint(findings: list[str]) -> str:
    """ADR-0383 C8：同文告警的指纹（用于聚合，不再每条重复存全文）。"""
    joined = "|".join(sorted(str(f) for f in (findings or [])))
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()[:10]


def _score_d1_recon_compliance(ctx: dict, duration: float) -> tuple[float | None, list[str]]:
    """D1: 侦察合规 — cognitive_map + pitfall 面包屑是否存在于执行时间窗口内。

    ADR-0383：无面包屑文件 / 模块不可用 = **不可测**，返回 None（旧实现给 0.3/0.5，
    把「测不到」演成「半合规」）。
    """
    findings = []
    if not BREADCRUMB_FILE.exists():
        findings.append("无面包屑文件，D1 不可测")
        return None, findings

    window_minutes = max(duration / 60 + 1, 2)
    try:
        from scripts.agent.thinking_breadcrumb import read_recent

        crumbs = read_recent(minutes=int(window_minutes))
    except ImportError:
        return None, ["面包屑模块不可用，D1 不可测"]

    has_cognitive = any(c.get("tool") == "cognitive_map" for c in crumbs)
    has_pitfall = any(c.get("tool") == "pitfall_search" for c in crumbs)

    score = 0.0
    if has_cognitive:
        score += 0.5
    else:
        findings.append("cognitive_map未执行")
    if has_pitfall:
        score += 0.5
    else:
        findings.append("pitfall_search未执行")

    # governance source 跳过recon是合理的
    if ctx.get("source") == "governance":
        score = max(score, 0.7)
        if findings:
            findings = [f + "（治理回归可豁免）" for f in findings]

    return score, findings


def _score_d2_chain_integrity(ctx: dict) -> tuple[float, list[str]]:
    """D2: 链路完整 — trace 结构化程度。
    auto_generated trace 保底 0.8，LLM 手动补充 findings/decisions 可达 1.0。
    """
    findings = []
    trace = ctx.get("trace") or {}
    score = 0.5

    if not trace:
        findings.append("return无trace，链路日志缺失")
        return 0.2, findings

    if isinstance(trace, dict):
        is_auto = trace.get("auto_generated", False)
        has_phase = "phase" in trace
        has_findings = bool(trace.get("findings"))
        has_decisions = bool(trace.get("decisions"))
        has_confidence = "confidence" in trace

        if is_auto:
            score = 0.8
            if has_findings and isinstance(trace["findings"], list) and len(trace["findings"]) > 0:
                score += 0.1
            if has_decisions and isinstance(trace["decisions"], list) and len(trace["decisions"]) > 0:
                score += 0.1
            score = min(score, 1.0)
        else:
            structured = sum([has_phase, has_findings, has_decisions, has_confidence])
            score = 0.3 + (structured / 4) * 0.7

        if not has_phase:
            findings.append("trace缺少phase字段")
        if not is_auto and not has_findings:
            findings.append("trace缺少findings字段")
    else:
        findings.append("trace非结构化（应为dict）")
        score = 0.3

    return score, findings


def _score_d3_change_quality(ctx: dict, hook_results: dict) -> tuple[float | None, list[str]]:
    """D3: 变更质量 — validation + auto_test 结果。

    ADR-0383：两个数据源都缺席时 = **不可测**，返回 None（旧实现给 0.5，
    把「没验证」洗成「中等质量」，与 2026-09-06 三态判型铁律冲突）。
    """
    findings = []
    score = 0.7

    validation = hook_results.get("validation") or {}
    if validation.get("has_errors"):
        score -= 0.3
        findings.append(f"代码验证发现 {validation.get('total_errors', '?')} 个错误")

    auto_test = hook_results.get("auto_test") or {}
    if auto_test.get("failed", 0) > 0:
        score -= 0.3
        findings.append(f"测试失败: {auto_test['failed']} 个")
    elif auto_test.get("passed", 0) > 0:
        score = min(score + 0.2, 1.0)

    if not validation and not auto_test:
        findings.append("无验证数据（validation/auto_test 均未返回），D3 不可测")
        return None, findings

    return max(score, 0.0), findings


def _score_d4_error_closure(ctx: dict) -> tuple[float, list[str]]:
    """D4: 错误闭环 — trace 中的 errors 是否被记录。"""
    findings = []
    trace = ctx.get("trace") or {}
    status = ctx.get("status", "unknown")

    if status == "failed":
        errors = trace.get("errors", []) if isinstance(trace, dict) else []
        if errors:
            return 0.6, [f"失败但记录了 {len(errors)} 个错误（有闭环意识）"]
        else:
            return 0.2, ["失败且未记录错误原因"]

    if status == "success":
        errors = trace.get("errors", []) if isinstance(trace, dict) else []
        if errors:
            return 0.8, [f"成功但记录了 {len(errors)} 个过程错误（诚实自报）"]
        return 1.0, []

    return 0.5, [f"状态为 {status}"]


def _score_d5_governance_adherence(ctx: dict) -> tuple[float | None, list[str]]:
    """D5: 治理遵从 — governance_hints 是否被消解。

    ADR-0383：旧实现只有一个 if（source==governance→1.0 否则 0.7），而本文件开头
    就声称 D5 审「governance_hints 是否被消解」却从未读 hints = 常量维度零判据。
    现接真判据；无 hints 数据 → None（不可测），不得再给 0.7。
    """
    findings = []
    source = ctx.get("source", "task")

    if source == "governance":
        return 1.0, []

    hints = ctx.get("governance_hints")
    if not isinstance(hints, dict) or not hints:
        return None, ["无 governance_hints 数据，D5 不可测"]

    unresolved = []
    auto = hints.get("auto") or {}
    manual = hints.get("manual") or {}
    for key in ("doc_sync", "index_update", "kb_sync", "d_format_check", "git_commit_due"):
        if auto.get(key):
            unresolved.append(f"auto.{key}")
    if manual.get("large_file_count", 0):
        unresolved.append(f"manual.large_file_count={manual['large_file_count']}")

    if not unresolved:
        return 1.0, []

    findings.append(f"治理提示未消解 {len(unresolved)} 项: {', '.join(unresolved[:4])}")
    return 0.5, findings


def _score_d6_efficiency(ctx: dict, quality_data: dict) -> tuple[float | None, list[str]]:
    """D6: 效率趋势 — duration 与历史均值比较。

    ADR-0383：duration 缺失（fast 路径旧实现根本不传该键 → 实测 duration_s 恒 0）
    或历史无有效样本时 = **不可测**，返回 None（旧实现恒返回 0.7，其 0.4/0.6/0.9
    三档成为永不触发的死码）。
    """
    findings = []
    duration = ctx.get("duration", 0) or 0

    if not duration or duration <= 0:
        return None, ["无 duration 数据，D6 不可测"]

    recent = quality_data.get("recent_scores", [])
    if len(recent) < 3:
        return None, ["历史样本不足 3 条，D6 不可测"]

    recent_durations = [r.get("duration_s", 0) for r in recent[-10:] if r.get("duration_s")]
    if not recent_durations:
        return None, ["历史 duration 全为 0，D6 不可测"]

    avg_duration = sum(recent_durations) / len(recent_durations)

    if duration > avg_duration * 2:
        findings.append(f"耗时 {duration:.0f}s 是历史均值 {avg_duration:.0f}s 的 {duration/avg_duration:.1f} 倍")
        return 0.4, findings
    elif duration > avg_duration * 1.5:
        return 0.6, [f"耗时偏高: {duration:.0f}s vs 均值 {avg_duration:.0f}s"]
    else:
        return 0.9, []


def _score_d7_claim_vs_reality(ctx: dict) -> tuple[float | None, list[str]]:
    """D7: 声明 vs 实际 — 代理的断言是否有当轮证据支撑（ADR-0384 E5 · GT04/GT07）。

    为什么需要这一维：本仓反复出现「把推断写成实测」「声明已修但无实体」，
    而 D1-D6 无一能发现它（它们看的是过程合规，不看声明与事实的一致性）。

    判据（全机器可算，不靠 LLM）：
      1) 从 trace.findings / trace.decisions / trace.summary 抽出**强断言**（实测/已验证/已修复/已落地/已接通/已闭环）
      2) 支撑证据 = trace.commands 非空 或 trace.evidence_refs 非空 或 hook_results 里有 validation/auto_test 结果
      3) 若 ctx 带 changed_files，额外比对：声明里提到的仓内路径是否真在变更集里
      4) 无强断言 → None（不可测，GT02：不得给常量分）
    """
    findings = []
    trace = ctx.get("trace") if isinstance(ctx.get("trace"), dict) else {}

    claims_text = " ".join(
        str(x) for x in (
            [trace.get("summary") or ""]
            + list(trace.get("findings") or [])
            + list(trace.get("decisions") or [])
        ) if x
    )
    if not claims_text.strip():
        return None, ["无声明文本，D7 不可测"]

    strong = _re_claim.search(claims_text)
    if not strong:
        # 没有强断言 = 本轮未声称任何需自证的事，不可测（不得当满分）
        return None, []

    supports = []
    if trace.get("commands"):
        supports.append(f"commands={len(trace['commands'])}")
    if trace.get("evidence_refs"):
        supports.append(f"evidence_refs={len(trace['evidence_refs'])}")
    hook_results = ctx.get("hook_results") or {}
    if hook_results.get("validation") or hook_results.get("auto_test"):
        supports.append("validation/auto_test")

    score = 1.0
    if not supports:
        score = 0.3
        findings.append(
            f"D7: 声明含「{strong.group(0)}」类强断言但无当轮命令/证据支撑（GT04：实测必须能指出命令与输出）"
        )

    # 声明提到的仓内路径是否真在变更集里（仅在 ctx 带 changed_files 时做，不猜）
    changed = ctx.get("changed_files")
    if isinstance(changed, (list, tuple, set)) and changed:
        changed_norm = {str(c).replace("\\", "/") for c in changed}
        mentioned = set(_re_path.findall(claims_text))
        if mentioned:
            missing = sorted(m for m in mentioned if m not in changed_norm)
            if missing:
                score = min(score, 0.5)
                findings.append(
                    f"D7: 声明提到 {len(missing)} 个路径不在本轮变更集（GT07 声明必有实体）: "
                    + ", ".join(missing[:3])
                )

    return score, findings


def thinking_chain_audit_hook(ctx: dict) -> dict | None:
    """主入口：6维度审计，输出质量分和发现。"""
    try:
        hook_results = ctx.get("hook_results") or {}
        duration = ctx.get("duration", 0) or 0
        quality_data = _read_quality()

        dimensions = {}
        all_findings = []

        d1_score, d1_findings = _score_d1_recon_compliance(ctx, duration)
        dimensions["D1_recon_compliance"] = d1_score
        all_findings.extend(d1_findings)

        d2_score, d2_findings = _score_d2_chain_integrity(ctx)
        dimensions["D2_chain_integrity"] = d2_score
        all_findings.extend(d2_findings)

        d3_score, d3_findings = _score_d3_change_quality(ctx, hook_results)
        dimensions["D3_change_quality"] = d3_score
        all_findings.extend(d3_findings)

        d4_score, d4_findings = _score_d4_error_closure(ctx)
        dimensions["D4_error_closure"] = d4_score
        all_findings.extend(d4_findings)

        d5_score, d5_findings = _score_d5_governance_adherence(ctx)
        dimensions["D5_governance"] = d5_score
        all_findings.extend(d5_findings)

        d6_score, d6_findings = _score_d6_efficiency(ctx, quality_data)
        dimensions["D6_efficiency"] = d6_score
        all_findings.extend(d6_findings)

        # ADR-0384 E5：D7 声明 vs 实际（SKILL 早已宣称、至今未实装的那一维）
        d7_score, d7_findings = _score_d7_claim_vs_reality(ctx)
        dimensions["D7_claim_vs_reality"] = d7_score
        all_findings.extend(d7_findings)

        # ── ADR-0383 D3: 只对**可测**维度求均；None 不入分母、不折叠成数值 ──
        measured = [v for v in dimensions.values() if v is not None]
        unmeasured = [k for k, v in dimensions.items() if v is None]
        total = round(sum(measured) / len(measured), 3) if measured else None

        # 更新累计数据
        quality_data["total_audits"] = quality_data.get("total_audits", 0) + 1

        # 滑动平均（跳过不可测维度，避免把 None 当 0 拉低均值）
        avgs = quality_data.setdefault("dimension_avgs", {})
        for dim, score in dimensions.items():
            if score is None:
                continue
            old = avgs.get(dim)
            if not isinstance(old, (int, float)):
                old = score
            avgs[dim] = round(old * 0.8 + score * 0.2, 3)

        record = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "agent_id": ctx.get("agent_id", "unknown"),
            "total": total,
            "dimensions": {k: _round_or_none(v) for k, v in dimensions.items()},
            "measured_dims": len(measured),
            "unmeasured_dims": unmeasured,
            "duration_s": round(duration, 1),
            "findings_count": len(all_findings),
        }
        recent = quality_data.setdefault("recent_scores", [])
        recent.append(record)
        if len(recent) > 50:
            quality_data["recent_scores"] = recent[-50:]

        # ── alert 阈值（total=None 时**不告警也不默认健康**，只诚实标记测量不足）──
        measurement_insufficient = total is None
        audit_alert = (total is not None) and (total < 0.6)
        if measurement_insufficient:
            insufficient = quality_data.setdefault("insufficient_measurement", {})
            insufficient["count"] = int(insufficient.get("count", 0)) + 1
            insufficient["last_ts"] = record["ts"]
            insufficient["last_unmeasured_dims"] = unmeasured
            logger.warning(
                "thinking_chain_audit: 本轮无可测维度（unmeasured=%s），不计分也不告警",
                unmeasured,
            )
        if audit_alert:
            # ADR-0383 C8：同文告警按指纹聚合（保留正向留痕，不再每条重复存全文）
            alerts = quality_data.setdefault("alerts_history", [])
            fp = _findings_fingerprint(all_findings)
            existing = next((a for a in alerts if isinstance(a, dict) and a.get("fingerprint") == fp), None)
            if existing is not None:
                existing["last_seen"] = record["ts"]
                existing["occurrences"] = int(existing.get("occurrences", 1)) + 1
                existing["total"] = record["total"]
                agents = existing.setdefault("agents", [])
                if record["agent_id"] not in agents:
                    agents.append(record["agent_id"])
                if len(agents) > 8:
                    existing["agents"] = agents[-8:]
            else:
                alerts.append(
                    {
                        "fingerprint": fp,
                        "first_seen": record["ts"],
                        "last_seen": record["ts"],
                        "occurrences": 1,
                        "agent_id": record["agent_id"],
                        "agents": [record["agent_id"]],
                        "total": record["total"],
                        "findings": all_findings[:5],
                    }
                )
            if len(alerts) > 30:
                quality_data["alerts_history"] = alerts[-30:]
            # Wave 42.4: 偏差检测持久化到 feedback_events
            try:
                from scripts.hooks.deviation_persist import persist_deviation

                trace_id = ctx.get("trace_id", "unknown")
                agent_id = ctx.get("agent_id", "unknown")
                persist_deviation(
                    trace_id=trace_id,
                    agent_id=agent_id,
                    quality_score=total,
                    findings=all_findings,
                    dimensions=dimensions,
                )
            except Exception as e:
                logger.debug("deviation_persist: %s", e)

        _write_quality(quality_data)

        # Wave 42.5: 思维链质检落盘到 feedback_events（有有效测量时写，闭环自审）
        # ADR-0383：total=None 时不落库（不得把「不可测」写成任何数值），只留 warning
        if total is not None:
            try:
                from scripts.hooks.thinking_quality_persist import persist_thinking_quality

                trace_id = ctx.get("trace_id", "unknown")
                agent_id = ctx.get("agent_id", "unknown")
                persist_thinking_quality(
                    trace_id=trace_id,
                    agent_id=agent_id,
                    quality_score=total,
                    dimensions={k: _round_or_none(v) for k, v in dimensions.items()},
                    duration_s=round(duration, 1),
                    findings_count=len(all_findings),
                )
            except Exception as e:
                logger.debug("thinking_quality_persist: %s", e)

        result = {
            "quality_score": total,
            "measured_dims": len(measured),
            "dimensions": {k: _round_or_none(v) for k, v in dimensions.items()},
        }
        if unmeasured:
            result["unmeasured_dims"] = unmeasured
        if measurement_insufficient:
            result["measurement"] = "insufficient"
            result["measurement_note"] = "本轮无可测维度，不评分也不告警（诚实 N/A，不默认健康）"
        if all_findings:
            result["findings"] = all_findings[:3]
        if audit_alert:
            result["audit_alert"] = True
            result["recommendation"] = "建议路由谛听(di-ting)进行深度审查"

        return result

    except Exception as e:
        logger.debug("thinking_chain_audit_hook: %s", e)
        return None
