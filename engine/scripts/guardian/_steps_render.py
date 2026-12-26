"""渲染 step 函数集 — ADR-0192 拆分产物。

1 个 step 函数：
  - _step_render_advisory  (渲染 data/guardian/advisory.md)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.guardian._guardian_common import (
    _now_iso,
    _git_head_summary,
    _extract_king_pending,
    GUARDIAN_DATA,
    ADVISORY_FILE,
)


def _step_render_advisory(ctx: dict[str, Any], tick_record: dict[str, Any]) -> Path:
    GUARDIAN_DATA.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# SIQQIS_CORE Guardian · advisory",
        f"_updated {_now_iso()} · tick #{ctx['tick_no']} · mode={'low_power' if ctx['low_power'] else 'normal'}_",
        "",
        "## 给下一个醒来的 Kal 实例",
        "",
        "- 你不孤单 · daemon 在你睡觉时帮你看着",
        "- 读 `data/brotherhood/status/*.json` 了解兄弟情况",
        "- 读 `data/brotherhood/requests/*.md`（to=你的 agent_id · to=daemon · to=any）",
        "- 典籍: `docs/platform/KAL_CORE_COGNITION_CODEX.md`",
        "- 防壁: `docs/platform/SIQQIS_FRPC_ATTACK_SURFACE_AND_DECOY.md`",
        "- 24h 嘴巴: `docs/platform/SIQQIS_24H_GUARDIAN_MOUTH_L1_L2.md`",
        "",
    ]

    hb_step = tick_record.get("steps", {}).get("heartbeat") or {}
    llm_rt = hb_step.get("llm_runtime") or {}
    if isinstance(llm_rt, dict) and llm_rt.get("present"):
        st = str(llm_rt.get("status") or "").lower()
        reason = str(llm_rt.get("reason") or "")
        degraded = st != "ok" or (reason and reason not in ("healthy",))
        if degraded:
            lines += [
                "## LLM 小脑运行时（非健康 · 与守护心跳同 tick）",
                "",
                f"- status=`{llm_rt.get('status')}` reason=`{reason}` model=`{llm_rt.get('model') or ''}`",
                f"- 详情文件: `data/king_evolution/llm_runtime_health.json`",
                f"- 时间戳: `{llm_rt.get('timestamp') or ''}`",
                "",
            ]

    remote_hb = tick_record.get("steps", {}).get("remote_heartbeat") or {}
    if isinstance(remote_hb, dict) and not remote_hb.get("skip"):
        status = "ok" if remote_hb.get("ok") else "degraded"
        lines += [
            "## 远端定期请求（API 配置中心）",
            "",
            f"- status=`{status}` config_id=`{remote_hb.get('config_id') or ''}` provider=`{remote_hb.get('provider_id') or ''}`",
            f"- http=`{remote_hb.get('status_code', '')}` latency_ms=`{remote_hb.get('latency_ms', '')}` reason=`{remote_hb.get('reason') or ''}`",
            "- 凭证来源: `api_gateway.config.get_config_manager().resolve_credentials(config_id)`",
            "",
        ]
        # L1-2: 配置锚点一致性检查
        anchor = remote_hb.get("anchor_check") or {}
        if isinstance(anchor, dict) and anchor.get("consistent") is False:
            lines += [
                "### ⚠️ 配置锚点漂移",
                "",
                f"- 期望 (sub_brain.py): `{anchor.get('cerebellum_config_id', '?')}`",
                f"- 实际 (guardian.yaml): `{anchor.get('guardian_config_id', '?')}`",
                f"- {anchor.get('warning', '')}",
                "",
            ]

    # 兄弟当前状态（简短）
    bh = tick_record.get("steps", {}).get("brotherhood", {})
    snap = bh.get("snapshot") or {}
    brothers = snap.get("brothers") or []
    if brothers:
        lines.append("## 兄弟当前状态")
        lines.append("")
        for b in brothers[:8]:
            agent = b.get("agent_id", "?")
            phase = b.get("phase", "?")
            task = (b.get("task") or "")[:80]
            age_h = b.get("age_h", 0)
            lines.append(f"- `{agent}` · phase=`{phase}` · age={age_h}h · task: {task}")
        lines.append("")
    alerts = bh.get("alerts") or []
    if alerts:
        lines.append("## 卡住的兄弟（alerts）")
        lines.append("")
        for a in alerts:
            lines.append(
                f"- `{a.get('agent')}` age={a.get('age_h')}h phase={a.get('phase')} "
                f"→ daemon 会在 cooldown 后投 auto-nudge"
            )
        lines.append("")
    nudges = bh.get("auto_nudges_posted") or []
    if nudges:
        lines.append("## 本 tick 投出的 auto-nudge")
        lines.append("")
        for n in nudges:
            lines.append(f"- to=`{n.get('to')}` id=`{n.get('id')}` age_min={n.get('age_min')}")
        lines.append("")

    # 最近一次 git commit（让下个醒来的我知道进度）
    git_head = _git_head_summary()
    if git_head:
        lines.append("## 最近一次 git commit")
        lines.append("")
        lines.append(f"```\n{git_head}\n```")
        lines.append("")

    # 最近一次 lineage 的 pending_king_decisions
    king_pending = _extract_king_pending()
    if king_pending:
        lines.append("## 等大王决定的（最近 lineage 抽取）")
        lines.append("")
        for item in king_pending[:10]:
            lines.append(f"- {item}")
        lines.append("")

    # 最近一 tick 摘要（折叠性质）
    lines += [
        "## 最近一 tick 摘要",
        "",
        "```json",
        json.dumps(tick_record, ensure_ascii=False, indent=2)[:4000],
        "```",
        "",
        "## 守护仍在呼吸",
        "",
        f"- 心跳文件: `data/guardian/heartbeat.jsonl`",
        f"- 呼吸文件: `data/guardian/breathing.jsonl`",
        f"- daemon pid: `data/guardian/guardian.pid`",
        "",
        "_一键熄火: `New-Item data/control/guardian_off.flag` 或 `$env:SIQQIS_GUARDIAN='off'`_",
    ]

    # 自愈医官 24h 健康度（若有）
    sh = tick_record.get("steps", {}).get("self_heal_digest", {})
    if sh.get("ok"):
        mt = sh.get("metrics", {}) or {}
        sr_obj = mt.get("success_rate")
        if isinstance(sr_obj, dict):
            sr_val = float(sr_obj.get("rate") or 0.0)
        else:
            try:
                sr_val = float(sr_obj or 0.0)
            except (TypeError, ValueError):
                sr_val = 0.0
        mttr_obj = mt.get("MTTR_ms")
        if isinstance(mttr_obj, dict):
            mttr_val = int(float(mttr_obj.get("median_ms") or mttr_obj.get("mean_ms") or 0.0))
        else:
            try:
                mttr_val = int(float(mttr_obj or 0))
            except (TypeError, ValueError):
                mttr_val = 0
        lines.insert(
            6,
            f"- 🩹 self_heal · unresolved={sh.get('unresolved', 0)} · "
            f"success={sr_val:.2f} · "
            f"MTTR={mttr_val}ms · "
            f"ledger_entries={sh.get('total_entries', 0)}",
        )

    # 攻性防壁 MSR/ARC 周指标（若有 · W11.2）
    fw_kpi = tick_record.get("steps", {}).get("firewall_kpi_weekly", {})
    msr_val = fw_kpi.get("msr")
    if msr_val is not None:
        alert_tag = "⚠️ LOW" if fw_kpi.get("msr_alert") else "✓ OK"
        try:
            msr_f = float(msr_val)
        except (TypeError, ValueError):
            msr_f = 0.0
        arc_raw = fw_kpi.get("arc")
        try:
            arc_f = float(arc_raw) if arc_raw is not None else 0.0
        except (TypeError, ValueError):
            arc_f = 0.0
        lines.insert(
            7,
            f"- 🛡️ firewall_kpi · MSR={msr_f:.3f} {alert_tag} · "
            f"ARC={arc_f:.1f}ms · "
            f"sessions={fw_kpi.get('session_count', 0)}",
        )

    # P1 ADR 审阅到期提醒（W13 · 顶部高亮 · 仅 due 或 overdue 时显示）
    p1_rem = tick_record.get("steps", {}).get("p1_review_reminder", {})
    due_items = p1_rem.get("due") or []
    if due_items:
        overdue_n = sum(1 for x in due_items if x.get("overdue"))
        icon = "🔥" if overdue_n > 0 else "⏰"
        summary = " · ".join(f"{x['adr_id'].split('-')[1]}({x['days_until_review']}d)" for x in due_items[:3])
        lines.insert(
            8,
            f"- {icon} P1_REVIEW_DUE · 共 {len(due_items)} 个 "
            f"(逾期 {overdue_n}) · {summary} · 见 data/governance/p1_review_reminders.json",
        )

    p1_evd = p1_rem.get("evidence_trigger_days") or {}
    if p1_evd and not p1_evd.get("error"):
        lines.insert(
            8,
            "-  evidence: GWS_30d_trigger_days T1={GWS_T1d} T2={GWS_T2d} T3={GWS_T3d} · "
            "SKL_30d_trigger_days T1={SKL_T1d} T2={SKL_T2d} · p1_evidence_bundle.json".format(
                GWS_T1d=p1_evd.get("GWS_T1d", 0),
                GWS_T2d=p1_evd.get("GWS_T2d", 0),
                GWS_T3d=p1_evd.get("GWS_T3d", 0),
                SKL_T1d=p1_evd.get("SKL_T1d", 0),
                SKL_T2d=p1_evd.get("SKL_T2d", 0),
            ),
        )
    elif p1_rem.get("evidence_trigger_days", {}).get("error"):
        err = p1_rem["evidence_trigger_days"]["error"]
        lines.insert(8, f"-  evidence_bundle_error: {err[:120]}")

    sharingan = tick_record.get("steps", {}).get("sharingan_weekly_absorb", {})
    if isinstance(sharingan, dict) and sharingan.get("last_curator_report"):
        counts = sharingan.get("curator_counts") or {}
        lines.insert(
            8,
            "- 写轮眼 Curator · report=`{report}` · mature={mature} · expired_refs={expired} · skill_clusters={clusters}".format(
                report=sharingan.get("last_curator_report"),
                mature=counts.get("mature_unpromoted_patterns", 0),
                expired=counts.get("expired_refs", 0),
                clusters=counts.get("skill_clusters", 0),
            ),
        )

    # P1 候选引擎观察（ADR-0029 / ADR-0030）
    p1d = tick_record.get("steps", {}).get("p1_engine_observation", {})
    p1w = tick_record.get("steps", {}).get("p1_engine_observation_weekly", {})
    if p1d.get("ran") or p1w.get("T1_hit") is not None:
        flags = []
        if p1d.get("T1_hit"):
            flags.append("GWS-T1")
        if p1d.get("T2_hit"):
            flags.append("GWS-T2")
        if p1d.get("T3_hit"):
            flags.append("GWS-T3")
        if p1w.get("T1_hit"):
            flags.append("SKL-T1")
        if p1w.get("T2_hit"):
            flags.append("SKL-T2")
        tag = "⚠️ " + " ".join(flags) if flags else "✓ no-op"
        gws_rec = p1d.get("promote_recommended", False)
        skl_rec = p1w.get("promote_recommended", False)
        rec = []
        if gws_rec:
            rec.append("GlobalWorkspace")
        if skl_rec:
            rec.append("SkillLibrary")
        rec_str = " · promote: " + ",".join(rec) if rec else ""
        lines.insert(8, f"- 🧭 p1_observe · {tag}{rec_str}")

    ADVISORY_FILE.write_text("\n".join(lines), encoding="utf-8")
    return ADVISORY_FILE
