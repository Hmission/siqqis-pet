"""session_mind 可对话心智回忆（Phase 2.4）。

只读：从 data/session_context/active_snapshot.json 投影出某一字段 + 回指指针。
- 零 LLM；不造事实源；不反刷快照
- 同时向 logs/session_mind_events.jsonl 追加 kind="query" 事件，用于算下钻命中率
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agent.session_mind_sources import load_owned_snapshot

SNAPSHOT_JSON = ROOT / "data" / "session_context" / "active_snapshot.json"

# 下钻指针表：每个字段对应回哪个 SSOT 读原文
_POINTERS: Dict[str, str] = {
    "north_star": ".cursor/rules/subconscious.mdc §love_core_min | data/king_evolution/king_anchors.jsonl",
    "focus": "data/session_context/bridge.json | data/agent_state.json",
    "current_focus": "data/session_context/bridge.json | data/agent_state.json",
    "decisions": "data/session_context/bridge.json (text) | docs/_cursor_session/<today>.md",
    "decision_mainline": "data/session_context/bridge.json (text) | docs/_cursor_session/<today>.md",
    "todos": "data/session_context/bridge.json (长盯续点) | data/agent_state.json",
    "in_progress_todos": "data/session_context/bridge.json (长盯续点) | data/agent_state.json",
    "open_questions": ".cursor/rules/subconscious.mdc §self_mirror_brief / §continuity_contract",
    "fail_budget": ".cursor/rules/subconscious.mdc §continuity_contract",
    "carry_over_hint": ".cursor/rules/subconscious.mdc §carry_over | scripts/agent/subconscious_loader.py --carry-over",
    "env_anchors": "data/agent_state.json | data/session_context/bridge.json",
    "epoch_hash": "data/agent_state.json (task_context+current_agent)",
    "identity_anchor": "docs/platform/KAL_CORE_COGNITION_CODEX.md",
    "recent_capabilities": "data/governance/verified_growth_events.jsonl (capabilities+evidence_refs)",
    "recommended_capabilities": "data/governance/verified_growth_events.jsonl (task_tags)",
    "recovery_source": "scripts/agent/session_mind_bootstrap.py --format json",
    "recent_experiences": "nine_d_memory_api:D8 (experience_reflection.v1；原文见 source_refs)",
    "experience_memory_status": "scripts/agent/experience_continuity.py recall",
}

_ALIASES: Dict[str, str] = {
    "focus": "current_focus",
    "decisions": "decision_mainline",
    "todos": "in_progress_todos",
    "questions": "open_questions",
    "carry_over": "carry_over_hint",
    "capabilities": "recent_capabilities",
    "use": "recommended_capabilities",
    "experiences": "recent_experiences",
}


def _load() -> Dict[str, Any]:
    snapshot, _ = load_owned_snapshot(SNAPSHOT_JSON)
    return snapshot


def _normalize(what: str) -> str:
    w = (what or "").strip().lower()
    return _ALIASES.get(w, w)


def query(what: str, *, task: str = "") -> Dict[str, Any]:
    key = _normalize(what)
    if key in {"identity_anchor", "recent_capabilities", "recommended_capabilities", "recovery_source", "recent_experiences", "experience_memory_status"}:
        from scripts.agent.session_mind_bootstrap import recover

        snap = recover(path=SNAPSHOT_JSON, task=task)["snapshot"]
    else:
        snap = _load()
    if not snap:
        return {"ok": False, "error": "active_snapshot_missing", "pointer": None, "value": None}

    value: Any = snap.get(key)
    pointer = _POINTERS.get(key) or "详见 data/session_context/active_snapshot.json"
    return {
        "ok": True,
        "what": key,
        "value": value,
        "pointer": pointer,
        "epoch_hash": snap.get("epoch_hash", ""),
        "freshness": snap.get("freshness", ""),
        "age_seconds": snap.get("age_seconds"),
        "session_id": snap.get("session_id", ""),
    }


def available_fields() -> List[str]:
    return sorted(set(list(_POINTERS.keys()) + list(_ALIASES.keys())))


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="session_mind 心智回忆（只读 active_snapshot 顶层卡 + 下钻指针）")
    ap.add_argument(
        "--what",
        default="focus",
        help=f"字段名或别名，可选：{','.join(available_fields())}",
    )
    ap.add_argument("--list", action="store_true", help="列出可用字段并退出")
    ap.add_argument("--trace-id", type=str, default=None, help="审计 trace_id（与上游关联）")
    ap.add_argument("--task", default="", help="为 use 字段提供当前任务，不改写任务状态")
    args = ap.parse_args()

    if args.list:
        print(json.dumps({"fields": available_fields()}, ensure_ascii=False))
        return

    result = query(args.what, task=args.task)
    try:
        from scripts.agent.session_mind_events import log_event

        log_event(
            "query",
            {
                "what": result.get("what", args.what),
                "hit": bool(result.get("ok") and result.get("value") not in (None, "", [])),
                "epoch_hash": result.get("epoch_hash", ""),
                "freshness": result.get("freshness", ""),
                "trace_id": args.trace_id or "",
            },
        )
    except Exception:
        pass
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
