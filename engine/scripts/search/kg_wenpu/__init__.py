"""
kg_wenpu — 问谱 · 智能体导航系统 (SSOT: 793_WENPU_AGENT_NAVIGATION_SSOT)

问谱是 SIQQIS_CORE 智能体的第一感知器官。任何代码定位、文档查找、关系查询，先问谱，谱不到再降级。
智能体是问谱的第一用户，人是共治者。

用法:
    from scripts.search.kg_wenpu import Wenpu

    # 导航
    Wenpu.find("review_endpoints.py")
    Wenpu.who_calls("agent_router.py")
    Wenpu.related_docs("太极引擎")
    Wenpu.where_is("消息幂等性")
    Wenpu.module_of("kg_engine.py")

    # 分析
    Wenpu.impact("agent_router.py")
    Wenpu.blast("kg_engine.py")
    Wenpu.hotspots()
    Wenpu.coupling()

    # 社区检测 (Leiden)
    Wenpu.communities()
    Wenpu.community_of("node_id")
    Wenpu.community_neighbors("node_id")

    # RAG 语义检索 (Phase 2: BGE 向量索引)
    Wenpu.rag("知识图谱的架构设计是什么？")
    Wenpu.rag("pipeline engine", domain_filter="engine", top_k=5)

    # 自然语言 (含向量增强)
    Wenpu.ask("review_endpoints.py 被谁调用？")

    # 动态工具
    Wenpu.generate(intent="...", query_fn=my_fn)
    Wenpu.tools()
    Wenpu.call("tool_name", **kwargs)
"""

from scripts.search.kg_wenpu.wenpu_core import Wenpu

# ── 注册内置工具 ─────────────────────────────────────
def _register_builtins():
    """延迟注册所有内置能力到 tool registry。"""
    try:
        from scripts.search.kg_wenpu.registry import register_builtin
        from scripts.search.kg_wenpu.builtin.hybrid import hybrid_search

        register_builtin(
            name="hybrid_search",
            intent="hybrid: 图谱精确匹配 + 向量语义搜索 → RRF 融合排序",
            fn=lambda engine, **kw: hybrid_search(
                query=kw.get("query", ""),
                top_k=kw.get("top_k", 10),
                domains=kw.get("domains"),
                include_vector=kw.get("include_vector", True),
            ),
        )
    except Exception:
        pass  # 静默失败，不影响问谱导入

_register_builtins()

__all__ = ["Wenpu"]
