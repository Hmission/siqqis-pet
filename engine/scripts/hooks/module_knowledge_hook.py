"""
Return 钩子：模块知识图谱自动刷新。

触发条件：本轮 `ctx.changed_files` 命中以下任一路径前缀／文件时，
后台跑 `scripts/platform/module_knowledge_sop.py` 刷新模块知识图谱。

触发文件：
- data/module_registry.json
- data/chain_map.json
- data/code_dependency_graph.json
- data/module_dependency_graph.json
- data/node_registry.json
- scripts/platform/annotate_chain_module.py
- scripts/platform/project_module_deps.py
- scripts/platform/module_knowledge_sop.py
- scripts/agent/cognitive_map.py
- docs/platform/MODULE_KNOWLEDGE_MAP_SSOT.md

设计原则：
- 标为 DEFERRED（在 `scripts/agent/agent_router_hooks.py` 的 DEFERRED 组运行），不阻塞 return。
- 子进程 timeout 60s；SOP 单跑约 8s。
- 幂等：可重复跑。

修改前置条件：`scripts/platform/module_knowledge_sop.py` 可执行。
修改约束：失败只记录 warn，不抛异常影响 return 主流程。
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_BASE = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# 触发 SOP 的文件路径（相对仓库，支持前缀匹配）
_TRIGGERS = (
    "data/module_registry.json",
    "data/chain_map.json",
    "data/code_dependency_graph.json",
    "data/module_dependency_graph.json",
    "data/node_registry.json",
    "scripts/platform/annotate_chain_module.py",
    "scripts/platform/project_module_deps.py",
    "scripts/platform/module_knowledge_sop.py",
    "scripts/agent/cognitive_map.py",
    "docs/platform/MODULE_KNOWLEDGE_MAP_SSOT.md",
)


def _normalize(p: str) -> str:
    return (p or "").replace("\\", "/").lstrip("./").lower()


def _should_trigger(changed_files: list[str]) -> list[str]:
    triggers = set(_normalize(t) for t in _TRIGGERS)
    hits: list[str] = []
    for f in changed_files or []:
        fn = _normalize(f)
        if fn in triggers:
            hits.append(f)
    return hits


def module_knowledge_hook(ctx: dict) -> dict | None:
    """Return 钩子：变更触发时刷新模块知识图谱。"""
    if ctx.get("source") == "governance":
        return None
    changed = ctx.get("changed_files") or []
    hits = _should_trigger(changed)
    if not hits:
        return {"skipped": True, "reason": "no_trigger_files_changed"}

    try:
        result = subprocess.run(
            [sys.executable, "scripts/platform/module_knowledge_sop.py"],
            cwd=str(_BASE),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            creationflags=_NO_WINDOW,
        )
        tail = (result.stdout or "").strip().splitlines()[-2:]
        summary_line = tail[-1] if tail else ""
        ok = result.returncode in (0, 1)
        return {
            "triggered_by": hits[:5],
            "exit_code": result.returncode,
            "verdict_line": summary_line,
            "ok": ok,
        }
    except subprocess.TimeoutExpired:
        logger.warning("module_knowledge_hook: SOP timeout")
        return {"triggered_by": hits[:5], "error": "timeout_90s"}
    except Exception as exc:
        logger.warning("module_knowledge_hook failed: %s", exc)
        return {"triggered_by": hits[:5], "error": str(exc)}
