"""W3 收件箱统一写状态机（ADR-0424）：把两面的确认/恢复动作收敛为一个显式入口。

不变式（ADR-0379 两面独立）：
- king_outbox 与 agent_inbox 两个真源**不合并**；本模块只做统一入口：合法性校验 → 调对应面真源 writer
  （king_outbox → outbox_body.ack / restore_triage_batch；agent_inbox → agent_inbox_utils.ack_message）
  → 归一结果 → 留痕 `data/governance/inbox_write_log.jsonl`。
- 状态语义：
    king_outbox: unread --ack--> acked(读/已处理)；archived --restore--> inbox（triage restore）
    agent_inbox: pending --ack--> acked
- 不伪造成功：writer 返回失败即 ok=False、state=unchanged。

用法：
  python scripts/agent/inbox_write.py ack --origin king_outbox --id <item_id>
  python scripts/agent/inbox_write.py ack --origin agent_inbox --id <item_id>
  python scripts/agent/inbox_write.py restore --batch-id <id> [--action-id <aid> ...]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

LOG_PATH = BASE_DIR / "data" / "governance" / "inbox_write_log.jsonl"
ORIGINS = ("king_outbox", "agent_inbox")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _append_log(event: Dict[str, Any], path: Optional[Path] = None) -> None:
    target = path or LOG_PATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _find_agent_pending(item_id: str) -> Optional[str]:
    from scripts.agent import agent_inbox_utils as aiu

    for it in aiu.read_pending() or []:
        if not isinstance(it, dict):
            continue
        if str(it.get("id") or "") == item_id or str(it.get("_file") or "") == item_id:
            return str(it.get("_file") or "")
    return ""


def ack(origin: str, item_id: str, *, reason: str = "processed", log_path: Optional[Path] = None) -> Dict[str, Any]:
    """统一确认入口：origin 必须显式；失败不伪造成功。"""
    origin = str(origin or "").strip()
    item_id = str(item_id or "").strip()
    if origin not in ORIGINS:
        ev = {"ts": _now_iso(), "action": "ack", "origin": origin, "item_id": item_id,
              "ok": False, "state": "unchanged", "reason": f"invalid_origin:{origin}"}
        _append_log(ev, log_path)
        return ev
    if not item_id:
        ev = {"ts": _now_iso(), "action": "ack", "origin": origin, "item_id": item_id,
              "ok": False, "state": "unchanged", "reason": "missing_item_id"}
        _append_log(ev, log_path)
        return ev
    ok = False
    reason_out = ""
    try:
        if origin == "king_outbox":
            from siqqis_core.services.siqqis import outbox_body as ob

            ok = bool(ob.ack(item_id))
            if not ok:
                reason_out = "king_ack_false_or_not_found"
        else:
            from scripts.agent import agent_inbox_utils as aiu

            fname = _find_agent_pending(item_id)
            if not fname:
                ok = False
                reason_out = "pending_not_found"
            else:
                ok = bool(aiu.ack_message(fname, reason=reason))
                if not ok:
                    reason_out = "agent_ack_false"
    except Exception as exc:  # noqa: BLE001
        ok = False
        reason_out = f"{type(exc).__name__}: {exc}"
    event = {
        "ts": _now_iso(),
        "action": "ack",
        "origin": origin,
        "item_id": item_id,
        "ok": ok,
        "state": "acked" if ok else "unchanged",
        "reason": "" if ok else (reason_out or "ack_failed"),
    }
    _append_log(event, log_path)
    return event


def restore(
    *,
    batch_id: str = "",
    action_ids: Optional[List[str]] = None,
    log_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """king_outbox 归档恢复（triage restore）统一入口。"""
    from siqqis_core.services.siqqis import outbox_body as ob

    try:
        res = ob.restore_triage_batch(batch_id=batch_id, action_ids=list(action_ids or []))
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    ok = bool(isinstance(res, dict) and res.get("ok"))
    event = {
        "ts": _now_iso(),
        "action": "restore",
        "origin": "king_outbox",
        "batch_id": batch_id,
        "action_ids": list(action_ids or []),
        "ok": ok,
        "state": "restored" if ok else "unchanged",
        "result": res if not ok else {"restored": res.get("restored"), "ids": res.get("ids")},
    }
    _append_log(event, log_path)
    return event


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="收件箱统一写状态机（ack/restore）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_ack = sub.add_parser("ack")
    p_ack.add_argument("--origin", required=True, choices=list(ORIGINS))
    p_ack.add_argument("--id", required=True)
    p_ack.add_argument("--reason", default="processed")
    p_rest = sub.add_parser("restore")
    p_rest.add_argument("--batch-id", default="")
    p_rest.add_argument("--action-id", action="append", default=[])
    args = ap.parse_args(argv)
    if args.cmd == "ack":
        res = ack(args.origin, args.id, reason=args.reason)
    else:
        res = restore(batch_id=args.batch_id, action_ids=args.action_id)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
