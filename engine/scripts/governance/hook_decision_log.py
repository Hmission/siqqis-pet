# -*- coding: utf-8 -*-
"""W2a 钩子决策日志：append-only JSONL + 汇总。

字段：ts/hook/event/tool/decision/reason/session/bucket/source。
契约：record 绝不抛异常；写失败返回 False（观测不得拖死守卫）。
"""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOG = ROOT / "logs" / "hook_decisions.jsonl"
MAX_LOG_BYTES = 5 * 1024 * 1024
MAX_BACKUPS = 3


def rotate_log(path: Path | str | None = None, *, max_bytes: int = MAX_LOG_BYTES,
               backups: int = MAX_BACKUPS) -> dict:
    """按大小轮转：path → path.1 → … → path.N；只保留 N 份。失败不抛。"""
    target = Path(path) if path is not None else DEFAULT_LOG
    if not target.is_file():
        return {"rotated": False, "reason": "missing"}
    try:
        size = target.stat().st_size
    except OSError as exc:
        return {"rotated": False, "error": str(exc)}
    if size <= max_bytes:
        return {"rotated": False, "size": size}
    try:
        oldest = target.with_name(f"{target.name}.{backups}")
        if oldest.exists():
            oldest.unlink()
        for index in range(backups - 1, 0, -1):
            src = target.with_name(f"{target.name}.{index}")
            dst = target.with_name(f"{target.name}.{index + 1}")
            if src.exists():
                src.replace(dst)
        target.replace(target.with_name(f"{target.name}.1"))
        return {"rotated": True, "size": size}
    except OSError as exc:
        return {"rotated": False, "error": str(exc)}


def _maybe_rotate(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > MAX_LOG_BYTES:
            rotate_log(path, max_bytes=MAX_LOG_BYTES)
    except BaseException:
        pass


def record(*, hook: str, event: str = "PreToolUse", tool: str | None = None,
           decision: str, reason: str | None = None, session: str | None = None,
           bucket: str | None = None, source: str | None = None,
           log_path: Path | str | None = None) -> bool:
    try:
        path = Path(log_path) if log_path is not None else DEFAULT_LOG
        row = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "hook": hook,
            "event": event,
            "tool": tool,
            "decision": decision,
            "reason": reason,
            "session": session,
            "bucket": bucket,
            "source": source,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        _maybe_rotate(path)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        return True
    except BaseException:
        return False


def read_log(path: Path | str | None = None, *, include_backups: bool = False):
    target = Path(path) if path is not None else DEFAULT_LOG
    paths = [target]
    if include_backups:
        paths = [target.with_name(f"{target.name}.{index}") for index in range(MAX_BACKUPS, 0, -1)] + [target]
    for candidate in paths:
        if not candidate.is_file():
            continue
        try:
            lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if isinstance(row, dict):
                yield row


def _ts_epoch(value) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def summarize(records, days: int = 7) -> dict:
    cutoff = time.time() - max(0, int(days)) * 86400 if days and days > 0 else None
    counts: Counter = Counter()
    hooks: Counter = Counter()
    deny_reasons: Counter = Counter()
    tools: Counter = Counter()
    unknown_identity = 0
    total = 0
    for row in records or []:
        ep = _ts_epoch(row.get("ts"))
        if cutoff is not None and ep is not None and ep < cutoff:
            continue
        total += 1
        decision = str(row.get("decision") or "unknown")
        counts[decision] += 1
        hooks[str(row.get("hook") or "unknown")] += 1
        tools[str(row.get("tool") or "unknown")] += 1
        reason = str(row.get("reason") or "")
        if reason in ("unknown_identity", "identity_gap"):
            unknown_identity += 1
        if decision == "deny":
            deny_reasons[reason or "unknown"] += 1
    return {
        "window_days": days,
        "total": total,
        "allow": counts.get("allow", 0),
        "deny": counts.get("deny", 0),
        "warn": counts.get("warn", 0),
        "unknown_identity": unknown_identity,
        "decisions": dict(counts),
        "hooks": dict(hooks.most_common(10)),
        "top_deny_reasons": [
            {"reason": reason, "count": count}
            for reason, count in deny_reasons.most_common(5)
        ],
        "top_tools": dict(tools.most_common(10)),
    }