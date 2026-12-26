"""
构建知识治理图谱：扫描 docs frontmatter 与 CODEBASE_INDEX，产出 nodes + edges。
产出物可被 GET /api/monitor/knowledge-governance/graph 使用。

修改前置条件:
  - `config/frontend_source_map.json` 含 `governance_targets`；本脚本对其中 **全部约定子键** 逐键并入 workflow_studio code_unit 白名单
  - 与 `docs/workflow_studio/MULTIDIM_GOVERNANCE_711_CONVERGENCE_PLAN.md` §十三「治理图」叙述对账时再改键集合
修改约束:
  - **勿**将 `domains.*` 隐式并入：扩面须在 SSOT 显式增 `governance_targets` 键或改本脚本白名单常量并更新规划文
  - 主索引大图仍以 `scripts/search/build_all_indexes.py --only graph` 为准；本产物为轻量 **output** 口径，勿与 data 混用真相源
"""

from pathlib import Path
import re
import json

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = PROJECT_ROOT / "docs"
OUTPUT_DIR = PROJECT_ROOT / "output"
OUTPUT_FILE = OUTPUT_DIR / "knowledge_governance_graph.json"
FRONTEND_SOURCE_MAP_PATH = PROJECT_ROOT / "config" / "frontend_source_map.json"


