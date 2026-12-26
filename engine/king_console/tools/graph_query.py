"""
知识图谱查询工具 — 让豆包 console 直接调用图谱能力。

封装 scripts/knowledge_graph_query.py 的 GraphEngine，
提供影响分析、热度排名、依赖路径、孤岛检测、跨模块耦合、统计等查询。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # OneTakeMVP/

# 将 scripts/ 加入 path 以复用 GraphEngine
_SCRIPTS_DIR = str(BASE_DIR / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)


def _load_engine():
    """加载图谱并返回 GraphEngine 实例。"""
    try:
        from knowledge_graph_query import load_graph, GraphEngine
    except ImportError:
        return None, "knowledge_graph_query.py 未找到"

    data = load_graph()
    if data is None:
        return None, "知识图谱文件不存在，请先运行 build_all_indexes.py"
    return GraphEngine(data), None


def query_knowledge_graph(action: str, target: str = "") -> Dict[str, Any]:
    """查询知识图谱。

    Args:
        action: 查询类型 (impact / hotspots / path / orphans / coupling / stats)
        target: 查询目标
            - impact: 文件路径或关键词（如 'agent_router.py'）
            - path: "起点->终点" 格式（如 'server.py->config.json'）
            - 其他 action 不需要 target

    Returns:
        dict: {ok, action, ...结果字段}
    """
    engine, err = _load_engine()
    if err:
        return {"ok": False, "error": err}

    try:
        if action == "stats":
            result = engine.stats()
            return {"ok": True, "action": "stats", **result}

        elif action == "hotspots":
            result = engine.hotspots(top_n=15)
            return {"ok": True, "action": "hotspots", **result}

        elif action == "impact":
            if not target:
                return {"ok": False, "error": "impact 需要 target 参数（文件路径或关键词）"}
            result = engine.impact_analysis(target)
            if "error" in result:
                return {"ok": False, "error": result["error"]}
            return {"ok": True, "action": "impact", **result}

        elif action == "path":
            if "->" not in target:
                return {"ok": False, "error": "path 需要 target 格式为 '起点->终点'（如 'server.py->config.json'）"}
            parts = target.split("->", 1)
            src, dst = parts[0].strip(), parts[1].strip()
            result = engine.find_path(src, dst)
            if "error" in result:
                return {"ok": False, "error": result["error"]}
            return {"ok": True, "action": "path", **result}

        elif action == "orphans":
            result = engine.find_orphans()
            return {"ok": True, "action": "orphans", **result}

        elif action == "coupling":
            result = engine.cross_module_coupling()
            return {"ok": True, "action": "coupling", **result}

        else:
            return {
                "ok": False,
                "error": f"未知 action: {action}，支持: stats / hotspots / impact / path / orphans / coupling",
            }

    except Exception as e:
        return {"ok": False, "error": f"图谱查询异常: {e}"}
