import sys, os  # noqa: E401  Windows中文编码修复
if sys.platform == "win32":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ADR-0230: ensure project root in sys.path for direct script execution
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

"""
P1-3: Knowledge Graph Query Tool（知识图谱增强查询）

在 project_search.py --graph 基础上，提供更强大的图谱查询能力：
- 影响分析：改了某个文件/函数，影响哪些文档和代码
- 爆炸半径：有向 + 语义过滤的 N 跳影响面（blast_radius）
- 依赖链：从 A 到 B 的所有路径
- 孤岛检测：没有任何关联的文档或代码
- 热度排名：被引用最多的文档/代码
- 跨模块边界：哪些模块之间有耦合

用法：
  python scripts/search/knowledge_graph_query.py --node <id>          # 节点详情 + 1跳邻域
  python scripts/search/knowledge_graph_query.py --impact <file_or_doc>    # 影响分析（2跳无向）
  python scripts/search/knowledge_graph_query.py --blast <file_or_keyword>  # 下游爆炸半径（3跳有向）
  python scripts/search/knowledge_graph_query.py --blast-up <file_or_kw>    # 上游依赖链（3跳有向）
  python scripts/search/knowledge_graph_query.py --orphans                  # 孤岛检测
  python scripts/search/knowledge_graph_query.py --hotspots                 # 热度排名
  python scripts/search/knowledge_graph_query.py --coupling                 # 跨模块耦合
  python scripts/search/knowledge_graph_query.py --path <from> <to>         # 依赖路径
  python scripts/search/knowledge_graph_query.py --stats                    # 图谱统计
  python scripts/search/knowledge_graph_query.py --mode status              # 711 状态分层
  python scripts/search/knowledge_graph_query.py --mode impact --query q    # 四类治理查询
  python scripts/search/knowledge_graph_query.py --mode semantic --lens hei-xiong-jing --query q  # 语义透镜查询
  python scripts/search/knowledge_graph_query.py --search-nodes <keyword> [--page N] [--limit M]  # 冷节点流式分页查询 (Phase 5)
  python scripts/search/knowledge_graph_query.py --search-nodes --filter-lifecycle active --page 1 --limit 20  # 按生命周期过滤
  python scripts/search/knowledge_graph_query.py --journey <code_symbol或关键词> [--depth N] [--symbol-level]  # BFS 路径可视化
  python scripts/search/knowledge_graph_query.py --timeline <code_symbol或关键词>  # 时间线查询
  python scripts/search/knowledge_graph_query.py --orphan-cleanup [--safe] [--node-type <type>]  # 孤立节点清理
  python scripts/search/knowledge_graph_query.py --quality <code_symbol或关键词> [--min-quality N]  # 质量聚合评分
  python scripts/search/knowledge_graph_query.py --json                     # JSON 输出
  python scripts/search/knowledge_graph_query.py --tier auto|skeleton|lite|full  # 分阶加载（L2）
  python scripts/search/knowledge_graph_query.py --verbose                  # 详细输出（默认compact L1）
"""

# --- ADR-0230 Phase 6: 实现体 → knowledge_graph_query_impl/_body.py (模式A) ---
from scripts.search.knowledge_graph_query_impl import *  # noqa: F403

if __name__ == "__main__":
    main()
