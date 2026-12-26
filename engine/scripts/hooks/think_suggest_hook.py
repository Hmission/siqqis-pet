"""
思考框架星图 · reflex_arc 自动 suggest 钩子

每次 return 时，根据本轮 task_context / trace summary 自动调 think_tool suggest --record，
将推荐结果写入 usage.jsonl（outcome=suggested），让思考框架断脉风险归零。

设计原则（典籍 v0.6 · reflex_arc_design 节点）：
  - 零 LLM 成本：think_tool suggest 是纯关键词匹配
  - 非阻断：任何异常静默降级，不影响 return 主流程
  - 证据留痕：每次 suggest 都写 usage.jsonl，weekly-review 可量化命中率

锚：docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md §C
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger("hooks.think_suggest")

_BASE = Path(__file__).resolve().parents[2]
_THINK_TOOL = _BASE / "scripts" / "thinking" / "think_tool.py"

# 最低 token 长度门槛：task_context 太短（纯 gate/status 调用）则跳过
_MIN_CONTEXT_LEN = 20

# 防抖：同一轮 activation_id 最多 suggest 一次
_SUGGESTED_ACTIVATIONS: set[str] = set()


def _build_problem(ctx: dict) -> str:
    """从 return ctx 提取任务描述，优先 task_context，其次 trace summary。"""
    parts = []
    task_ctx = str(ctx.get("task_context") or "").strip()
    if task_ctx:
        parts.append(task_ctx[:300])
    trace = ctx.get("trace") or {}
    if isinstance(trace, dict):
        summary = str(trace.get("summary") or "").strip()
        if summary and summary not in task_ctx:
            parts.append(summary[:200])
    return " ".join(parts).strip()


def think_suggest_hook(ctx: dict) -> dict | None:
    """Return 触点：自动调 think_tool suggest --record，写 usage.jsonl。"""
    try:
        activation_id = str(ctx.get("activation_id") or ctx.get("trace_id") or "")
        if activation_id and activation_id in _SUGGESTED_ACTIVATIONS:
            return {"think_suggest": "skipped", "reason": "debounce"}
        if activation_id:
            _SUGGESTED_ACTIVATIONS.add(activation_id)
            if len(_SUGGESTED_ACTIVATIONS) > 500:
                _SUGGESTED_ACTIVATIONS.clear()

        problem = _build_problem(ctx)
        if len(problem) < _MIN_CONTEXT_LEN:
            return {"think_suggest": "skipped", "reason": "context_too_short"}

        if not _THINK_TOOL.exists():
            return {"think_suggest": "skipped", "reason": "think_tool_not_found"}

        _cflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        result = subprocess.run(
            [sys.executable, str(_THINK_TOOL), "suggest", "--problem", problem[:400], "--record"],
            capture_output=True,
            text=True,
            cwd=str(_BASE),
            timeout=15,
            creationflags=_cflags, encoding="utf-8", errors="replace",
        )

        if result.returncode != 0:
            return {"think_suggest": "error", "stderr": result.stderr[:200]}

        try:
            out = json.loads(result.stdout)
        except json.JSONDecodeError:
            return {"think_suggest": "ok_no_parse"}

        suggestions = out.get("suggestions") or []
        top = [s.get("id") for s in suggestions[:3] if s.get("id")]
        return {
            "think_suggest": "ok",
            "top_nodes": top,
            "recorded": out.get("recorded", 0),
            "problem_len": len(problem),
        }

    except subprocess.TimeoutExpired:
        return {"think_suggest": "timeout"}
    except Exception as e:
        logger.debug("think_suggest_hook error: %s", e)
        return {"think_suggest": "error", "detail": str(e)[:120]}
