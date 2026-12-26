"""
session_closure 末尾调用的演化一步：打通 711 自进化主链的工程接线（零 LLM）。

- spot_check_traces -> lineage（ingest）
- chain_logs 边界信号 -> boundary_judgments.jsonl
- 大王决策短语 -> data/king_anchors.jsonl（D7）
- 高置信 + spot pass -> data/deep_memory/verified_patterns.jsonl 累计
- 边界类重复 >=5 -> auto_rule_proposal_queue.jsonl

用法:
  python scripts/governance/session_evolve_step.py
  python scripts/governance/session_evolve_step.py --dry-run
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr

    _DATA_ROOT = _gdr()
except Exception:
    _DATA_ROOT = PROJECT_ROOT / "data"

BOUNDARY_LOG = _DATA_ROOT / "governance" / "boundary_judgments.jsonl"
KING_ANCHORS_PUBLIC = _DATA_ROOT / "king_anchors.jsonl"
DEEP_DIR = _DATA_ROOT / "deep_memory"
VERIFIED_PATTERNS = DEEP_DIR / "verified_patterns.jsonl"
EVOLVE_EVENTS = _DATA_ROOT / "governance" / "evolve_session_events.jsonl"
AUTO_PROPOSAL_QUEUE = _DATA_ROOT / "governance" / "auto_rule_proposal_queue.jsonl"
BOUNDARY_QUEUE_WM = _DATA_ROOT / "governance" / "auto_proposal_boundary_watermark.json"
SPOT_TRACES = _DATA_ROOT / "governance" / "spot_check_traces.jsonl"
CALIBRATION = _DATA_ROOT / "governance" / "confidence_calibration.jsonl"

_KING_MARKERS = re.compile(
    r"(大王|确认执行|确认|批准|主权|口述)",
    re.I,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _boundary_signal_key(o: dict[str, Any]) -> str:
    """边界信号去重键：同一 trace 的同类信号只计一次，防重复扫描把计数灌水到阈值。"""
    return "|".join(
        (str(o.get("kind", "")), str(o.get("trace_id", "")), str(o.get("hash") or o.get("excerpt") or ""))
    )


def _existing_boundary_keys() -> set[str]:
    keys: set[str] = set()
    if not BOUNDARY_LOG.exists():
        return keys
    for ln in BOUNDARY_LOG.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            keys.add(_boundary_signal_key(json.loads(ln)))
        except json.JSONDecodeError:
            continue
    return keys


def _scan_chain_boundary_signals() -> list[dict[str, Any]]:
    """从最近 chain 日志条目中抽取 siqqis_core/api 共现等边界信号。

    2026-09-06 评分体检（ADR-0376 L3b）实测：本函数两个判据中只有第一个会触发；
    `entry["decisions"]` 在 `data/chain_logs/*.jsonl` 全量 227 行里 **0 次出现**（写入方
    `agent_router_return_result_support` 仅在 agent 主动传 `decisions` 时才落字段，而宿主
    返回包没这个入口）→ “大王决策短语 → king_anchors(D7)” 实际无采集通道。
    本轮不硬接一个代替源（`active_snapshot.decision_mainline` 实测内容全是
    「会话同步 success git_commit: …」类流水，不是决策），只把“采集口缺失”记入 ADR 待定。
    """
    try:
        from scripts.agent.chain_logger import read_recent
    except Exception as e:  # 静默 return [] 会让整条演化输入链“看起来无事发生”
        # 本模块 stdout 是 JSON 合同（被 session_closure 解析），告警只能走 stderr。
        print(f"[session_evolve_step] chain_logger 导入失败，边界信号采集本轮跳过: {type(e).__name__}: {e}",
              file=sys.stderr)
        return []
    out: list[dict[str, Any]] = []
    for entry in read_recent(last_n=6):
        blob = json.dumps(entry, ensure_ascii=False)
        if "siqqis_core/" in blob and "api/" in blob:
            h = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
            out.append(
                {
                    "kind": "siqqis_core_api_paths_cooccur",
                    "trace_id": entry.get("trace_id"),
                    "agent_id": entry.get("agent_id"),
                    "hash": h,
                    "ts": _now_iso(),
                }
            )
        decisions = entry.get("decisions") or []
        for d in decisions[:5]:
            ds = str(d)
            if _KING_MARKERS.search(ds):
                out.append(
                    {
                        "kind": "king_decision_marker",
                        "trace_id": entry.get("trace_id"),
                        "excerpt": ds[:240],
                        "ts": _now_iso(),
                    }
                )
    return out


def _append_king_anchors_from_chain(signals: list[dict[str, Any]]) -> int:
    n = 0
    for s in signals:
        if s.get("kind") != "king_decision_marker":
            continue
        rec = {
            "ts": s.get("ts", _now_iso()),
            "source": "session_evolve_step",
            "anchor_type": "decision_marker",
            "text": s.get("excerpt", ""),
            "trace_id": s.get("trace_id"),
        }
        _append_jsonl(KING_ANCHORS_PUBLIC, rec)
        n += 1
    return n


def _bump_verified_patterns_from_traces() -> dict[str, Any]:
    """高置信 + overall pass 的 trace 累计 session 命中，>=3 写入 verified_patterns。"""
    if not SPOT_TRACES.exists():
        return {"updated": 0, "reason": "no_spot_traces"}
    lines = [ln.strip() for ln in SPOT_TRACES.read_text(encoding="utf-8").splitlines() if ln.strip()]
    tail = lines[-80:]
    counts_path = DEEP_DIR / "pattern_hit_counts.json"
    counts: dict[str, dict[str, Any]] = {}
    if counts_path.exists():
        try:
            counts = json.loads(counts_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            counts = {}
    updated = 0
    for ln in tail:
        try:
            tr = json.loads(ln)
        except json.JSONDecodeError:
            continue
        overall = str(tr.get("overall", "")).lower()
        conf = str(tr.get("agent_confidence", "")).lower()
        if overall != "pass" or conf != "high":
            continue
        key_src = json.dumps(
            {"f": tr.get("changed_files"), "r": tr.get("results")},
            sort_keys=True,
            ensure_ascii=False,
        )
        key = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:20]
        slot = counts.setdefault(key, {"hits": 0, "sessions": []})
        if slot.get("promoted"):
            continue
        slot["hits"] = int(slot.get("hits", 0)) + 1
        if len(slot.get("sessions", [])) < 12:
            slot.setdefault("sessions", []).append(_now_iso())
        if slot["hits"] >= 3:
            rec = {
                "pattern_key": key,
                "hits": slot["hits"],
                "established_at": _now_iso(),
                "source": "spot_check_high_confidence_pass",
                "sample": key_src[:400],
            }
            DEEP_DIR.mkdir(parents=True, exist_ok=True)
            with open(VERIFIED_PATTERNS, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            updated += 1
            slot["promoted"] = True
            slot["hits"] = 0
    counts_path.parent.mkdir(parents=True, exist_ok=True)
    counts_path.write_text(json.dumps(counts, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"updated": updated, "keys_tracked": len(counts)}


def _boundary_type_counts() -> dict[str, int]:
    if not BOUNDARY_LOG.exists():
        return {}
    counts: dict[str, int] = {}
    for ln in BOUNDARY_LOG.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            o = json.loads(ln)
        except json.JSONDecodeError:
            continue
        k = str(o.get("kind", "unknown"))
        counts[k] = counts.get(k, 0) + 1
    return counts


def _maybe_queue_auto_proposals() -> int:
    """同类边界信号累计 >=5 条时写一条队列记录（每 kind 首次跨阈值只触发一次）。"""
    counts = _boundary_type_counts()
    wm: dict[str, int] = {}
    if BOUNDARY_QUEUE_WM.exists():
        try:
            wm = json.loads(BOUNDARY_QUEUE_WM.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            wm = {}
    queued = 0
    for kind, n in counts.items():
        if n < 5:
            continue
        prev = int(wm.get(kind, 0))
        if prev >= 5:
            continue
        rec = {
            "ts": _now_iso(),
            "kind": kind,
            "observed_count": n,
            "hint": "请评审是否固化为 ide/rules 或 governance 条目",
            "status": "pending",
        }
        _append_jsonl(AUTO_PROPOSAL_QUEUE, rec)
        wm[kind] = n
        queued += 1
    BOUNDARY_QUEUE_WM.parent.mkdir(parents=True, exist_ok=True)
    BOUNDARY_QUEUE_WM.write_text(json.dumps(wm, ensure_ascii=False, indent=2), encoding="utf-8")
    return queued


def run_session_evolve_step(dry_run: bool = False) -> dict[str, Any]:
    from scripts.agent.evolution_lineage import ingest_spot_check_traces

    report: dict[str, Any] = {"ts": _now_iso(), "dry_run": dry_run}
    if dry_run:
        report["ingest_spot_check"] = {"skipped": True, "reason": "dry_run"}
        report["boundary_signals"] = _scan_chain_boundary_signals()
        return report

    report["ingest_spot_check"] = ingest_spot_check_traces(max_lines=200)

    # DS v4 机制健康监测（零 LLM）
    try:
        from scripts.governance.dsv4_mechanism_monitor import build_health_report
        report["dsv4_mechanism_health"] = build_health_report(window_days=7)
    except Exception:
        report["dsv4_mechanism_health"] = {"ok": False, "error": "monitor_failed"}

    raw_signals = _scan_chain_boundary_signals()
    seen_keys = _existing_boundary_keys()
    signals: list[dict[str, Any]] = []
    for s in raw_signals:
        k = _boundary_signal_key(s)
        if k in seen_keys:
            continue
        seen_keys.add(k)
        signals.append(s)
    report["boundary_signals_count"] = len(signals)
    report["boundary_signals_duplicate_skipped"] = len(raw_signals) - len(signals)
    for s in signals:
        _append_jsonl(BOUNDARY_LOG, s)

    report["king_anchors_appended"] = _append_king_anchors_from_chain(signals)
    report["deep_memory"] = _bump_verified_patterns_from_traces()
    report["auto_proposals_queued"] = _maybe_queue_auto_proposals()

    _append_jsonl(
        EVOLVE_EVENTS,
        {
            "ts": _now_iso(),
            "ingest": report["ingest_spot_check"],
            "boundary_written": len(signals),
            "deep_memory": report["deep_memory"],
        },
    )
    report["ok"] = True
    return report


def main() -> int:
    import argparse

    p = argparse.ArgumentParser(description="会话闭环演化一步（零 LLM）")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    r = run_session_evolve_step(dry_run=args.dry_run)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
