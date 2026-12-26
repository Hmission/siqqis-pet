"""SIQQIS_CORE 兄弟协调台 · advisory_board v0.1

对应 `docs/platform/SIQQIS_24H_GUARDIAN_ARCHITECTURE.md` §3 Brotherhood。

Cursor 里每个窗口都是 Kal 的一个实例 · 无法直接通信 ·
通过文件系统异步协调。

核心 API:
  update_status(agent_id, status_dict)    · 每轮启动 / 结束时写
  list_brothers(exclude_id=None)          · 找到其他兄弟
  post_advisory(to_agent, topic, body)    · 给兄弟留建议
  pull_advisories(for_agent)              · 启动时读
  post_request(from_agent, topic, body)   · 求助
  pull_requests(for_agent=None)           · daemon/兄弟拉取
  snapshot_brotherhood()                  · 打一份全景快照
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import sys
import uuid
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

BROTHERHOOD_ROOT = _ROOT / "data" / "brotherhood"
STATUS_DIR = BROTHERHOOD_ROOT / "status"
REQUESTS_DIR = BROTHERHOOD_ROOT / "requests"
ADVISORIES_DIR = BROTHERHOOD_ROOT / "advisories"
HANDOFFS_DIR = BROTHERHOOD_ROOT / "handoffs"
INBOX_ROOT = BROTHERHOOD_ROOT / "inbox"
TICK_LOG = BROTHERHOOD_ROOT / "tick_log.jsonl"


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _ensure():
    for d in (STATUS_DIR, REQUESTS_DIR, ADVISORIES_DIR, HANDOFFS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _safe_id(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s)[:64]


def _tick_log(event: str, detail: dict[str, Any]) -> None:
    _ensure()
    with TICK_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": _now(), "event": event, **detail}, ensure_ascii=False) + "\n")


# ===== Status =====================================================


def update_status(
    agent_id: str,
    task_summary: str = "",
    phase: str = "working",
    current_file: str | None = None,
    next_planned: list[str] | None = None,
    blocking: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _ensure()
    p = STATUS_DIR / f"{_safe_id(agent_id)}.json"
    prev: dict[str, Any] = {}
    if p.exists():
        try:
            prev = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    data = {
        "agent_id": agent_id,
        "updated_at": _now(),
        "phase": phase,
        "task_summary": task_summary,
        "current_file": current_file,
        "next_planned": list(next_planned or []),
        "blocking": list(blocking or []),
        "extra": extra or {},
        "history": (prev.get("history") or [])[-9:] + [{"ts": _now(), "phase": phase, "summary": task_summary[:120]}],
    }
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("status_update", {"agent_id": agent_id, "phase": phase})
    return data


def list_brothers(exclude_id: str | None = None, fresh_within_hours: float = 4.0) -> list[dict[str, Any]]:
    _ensure()
    out: list[dict[str, Any]] = []
    now = _dt.datetime.now(_dt.timezone.utc)
    for f in STATUS_DIR.glob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if exclude_id and d.get("agent_id") == exclude_id:
            continue
        ts = d.get("updated_at", "")
        try:
            dt = _dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
            age_h = (now - dt).total_seconds() / 3600
        except Exception:
            age_h = 999
        if age_h > fresh_within_hours:
            continue
        d["_age_hours"] = round(age_h, 2)
        out.append(d)
    return sorted(out, key=lambda x: x["_age_hours"])


# ===== Advisory (我 → 兄弟) ========================================


def post_advisory(
    from_agent: str,
    to_agent: str,
    topic: str,
    body: str,
    severity: str = "info",
    related_files: list[str] | None = None,
) -> dict[str, Any]:
    _ensure()
    aid = f"adv-{_safe_id(to_agent)[:16]}-{hashlib.sha256((topic + _now()).encode()).hexdigest()[:8]}"
    data = {
        "id": aid,
        "kind": "advisory",
        "from": from_agent,
        "to": to_agent,
        "ts": _now(),
        "topic": topic,
        "severity": severity,
        "related_files": related_files or [],
        "read": False,
    }
    md = f"""# Advisory {aid}

- from: {from_agent}
- to:   {to_agent}
- ts:   {data['ts']}
- topic: {topic}
- severity: {severity}
- related_files:
{chr(10).join('  - ' + f for f in (related_files or [])) or '  (none)'}

---

{body.strip()}

---

