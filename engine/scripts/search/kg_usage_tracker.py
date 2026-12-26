# -*- D-SELF-DESC -*-
# module: scripts.search.kg_usage_tracker
# purpose: KG 查询统一追踪中间件 — SSOT 唯一生产者日志
# constraints:
#   - 所有 KG 查询入口共享此 tracker
#   - 日志写入 logs/kg_usage.jsonl，JSONL 格式
#   - 零阻塞：所有操作 try/except 包裹
#   - 线程安全：threading.Lock 保护文件写入
"""
KG Usage Tracker — 知识图谱利用率可观测性中间件

装饰器包装 GraphEngine 公共方法，每次查询自动记录一行 JSONL。
供聚合 API (/api/monitor/knowledge-governance/usage) 消费。
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# 日志目录
from utils.storage_roots import get_log_root
LOG_ROOT = get_log_root()
LOG_DIR = LOG_ROOT
LOG_FILE = LOG_DIR / "kg_usage.jsonl"

# 环境变量
_DWS_SESSION_ENV = "DWS_SESSION"

_lock = threading.Lock()


def _sha8(text: str) -> str:
    """SHA256 前 8 字符，防敏感内容泄露。"""
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:8]


def _infer_caller() -> str:
    """从调用栈提取调用方模块名（跳过 tracker 自身 + Python 运行时帧）。"""
    try:
        stack = inspect.stack()
        # 只跳过 tracker 自身 + Python 运行时；让 knowledge_graph_query 通过
        skip_modules = {
            "kg_usage_tracker",
            "runpy", "__main__", "__init__",
            "_bootstrap", "_bootstrap_external", "frozen_importlib",
        }
        for frame_info in stack[1:]:
            mod = Path(frame_info.filename).stem
            if mod in skip_modules:
                continue
            # knowledge_graph_query.py → 区分 CLI 入口 vs 被 import
            if mod == "knowledge_graph_query":
                if frame_info.function == "main":
                    return "cli"
                return mod
            return mod
        return "unknown"
    except Exception:
        return "unknown"


def _log_query(
    mode: str,
    keyword: str,
    has_results: bool,
    result_count: int,
    agent_id: str = "",
    lens_id: str = "",
    duration_ms: int = 0,
) -> None:
    """写一行 JSONL 到 logs/kg_usage.jsonl。零阻塞。"""
    try:
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "mode": mode,
            "agent_id": agent_id,
            "lens_id": lens_id,
            "keyword_hash": _sha8(keyword) if keyword else "",
            "has_results": has_results,
            "result_count": result_count,
            "caller": _infer_caller(),
            "session_id": os.environ.get(_DWS_SESSION_ENV, ""),
            "duration_ms": duration_ms,
        }
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with _lock:
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass  # 零阻塞：tracker 异常不得影响主流程


def _count_results(result: Any) -> tuple:
    """从查询结果提取 (has_results, result_count)。"""
    if result is None:
        return False, 0
    if isinstance(result, dict):
        if result.get("error"):
            return False, 0
        # blast_radius 返回 by_depth 列表
        if "by_depth" in result:
            total = sum(
                len(layer.get("nodes", []))
                for layer in result.get("by_depth", [])
            )
            return total > 0, total
        # query_mode 返回 result 子字典
        inner = result.get("result")
        if isinstance(inner, dict):
            nodes = inner.get("by_depth", [])
            if nodes:
                total = sum(len(l.get("nodes", [])) for l in nodes)
                return total > 0, total
        # 通用: 计算顶层有效键数
        keys = [k for k in result if not k.startswith("_") and k not in ("error",)]
        return len(keys) > 0, len(keys)
    if isinstance(result, (list, tuple)):
        return len(result) > 0, len(result)
    return bool(result), 1 if result else 0


# ── 需追踪的 GraphEngine 方法 → mode 映射 ──────────────────
_TRACKED_METHODS = {
    "query_mode": lambda args, kwargs: kwargs.get("mode", args[1] if len(args) > 1 else "unknown"),
    "impact_analysis": lambda args, kwargs: "impact",
    "blast_radius": lambda args, kwargs: "blast",
    "semantic_chain_view": lambda args, kwargs: "semantic",
    "find_orphans": lambda args, kwargs: "orphans",
    "hotspots": lambda args, kwargs: "hotspots",
    "cross_module_coupling": lambda args, kwargs: "coupling",
    "find_path": lambda args, kwargs: "path",
    "stats": lambda args, kwargs: "stats",
}


def _track_call(engine, method_name: str, args: tuple, kwargs: dict, result: Any, elapsed_ms: int) -> None:
    """通用追踪分发。"""
    mode_extractor = _TRACKED_METHODS.get(method_name)
    mode = mode_extractor((None, *args), kwargs) if mode_extractor else method_name

    # 从 kwargs 提取 lens_id / agent_id
    lens_id = kwargs.get("lens_id", "")
    agent_id = kwargs.get("agent_id", "")

    # keyword: 各方法第一个位置参数或 kwargs
    keyword = ""
    if args:
        keyword = str(args[0])
    elif "keyword" in kwargs:
        keyword = str(kwargs["keyword"])
    elif "query" in kwargs:
        keyword = str(kwargs["query"])

    has_results, result_count = _count_results(result)
    _log_query(
        mode=mode,
        keyword=keyword,
        has_results=has_results,
        result_count=result_count,
        agent_id=agent_id,
        lens_id=lens_id,
        duration_ms=elapsed_ms,
    )


def get_tracked_engine(engine) -> Any:
    """
    包装 GraphEngine 实例，为公共方法添加追踪。
    返回同一实例（方法已 monkey-patch）。
    """
    for method_name in _TRACKED_METHODS:
        original = getattr(engine, method_name, None)
        if original is None:
            continue

        def _make_wrapper(orig, name):
            def wrapper(*args, **kwargs):
                t0 = time.monotonic()
                result = orig(*args, **kwargs)
                elapsed = int((time.monotonic() - t0) * 1000)
                try:
                    _track_call(engine, name, args, kwargs, result, elapsed)
                except Exception:
                    pass
                return result
            wrapper.__name__ = name
            wrapper.__qualname__ = f"GraphEngine.{name}"
            return wrapper

        setattr(engine, method_name, _make_wrapper(original, method_name))

    return engine
