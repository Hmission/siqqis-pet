"""轻量 ReAct 自我管理工作台 · 上下文与生命周期辅助。

职责：
- token 估算与上下文压力计算；
- 上下文消息装配（系统提示 + 模式提示 + 会话摘要 + 最近消息 + 记忆 + 实时快照）；
- 本地抽取式压缩摘要 + 检查点（不删除完整消息）；
- 会话收口/交接摘要与记忆候选（候选只展示，不自动写 memories.db）。
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from siqqis_core.services.siqqis import chat_session_store as store

DEFAULT_BUDGET_TOKENS = 32000
AUTO_COMPACT_RATIO = 0.7
KEEP_RECENT_MESSAGES = 16
MANUAL_KEEP_RECENT = 8
SUMMARY_MAX_CHARS = 3600

_MEMORY_HINT_RE = re.compile(r"(记住|偏好|喜欢|习惯|以后|约定|不要|别忘了|remember|prefer)", re.I)


def context_budget() -> int:
    raw = os.environ.get("SIQQIS_CHAT_CONTEXT_BUDGET_TOKENS", "").strip()
    try:
        val = int(raw) if raw else DEFAULT_BUDGET_TOKENS
    except (TypeError, ValueError):
        val = DEFAULT_BUDGET_TOKENS
    return max(1000, val)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def estimate_tokens(text: Any) -> int:
    s = str(text or "")
    if not s:
        return 0
    return max(1, (len(s) + 1) // 2)


def estimate_messages_tokens(messages: List[Dict[str, Any]]) -> int:
    total = 0
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        total += estimate_tokens(m.get("content")) + estimate_tokens(m.get("reasoning")) + 8
    return total


def _clip(text: Any, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def context_meta(
    session_id: str,
    *,
    session: Optional[Dict[str, Any]] = None,
    messages: Optional[List[Dict[str, Any]]] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    sess = session if isinstance(session, dict) else (store.get_session(session_id, path=path) or {})
    msgs = messages if isinstance(messages, list) else store.list_messages(session_id, limit=200, path=path)
    budget = context_budget()
    tokens = estimate_messages_tokens(msgs) + estimate_tokens(sess.get("summary"))
    return {
        "tokens": tokens,
        "budget": budget,
        "percent": round(min(100.0, (tokens / budget) * 100.0), 1) if budget else 0.0,
        "message_count": len(msgs),
    }


def summarize_messages(messages: List[Dict[str, Any]], *, max_chars: int = 1800) -> str:
    """本地抽取摘要（不冒充模型摘要；来源在检查点 metadata 标明 local_extract）。"""
    if not messages:
        return ""
    lines: List[str] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        content = _clip(m.get("content") or "", 180)
        if not content:
            continue
        if role == "user":
            lines.append(f"- 用户：{content}")
        elif role == "assistant":
            lines.append(f"- 硅炁：{content}")
    if not lines:
        return ""
    out = "较早对话摘要：\n" + "\n".join(lines)
    if len(out) <= max_chars:
        return out
    # 压缩时保留头尾：开头目标 + 最近结论更重要
    head = out[: int(max_chars * 0.55)]
    tail = out[-int(max_chars * 0.35):]
    return head.rstrip() + "\n…\n" + tail.lstrip()


def _strip_public_question_for_history(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        content = str(m.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            out.append({"role": role, "content": content[:4000]})
    return out


def build_context_messages(
    base_system: str,
    session: Dict[str, Any],
    recent_messages: List[Dict[str, Any]],
    question: str,
    *,
    memory_context: str = "",
    system_context: str = "",
    mode_prompt: str = "",
    fallback_history: Any = None,
) -> List[Dict[str, Any]]:
    messages: List[Dict[str, Any]] = [{"role": "system", "content": str(base_system or "")}]
    if mode_prompt:
        messages.append({"role": "system", "content": str(mode_prompt)[:1200]})
    if system_context:
        messages.append({"role": "system", "content": str(system_context)[:6000]})
    if memory_context:
        messages.append({"role": "system", "content": str(memory_context)[:4000]})
    summary = str(session.get("summary") or "").strip()
    if summary:
        messages.append({"role": "system", "content": "【本会话较早对话摘要（仅供参考；完整历史仍可翻页查看）】\n" + summary[:SUMMARY_MAX_CHARS]})
    history = _strip_public_question_for_history(recent_messages)
    if not history and isinstance(fallback_history, list):
        history = _strip_public_question_for_history(fallback_history)[-20:]
    for item in history[-24:]:
        messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": str(question or "")[:4000]})
    return messages


def compact_session(
    session_id: str,
    *,
    kind: str = "manual_compact",
    keep_recent: Optional[int] = None,
    budget: Optional[int] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    session = store.get_session(session_id, path=path)
    if session is None:
        return {"ok": False, "error": "session_not_found"}
    messages = store.list_messages(session_id, limit=200, path=path)
    if not messages:
        return {"ok": True, "compacted": False, "reason": "no_messages", "session_id": session_id}
    keep = MANUAL_KEEP_RECENT if keep_recent is None and kind == "manual_compact" else (keep_recent or KEEP_RECENT_MESSAGES)
    keep = max(0, min(int(keep), 60))
    if len(messages) > keep and keep > 0:
        old = messages[:-keep]
        recent = messages[-keep:]
    elif kind == "manual_compact":
        old = messages
        recent = []
    else:
        return {"ok": True, "compacted": False, "reason": "nothing_older", "session_id": session_id,
                "tokens": estimate_messages_tokens(messages), "budget": budget or context_budget()}
    prev_summary = str(session.get("summary") or "").strip()
    new_part = summarize_messages(old, max_chars=1800)
    if prev_summary and new_part:
        merged = prev_summary.rstrip() + "\n\n" + new_part
        if len(merged) > SUMMARY_MAX_CHARS:
            merged = merged[-SUMMARY_MAX_CHARS:]
        summary = merged
    else:
        summary = new_part or prev_summary
    tokens_before = estimate_messages_tokens(messages) + estimate_tokens(prev_summary)
    tokens_after = estimate_messages_tokens(recent) + estimate_tokens(summary)
    covers = int(old[-1]["id"]) if old and old[-1].get("id") is not None else session.get("summary_until_message_id")
    ckpt = store.add_checkpoint(
        session_id,
        kind,
        summary,
        covers_until_message_id=covers,
        tokens_before=tokens_before,
        tokens_after=tokens_after,
        metadata={
            "source": "local_extract",
            "old_count": len(old),
            "recent_count": len(recent),
            "created_at": _now_iso(),
        },
        path=path,
    )
    store.set_session_summary(
        session_id,
        summary,
        covers_until_message_id=covers,
        context_tokens_est=tokens_after,
        path=path,
    )
    store.add_session_event(session_id, "compacted", {
        "kind": kind,
        "tokens_before": tokens_before,
        "tokens_after": tokens_after,
        "checkpoint_id": ckpt["id"],
        "source": "local_extract",
    }, path=path)
    return {
        "ok": True,
        "compacted": True,
        "session_id": session_id,
        "kind": kind,
        "summary": summary,
        "tokens_before": tokens_before,
        "tokens_after": tokens_after,
        "checkpoint_id": ckpt["id"],
        "covers_until_message_id": covers,
        "kept_messages": len(recent),
        "source": "local_extract",
    }


def maybe_auto_compact(session_id: str, *, budget: Optional[int] = None, path: Optional[Path | str] = None) -> Dict[str, Any]:
    budget_val = int(budget or context_budget())
    session = store.get_session(session_id, path=path)
    if session is None:
        return {"ok": False, "error": "session_not_found"}
    messages = store.list_messages(session_id, limit=200, path=path)
    tokens = estimate_messages_tokens(messages) + estimate_tokens(session.get("summary"))
    percent = round(min(100.0, (tokens / budget_val) * 100.0), 1) if budget_val else 0.0
    if tokens <= int(budget_val * AUTO_COMPACT_RATIO) or len(messages) <= KEEP_RECENT_MESSAGES:
        return {"ok": True, "compacted": False, "tokens": tokens, "budget": budget_val, "percent": percent}
    result = compact_session(session_id, kind="auto_compact", keep_recent=KEEP_RECENT_MESSAGES, budget=budget_val, path=path)
    result.update({"budget": budget_val, "percent": round(min(100.0, (result.get("tokens_after", tokens) / budget_val) * 100.0), 1)})
    return result


def _extract_memory_candidates(messages: List[Dict[str, Any]], *, limit: int = 8) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for m in messages:
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        text = _clip(m.get("content") or "", 240)
        if not text or text in seen:
            continue
        if not _MEMORY_HINT_RE.search(text):
            continue
        seen.add(text)
        out.append({
            "text": text,
            "scope": "user",
            "source_message_id": m.get("id"),
            "reason": "user_explicit_or_preference_cue",
        })
    return out[-limit:]


def closeout_session(
    session_id: str,
    *,
    handoff: bool = False,
    archive: bool = False,
    path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    session = store.get_session(session_id, path=path)
    if session is None:
        return {"ok": False, "error": "session_not_found"}
    messages = store.list_messages(session_id, limit=200, path=path)
    summary = summarize_messages(messages, max_chars=2400) or str(session.get("summary") or "")
    kind = "handoff" if handoff else "closeout"
    ckpt = store.add_checkpoint(
        session_id,
        kind,
        summary,
        covers_until_message_id=int(messages[-1]["id"]) if messages and messages[-1].get("id") is not None else None,
        tokens_before=estimate_messages_tokens(messages) + estimate_tokens(session.get("summary")),
        tokens_after=estimate_tokens(summary),
        metadata={"source": "local_extract", "message_count": len(messages)},
        path=path,
    )
    update_fields: Dict[str, Any] = {"summary": summary, "closed_at": _now_iso()}
    if messages and messages[-1].get("id") is not None:
        update_fields["summary_until_message_id"] = int(messages[-1]["id"])
    if archive:
        update_fields["status"] = "archived"
    sess = store.update_session(session_id, path=path, **update_fields)
    candidates = _extract_memory_candidates(messages)
    store.add_session_event(session_id, "closed", {
        "handoff": bool(handoff),
        "archived": bool(archive),
        "checkpoint_id": ckpt["id"],
        "summary": str(summary or "")[:500],
    }, path=path)
    return {
        "ok": True,
        "session_id": session_id,
        "handoff": bool(handoff),
        "summary": summary,
        "memory_candidates": candidates,
        "checkpoint_id": ckpt["id"],
        "closed_at": update_fields["closed_at"],
        "archived": bool(archive),
        "session": sess,
        "note": "记忆候选只展示；确认后经记忆接口/受控动作写入 memories.db",
    }
