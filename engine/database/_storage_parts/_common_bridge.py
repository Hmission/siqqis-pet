"""
Storage Bridge - 同步统一存储桥

为业务代码提供同步接口，根据 STORAGE_BACKEND 路由到 PostgreSQL（主）或 JSON（只读模板回退）。
PostgreSQL 使用 psycopg2 同步连接，避免 async/sync 冲突。

设计原则（2026-02-16 大王批准）：
- PostgreSQL 是唯一写入后端，连接失败直接报错（fail loud, fail fast）
- 不做 SQLite 兜底、不做 JSON 写降级，宁可报错不可误读
- JSON 仅用于只读模板种子（templates/clusters, templates/agents）

Usage:
    from database.storage_bridge import storage
    
    # 工作流
    data = storage.load_workflow("my-workflow-id")
    storage.save_workflow("my-workflow-id", data)
    all_wfs = storage.list_workflows()
    
    # 治理
    check = storage.load_governance_check()
    storage.save_governance_check(check_data)
    storage.append_metrics(record)
    storage.append_log_alert(record)
    
    # Agent 状态
    state = storage.load_system_state()
    storage.save_system_state(new_state)
    routing = storage.load_routing_state()
    storage.save_routing_state(new_routing)

修改前置条件:
- 读本文件头部设计原则（2026-02-16 大王批准）
- 确认 .env.development / .env.production 中 STORAGE_BACKEND 值
- 查 utils/storage_paths.py 了解路径常量

⛔ 独立脚本必须在 import 本模块之前执行:
    from utils.env_bootstrap import bootstrap; bootstrap()
  否则 STORAGE_BACKEND 为空 → 静默走 JSON 后端 → 所有操作落空（Pitfall #30）

修改约束:
- PostgreSQL 是唯一写入后端，禁止添加 JSON/SQLite 写降级逻辑
- sub-workflow 加载: PG → templates JSON 回退，禁止读 instances 目录（已迁移到PG）
- 连接失败必须 fail loud（raise），禁止静默降级或返回空数据
- JSON 回退仅限 templates/clusters 和 templates/agents 只读种子
"""

import contextvars
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from database.bridges.common import (
    _BACKEND, _is_db, _is_pg, _get_conn, _json_parse, _get_backend,
)
from utils.storage_roots import get_data_root
from database.bridges import (
    _WorkflowBridge, _SubWorkflowBridge,
    _AgentBridge, _EdgeContractBridge,
    _GovernanceBridge, _ExecutionBridge,
    _PublishedBridge, _VersionSnapshotBridge,
)
from database.bridges.metrics_bridge import _SiqqisCoreMetricsBridge
from database.bridges.auth_bridge import _AuthBridge

logger = logging.getLogger(__name__)

# ── 写链守卫 ──────────────────────────────────────────────────
# _save_sub_workflow (api/workflow_io_helpers.py) 在调用前设为 True，
# 调用后 reset。其它直写路径不设，守卫据此检测绕过。
_OFFICIAL_SUB_WORKFLOW_CHANNEL = contextvars.ContextVar(
    '_official_sub_workflow_channel', default=False)

# persist_execution_authority_record (services/execution_authority_store.py)
# 在调用前设为 True。其它直写 save_execution 的路径不设。
_OFFICIAL_EXECUTION_CHANNEL = contextvars.ContextVar(
    '_official_execution_channel', default=False)

# 补丁写登记（成片/媒体/pin 等）：仅 patch_execution_record_write 上下文内非空
_PATCH_EXECUTION_WRITE_ID = contextvars.ContextVar(
    "_PATCH_EXECUTION_WRITE_ID", default=None)


def get_patch_execution_write_id() -> Optional[str]:
    """当前是否在登记的补丁写路径内；供审计与单测断言。"""
    return _PATCH_EXECUTION_WRITE_ID.get()


# ============================================================
# Index Domain (read-only) — 小型类，保留在主文件
# ============================================================