def _load_frontend_source_map() -> dict:
    """从 SSOT 读取前端文件路径配置。"""
    if not FRONTEND_SOURCE_MAP_PATH.exists():
        return {}
    try:
        return json.loads(FRONTEND_SOURCE_MAP_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


# 与 config/frontend_source_map.json `governance_targets` **子键全集** 显式对齐（MULTIDIM §十三审计口径）
_GOVERNANCE_TARGET_KEYS: tuple[str, ...] = (
    "menu_config",
    "menu_metadata",
    "pins",
    "semantic_names",
    "react_components",
    "sub_canvas_categories",
    "node_category",
)


def _get_workflow_studio_files_from_ssot() -> list[str]:
    """从 SSOT 获取 workflow_studio 相关前端文件路径（governance_targets 各键并集，去重保序）。"""
    source_map = _load_frontend_source_map()
    targets = source_map.get("governance_targets") or {}
    files: list[str] = []
    for key in _GOVERNANCE_TARGET_KEYS:
        files.extend(targets.get(key) or [])
    return list(dict.fromkeys(files))


# 从 CODEBASE_INDEX 提炼的 module -> 关键文件（用于 code_unit 节点）
# workflow_studio 前端路径从 config/frontend_source_map.json 读取
def _get_module_code_map() -> dict:
    workflow_frontend = _get_workflow_studio_files_from_ssot()
    workflow_studio = [
        "api/lab_workflow_endpoints.py",
        "api/lab_workflow_models.py",
        *workflow_frontend,
    ]
    base = {
        "workflow_studio": workflow_studio,
        "pipeline": [
            "pipeline/main_pipeline_engine.py",
            # ADR_cluster_orchestrator_deprecation: 已废弃
            # "pipeline/cluster_orchestrator.py",
            "pipeline/pipeline_engine.py",
            "api/pipeline_endpoints.py",
        ],
        "api_gateway": ["api_gateway/web/app.py"],
        "agents": ["agents/agent_registry.py"],
        "review": ["human_review/api/review_endpoints.py", "human_review/review_manager.py"],
        "storage": ["data/storage_base.py", "data/workflow_storage.py", "data/metrics_collector.py"],
        "api": ["api/dashboard_endpoints.py", "api/lab_workflow_endpoints.py"],
        "operations": [
            "operations/health_check/health_monitor.py",
            "operations/cost_tracking/cost_manager.py",
            "operations/launcher/process_manager.py",
            "operations/render_planner.py",
            "operations/render_engine_router.py",
            "operations/render_engines/moviepy_cpu_executor.py",
            "operations/render_engines/ffmpeg_nvenc_executor.py",
        ],
        "dashboard": ["dashboard_center/web_ui/templates/dashboard.html", "api/dashboard_endpoints.py"],
        "creative": ["creative/templates/creative-center.html"],
        "dispatch": [
            "dispatch/templates/dispatch_console.html",
            "api/dispatch_endpoints.py",
            "api/pipeline_endpoints.py",
        ],
        "auth": ["auth/user_manager.py", "auth/page_auth_middleware.py"],
        "config": ["config/settings.py"],
        "models": ["models/dispatch_models.py"],
    }
    return base


MODULE_CODE_MAP = _get_module_code_map()

MODULE_LABELS = {
    "workflow_studio": "工作流编排",
    "pipeline": "流水线",
    "api_gateway": "API 网关",
    "agents": "智能体",
    "review": "审校",
    "storage": "存储",
    "api": "API",
    "operations": "运维",
    "dashboard": "仪表盘",
    "creative": "编创中心",
    "dispatch": "调度台",
    "auth": "认证",
    "config": "配置",
    "models": "数据模型",
    "lab": "Lab",
    "platform": "平台",
}


def _parse_frontmatter(content: str) -> dict:
    """从 md 内容中解析 YAML frontmatter（--- 与 --- 之间），仅解析 doc_id、module、relates。"""
    match = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
    if not match:
        return {}
    block = match.group(1)
    out = {}
    for line in block.splitlines():
        m = re.match(r"^(doc_id|module|relates)\s*:\s*(.+)$", line.strip())
        if m:
            key, val = m.group(1), m.group(2).strip()
            if key == "relates":
                if val.startswith("["):
                    out[key] = re.findall(r"[\w_-]+", val)
                else:
                    out[key] = [v.strip() for v in val.split(",") if v.strip()]
            else:
                out[key] = val.strip().strip("\"'")
    return out


def _scan_docs() -> tuple[list, list]:
    """扫描 docs 下所有 .md，返回 (nodes, edges)。"""
    nodes = []
    edges = []
    seen_doc = set()
    seen_mod = set()

    for md_path in DOCS_DIR.rglob("*.md"):
        if "_cursor_session" in str(md_path) or "README" in md_path.name and md_path.parent.name in ("docs",):
            continue
        try:
            text = md_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        meta = _parse_frontmatter(text)
        doc_id = meta.get("doc_id") or md_path.stem
        module = meta.get("module") or md_path.parent.name
        relates = meta.get("relates")
        if isinstance(relates, str):
            relates = [relates]
        elif not relates:
            relates = []

        rel_path = str(md_path.relative_to(PROJECT_ROOT)).replace("\\", "/")
        node_id = f"doc_{doc_id}"
        if node_id not in seen_doc:
            seen_doc.add(node_id)
            nodes.append(
                {
                    "id": node_id,
                    "type": "doc",
                    "label": doc_id,
                    "meta": {"doc_id": doc_id, "path": rel_path, "module": module},
                }
            )
        mod_id = f"mod_{module}"
        if mod_id not in seen_mod:
            seen_mod.add(mod_id)
            nodes.append(
                {
                    "id": mod_id,
                    "type": "module",
                    "label": MODULE_LABELS.get(module, module),
                    "meta": {"module": module},
                }
            )
        edges.append({"source": node_id, "target": mod_id, "type": "doc_belongs_to_module"})
        for rel in relates:
            if rel and isinstance(rel, str):
                target_doc_id = f"doc_{rel}"
                edges.append({"source": node_id, "target": target_doc_id, "type": "doc_relates_doc"})

    return nodes, edges


def _add_code_units(nodes: list, edges: list) -> None:
    """根据 MODULE_CODE_MAP 添加 code_unit 节点与 code_belongs_to_module 边。"""
    seen_code = set()
    for module, files in MODULE_CODE_MAP.items():
        mod_id = f"mod_{module}"
        for f in files:
            nid = "code_" + f.replace("/", "_").replace(".", "_")
            if nid in seen_code:
                continue
            seen_code.add(nid)
            label = Path(f).name
            nodes.append(
                {
                    "id": nid,
                    "type": "code_unit",
                    "label": label,
                    "meta": {"path": f},
                }
            )
            edges.append({"source": nid, "target": mod_id, "type": "code_belongs_to_module"})


def build_graph(view: str = "full", module_filter: str = "", topic_filter: str = "") -> dict:
    """构建图谱。view=full|by_module|by_topic；module_filter/topic_filter 用于子图裁剪。"""
    nodes, edges = _scan_docs()
    _add_code_units(nodes, edges)

    if view == "by_module" and module_filter:
        mod_id = f"mod_{module_filter}"
        keep = {mod_id}
        for e in edges:
            if e["source"] == mod_id or e["target"] == mod_id:
                keep.add(e["source"])
                keep.add(e["target"])
        nodes = [n for n in nodes if n["id"] in keep]
        edges = [e for e in edges if e["source"] in keep and e["target"] in keep]
    elif view == "by_topic" and topic_filter:
        # 简单实现：按 topic 过滤 doc 的 label/meta 包含 topic 的节点（暂无 topics 字段时可先不裁）
        pass

    return {
        "graph_type": "knowledge_governance",
        "nodes": nodes,
        "edges": edges,
    }


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    graph = build_graph()
    OUTPUT_FILE.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {OUTPUT_FILE}，节点数 {len(graph['nodes'])}, 边数 {len(graph['edges'])}")


if __name__ == "__main__":
    main()
