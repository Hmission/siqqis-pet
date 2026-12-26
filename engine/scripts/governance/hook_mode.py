# -*- coding: utf-8 -*-
"""W2c 钩子三态：enforce / warn / shadow + 单窗 canary。

- enforce：保持原阻断（exit 2）
- warn：放行 + stderr 告警 + decision=warn/would_block=true
- shadow：静默放行 + decision=shadow/would_block=true
安全类拒绝不在可软化白名单内，永远 enforce。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config" / "hook_modes.json"
MODES = frozenset({"enforce", "warn", "shadow"})
# 只软化治理型拒绝；raw_git_add / human_review_dual_write 等安全项永远 enforce
MODEABLE_GATE_REASONS = frozenset({
    "stale_session_anchor",
    "no_session_anchor",
    "stale_snapshot",
    "search_depth_limit",
})


def load_config(path: Path | str | None = None) -> dict:
    target = Path(path) if path is not None else Path(
        os.environ.get("SIQQIS_HOOK_MODES_CONFIG") or CONFIG)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _current_window_ids(payload: dict | None) -> set[str]:
    try:
        from scripts.agent.host_window import resolve_identity

        ident = resolve_identity(payload if isinstance(payload, dict) else None)
        return {str(ident.get("window_id") or ""), str(ident.get("bucket_id") or "")} - {""}
    except Exception:
        return set()


def resolve_mode(hook_id: str, payload: dict | None = None,
                 config_path: Path | str | None = None,
                 config: dict | None = None) -> str:
    cfg = config if isinstance(config, dict) else load_config(config_path)
    mode = str(cfg.get("default") or "enforce").strip().lower()
    mode = str((cfg.get("hooks") or {}).get(hook_id, mode)).strip().lower()
    if mode not in MODES:
        mode = "enforce"
    canary = cfg.get("canary") or {}
    canary_ids = {str(item) for item in (canary.get("window_ids") or []) if str(item).strip()}
    if canary_ids and _current_window_ids(payload) & canary_ids:
        canary_mode = str((canary.get("hooks") or {}).get(hook_id, mode)).strip().lower()
        if canary_mode in MODES:
            mode = canary_mode
    return mode


def allow_if_soft(hook_id: str, reason: str, payload: dict | None = None,
                  *, tool: str | None = None, session: str | None = None,
                  bucket: str | None = None, log_path=None,
                  config_path: Path | str | None = None) -> bool:
    """非 enforce 时记录 warn/shadow 并返回 True；enforce 返回 False。"""
    mode = resolve_mode(hook_id, payload, config_path=config_path)
    if mode == "enforce":
        return False
    from scripts.governance.hook_decision_log import record

    decision = "warn" if mode == "warn" else "shadow"
    record(
        hook=hook_id,
        event="PreToolUse",
        tool=tool,
        decision=decision,
        reason=f"mode_{mode}:{reason}",
        session=session,
        bucket=bucket,
        source=f"hook_mode:{mode}",
        would_block=True,
        log_path=log_path,
    )
    if mode == "warn":
        try:
            sys.stderr.write(
                f"[CP-MODE] {hook_id} WARN: {reason} (would deny; mode=warn)\n"
            )
        except Exception:
            pass
    return True