# D-FORMAT:v1
"""生成跨会话桥接摘要 → ``data/session_context/bridge.json``。

供 8099 ``prompt_builder`` / ``session_context_bridge`` 消费；机读摘要无 LLM 依赖。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_FILE = ROOT / "data" / "session_context" / "bridge.json"


def _collect_chain_lines(last_n: int = 10) -> List[str]:
    try:
        from scripts.agent.chain_logger import read_recent

        entries = read_recent(last_n=last_n) or []
    except Exception:
        entries = []
    lines: List[str] = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        agent = e.get("agent_name") or e.get("agent_id") or "?"
        status = e.get("status") or "?"
        phase = e.get("phase") or ""
        summ = (e.get("summary") or e.get("conclusion") or "")[:120]
        tid = (e.get("trace_id") or "")[:12]
        lines.append(f"- [{tid}] {agent} {status} {phase}: {summ}".strip())
    return lines


def build_bridge_record(*, last_n: int = 10) -> Dict[str, Any]:
    lines = _collect_chain_lines(last_n=last_n)
    gov_line = ""
    longrun_line = ""
    longrun_todo_line = ""
    try:
        from scripts.agent.agent_router_perception import _collect_perception

        p = _collect_perception() or {}
        score = p.get("governance_score", "?")
        brief = (p.get("auto_brief") or "")[:200]
        gov_line = f"治理感知: {score} | {brief}"
    except Exception:
        pass
    try:
        from scripts.agent.agent_inbox_utils import read_system_state

        system_state = read_system_state() or {}
        longrun = (
            system_state.get("dispatch_review_longrun")
            if isinstance(system_state.get("dispatch_review_longrun"), dict)
            else {}
        )
        summary = longrun.get("guard_summary") if isinstance(longrun.get("guard_summary"), dict) else {}
        resume_entry = longrun.get("resume_entry") if isinstance(longrun.get("resume_entry"), dict) else {}
        active_task_id = str(longrun.get("active_task_id") or "").strip()
        if summary:
            longrun_line = (
                f"长盯主链: {active_task_id or '-'}"
                f" | {str(summary.get('title') or '').strip()}"
                f" | {str(summary.get('summary') or '').strip()[:160]}"
            )
        if resume_entry:
            longrun_todo_line = (
                f"长盯续点: {str(resume_entry.get('current_todo_label') or '').strip() or '-'}"
                f" | {str(resume_entry.get('current_todo_status') or '').strip() or '-'}"
            )
    except Exception:
        pass

    parts = ["【跨会话桥接·机读】", "近期链路摘要:"]
    parts.extend(lines[-8:] if lines else ["- （暂无 chain 记录）"])
    if gov_line:
        parts.append(gov_line)
    if longrun_line:
        parts.append(longrun_line)
    if longrun_todo_line:
        parts.append(longrun_todo_line)

    text = "\n".join(parts)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "text": text,
        "source": "write_session_context_bridge",
        "chain_lines": len(lines),
    }


def write_bridge(*, last_n: int = 10) -> Dict[str, Any]:
    rec = build_bridge_record(last_n=last_n)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "path": str(OUT_FILE), "generated_at": rec["generated_at"]}


def main() -> None:
    ap = argparse.ArgumentParser(description="写入 session_context 桥接 JSON")
    ap.add_argument("--last-n", type=int, default=10, help="读取最近 chain 条数")
    args = ap.parse_args()
    print(json.dumps(write_bridge(last_n=args.last_n), ensure_ascii=False))


if __name__ == "__main__":
    main()