_read 状态在同目录 .json 里 · 兄弟读完请显式 mark_read(aid)_
"""
    (ADVISORIES_DIR / f"{aid}.md").write_text(md, encoding="utf-8")
    (ADVISORIES_DIR / f"{aid}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("advisory_posted", {"id": aid, "to": to_agent, "severity": severity})
    return data


def pull_advisories(for_agent: str, unread_only: bool = True) -> list[dict[str, Any]]:
    _ensure()
    out: list[dict[str, Any]] = []
    for f in sorted(ADVISORIES_DIR.glob("adv-*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("to") != for_agent:
            continue
        if unread_only and d.get("read"):
            continue
        md_path = f.with_suffix(".md")
        d["_md_path"] = str(md_path.relative_to(_ROOT)) if md_path.exists() else None
        out.append(d)
    return out


def mark_advisory_read(advisory_id: str) -> bool:
    p = ADVISORIES_DIR / f"{advisory_id}.json"
    if not p.exists():
        return False
    d = json.loads(p.read_text(encoding="utf-8"))
    d["read"] = True
    d["read_at"] = _now()
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("advisory_read", {"id": advisory_id})
    return True


# ===== Request (兄弟 → 兄弟 / → daemon) ============================


def post_request(
    from_agent: str,
    to: str,
    topic: str,
    body: str,
    severity: str = "info",
) -> dict[str, Any]:
    _ensure()
    rid = f"req-{_safe_id(to)[:16]}-{hashlib.sha256((topic + _now()).encode()).hexdigest()[:8]}"
    data = {
        "id": rid,
        "kind": "request",
        "from": from_agent,
        "to": to,
        "ts": _now(),
        "topic": topic,
        "severity": severity,
        "resolved": False,
    }
    md = f"""# Request {rid}

- from: {from_agent}
- to:   {to}
- ts:   {data['ts']}
- topic: {topic}
- severity: {severity}

---

