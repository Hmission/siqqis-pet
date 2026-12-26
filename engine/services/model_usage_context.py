"""
模型用量日志关联上下文（trace / activation / session）

修改前置条件:
- 已读 docs/platform/SIQQIS_TOKEN_COST_CHAIN_SSOT.md §3.1 / §8
修改约束:
- 键名固定 trace_id、activation_id、dws_session；与 chain_logs / agent_routing 对齐
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Iterator

_SESSION_CORR_FALLBACK = Path("data/governance/session_correlation.json")

__all__ = [
    "model_usage_correlation_scope",
    "get_model_usage_correlation",
    "usage_log_entry_prompt_completion",
    "usage_log_entry_token_total",
    "ENV_TRACE_ID",
    "ENV_ACTIVATION_ID",
    "ENV_DWS_SESSION",
]

ENV_TRACE_ID = "DWS_TRACE_ID"
ENV_ACTIVATION_ID = "DWS_ACTIVATION_ID"
ENV_DWS_SESSION = "DWS_SESSION"


def usage_log_entry_prompt_completion(entry: dict) -> tuple[int, int]:
    """统一 legacy / unified 用量行上的 token 口径（与 efficiency_tracker 成本维一致）。"""
    pt = int(entry.get("prompt_tokens") or 0)
    ct = int(entry.get("completion_tokens") or 0)
    if pt or ct:
        return pt, ct
    t = int(entry.get("tokens") or entry.get("total_tokens") or 0)
    return t, 0


def usage_log_entry_token_total(entry: dict) -> int:
    """单行总 token（prompt+completion，或回退到 tokens/total_tokens）。"""
    a, b = usage_log_entry_prompt_completion(entry)
    return a + b


_trace_id_var: ContextVar[str | None] = ContextVar("model_usage_trace_id", default=None)
_activation_id_var: ContextVar[str | None] = ContextVar("model_usage_activation_id", default=None)
_dws_session_var: ContextVar[str | None] = ContextVar("model_usage_dws_session", default=None)


def _fallback_correlation_from_gate_artifact() -> dict[str, str]:
    """最近一次 gate 落盘的 trace/session（同机进程未设 DWS_* 时补齐）。"""
    try:
        if not _SESSION_CORR_FALLBACK.exists():
            return {}
        raw = json.loads(_SESSION_CORR_FALLBACK.read_text(encoding="utf-8"))
        out: dict[str, str] = {}
        for k in ("trace_id", "activation_id", "dws_session"):
            v = str(raw.get(k) or "").strip()
            if v:
                out[k] = v
        return out
    except Exception:
        return {}


def get_model_usage_correlation() -> dict[str, str]:
    """返回可并入 unified 日志顶层的关联字段；ContextVar > 环境变量 > gate 落盘。"""
    out: dict[str, str] = {}
    fb = _fallback_correlation_from_gate_artifact()
    tid = (_trace_id_var.get() or "").strip() or os.environ.get(ENV_TRACE_ID, "").strip() or fb.get("trace_id")
    if tid:
        out["trace_id"] = tid
    aid = (
        (_activation_id_var.get() or "").strip()
        or os.environ.get(ENV_ACTIVATION_ID, "").strip()
        or fb.get("activation_id")
    )
    if aid:
        out["activation_id"] = aid
    sid = (_dws_session_var.get() or "").strip() or os.environ.get(ENV_DWS_SESSION, "").strip() or fb.get("dws_session")
    if sid:
        out["dws_session"] = sid
    return out


@contextmanager
def model_usage_correlation_scope(
    *,
    trace_id: str | None = None,
    activation_id: str | None = None,
    dws_session: str | None = None,
) -> Iterator[None]:
    """在当前协程/线程任务内临时绑定关联 ID（供同进程 LLM 调用链使用）。"""
    tokens: list[tuple[ContextVar[str | None], Token[str | None]]] = []
    if trace_id:
        tokens.append((_trace_id_var, _trace_id_var.set(trace_id)))
    if activation_id:
        tokens.append((_activation_id_var, _activation_id_var.set(activation_id)))
    if dws_session:
        tokens.append((_dws_session_var, _dws_session_var.set(dws_session)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)
