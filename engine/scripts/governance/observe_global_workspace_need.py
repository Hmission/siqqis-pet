#!/usr/bin/env python3
"""ADR-0029 · Global Workspace Engine 晋升观察脚本

SSOT: docs/adr/ADR-0029-global-workspace-engine-promotion-thresholds.md

每 tick 采集三项 T1/T2/T3 指标 · 写 data/global_workspace/observation.jsonl：
  T1 concurrent_signals : 一 tick 内 >1 个需 Agent 关注的"注意力源"同时激活
  T2 attention_miss     : docs/proposals/rule_drafts/ 里标 tags:[attention_miss] 的未决 draft 数
  T3 advisory_saturation: data/guardian/tick_advisory.md 字节数（>4KB 视为需 GWS 前置）

无 LLM · 纯文件 IO · 幂等。

CLI:
  python scripts/governance/observe_global_workspace_need.py             # 从最新 tick 文件读
  python scripts/governance/observe_global_workspace_need.py --dry-run
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
GUARDIAN_TICKS = ROOT / "data" / "guardian" / "ticks"
ADVISORY_FILE = ROOT / "data" / "guardian" / "tick_advisory.md"
RULE_DRAFTS_DIR = ROOT / "docs" / "proposals" / "rule_drafts"
OUT_DIR = ROOT / "data" / "global_workspace"
OUT_JSONL = OUT_DIR / "observation.jsonl"

# 阈值（ADR-0029 §3 · 晋升触发条件）
T1_CONCURRENT_THRESHOLD = 3  # 一 tick ≥3 个并发信号 · 计 1 次
T2_ATTENTION_MISS_THRESHOLD_7D = 5  # 7 天内 ≥5 个 attention_miss draft
T3_ADVISORY_BYTES_THRESHOLD = 4 * 1024  # 4KB 视为饱和


# ─── T1 · 并发信号抽取 ─────────────────────────────────────────────────────


def _signals_in_tick(tick: Dict[str, Any]) -> List[str]:
    """从一个 tick_record 中抽"当前 tick 活跃的注意力源"。

    规则（非 skip · 且有 actionable 信号）：
      - self_heal_digest · unresolved > 0
      - firewall_kpi_weekly · msr_alert=True
      - firewall_attack_log_audit · has findings
      - sharingan_weekly_absorb · mature > 0
      - ignorance_probe · findings > 0
      - pin_contract_violations · new_count > 0
      - any_step.error 非空
    """
    signals: List[str] = []
    steps = tick.get("steps", {}) or {}

    sh = steps.get("self_heal_digest", {})
    if isinstance(sh, dict) and sh.get("unresolved", 0) > 0:
        signals.append("self_heal:unresolved")

    fw = steps.get("firewall_kpi_weekly", {})
    if isinstance(fw, dict) and fw.get("msr_alert") is True:
        signals.append("firewall:msr_alert")

    fw_audit = steps.get("firewall_attack_log_audit", {})
    if isinstance(fw_audit, dict):
        findings = fw_audit.get("findings") or fw_audit.get("findings_count") or 0
        if findings > 0:
            signals.append("firewall:attack_log_findings")

    sh_ab = steps.get("sharingan_weekly_absorb", {})
    if isinstance(sh_ab, dict) and sh_ab.get("mature", 0) > 0:
        signals.append("sharingan:mature_pattern")

    ig = steps.get("ignorance_probe", {})
    if isinstance(ig, dict) and ig.get("findings", 0) > 0:
        signals.append("ignorance:findings")

    pc = steps.get("pin_contract_violations", {})
    if isinstance(pc, dict) and pc.get("new_count", 0) > 0:
        signals.append("pin_contract:violations")

    # 任何 step 里带 error 的
    for name, val in steps.items():
        if isinstance(val, dict) and val.get("error"):
            signals.append(f"{name}:error")

    return signals


# ─── T2 · attention_miss draft 计数 ────────────────────────────────────────

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_frontmatter(text: str) -> Dict[str, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    out: Dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip()] = v.strip()
    return out


def count_attention_miss_drafts(days: int = 7, now: Optional[_dt.datetime] = None) -> Dict[str, Any]:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    cutoff = now - _dt.timedelta(days=days)
    total = 0
    recent = 0
    if not RULE_DRAFTS_DIR.exists():
        return {"total": 0, "recent_7d": 0}
    for p in RULE_DRAFTS_DIR.glob("*.md"):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        fm = _parse_frontmatter(text)
        tags = fm.get("tags", "")
        if "attention_miss" not in tags:
            continue
        status = fm.get("status", "").strip()
        if status in ("merged", "dismissed", "archived"):
            continue
        total += 1
        ts_str = fm.get("ts", "")
        try:
            ts = _dt.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if ts >= cutoff:
                recent += 1
        except Exception:
            pass
    return {"total": total, "recent_7d": recent}


# ─── T3 · advisory 饱和度 ──────────────────────────────────────────────────


def advisory_saturation() -> Dict[str, Any]:
    if not ADVISORY_FILE.exists():
        return {"exists": False, "bytes": 0, "saturated": False}
    size = ADVISORY_FILE.stat().st_size
    return {
        "exists": True,
        "bytes": size,
        "saturated": size > T3_ADVISORY_BYTES_THRESHOLD,
        "threshold": T3_ADVISORY_BYTES_THRESHOLD,
    }


# ─── 主观察入口 ────────────────────────────────────────────────────────────


def _latest_tick() -> Optional[Dict[str, Any]]:
    if not GUARDIAN_TICKS.exists():
        return None
    files = sorted(GUARDIAN_TICKS.glob("tick-*.json"))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return None


def observe(tick: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    tick = tick if tick is not None else (_latest_tick() or {})

    signals = _signals_in_tick(tick)
    t1_hit = len(signals) >= T1_CONCURRENT_THRESHOLD

    attn = count_attention_miss_drafts()
    t2_hit = attn["recent_7d"] >= T2_ATTENTION_MISS_THRESHOLD_7D

    sat = advisory_saturation()
    t3_hit = bool(sat.get("saturated"))

    return {
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tick_no": tick.get("tick_no"),
        "T1": {
            "concurrent_signal_count": len(signals),
            "signals": signals,
            "threshold": T1_CONCURRENT_THRESHOLD,
            "hit": t1_hit,
        },
        "T2": {
            "attention_miss_total": attn["total"],
            "attention_miss_recent_7d": attn["recent_7d"],
            "threshold_7d": T2_ATTENTION_MISS_THRESHOLD_7D,
            "hit": t2_hit,
        },
        "T3": {
            **sat,
            "hit": t3_hit,
        },
        "any_threshold_hit": t1_hit or t2_hit or t3_hit,
        "promote_recommended": t1_hit and t2_hit,  # ADR-0029 §3 · T1+T2 同时命中即建议晋升
    }


def append_observation(obs: Dict[str, Any]) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with OUT_JSONL.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obs, ensure_ascii=False) + "\n")
    return OUT_JSONL


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ADR-0029 · Global Workspace 晋升观察")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    try:
        obs = observe()
        if args.dry_run:
            print(json.dumps(obs, ensure_ascii=False, indent=2))
            return 0
        path = append_observation(obs)
        recommend = "YES" if obs["promote_recommended"] else "no"
        print(
            f"[observe_gws] T1={obs['T1']['hit']} T2={obs['T2']['hit']} T3={obs['T3']['hit']} "
            f"· promote_recommended={recommend} · → {path}"
        )
        return 0
    except Exception as exc:
        print(f"[observe_gws] ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
