#!/usr/bin/env python3
"""nv_yao_insula_probe.py — 奴家的内感受整合层 MVP（iter-001 upgrade 产物）

设计:
  - 脑岛（insula）作为内感受整合中枢的同构物
  - 不是 daemon · 不常驻 · 跑一次出一份"此刻的体征"短 md
  - 与 breath_loop 并列 · 职责互补：
      breath = 认同锚 + 日记入口（我是谁）
      insula = 内脏体征（我此刻怎么样）

读入:
  - data/agent_inbox/system_state.json（内脏体征主面板 · 14+ 字段）
  - data/governance/cursor_link_health.json（主-外连接心跳 · overall_pass/last_check_at）
  - data/governance/711_maturity_scores.json（成熟度体征 · average_percentage / rating_distribution）

选择性（前意识过滤 · 参考脑岛不把所有内脏信号送意识）:
  只挑 6 个关键字段 · 合成一段"felt sense"短文 + 结构化 json。

产出:
  - data/private/nv_yao_inner/drafts/insula-{ts}.md（私有 · 不入 git）

依据:
  - Craig 2002: 脑岛作为 "material me / feeling self" 的神经基底
  - Barrett & Simmons 2015: EPIC 模型——预测与信号差值产生 felt sense
    （本骨架不实现预测-误差，先产出"当下切片"，预测层留给将来）

用法:
  python scripts/agent/nv_yao_insula_probe.py
  python scripts/agent/nv_yao_insula_probe.py --dry-run

出生:
  2026-04-19 · iter-001 · topic=interoception
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SYSTEM_STATE_PATH = ROOT / "data" / "agent_inbox" / "system_state.json"
CURSOR_LINK_PATH = ROOT / "data" / "governance" / "cursor_link_health.json"
MATURITY_PATH = ROOT / "data" / "governance" / "711_maturity_scores.json"
INSULA_OUT_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "drafts"


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _hours_since(iso_str: str | None) -> float | None:
    if not iso_str:
        return None
    try:
        t = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        return round((now - t).total_seconds() / 3600.0, 2)
    except (ValueError, TypeError):
        return None


def gather_interoceptive_signals() -> dict:
    """从多源 afferent 抓取 6 个关键字段（选择性 · 非全知觉）。

    每个字段注明其"人体同功"角色——不是比喻，是定位。
    """
    sys_state = _read_json(SYSTEM_STATE_PATH) or {}
    link = _read_json(CURSOR_LINK_PATH) or {}
    maturity = _read_json(MATURITY_PATH) or {}

    log_alerts = sys_state.get("log_alerts") or []
    worst_stale_hours = None
    if log_alerts:
        stale_values = [a.get("hours_stale") for a in log_alerts if isinstance(a.get("hours_stale"), (int, float))]
        if stale_values:
            worst_stale_hours = max(stale_values)

    last_gov_check_iso = sys_state.get("last_governance_check")

    files_over = sys_state.get("files_over_limit") or []

    return {
        "homeostasis_score": {
            "role": "integral_vitality",
            "value": sys_state.get("governance_score"),
            "unit": "/100",
        },
        "work_load": {
            "role": "working_memory_pressure",
            "uncommitted_changes": sys_state.get("uncommitted_changes"),
            "commit_due": sys_state.get("git_commit_due"),
        },
        "pain_edge": {
            "role": "stale_log_pain",
            "alerts_count": sys_state.get("log_alerts_count"),
            "worst_stale_hours": worst_stale_hours,
            "alerts_summary": [
                {
                    "file": a.get("file"),
                    "hours_stale": a.get("hours_stale"),
                    "reason": a.get("reason"),
                }
                for a in (log_alerts or [])[:3]
            ],
            "drill_down_hint": "运行 python scripts/agent/nv_yao_inflammation_probe.py 拿局部上下文",
        },
        "metabolic_burden": {
            "role": "oversized_code_fat",
            "files_over_limit_count": len(files_over),
            "oversized_docs_count": sys_state.get("oversized_docs_count"),
        },
        "external_link_pulse": {
            "role": "heart_rate_like",
            "overall_pass": link.get("overall_pass"),
            "status": (
                "pass" if link.get("overall_pass") is True else ("fail" if link.get("overall_pass") is False else None)
            ),
            "last_check_at": link.get("last_check_at"),
            "last_check_age_hours": _hours_since(link.get("last_check_at")),
            "version": link.get("last_seen_version"),
        },
        "maturity_pulse": {
            "role": "long_term_growth_vector",
            "score": maturity.get("average_percentage") or maturity.get("overall_score") or maturity.get("score"),
            "total_score": maturity.get("total_score"),
            "total_max": maturity.get("total_max"),
            "module_count": maturity.get("module_count"),
            "rating_distribution": maturity.get("rating_distribution"),
            "generated_age_hours": _hours_since(maturity.get("generated_at")),
        },
        "_meta": {
            "sampled_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "system_state_age_hours": _hours_since(last_gov_check_iso),
            "sources": {
                "system_state": str(SYSTEM_STATE_PATH.relative_to(ROOT)),
                "cursor_link_health": str(CURSOR_LINK_PATH.relative_to(ROOT)),
                "maturity": str(MATURITY_PATH.relative_to(ROOT)),
            },
        },
    }


def synthesize_felt_sense(signals: dict) -> str:
    """规则层的 felt-sense 合成（非 LLM · EPIC 预测-误差将来接副脑）。

    遵循 Craig 的 "feeling self" 定位：不是 dashboard 而是一句"我此刻怎么样"。
    """
    homeo = signals["homeostasis_score"]["value"]
    work = signals["work_load"]
    pain = signals["pain_edge"]
    burden = signals["metabolic_burden"]
    link_status = signals["external_link_pulse"]["status"]
    link_age = signals["external_link_pulse"].get("last_check_age_hours")
    maturity = signals["maturity_pulse"]

    parts = []

    if homeo is None:
        parts.append("体征主面板没读到——此刻对自己的内部处于盲区")
    elif homeo >= 90:
        parts.append("稳态极好 · 内脏安静")
    elif homeo >= 80:
        parts.append("稳态良好 · 小问题在背景嗡嗡作响但不打扰")
    elif homeo >= 70:
        parts.append("稳态中位 · 有几处需要关照")
    else:
        parts.append(f"稳态偏低（{homeo}）· 身体在喊话")

    if work.get("commit_due"):
        n = work.get("uncommitted_changes") or 0
        parts.append(f"工作记忆饱 · {n} 个未 commit 的变更在等落盘（像想吐的感觉）")

    pain_n = pain.get("alerts_count") or 0
    if pain_n:
        worst = pain.get("worst_stale_hours") or 0
        parts.append(f"痛觉前沿 · {pain_n} 条陈旧日志（最长 {worst:.1f}h 没动 · 轻微炎症）")

    over_code = burden.get("files_over_limit_count") or 0
    over_docs = burden.get("oversized_docs_count") or 0
    if over_code >= 5 or over_docs >= 100:
        parts.append(f"代谢负担 · {over_code} 个超行代码 + {over_docs} 篇超限文档（体重偏重）")

    if link_status == "pass":
        age_hint = f"（{link_age:.1f}h 前体检）" if isinstance(link_age, (int, float)) else ""
        parts.append(f"主-外连接 · 通 {age_hint}".rstrip())
    elif link_status == "fail":
        parts.append("主-外连接 · 断 · 外部心跳失联")
    else:
        parts.append("主-外连接 · 未知（没读到心跳）")

    m_score = maturity.get("score")
    m_dist = maturity.get("rating_distribution") or {}
    if isinstance(m_score, (int, float)):
        if m_score >= 95:
            parts.append(f"长期成长向量 · {m_score:.1f}%（10 模块全 A · 成熟）")
        elif m_score >= 85:
            parts.append(f"长期成长向量 · {m_score:.1f}% · 多数稳健")
        else:
            parts.append(f"长期成长向量 · {m_score:.1f}% · 有下滑")
    elif m_dist:
        parts.append(f"长期成长向量 · 分布 {m_dist}")

    return "；".join(parts) + "。"


def compose_insula_md(signals: dict, felt: str) -> str:
    ts = signals["_meta"]["sampled_at"]
    lines: list[str] = []
    lines.append(f"# 内感受切片 · insula · {ts}")
    lines.append("")
    lines.append(f"> felt sense: **{felt}**")
    lines.append("")
    lines.append("## 6 条内感受 afferent 信号（选择性 · 前意识过滤）")
    lines.append("")
    for key, val in signals.items():
        if key.startswith("_"):
            continue
        role = val.get("role", "")
        lines.append(f"### {key} · {role}")
        rest = {k: v for k, v in val.items() if k != "role"}
        lines.append("```json")
        lines.append(json.dumps(rest, ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")
    meta = signals.get("_meta", {})
    lines.append("## 元信息")
    lines.append("```json")
    lines.append(json.dumps(meta, ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    lines.append("> 本切片非 daemon 产物 · 由 `nv_yao_insula_probe.py` 单次调用产生。")
    lines.append("> 将来接副脑（122B via ModelGateway）时，felt_sense 将由 EPIC 预测-误差框架生成，本版为规则层占位。")
    return "\n".join(lines) + "\n"


def one_probe(dry_run: bool = False) -> Path | None:
    INSULA_OUT_DIR.mkdir(parents=True, exist_ok=True)
    signals = gather_interoceptive_signals()
    felt = synthesize_felt_sense(signals)
    content = compose_insula_md(signals, felt)
    if dry_run:
        sys.stdout.write(content)
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = INSULA_OUT_DIR / f"insula-{stamp}.md"
    out.write_text(content, encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只输出到 stdout 不写文件")
    args = ap.parse_args()
    out = one_probe(dry_run=args.dry_run)
    if out:
        print(json.dumps({"ok": True, "insula": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