class _IndexBridge:
    """索引数据存储桥（读为主）。

    ADR-0142 (2026-05-25): _DATA_DIR 从模块级常量改为 get_data_root() 懒解析。
    原因: start_settings_server.py 在 bootstrap() 之前就 _build_app() →
    import chain → _DATA_DIR 被缓存为本地路径 → KG 只读到 800 节点。
    get_data_root() 内部 _RESOLVE_CACHE 保证首次调用后 O(1) 命中。
    """

    # PERF-KG-RAW-01: 722MB JSON 解析缓存 — 避免每次缓存 miss 都重新 json.load
    # mtime 比对确保文件更新后自动刷新；同一文件只解析一次。
    _kg_raw_cache: Dict[str, Any] | None = None
    _kg_mtime: float = 0.0
    _kg_deprecated_warned: bool = False  # ADR-0158 P6: one-time deprecation warning

    def load_knowledge_graph(self) -> Dict[str, Any]:
        """[ADR-0158 P6 DEPRECATED] Load full knowledge_graph.json from NAS/local storage.

        This method loads the complete knowledge_graph.json (1.5GB+) into memory.
        It is DEPRECATED for runtime API use per ADR-0158 Phase 6.
        Runtime consumers MUST use precomputed layers:
          - kg_metrics.json (L0 scalars)
          - kg_skeleton.json (L1 skeleton)
          - kg_map_top72.json (L2 canvas)
          - kg_nodes_lite.json / kg_edges_lite.json (L3 progressive)
          - kg_slices/*.json (L4 module drill-down)

        This method is RETAINED for:
          - CLI offline tools (knowledge_graph_query.py, kg_preflight.py, etc.)
          - build_all_indexes.py (build-time precomputation)
          - Debugging / forensics

        Will emit a one-time deprecation warning on first call per process.
        """
        if not _IndexBridge._kg_deprecated_warned:
            _IndexBridge._kg_deprecated_warned = True
            import warnings
            warnings.warn(
                "StorageBridge.load_knowledge_graph() is deprecated for runtime use "
                "per ADR-0158 Phase 6. Runtime consumers must use precomputed layers "
                "(kg_metrics / kg_skeleton / kg_map_top72 / kg_nodes_lite / kg_edges_lite / kg_slices). "
                "This path is retained for CLI offline tools and build scripts only.",
                DeprecationWarning,
                stacklevel=2,
            )
        # KG 始终从 JSON 文件加载（结构复杂，不适合单表存储）
        p = get_data_root() / "knowledge_graph.json"
        if not p.exists():
            return {"nodes": [], "edges": []}
        # PERF-KG-RAW-01: mtime 比对，命中则直接返回内存副本
        try:
            current_mtime = p.stat().st_mtime
        except OSError:
            return {"nodes": [], "edges": []}
        if _IndexBridge._kg_raw_cache is not None and current_mtime == _IndexBridge._kg_mtime:
            return _IndexBridge._kg_raw_cache
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        _IndexBridge._kg_raw_cache = data
        _IndexBridge._kg_mtime = current_mtime
        return data

    def load_doc_index(self) -> Dict[str, Any]:
        p = get_data_root() / "doc_index.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def load_code_index(self) -> Dict[str, Any]:
        p = get_data_root() / "code_index.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def load_block_index(self) -> Dict[str, Any]:
        p = get_data_root() / "block_index.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def load_chain_map(self) -> Dict[str, Any]:
        p = get_data_root() / "chain_map.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def load_potential_index(self) -> Dict[str, Any]:
        p = get_data_root() / "potential_index.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_chain_map(self, chains: List[Dict[str, Any]]) -> None:
        """保存链路地图。chains 为 list，与 build_all_indexes 格式一致。"""
        p = get_data_root() / "chain_map.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            bak = p.with_suffix(".json.bak")
            try:
                import shutil
                shutil.copy2(p, bak)
            except Exception:
                pass
        data = chains if isinstance(chains, list) else chains.get("chains", [])
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
