#!/usr/bin/env python3
"""SIQQIS_CORE 周度复盘编排器（2026-12-22 波次13/P0）。

把既有但无人调度的周扫脚本接成一条周级链路，并把夜跑/日扫产物接进消费端：

  1. run_skill_tree_ledger_refresh.py         能力清单全量重建 + 技能树重扫 + weekly_skill_tree_hints(14d)
  2. weekly_capability_gap_report.py --write  周能力缺口快照(7d)
  3. check_governance_telemetry_weekly.py --json 治理遥测周检
  4. 汇总夜跑/日扫最新产物 + 关键读数 → 一份周报（md+json）→ 投递收件箱（带 action，可被阅读/ack）

设计约束：
- 只编排既有脚本，不新造指标；任一子步骤失败仍出报告并如实标失败，不静默吞。
- 周报必须给出"本周建议下一刀"（来自 gap report suggested_next_actions），不是再堆一张表。
- 投递走 agent_inbox_utils.write_message 单出口（带 action_required 才会桥到大王收件箱）。

用法:
  python scripts/governance/weekly_review_orchestrator.py
  python scripts/governance/weekly_review_orchestrator.py --no-notify
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
try:
    from utils.env_bootstrap import bootstrap as _bootstrap
    _bootstrap(verbose=False)
except Exception:  # noqa: BLE001
    pass

OUT_DIR = BASE / "data" / "governance"
WEEKLY_DIR = OUT_DIR / "weekly_review"
STATE_PATH = OUT_DIR / "weekly_review_state.json"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "weekly_review_orchestrator",
            "type": "script",
            "tier": "core",
            "description": "周度复盘编排：既有周扫脚本→周报→收件箱；消费夜跑/日扫产物",
            "health_probe": {"method": "function_exists", "target": "main", "file": "scripts/governance/weekly_review_orchestrator.py"},
            "upstream": [
                "scripts/governance/run_skill_tree_ledger_refresh.py",
                "scripts/governance/weekly_capability_gap_report.py",
                "scripts/governance/check_governance_telemetry_weekly.py",
                "data/local_night_runs/",
                "data/github_scan/",
            ],
            "downstream": ["data/governance/weekly_review/", "data/governance/weekly_review_state.json"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "周级编排脚本 · 产物周报+收件箱通知 · 无独立面板",
            },
        }
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _run_step(name: str, argv: list[str], timeout: int) -> dict:
    t0 = time.time()
    try:
        r = subprocess.run(
            [sys.executable, *argv],
            cwd=str(BASE), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        return {
            "name": name, "rc": r.returncode,
            "duration_s": round(time.time() - t0, 1),
            "stdout_tail": (r.stdout or "")[-400:],
            "stderr_tail": (r.stderr or "")[-400:],
        }
    except Exception as e:  # noqa: BLE001
        return {"name": name, "rc": -1, "duration_s": round(time.time() - t0, 1), "error": f"{type(e).__name__}: {e}"[:200]}


def _load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _night_run_summaries() -> list[dict]:
    out = []
    root = BASE / "data" / "local_night_runs"
    for task in ("docs_digest", "github_scan_digest", "log_digest", "manju_jiaoben"):
        d = root / task
        rep = d / "report.md"
        item = {"task": task, "report_exists": rep.exists()}
        if rep.exists():
            item["report_mtime"] = datetime.fromtimestamp(rep.stat().st_mtime, tz=timezone.utc).isoformat()
            lines = rep.read_text(encoding="utf-8", errors="replace").splitlines()
            keep = [l for l in lines if l.startswith("- ")][:8]
            item["report_lines"] = keep
        out.append(item)
    return out


def _latest_github_scan_summary() -> dict:
    d = BASE / "data" / "github_scan"
    files = sorted(d.glob("scan_*_summary.md"), key=lambda p: p.stat().st_mtime, reverse=True) if d.exists() else []
    if not files:
        return {"present": False}
    f = files[0]
    txt = f.read_text(encoding="utf-8", errors="replace")
    return {"present": True, "file": str(f.relative_to(BASE)), "mtime": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(), "head": txt[:400]}


def _digest_backlog() -> dict:
    idx = _load_json(OUT_DIR / "plan_digest_index.json", {}) or {}
    entries = idx.get("entries") or []
    now = datetime.now(timezone.utc)
    def _age(e):
        try:
            return (now - datetime.fromisoformat(str(e.get("created_at", "")).replace("Z", "+00:00"))).days
        except Exception:  # noqa: BLE001
            return -1
    unconsumed = [e for e in entries if e.get("digestion_tier") == "digest_now" and not e.get("consumption_status")]
    unconsumed_sorted = sorted(unconsumed, key=_age, reverse=True)
    return {
        "counts": idx.get("counts") or {},
        "digest_now_unconsumed": len(unconsumed),
        "oldest_unconsumed": [
            {"id": e.get("id"), "age_days": _age(e), "evidence_refs": len(e.get("evidence_refs") or [])}
            for e in unconsumed_sorted[:8]
        ],
    }


def _build_summary(steps: list[dict], days: int) -> dict:
    gap = _load_json(OUT_DIR / "weekly_capability_gap_report.json", {}) or {}
    hints = _load_json(OUT_DIR / "weekly_skill_tree_hints.json", {}) or {}
    tel = {}
    for s in steps:
        if s["name"] == "governance_telemetry_weekly" and s.get("rc") == 0:
            try:
                tel = json.loads(s.get("stdout_tail") or "{}")
            except Exception:  # noqa: BLE001
                tel = {}
    lc = _load_json(OUT_DIR / "latest_check.json", {}) or {}
    sk = _load_json(OUT_DIR / "skill_tree_scores.json", {}) or {}
    mk = _load_json(BASE / "data" / "module_knowledge_report.json", {}) or {}
    backup = {}
    try:
        m = _load_json(Path("L:/SIQQIS_BACKUP/manifest.json"), {}) or {}
        runs = m.get("runs") or []
        if runs:
            r = runs[-1]
            backup = {"ts": r.get("ts"), "bundle_head": (r.get("bundle") or {}).get("head", "")[:8],
                      "zip_mb": (r.get("runtime_zip") or {}).get("size_mb"),
                      "pg": (r.get("pg_dump") or {}).get("status"),
                      "restore_ok": (r.get("restore_test") or {}).get("clone_ok")}
    except Exception:  # noqa: BLE001
        backup = {}
    pending = len(list((BASE / "data" / "agent_inbox" / "pending").glob("*.json")))
    return {
        "schema_version": "weekly_review.v1",
        "generated_at": _now_iso(),
        "window_days": days,
        "steps": steps,
        "all_steps_ok": all(s.get("rc") == 0 for s in steps),
        "governance": {"score": lc.get("governance_score"), "failed": lc.get("failed"), "warn": [c.get("check") for c in lc.get("checks", []) if c.get("status") == "warn"]},
        "skill_tree": {"total": sk.get("total_score"), "max": sk.get("max_score"), "health_pct": sk.get("health_pct")},
        "module_knowledge": {"verdict": mk.get("verdict"), "coverage": mk.get("coverage"), "avg_clarity": (mk.get("summary") or {}).get("avg_clarity")},
        "telemetry_checks": tel.get("checks", []),
        "governance_display": gap.get("governance_display"),
        "suggested_next_actions": (gap.get("suggested_next_actions") or [])[:6],
        "low_dimensions": (hints.get("manifest_dimensions_low_score") or [])[:6],
        "night_runs": _night_run_summaries(),
        "github_scan_latest": _latest_github_scan_summary(),
        "pending_inbox": pending,
        "backup_last": backup,
        "digest_backlog": _digest_backlog(),
    }


def _render_md(summary: dict) -> str:
    g = summary["governance"]; sk = summary["skill_tree"]; mk = summary["module_knowledge"]
    lines = [
        "# SIQQIS_CORE 周度复盘报告",
        "",
        f"- 生成: {summary['generated_at']} · 窗口 {summary['window_days']} 天",
        f"- 子步骤: {'全部成功' if summary['all_steps_ok'] else '存在失败（见 steps）'}",
        f"- 治理: score={g['score']} failed={g['failed']} warn={g['warn']}",
        f"- 技能树: {sk['total']}/{sk['max']} ({sk['health_pct']}%)",
        f"- 模块知识: {mk.get('verdict')} coverage={mk.get('coverage')} avg_clarity={mk.get('avg_clarity')}",
        f"- 备份最近: {summary['backup_last']}",
        f"- 专工 pending: {summary['pending_inbox']}",
        "",
        "## 本周建议下一刀（来自周能力缺口快照）",
    ]
    for a in summary["suggested_next_actions"]:
        lines.append(f"- [{a.get('id')}] {a.get('hint')}")
    if not summary["suggested_next_actions"]:
        lines.append("- （无启发式建议；治理面全绿）")
    lines += ["", "## 低分维度提示"]
    for d in summary["low_dimensions"]:
        lines.append(f"- {d.get('dimension_id')}: total={d.get('total')} T3={d.get('T3_integrated')}")
    db = summary.get("digest_backlog") or {}
    lines += ["", "## 外部认知消化池（digest backlog）"]
    lines.append(f"- 分层计数: {db.get('counts')}")
    lines.append(f"- digest_now 未消费: {db.get('digest_now_unconsumed')}")
    for e in (db.get("oldest_unconsumed") or [])[:6]:
        lines.append(f"    - {e.get('id')} | age={e.get('age_days')}d | refs={e.get('evidence_refs')}")
    lines += ["", "## 夜跑/日扫产物消费摘要"]
    for n in summary["night_runs"]:
        lines.append(f"- {n['task']}: report_exists={n['report_exists']} mtime={n.get('report_mtime','-')}")
        for l in (n.get("report_lines") or [])[:4]:
            lines.append(f"    {l}")
    gs = summary["github_scan_latest"]
    lines.append(f"- 日扫最新: {gs.get('file','-')} mtime={gs.get('mtime','-')}")
    lines += ["", "## 治理遥测周检"]
    for c in summary["telemetry_checks"]:
        lines.append(f"- [{c.get('status')}] {c.get('check')}: {c.get('message','')}")
    lines += ["", "> 本报告由 scripts/governance/weekly_review_orchestrator.py 自动生成；子步骤失败会如实列出。"]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE 周度复盘编排器")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--no-notify", action="store_true", help="只出报告，不投递收件箱")
    ap.add_argument("--summary-only", action="store_true", help="跳过子步骤，仅用既有产物重建周报（快速更新）")
    args = ap.parse_args()

    if args.summary_only:
        steps = []
    else:
        steps = [
            _run_step("skill_tree_ledger_refresh", ["scripts/governance/run_skill_tree_ledger_refresh.py"], 1200),
            _run_step("weekly_capability_gap_report", ["scripts/governance/weekly_capability_gap_report.py", "--days", str(args.days), "--write"], 300),
            _run_step("governance_telemetry_weekly", ["scripts/governance/check_governance_telemetry_weekly.py", "--json"], 120),
        ]
    summary = _build_summary(steps, args.days)
    md = _render_md(summary)

    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    dated_md = WEEKLY_DIR / f"weekly_review_{stamp}.md"
    dated_json = WEEKLY_DIR / f"weekly_review_{stamp}.json"
    latest_md = OUT_DIR / "weekly_review_latest.md"
    latest_json = OUT_DIR / "weekly_review_latest.json"
    for p, txt in ((dated_md, md), (latest_md, md)):
        p.write_text(txt, encoding="utf-8")
    for p in (dated_json, latest_json):
        p.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATE_PATH.write_text(json.dumps({
        "last_run_at": summary["generated_at"], "all_steps_ok": summary["all_steps_ok"],
        "steps": [{"name": s["name"], "rc": s.get("rc")} for s in steps],
        "report_md": str(latest_md), "report_json": str(latest_json),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not args.no_notify:
        try:
            from scripts.agent.agent_inbox_utils import write_message
            g = summary["governance"]
            body = (
                f"治理 {g['score']} 分 / failed {g['failed']}；技能树 {summary['skill_tree']['total']}/{summary['skill_tree']['max']}；"
                f"模块知识 {summary['module_knowledge'].get('verdict')}；pending {summary['pending_inbox']}。"
                f"本周建议下一刀：" + "; ".join(a.get("hint", "")[:60] for a in summary["suggested_next_actions"][:3])
            )[:600]
            write_message(
                source="weekly_review",
                title="周度系统复盘报告",
                body=body,
                priority="normal",
                action_required="review_weekly_report",
                dedup_key="weekly_review_latest",
                summary="周度复盘：治理/技能树/模块知识/夜跑消费摘要 + 本周建议下一刀",
                payload={"report_md": str(latest_md), "report_json": str(latest_json), "all_steps_ok": summary["all_steps_ok"]},
            )
        except Exception as e:  # noqa: BLE001
            print(f"[weekly_review] notify failed: {type(e).__name__}: {e}", file=sys.stderr)

    print(json.dumps({"ok": summary["all_steps_ok"], "report_md": str(latest_md), "steps": [{"name": s["name"], "rc": s.get("rc")} for s in steps]}, ensure_ascii=False))
    return 0 if summary["all_steps_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())