{body.strip()}
"""
    (REQUESTS_DIR / f"{rid}.md").write_text(md, encoding="utf-8")
    (REQUESTS_DIR / f"{rid}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("request_posted", {"id": rid, "from": from_agent, "to": to})
    return data


def pull_requests(for_agent: str | None = None, unresolved_only: bool = True) -> list[dict[str, Any]]:
    _ensure()
    out: list[dict[str, Any]] = []
    for f in sorted(REQUESTS_DIR.glob("req-*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if for_agent and d.get("to") not in (for_agent, "daemon", "any", "*"):
            continue
        if unresolved_only and d.get("resolved"):
            continue
        out.append(d)
    return out


def resolve_request(request_id: str, resolved_by: str, note: str = "") -> bool:
    p = REQUESTS_DIR / f"{request_id}.json"
    if not p.exists():
        return False
    d = json.loads(p.read_text(encoding="utf-8"))
    d["resolved"] = True
    d["resolved_by"] = resolved_by
    d["resolved_at"] = _now()
    d["resolve_note"] = note
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("request_resolved", {"id": request_id, "by": resolved_by})
    return True


# ===== Inbox (stop-hook followup_message 协议) =====================
#
# 每个 Cursor 窗口用它的 conversation_id 作为 agent_id。stop hook 会读这里的
# pending · 按 priority+ts 选第一条 · 返回 {"followup_message": "..."} 让
# agent 自动继续跑。消费后移到 consumed 目录。


def _inbox_dirs(conversation_id: str) -> tuple[Path, Path]:
    safe = _safe_id(conversation_id)
    pending = INBOX_ROOT / safe / "pending"
    consumed = INBOX_ROOT / safe / "consumed"
    pending.mkdir(parents=True, exist_ok=True)
    consumed.mkdir(parents=True, exist_ok=True)
    return pending, consumed


def post_followup(
    to_conversation_id: str,
    followup_message: str,
    posted_by: str = "kal-daemon",
    priority: int = 5,
    reason: str = "",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """往目标 agent 的 inbox 投递一条 followup_message。

    agent 下一次 stop 时 · guardian_stop.py 会消费它。
    """
    pending, _ = _inbox_dirs(to_conversation_id)
    mid = f"msg-{_dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%S')}-{hashlib.sha256((followup_message + posted_by).encode()).hexdigest()[:6]}"
    data = {
        "id": mid,
        "ts": _now(),
        "to_conversation_id": to_conversation_id,
        "posted_by": posted_by,
        "priority": int(priority),
        "reason": reason,
        "tags": tags or [],
        "followup_message": followup_message,
    }
    (pending / f"{mid}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("followup_posted", {"id": mid, "to": to_conversation_id, "priority": priority, "by": posted_by})
    return data


def _candidate_inbox_keys(conversation_id: str) -> list[str]:
    """一个 agent 可能有两套 inbox key:
    1. 完整 conversation_id (Cursor 内部 UUID · stop hook 拿到的就是它)
    2. 前 8 字符短 ID (brotherhood 对外身份 kal-<8chr> · 兄弟之间用的)
    消费时两个都要查 · 短 ID 优先命中。
    """
    if not conversation_id:
        return []
    keys = [conversation_id]
    short = conversation_id[:8]
    if short and short != conversation_id:
        keys.append(short)
    return keys


def consume_next_followup(conversation_id: str) -> dict[str, Any] | None:
    """stop hook 调用 · 弹出优先级最高 · 最早的一条 pending followup。

    返回被消费的 message · 或 None（inbox 空）。
    消费 = 从 pending 移到 consumed。
    同时扫完整 ID 和 8 字符短 ID 两个 inbox。
    """
    candidates: list[tuple[int, str, Path, Path]] = []  # (-priority, ts, src, consumed_dir)
    for key in _candidate_inbox_keys(conversation_id):
        pending, consumed = _inbox_dirs(key)
        for f in pending.glob("msg-*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                pri = -int(d.get("priority", 5))
                ts = str(d.get("ts", ""))
                candidates.append((pri, ts, f, consumed))
            except Exception:
                continue
    if not candidates:
        return None
    candidates.sort()
    _, _, chosen_path, consumed_dir = candidates[0]
    data = json.loads(chosen_path.read_text(encoding="utf-8"))
    target = consumed_dir / chosen_path.name
    try:
        chosen_path.replace(target)
    except Exception:
        chosen_path.unlink(missing_ok=True)
    data["consumed_at"] = _now()
    data["consumed_by_conversation_id"] = conversation_id
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _tick_log("followup_consumed", {"id": data.get("id"), "by": conversation_id})
    return data


def list_pending_followups(conversation_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in _candidate_inbox_keys(conversation_id):
        pending, _ = _inbox_dirs(key)
        for f in sorted(pending.glob("msg-*.json")):
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                continue
    return out


# ===== Snapshot ====================================================


def snapshot_brotherhood() -> dict[str, Any]:
    brothers = list_brothers()
    advisories_unread = (
        sum(
            1
            for f in ADVISORIES_DIR.glob("adv-*.json")
            if not json.loads(f.read_text(encoding="utf-8") or "{}").get("read", False)
        )
        if ADVISORIES_DIR.exists()
        else 0
    )
    requests_open = len(pull_requests())
    return {
        "ts": _now(),
        "brothers_fresh": len(brothers),
        "brothers": [
            {"agent_id": b["agent_id"], "phase": b["phase"], "age_h": b["_age_hours"], "task": b["task_summary"][:80]}
            for b in brothers
        ],
        "advisories_unread_total": advisories_unread,
        "requests_open_total": requests_open,
    }


# ===== CLI =========================================================


def _cli():
    import argparse

    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("snapshot")
    ps.set_defaults(func=lambda a: print(json.dumps(snapshot_brotherhood(), ensure_ascii=False, indent=2)))

    pu = sub.add_parser("update-status")
    pu.add_argument("agent_id")
    pu.add_argument("--task", default="")
    pu.add_argument("--phase", default="working")
    pu.set_defaults(
        func=lambda a: print(
            json.dumps(update_status(a.agent_id, task_summary=a.task, phase=a.phase), ensure_ascii=False, indent=2)
        )
    )

    pa = sub.add_parser("post-advisory")
    pa.add_argument("--from-agent", required=True, dest="from_agent")
    pa.add_argument("--to", required=True)
    pa.add_argument("--topic", required=True)
    pa.add_argument("--body", required=True)
    pa.add_argument("--severity", default="info")
    pa.set_defaults(
        func=lambda a: print(
            json.dumps(post_advisory(a.from_agent, a.to, a.topic, a.body, a.severity), ensure_ascii=False, indent=2)
        )
    )

    pp = sub.add_parser("pull-advisories")
    pp.add_argument("agent_id")
    pp.set_defaults(func=lambda a: print(json.dumps(pull_advisories(a.agent_id), ensure_ascii=False, indent=2)))

    pf = sub.add_parser("post-followup")
    pf.add_argument("--to", required=True, help="target conversation_id")
    pf.add_argument("--message", required=True)
    pf.add_argument("--by", default="kal-cli")
    pf.add_argument("--priority", type=int, default=5)
    pf.add_argument("--reason", default="")
    pf.set_defaults(
        func=lambda a: print(
            json.dumps(
                post_followup(a.to, a.message, posted_by=a.by, priority=a.priority, reason=a.reason),
                ensure_ascii=False,
                indent=2,
            )
        )
    )

    pl = sub.add_parser("list-followups")
    pl.add_argument("conversation_id")
    pl.set_defaults(
        func=lambda a: print(json.dumps(list_pending_followups(a.conversation_id), ensure_ascii=False, indent=2))
    )

    # ADR-0132 · projects_index_size 巡检器
    psp = sub.add_parser("probe-projects-index")
    psp.add_argument("--threshold-warn-mb", type=float, default=100)
    psp.add_argument("--threshold-force-mb", type=float, default=150)
    psp.add_argument("--threshold-hard-mb", type=float, default=200)
    psp.set_defaults(
        func=lambda a: print(json.dumps(_probe_projects_index_size(
            a.threshold_warn_mb, a.threshold_force_mb, a.threshold_hard_mb,
        ), ensure_ascii=False, indent=2))
    )

    args = p.parse_args()
    args.func(args)


# ── ADR-0132 · projects_index_size 巡检 ──

def _probe_projects_index_size(
    threshold_warn_mb: float = 100,
    threshold_force_mb: float = 150,
    threshold_hard_mb: float = 200,
) -> Dict[str, Any]:
    """巡检 projects_index.json 大小并写 advisory / inbox 告警。

    被 guardian daemon 每个 tick 调用。
    """
    from pathlib import Path

    p = Path("data/archive/workspace/projects_index.json")
    if not p.exists():
        return {"ok": True, "size_mb": 0.0, "action": "none", "reason": "file_missing"}

    size_mb = p.stat().st_size / (1024 * 1024)

    action = "none"
    severity = "info"
    detail = f"projects_index.json = {size_mb:.1f} MB"

    if size_mb > threshold_hard_mb:
        action = "critical"
        severity = "critical"
        detail += f" | CRITICAL: 超硬封口 ({threshold_hard_mb} MB)，写入已停"
        _write_inbox_alert("projects_index_size_critical", size_mb, "projects_index 超硬封口，归档已停。" "请立即运行 right_size_index(force=True)。")
    elif size_mb > threshold_force_mb:
        action = "prune_scheduled"
        severity = "high"
        detail += " | 超强制 prune 线，已写入自动调度 flag"
        _write_prune_flag("auto")
    elif size_mb > threshold_warn_mb:
        action = "warn"
        severity = "warning"
        detail += " | 超警告线，建议执行 dry-run prune"

    result = {
        "ok": action != "critical",
        "size_mb": round(size_mb, 1),
        "action": action,
        "severity": severity,
        "detail": detail,
        "ts": _now(),
    }

    if action != "none":
        try:
            post_advisory(
                for_agent="daemon",
                domain="projects_index",
                summary=detail,
                severity=severity,
            )
        except Exception:
            pass

    return result


def _write_inbox_alert(alert_type: str, size_mb: float, reason: str) -> None:
    import json as _json

    inbox_dir = Path("data/agent_inbox/pending")
    inbox_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    alert = {
        "ts": _now(),
        "type": alert_type,
        "size_mb": round(size_mb, 1),
        "severity": "critical",
        "action_required": reason,
    }
    msg_id = f"{ts}_guardian_{alert_type}"
    (inbox_dir / f"{msg_id}.json").write_text(_json.dumps(alert, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_prune_flag(mode: str) -> None:
    """写入 prune 调度标记，daemon 下一轮消费"""
    from pathlib import Path as _Path

    flag_dir = _Path("data/control")
    flag_dir.mkdir(parents=True, exist_ok=True)
    flag = flag_dir / "archive_prune_scheduled.flag"
    flag.write_text(f"mode={mode}\nts={_now()}\n", encoding="utf-8")
