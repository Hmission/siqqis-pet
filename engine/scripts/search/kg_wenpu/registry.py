"""
registry.py — 查询工具注册表

管理内置(builtin)和动态生成(generated)的查询工具。
工具生命周期: candidate → promoted → builtin → deprecated → archived
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_REGISTRY_FILE = _PROJECT_ROOT / "data" / "knowledge_graph" / "wenpu_registry.json"

# In-memory registry (lazy loaded)
_registry: Optional[Dict[str, Any]] = None
_tool_fns: Dict[str, Callable] = {}  # name → callable (not serialized)


def _ensure_registry() -> Dict[str, Any]:
    """Lazy load registry from disk."""
    global _registry
    if _registry is not None:
        return _registry
    if _REGISTRY_FILE.exists():
        try:
            with open(_REGISTRY_FILE, "r", encoding="utf-8") as f:
                _registry = json.load(f)
        except (OSError, json.JSONDecodeError):
            _registry = {"tools": {}, "meta": {"created": _now(), "version": 1}}
    else:
        _registry = {"tools": {}, "meta": {"created": _now(), "version": 1}}
    return _registry


def _save_registry():
    """Persist registry to disk."""
    if _registry is None:
        return
    _REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(_REGISTRY_FILE, "w", encoding="utf-8") as f:
        json.dump(_registry, f, ensure_ascii=False, indent=2, default=str)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def register_tool(intent: str, query_fn: Callable, *, name: str = "") -> Dict[str, Any]:
    """Register a new query tool.

    Args:
        intent: Tool description (what scenario it serves)
        query_fn: Callable with signature fn(graph_engine, **kwargs) -> dict
        name: Tool name (auto-generated if empty)

    Returns:
        {"status": "registered", "name": "...", "intent": "..."}
    """
    reg = _ensure_registry()
    if not name:
        name = f"gen_{uuid.uuid4().hex[:8]}"

    entry = {
        "name": name,
        "intent": intent,
        "source": "generated",
        "status": "candidate",
        "created": _now(),
        "call_count": 0,
        "success_count": 0,
        "fail_count": 0,
        "last_called": None,
    }

    reg["tools"][name] = entry
    _tool_fns[name] = query_fn
    _save_registry()

    return {"status": "registered", "name": name, "intent": intent}


def register_builtin(name: str, intent: str, fn: Callable) -> None:
    """Register a builtin tool (called during module init)."""
    reg = _ensure_registry()
    entry = {
        "name": name,
        "intent": intent,
        "source": "builtin",
        "status": "active",
        "created": _now(),
        "call_count": 0,
        "success_count": 0,
        "fail_count": 0,
        "last_called": None,
    }
    reg["tools"][name] = entry
    _tool_fns[name] = fn


def list_tools() -> List[Dict[str, Any]]:
    """List all registered tools (builtin + generated)."""
    reg = _ensure_registry()
    result = []
    for name, info in reg.get("tools", {}).items():
        result.append({
            "name": name,
            "intent": info.get("intent", ""),
            "source": info.get("source", "unknown"),
            "status": info.get("status", "unknown"),
            "call_count": info.get("call_count", 0),
            "success_count": info.get("success_count", 0),
        })
    return result


def call_tool(name: str, **kwargs) -> Optional[Dict[str, Any]]:
    """Call a registered tool by name.

    Returns tool result dict, or None if tool not found.
    """
    reg = _ensure_registry()
    if name not in reg.get("tools", {}):
        return None

    fn = _tool_fns.get(name)
    if fn is None:
        return {"error": f"Tool '{name}' registered but function not loaded"}

    entry = reg["tools"][name]
    entry["call_count"] = entry.get("call_count", 0) + 1
    entry["last_called"] = _now()

    try:
        # lite-first: 动态工具默认使用 lite 引擎
        from scripts.search.kg_wenpu.wenpu_core import _load_lite_engine
        engine = _load_lite_engine()

        import inspect
        sig = inspect.signature(fn)
        params = list(sig.parameters.keys())

        if params and params[0] in ("graph_engine", "engine", "ge"):
            result = fn(engine, **kwargs)
        else:
            result = fn(**kwargs)

        if result:
            entry["success_count"] = entry.get("success_count", 0) + 1
        else:
            entry["fail_count"] = entry.get("fail_count", 0) + 1
        _save_registry()
        return result

    except Exception as e:
        entry["fail_count"] = entry.get("fail_count", 0) + 1
        _save_registry()
        return {"error": str(e), "tool": name}


def remove_tool(name: str) -> bool:
    """Remove a generated tool."""
    reg = _ensure_registry()
    if name in reg.get("tools", {}):
        info = reg["tools"][name]
        if info.get("source") == "builtin":
            return False  # Cannot remove builtins
        del reg["tools"][name]
        _tool_fns.pop(name, None)
        _save_registry()
        return True
    return False
