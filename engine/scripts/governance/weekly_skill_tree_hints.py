#!/usr/bin/env python3
"""
技能树补强提示：只读聚合收件箱、PlaNa 证据 JSON、manifest 低分维度 → 机器可读待办。

不自动改写 config/capability_manifest.json；供人审或 PR 机器人消费。
输出：data/governance/weekly_skill_tree_hints.json（--write）

用法:
  python scripts/governance/weekly_skill_tree_hints.py
  python scripts/governance/weekly_skill_tree_hints.py --days 14 --json --write
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent.parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _inbox_pending_summary(base: Path, days: int) -> dict[str, Any]:
    pending_dir = base / "data" / "agent_inbox" / "pending"
    if not pending_dir.exists():
        return {"files": [], "by_source": {}, "by_dedup_key": {}, "samples": []}
    cutoff = time.time() - max(days, 1) * 86400
    files = sorted(
        [p for p in pending_dir.glob("*.json") if p.stat().st_mtime >= cutoff],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    by_source: Counter[str] = Counter()
    by_dedup: Counter[str] = Counter()
    samples: list[dict[str, Any]] = []
    for p in files[:50]:
        data = _load_json(p)
        if not isinstance(data, dict):
            continue
        src = str(data.get("source") or "?")
        by_source[src] += 1
        dk = str(data.get("dedup_key") or "")
        if dk:
            by_dedup[dk] += 1
        if len(samples) < 12:
            samples.append(
                {
                    "file": str(p.relative_to(base)),
                    "source": src,
                    "title": data.get("title"),
                    "dedup_key": data.get("dedup_key"),
                    "created_at": data.get("created_at"),
                }
            )
    return {
        "files_count": len(files),
        "by_source": dict(by_source),
        "by_dedup_key": dict(by_dedup),
        "samples": samples,
    }


def _plana_evidence_paths(base: Path, days: int) -> list[dict[str, Any]]:
    """mtime 窗口内 data/workflow_studio/plana_v2_*.json（轻量列名，不全读大文件）。"""
    ws = base / "data" / "workflow_studio"
    if not ws.exists():
        return []
    cutoff = time.time() - max(days, 1) * 86400
    out: list[dict[str, Any]] = []
    for p in sorted(ws.glob("plana_v2_*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            continue
        rel = str(p.relative_to(base))
        hint_keys: list[str] = []
        data = _load_json(p)
        if isinstance(data, dict):
            for k in (
                "execution_id",
                "summary",
                "verdict",
                "browser_resume_semantics",
                "bt03",
                "human_qc",
            ):
                if k in data:
                    hint_keys.append(k)
            summ = data.get("summary")
            if isinstance(summ, dict) and "status" in summ:
                hint_keys.append(f"summary.status={summ.get('status')}")
        out.append(
            {
                "path": rel,
                "mtime_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime)),
                "size_bytes": st.st_size,
                "hint_keys": hint_keys[:12],
            }
        )
        if len(out) >= 40:
            break
    return out


def _plana_doc_evidence_refs(base: Path) -> list[str]:
    r"""从 PLANA_V2_CHAIN_RUN_LOG.md 提取反引号包住的 data/... 证据路径（轻量正则）。"""
    doc = base / "docs" / "workflow_studio" / "PLANA_V2_CHAIN_RUN_LOG.md"
    if not doc.exists():
        return []
    try:
        text = doc.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    # backtick-enclosed paths under data/workflow_studio or data/workflows
    found = re.findall(
        r"`((?:data/(?:workflow_studio|workflows)/[^`]+\.(?:json|png)))`",
        text,
    )
    seen: set[str] = set()
    ordered: list[str] = []
    for f in found:
        if f not in seen:
            seen.add(f)
            ordered.append(f)
        if len(ordered) >= 24:
            break
    return ordered


def _session_dates(base: Path, days: int) -> list[str]:
    d = base / "docs" / "_cursor_session"
    if not d.exists():
        return []
    today = date.today()
    want = {(today - timedelta(days=i)).isoformat() for i in range(max(days, 1))}
    found = sorted({p.stem for p in d.glob("*.md") if p.stem in want})
    return found


def _continuity_signals(base: Path, days: int) -> dict[str, Any]:
    ctx = base / ".cursor" / "rules" / "session-context.mdc"
    out = {
        "session_context_present": False,
        "recent_session_dates": _session_dates(base, days),
        "decisions_count": 0,
        "open_loops_count": 0,
        "recall_status": "cold",
    }
    if not ctx.exists():
        return out
    try:
        text = ctx.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if "近期关键决策" in stripped:
            section = "decisions"
            continue
        if "未解决问题" in stripped or "待办事项" in stripped:
            section = "open_loops"
            continue
        if re.match(r"^\d+\.\s+.+", stripped):
            if section == "decisions":
                out["decisions_count"] += 1
            elif section == "open_loops":
                out["open_loops_count"] += 1
    out["session_context_present"] = True
    out["recall_status"] = (
        "strong"
        if out["recent_session_dates"] and out["decisions_count"] > 0
        else ("partial" if out["recent_session_dates"] or out["decisions_count"] > 0 else "cold")
    )
    return out


def _manifest_dimension_hints(manifest: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not manifest:
        return []
    dims = manifest.get("dimensions") or {}
    low: list[dict[str, Any]] = []
    if not isinstance(dims, dict):
        return []
    for dim_id, data in dims.items():
        if not isinstance(data, dict):
            continue
        sc = data.get("score") or {}
        total = sc.get("total")
        if total is not None and float(total) < 3.5:
            low.append(
                {
                    "dimension_id": dim_id,
                    "total": total,
                    "T3_integrated": sc.get("T3_integrated"),
                    "hint": "补探针或登记 __siqqis_core_manifest__ 上下游",
                }
            )
    return sorted(low, key=lambda x: float(x.get("total") or 0))[:16]


def _heuristic_hints(
    inbox: dict[str, Any],
    plana_paths: list[dict[str, Any]],
    manifest_low: list[dict[str, Any]],
    chain_parsed: dict[str, Any],
    continuity: dict[str, Any],
) -> list[dict[str, Any]]:
    """结构化待登记能力建议（非真相，仅供技能树迭代）。"""
    hints: list[dict[str, Any]] = []

    if inbox.get("by_source", {}).get("governance_check"):
        hints.append(
            {
                "id": "hint_lab_health_manifest_probe",
                "dimension": "governance",
                "suggested_capability_id": "review_server_health_alignment",
                "evidence": "data/agent_inbox/pending *governance_check*",
                "health_probe_suggestion": "对齐 test_server_health 与 capability manifest T2",
            }
        )
    if inbox.get("by_source", {}).get("git_governance"):
        hints.append(
            {
                "id": "hint_git_governance_inbox",
                "dimension": "governance",
                "suggested_capability_id": "git_governance_writeback",
                "evidence": "data/agent_inbox/pending *git_governance*",
                "health_probe_suggestion": "将未提交/治理分与 inbox dedup 联动",
            }
        )

    hints.append(
        {
            "id": "hint_bt03_human_qc_review_board",
            "dimension": "execution",
            "suggested_capability_id": "human_qc_auto_pass_review_trace",
            "evidence": "docs/workflow_studio/PLANA_V2_CHAIN_RUN_LOG.md §2026-04-06 BT-03",
            "health_probe_suggestion": "auto_pass 仍登记 review_task_id + ReviewManager；pytest tests/services/test_human_qc_bt03_auto_pass_mirror.py",
        }
    )

    if plana_paths:
        hints.append(
            {
                "id": "hint_plana_browser_evidence_refresh",
                "dimension": "verification",
                "suggested_capability_id": "plana_v2_browser_governance_artifacts",
                "evidence": plana_paths[0].get("path", "data/workflow_studio/"),
                "health_probe_suggestion": "保留 plana_v2_*_latest.json 与截图路径于 hints 列表",
            }
        )

    if manifest_low:
        hints.append(
            {
                "id": "hint_manifest_low_dimensions",
                "dimension": "accumulation",
                "suggested_capability_id": "manifest_dimension_followup",
                "evidence": "config/capability_manifest.json score.total",
                "health_probe_suggestion": f"优先维度: {[x['dimension_id'] for x in manifest_low[:5]]}",
            }
        )

    failure_top = list(chain_parsed.get("failure_taxonomy_top") or [])
    if failure_top:
        hints.append(
            {
                "id": "hint_failure_taxonomy_governance_display",
                "dimension": "verification",
                "suggested_capability_id": "failure_taxonomy_governance_display",
                "evidence": f"data/chain_logs top failure taxonomy={failure_top[0][0]}",
                "health_probe_suggestion": "把 failure taxonomy top 聚类接入 weekly gap report / governance display / route bias",
            }
        )

    if continuity.get("recall_status") != "strong" or continuity.get("open_loops_count", 0) > 0:
        hints.append(
            {
                "id": "hint_continuity_contract_writeback",
                "dimension": "accumulation",
                "suggested_capability_id": "continuity_contract_writeback",
                "evidence": ".cursor/rules/session-context.mdc + docs/_cursor_session",
                "health_probe_suggestion": "把 recall/open loops 稳定接入 weekly report 与 governance_display 高层摘要",
            }
        )

    return hints


def build_weekly_skill_tree_hints(base: Path, days: int = 7) -> dict[str, Any]:
    mf = _load_json(base / "config" / "capability_manifest.json")
    mf_low = _manifest_dimension_hints(mf if isinstance(mf, dict) else None)
    inbox = _inbox_pending_summary(base, days)
    plana = _plana_evidence_paths(base, days)
    from scripts.governance.chain_log_json_rollup import rollup_chain_logs

    chain_parsed = rollup_chain_logs(base, days, exclude_noise=True, top_n=12)
    continuity = _continuity_signals(base, days)

    return {
        "schema_version": "weekly_skill_tree_hints.v1.1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "window_days": days,
        "session_memory_dates_in_window": _session_dates(base, days),
        "continuity_signals": continuity,
        "agent_inbox_pending": inbox,
        "chain_log_clusters": {
            "failure_taxonomy_top": (chain_parsed.get("failure_taxonomy_top") or [])[:10],
            "capability_pressure_top": (chain_parsed.get("capability_pressure_top") or [])[:10],
            "task_contract_top": (chain_parsed.get("task_contract_top") or [])[:10],
        },
        "plana_workflow_studio_json_recent": plana,
        "plana_doc_evidence_paths": _plana_doc_evidence_refs(base),
        "manifest_dimensions_low_score": mf_low,
        "skill_tree_hints": _heuristic_hints(inbox, plana, mf_low, chain_parsed, continuity),
        "refs": {
            "weekly_gap_report": "scripts/governance/weekly_capability_gap_report.py",
            "capability_scanner": "scripts/agent/capability_scanner.py",
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Weekly skill tree hints (read-only aggregator)")
    ap.add_argument("--days", type=int, default=7, help="mtime / 日期窗口")
    ap.add_argument("--json", action="store_true", help="stdout 打印 JSON")
    ap.add_argument(
        "--write",
        action="store_true",
        help="写入 data/governance/weekly_skill_tree_hints.json",
    )
    ap.add_argument("--base", type=Path, default=None, help="仓库根")
    args = ap.parse_args()
    root = args.base.resolve() if args.base else BASE
    rep = build_weekly_skill_tree_hints(root, days=args.days)
    out_path = root / "data" / "governance" / "weekly_skill_tree_hints.json"
    if args.write:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json or args.write:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        h = rep["skill_tree_hints"]
        print(
            f"hints={len(h)} inbox_files={rep['agent_inbox_pending']['files_count']} plana_json={len(rep['plana_workflow_studio_json_recent'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
