# D-FORMAT:v1
"""Workflow + SubWorkflow 存储桥。"""

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from pathlib import Path

from .common import _is_db, _get_conn, _json_parse, _is_pg, _auto_register_pitfall

logger = logging.getLogger(__name__)


def _is_true(value: Optional[str]) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _allow_force_workflow_write() -> bool:
    """
    主 workflow 的 force 覆盖写入默认禁用。
    仅在显式设置 ALLOW_FORCE_WORKFLOW_WRITE=1 时放行。
    """
    return _is_true(os.getenv("ALLOW_FORCE_WORKFLOW_WRITE"))


def _resolve_workflow_tenant_id(data: Dict[str, Any]) -> str:
    """解析工作流的 tenant_id，确保外键约束有效。
    
    历史工作流可能缺 tenant_id 或使用 "__legacy__"（不存在于 auth_tenants）。
    本函数验证 tenant_id 是否存在于 auth_tenants，不存在时回退到 "onetake-main"。
    """
    tenant_id = str((data or {}).get("tenant_id") or "").strip()
    if not tenant_id:
        tenant_id = os.environ.get("SIQQIS_LEGACY_TENANT", "__legacy__")
    
    # 验证 tenant_id 是否存在于 auth_tenants（仅在 DB 模式下）
    if _is_db():
        try:
            conn = _get_conn()
            row = conn.execute(
                "SELECT tenant_id FROM auth_tenants WHERE tenant_id = ?", 
                (tenant_id,)
            ).fetchone()
            if not row:
                # tenant_id 不存在，回退到主租户
                fallback = os.environ.get("SIQQIS_DEFAULT_TENANT", "onetake-main")
                logger.warning(
                    "workflow tenant_id '%s' not found in auth_tenants, "
                    "falling back to '%s'", tenant_id, fallback
                )
                tenant_id = fallback
        except Exception as e:
            logger.debug("tenant validation skipped: %s", e)
    
    return tenant_id


def _sanitize_edge_render_fields(edge: Dict[str, Any]) -> int:
    changed = 0
    edge_data = edge.get("data")
    if not isinstance(edge_data, dict):
        edge["data"] = {}
        changed += 1

    if edge.get("style") is None and "style" in edge:
        edge.pop("style", None)
        changed += 1
    elif edge.get("style") is not None and not isinstance(edge.get("style"), dict):
        edge.pop("style", None)
        changed += 1

    for key in ("markerStart", "markerEnd"):
        if edge.get(key) is None and key in edge:
            edge.pop(key, None)
            changed += 1

    for key in ("labelStyle", "labelBgStyle"):
        value = edge.get(key)
        if value is None and key in edge:
            edge.pop(key, None)
            changed += 1
        elif value is not None and not isinstance(value, dict):
            edge.pop(key, None)
            changed += 1

    return changed


def _normalize_canvas_graph(data: Dict[str, Any], *, context: str) -> Dict[str, Any]:
    result = dict(data) if isinstance(data, dict) else {}
    nodes = result.get("nodes")
    result["nodes"] = nodes if isinstance(nodes, list) else []

    raw_edges = result.get("edges")
    edges = raw_edges if isinstance(raw_edges, list) else []
    cleaned_edges: List[Dict[str, Any]] = []
    sanitized_count = 0
    for raw_edge in edges:
        if not isinstance(raw_edge, dict):
            continue
        edge = dict(raw_edge)
        sanitized_count += _sanitize_edge_render_fields(edge)
        cleaned_edges.append(edge)
    result["edges"] = cleaned_edges
    if sanitized_count:
        logger.info("[%s] sanitized %d edge render fields", context, sanitized_count)
    return result


def _workflow_dict_to_summary_row(
    data: Dict[str, Any], *, assume_pipeline_type: bool
) -> Dict[str, Any]:
    """从完整 dict 抽取列表行（空 nodes/edges，带计数）。"""
    nodes = data.get("nodes") if isinstance(data.get("nodes"), list) else []
    edges = data.get("edges") if isinstance(data.get("edges"), list) else []
    md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    wt = data.get("workflow_type") or data.get("type")
    if wt is None and assume_pipeline_type:
        wt = "pipeline"
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "description": data.get("description"),
        "workflow_type": wt,
        "version": data.get("version", "1.0.0"),
        "version_number": int(data.get("version_number", 1) or 1),
        "status": data.get("status", "draft"),
        "updated_at": data.get("updated_at", "") or "",
        "created_at": data.get("created_at", ""),
        "created_by": data.get("created_by"),
        "published_cluster_id": data.get("published_cluster_id"),
        "metadata": md,
        "permissions": data.get("permissions"),
        "nodes": [],
        "edges": [],
        "_node_count": len(nodes),
        "_edge_count": len(edges),
    }


def _workflow_json_list_meta_from_path(
    path: Path, *, assume_pipeline_type: bool
) -> Optional[Dict[str, Any]]:
    """用 ijson 流式读取列表元数据，跳过 nodes/edges 大数组。失败返回 None。"""
    try:
        import ijson  # type: ignore[import-untyped]
    except ImportError:
        return None
    meta: Dict[str, Any] = {
        "nodes": [],
        "edges": [],
        "_node_count": 0,
        "_edge_count": 0,
    }
    skip_depth = 0
    type_alias: Optional[str] = None
    try:
        with open(path, "rb") as fp:
            for prefix, event, value in ijson.parse(fp):
                if skip_depth:
                    if prefix == "nodes.item" and event == "start_map":
                        meta["_node_count"] = int(meta.get("_node_count", 0)) + 1
                    elif prefix == "edges.item" and event == "start_map":
                        meta["_edge_count"] = int(meta.get("_edge_count", 0)) + 1
                    if event in ("start_map", "start_array"):
                        skip_depth += 1
                    elif event in ("end_map", "end_array"):
                        skip_depth -= 1
                    continue
                if prefix == "nodes" and event == "start_array":
                    skip_depth = 1
                    continue
                if prefix == "edges" and event == "start_array":
                    skip_depth = 1
                    continue
                if prefix == "id" and event == "string":
                    meta["id"] = value
                elif prefix == "name" and event in ("string", "null"):
                    meta["name"] = value
                elif prefix == "description" and event in ("string", "null"):
                    meta["description"] = value
                elif prefix == "workflow_type" and event == "string":
                    meta["workflow_type"] = value
                elif prefix == "type" and event == "string":
                    type_alias = value
                elif prefix == "version" and event in ("string", "number"):
                    meta["version"] = str(value) if value is not None else "1.0.0"
                elif prefix == "version_number" and event in ("number", "string"):
                    try:
                        meta["version_number"] = int(value)
                    except (TypeError, ValueError):
                        meta["version_number"] = 1
                elif prefix == "status" and event == "string":
                    meta["status"] = value
                elif prefix == "updated_at" and event == "string":
                    meta["updated_at"] = value
                elif prefix == "created_at" and event == "string":
                    meta["created_at"] = value
                elif prefix == "created_by" and event in ("string", "null"):
                    meta["created_by"] = value
                elif prefix == "published_cluster_id" and event in ("string", "null"):
                    meta["published_cluster_id"] = value
                elif prefix == "metadata.is_default" and event == "boolean":
                    md = meta.setdefault("metadata", {})
                    if isinstance(md, dict):
                        md["is_default"] = value
    except Exception as exc:
        logger.debug("ijson list-meta failed for %s: %s", path, exc)
        return None
    meta.setdefault("metadata", {})
    if not isinstance(meta["metadata"], dict):
        meta["metadata"] = {}
    meta["id"] = meta.get("id") or path.stem
    if meta.get("name") in (None, ""):
        meta["name"] = path.stem
    if assume_pipeline_type:
        meta.setdefault("workflow_type", "pipeline")
    elif meta.get("workflow_type") is None and type_alias:
        meta["workflow_type"] = type_alias
    meta.setdefault("version", "1.0.0")
    meta.setdefault("version_number", 1)
    meta.setdefault("status", "draft")
    meta.setdefault("updated_at", "")
    return meta


# ============================================================
# Workflow Domain
# ============================================================

class _WorkflowBridge:
    """工作流存储桥。"""

    def load(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        """加载工作流，返回完整 dict（与 JSON 文件格式兼容）。"""
        if _is_db():
            return self._load_db(workflow_id)
        return self._load_json(workflow_id)

    def save(self, workflow_id: str, data: Dict[str, Any], *,
             force: bool = False, expected_revision: Optional[int] = None) -> dict:
        """保存工作流。返回 {"ok": bool, "revision": int, "conflict": bool}。

        - expected_revision: 客户端持有的 revision，不匹配时返回 conflict=True
        - force=True: 跳过 revision 检查（迁移/强制覆盖专用）
        """
        if _is_db():
            return self._save_db(workflow_id, data, force=force,
                                 expected_revision=expected_revision)
        ok = self._save_json(workflow_id, data)
        return {"ok": ok, "revision": 0, "conflict": False}

    def list_all(
        self,
        *,
        summary: bool = False,
        workflow_type: Optional[str] = None,
        **filters,
    ) -> List[Dict[str, Any]]:
        """列出所有工作流。summary=True 时不加载完整图（JSON 用 ijson 跳过 nodes/edges）。"""
        if _is_db():
            return self._list_db(
                summary=summary, workflow_type=workflow_type, **filters
            )
        return self._list_json(
            summary=summary, workflow_type=workflow_type, **filters
        )

    def count(self, *, workflow_type: Optional[str] = None) -> int:
        """工作流条数。DB 走 COUNT(*)，JSON 走目录去重扫描；避免 list_all 返回 MB 级 graph。"""
        if _is_db():
            conn = _get_conn()
            try:
                if workflow_type:
                    row = conn.execute(
                        "SELECT COUNT(*) AS c FROM workflows WHERE workflow_type = ?",
                        (workflow_type,),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT COUNT(*) AS c FROM workflows"
                    ).fetchone()
                return int((row or {}).get("c") or 0) if hasattr(row, "get") else int(row["c"] or 0)
            finally:
                conn.close()
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        if workflow_type == "pipeline":
            bases = (PIPELINES_DIR,)
        else:
            bases = (PIPELINES_DIR, WORKFLOWS_DIR)
        seen: set = set()
        for base in bases:
            if not base.exists():
                continue
            for f in base.glob("*.json"):
                seen.add(f.stem)
        return len(seen)

    def delete(self, workflow_id: str) -> bool:
        """删除工作流。"""
        if _is_db():
            return self._delete_db(workflow_id)
        return self._delete_json(workflow_id)

    def exists(self, workflow_id: str) -> bool:
        """检查工作流是否存在。"""
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT 1 FROM workflows WHERE id = ?", (workflow_id,)
                ).fetchone()
                return row is not None
            finally:
                conn.close()
        # JSON: check file existence
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        return (
            (PIPELINES_DIR / f"{workflow_id}.json").exists()
            or (WORKFLOWS_DIR / f"{workflow_id}.json").exists()
        )

    def patch_name(self, workflow_id: str, name: str) -> dict:
        """PATCH 仅更新名称。返回 {"ok": bool, "revision": int}。"""
        if _is_db():
            return self._patch_name_db(workflow_id, name)
        return self._patch_name_json(workflow_id, name)

    def patch_edge(self, workflow_id: str, edge_id: str, port_mappings: dict) -> dict:
        """PATCH 仅更新指定边的 portMappings。返回 {"ok": bool, "revision": int}。"""
        if _is_db():
            return self._patch_edge_db(workflow_id, edge_id, port_mappings)
        return self._patch_edge_json(workflow_id, edge_id, port_mappings)

    def patch_node_config(self, workflow_id: str, node_id: str, config: dict) -> dict:
        """PATCH 仅更新指定节点的 config。返回 {"ok": bool, "revision": int}。"""
        if _is_db():
            return self._patch_node_config_db(workflow_id, node_id, config)
        return self._patch_node_config_json(workflow_id, node_id, config)

    # ---- DB implementation ----

    def _load_db(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            if not row:
                return None
            return self._row_to_dict(row)
        finally:
            conn.close()

    def _save_db(self, workflow_id: str, data: Dict[str, Any], *,
                 force: bool = False,
                 expected_revision: Optional[int] = None) -> dict:
        """保存工作流到 PG（revision-based OCC）。

        返回 {"ok": bool, "revision": int, "conflict": bool}。
        - force=True → 无条件覆盖，revision 重置为 current+1
        - expected_revision 不为 None 且不匹配 → conflict=True, ok=False
        """
        conn = _get_conn()
        try:
            now = datetime.now().isoformat()
            data = _normalize_canvas_graph(data, context="_WorkflowBridge._save_db")
            tenant_id = _resolve_workflow_tenant_id(data)
            data["tenant_id"] = tenant_id
            graph = json.dumps(data, ensure_ascii=False, default=str)
            name = data.get("name", "Untitled")
            description = data.get("description", "")
            wf_type = data.get("workflow_type", data.get("type", "pipeline"))
            cluster_type = data.get("cluster_type")
            version = str(data.get("version_number", data.get("version", "1")))
            status = data.get("status", "draft")
            if hasattr(status, "value"):
                status = status.value
            timeout = data.get("timeout")
            tags = json.dumps(data.get("metadata", {}).get("tags", []))

            if force and not _allow_force_workflow_write():
                logger.error(
                    "save_workflow blocked: force=True is disabled for workflow '%s'. "
                    "Set ALLOW_FORCE_WORKFLOW_WRITE=1 to override explicitly.",
                    workflow_id,
                )
                conn.rollback()
                current = conn.execute(
                    "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
                ).fetchone()
                return {
                    "ok": False,
                    "revision": current["revision"] if current else 0,
                    "conflict": False,
                    "error": "force_write_blocked",
                }

            if force:
                conn.execute("""
                    INSERT INTO workflows (id, name, description, workflow_type, cluster_type,
                                           version, status, "graph", timeout, tags,
                                           created_at, updated_at, tenant_id, revision)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name, description=excluded.description,
                        workflow_type=excluded.workflow_type, cluster_type=excluded.cluster_type,
                        version=excluded.version, status=excluded.status,
                        "graph"=excluded."graph", timeout=excluded.timeout,
                        tags=excluded.tags, updated_at=excluded.updated_at,
                        tenant_id=excluded.tenant_id,
                        revision = workflows.revision + 1
                """, (
                    workflow_id, name, description, wf_type, cluster_type,
                    version, status, graph, timeout, tags,
                    data.get("created_at", now), now, tenant_id,
                ))
                conn.commit()
                new_rev = conn.execute(
                    "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
                ).fetchone()
                return {"ok": True, "revision": new_rev["revision"] if new_rev else 1,
                        "conflict": False}

            if expected_revision is not None:
                cur = conn.execute("""
                    UPDATE workflows SET
                        name=?, description=?, workflow_type=?, cluster_type=?,
                        version=?, status=?, "graph"=?, timeout=?, tags=?,
                        updated_at=?, tenant_id=?, revision = revision + 1
                    WHERE id = ? AND revision = ?
                """, (
                    name, description, wf_type, cluster_type,
                    version, status, graph, timeout, tags,
                    now, tenant_id, workflow_id, expected_revision,
                ))
                if cur.rowcount == 0:
                    existing = conn.execute(
                        "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
                    ).fetchone()
                    conn.rollback()
                    current_rev = existing["revision"] if existing else 0
                    logger.warning(
                        "[revision OCC] 冲突: workflow=%s expected=%d actual=%d",
                        workflow_id, expected_revision, current_rev,
                    )
                    return {"ok": False, "revision": current_rev, "conflict": True}
                conn.commit()
                return {"ok": True, "revision": expected_revision + 1, "conflict": False}

            # No expected_revision: INSERT or UPDATE without OCC check (new workflow)
            conn.execute("""
                INSERT INTO workflows (id, name, description, workflow_type, cluster_type,
                                       version, status, "graph", timeout, tags,
                                       created_at, updated_at, tenant_id, revision)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, description=excluded.description,
                    workflow_type=excluded.workflow_type, cluster_type=excluded.cluster_type,
                    version=excluded.version, status=excluded.status,
                    "graph"=excluded."graph", timeout=excluded.timeout,
                    tags=excluded.tags, updated_at=excluded.updated_at,
                    tenant_id=excluded.tenant_id,
                    revision = workflows.revision + 1
            """, (
                workflow_id, name, description, wf_type, cluster_type,
                version, status, graph, timeout, tags,
                data.get("created_at", now), now, tenant_id,
            ))
            conn.commit()
            new_rev = conn.execute(
                "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            return {"ok": True, "revision": new_rev["revision"] if new_rev else 1,
                    "conflict": False}
        except Exception as e:
            logger.error("save_workflow DB error: %s", e)
            _auto_register_pitfall("save_workflow", workflow_id, str(e))
            conn.rollback()
            return {"ok": False, "revision": 0, "conflict": False}
        finally:
            conn.close()

    def _delete_db(self, workflow_id: str) -> bool:
        conn = _get_conn()
        try:
            cur = conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def _patch_name_db(self, workflow_id: str, name: str) -> dict:
        """PATCH 名称：直接 UPDATE name 列 + graph 内 name，不读全量 graph。"""
        conn = _get_conn()
        try:
            now = datetime.now().isoformat()
            # graph 为 TEXT，用 jsonb_set 更新内部 name 并转回 text
            cur = conn.execute("""
                UPDATE workflows SET
                    name = ?,
                    updated_at = ?,
                    "graph" = jsonb_set(COALESCE("graph"::jsonb, '{}'::jsonb), '{name}', to_jsonb(?::text))::text,
                    revision = revision + 1
                WHERE id = ?
            """, (name, now, name, workflow_id))
            if cur.rowcount == 0:
                return {"ok": False, "revision": 0}
            conn.commit()
            row = conn.execute(
                "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            rev = row["revision"] if row and "revision" in row else 1
            return {"ok": True, "revision": rev}
        except Exception as e:
            logger.error("patch_name_db error: %s", e)
            conn.rollback()
            return {"ok": False, "revision": 0}
        finally:
            conn.close()

    def _patch_edge_db(self, workflow_id: str, edge_id: str, port_mappings: dict) -> dict:
        """PATCH 边：读取 graph，只改目标 edge 的 portMappings，写回。编码安全。"""
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT \"graph\", revision FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            if not row or not row.get("graph"):
                return {"ok": False, "revision": 0}
            graph = _json_parse(row["graph"])
            if not isinstance(graph, dict):
                return {"ok": False, "revision": 0}
            edges = graph.get("edges", [])
            found = False
            for e in edges:
                if isinstance(e, dict) and e.get("id") == edge_id:
                    e["portMappings"] = port_mappings if isinstance(port_mappings, list) else ([port_mappings] if port_mappings else [])
                    found = True
                    break
            if not found:
                return {"ok": False, "revision": 0, "error": "edge_not_found"}
            graph_json = json.dumps(graph, ensure_ascii=False, default=str)
            now = datetime.now().isoformat()
            cur = conn.execute("""
                UPDATE workflows SET "graph" = ?, updated_at = ?, revision = revision + 1
                WHERE id = ?
            """, (graph_json, now, workflow_id))
            if cur.rowcount == 0:
                return {"ok": False, "revision": 0}
            conn.commit()
            latest = conn.execute(
                "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            rev = latest["revision"] if latest and "revision" in latest else 1
            return {"ok": True, "revision": rev}
        except Exception as e:
            logger.error("patch_edge_db error: %s", e)
            conn.rollback()
            return {"ok": False, "revision": 0}
        finally:
            conn.close()

    def _patch_node_config_db(self, workflow_id: str, node_id: str, config: dict) -> dict:
        """PATCH 节点 config：读取 graph，只改目标 node 的 data.config，写回。编码安全。"""
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT \"graph\", revision FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            if not row or not row.get("graph"):
                return {"ok": False, "revision": 0}
            graph = _json_parse(row["graph"])
            if not isinstance(graph, dict):
                return {"ok": False, "revision": 0}
            nodes = graph.get("nodes", [])
            found = False
            for n in nodes:
                if isinstance(n, dict) and n.get("id") == node_id:
                    if "data" not in n:
                        n["data"] = {}
                    if not isinstance(n["data"], dict):
                        n["data"] = {}
                    n["data"]["config"] = config
                    found = True
                    break
            if not found:
                return {"ok": False, "revision": 0, "error": "node_not_found"}
            graph_json = json.dumps(graph, ensure_ascii=False, default=str)
            now = datetime.now().isoformat()
            cur = conn.execute("""
                UPDATE workflows SET "graph" = ?, updated_at = ?, revision = revision + 1
                WHERE id = ?
            """, (graph_json, now, workflow_id))
            if cur.rowcount == 0:
                return {"ok": False, "revision": 0}
            conn.commit()
            latest = conn.execute(
                "SELECT revision FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
            rev = latest["revision"] if latest and "revision" in latest else 1
            return {"ok": True, "revision": rev}
        except Exception as e:
            logger.error("patch_node_config_db error: %s", e)
            conn.rollback()
            return {"ok": False, "revision": 0}
        finally:
            conn.close()

    def _list_db(
        self,
        *,
        summary: bool = False,
        workflow_type: Optional[str] = None,
        **filters,
    ) -> List[Dict[str, Any]]:
        conn = _get_conn()
        try:
            if summary:
                # summary 列表：在 PostgreSQL 上用工内 jsonb 计数，避免将 MB 级 graph 整段取回再 json 解析
                if _is_pg():
                    sql = """
                        SELECT id, name, description, workflow_type, cluster_type,
                               version, status, timeout, tags, created_at, updated_at, revision,
                               CASE
                                 WHEN "graph" IS NULL OR btrim(COALESCE("graph"::text, '')) = '' THEN 0
                                 ELSE COALESCE(
                                   jsonb_array_length(
                                     COALESCE((btrim("graph"::text))::jsonb->'nodes', '[]'::jsonb)
                                   ),
                                   0
                                 )::int
                               END AS _node_count,
                               CASE
                                 WHEN "graph" IS NULL OR btrim(COALESCE("graph"::text, '')) = '' THEN 0
                                 ELSE COALESCE(
                                   jsonb_array_length(
                                     COALESCE((btrim("graph"::text))::jsonb->'edges', '[]'::jsonb)
                                   ),
                                   0
                                 )::int
                               END AS _edge_count
                        FROM workflows
                    """
                    params_pg: tuple = ()
                    if workflow_type:
                        sql = sql.rstrip() + " WHERE workflow_type = ?\n"
                        params_pg = (workflow_type,)
                    sql = sql.rstrip() + " ORDER BY updated_at DESC NULLS LAST"
                    cur = conn.execute(sql, params_pg) if params_pg else conn.execute(sql)
                    rows = cur.fetchall()
                else:
                    sql = """
                        SELECT id, name, description, workflow_type, cluster_type,
                               version, status, timeout, tags, created_at, updated_at,
                               revision, "graph"
                        FROM workflows
                    """
                    params: tuple = ()
                    if workflow_type:
                        sql += " WHERE workflow_type = ?"
                        params = (workflow_type,)
                    sql += " ORDER BY updated_at DESC NULLS LAST"
                    cur = conn.execute(sql, params) if params else conn.execute(sql)
                    rows = cur.fetchall()
            else:
                sql = "SELECT * FROM workflows ORDER BY updated_at DESC NULLS LAST"
                if workflow_type:
                    sql = (
                        "SELECT * FROM workflows WHERE workflow_type = ? "
                        "ORDER BY updated_at DESC NULLS LAST"
                    )
                    rows = conn.execute(sql, (workflow_type,)).fetchall()
                else:
                    rows = conn.execute(sql).fetchall()
            results = []
            for row in rows:
                if summary:
                    tags = _json_parse(row["tags"]) if row.get("tags") else []
                    if not isinstance(tags, list):
                        tags = []
                    rev = row["revision"] if "revision" in row and row["revision"] is not None else 1
                    if _is_pg():
                        ncount = int(row.get("_node_count", 0) or 0)
                        ecount = int(row.get("_edge_count", 0) or 0)
                    else:
                        graph = _json_parse(row["graph"]) if row.get("graph") else {}
                        nodes = graph.get("nodes", []) if isinstance(graph, dict) else []
                        edges = graph.get("edges", []) if isinstance(graph, dict) else []
                        ncount = len(nodes) if isinstance(nodes, list) else 0
                        ecount = len(edges) if isinstance(edges, list) else 0
                    d = {
                        "id": row["id"],
                        "name": row["name"],
                        "description": row.get("description"),
                        "workflow_type": row["workflow_type"],
                        "cluster_type": row.get("cluster_type"),
                        "version": row.get("version", "1"),
                        "version_number": 1,
                        "status": row.get("status") or "draft",
                        "timeout": row.get("timeout"),
                        "updated_at": row.get("updated_at", "") or "",
                        "created_at": row.get("created_at", ""),
                        "revision": rev,
                        "metadata": {"tags": tags},
                        "nodes": [],
                        "edges": [],
                        "_node_count": ncount,
                        "_edge_count": ecount,
                    }
                else:
                    d = self._row_to_dict(row)
                if all(d.get(k) == v for k, v in filters.items()):
                    results.append(d)
            return results
        finally:
            conn.close()

    def _row_to_dict(self, row) -> Dict[str, Any]:
        """将 DB 行转为与 JSON 文件兼容的 dict。"""
        graph = _json_parse(row["graph"])
        if isinstance(graph, dict):
            result = graph.copy()
        else:
            result = {}

        result["id"] = row["id"]
        result["name"] = row["name"]
        result["description"] = row["description"]
        result["workflow_type"] = row["workflow_type"]
        result["cluster_type"] = row["cluster_type"]
        result["status"] = row["status"] or "draft"
        result["version"] = row["version"]
        result["timeout"] = row["timeout"]
        result["tags"] = _json_parse(row["tags"]) if row["tags"] else []
        result["created_at"] = row["created_at"]
        result["updated_at"] = row["updated_at"]
        result["revision"] = row.get("revision", 1) if hasattr(row, "get") else 1
        return _normalize_canvas_graph(result, context="_WorkflowBridge._row_to_dict")

    # ---- JSON implementation ----

    def _load_json(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        for search_dir in [PIPELINES_DIR, WORKFLOWS_DIR]:
            p = search_dir / f"{workflow_id}.json"
            if p.exists():
                with open(p, "r", encoding="utf-8") as f:
                    return _normalize_canvas_graph(json.load(f), context="_WorkflowBridge._load_json")
        return None

    def _save_json(self, workflow_id: str, data: Dict[str, Any]) -> bool:
        from utils.storage_paths import PIPELINES_DIR
        PIPELINES_DIR.mkdir(parents=True, exist_ok=True)
        p = PIPELINES_DIR / f"{workflow_id}.json"
        tmp = p.with_suffix(p.suffix + ".tmp")
        try:
            data = _normalize_canvas_graph(data, context="_WorkflowBridge._save_json")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
            if p.exists():
                p.unlink()
            tmp.replace(p)
            return True
        except Exception as e:
            logger.error("save_workflow JSON error: %s", e)
            if tmp.exists():
                tmp.unlink()
            return False

    def _delete_json(self, workflow_id: str) -> bool:
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        for search_dir in [PIPELINES_DIR, WORKFLOWS_DIR]:
            p = search_dir / f"{workflow_id}.json"
            if p.exists():
                p.unlink()
                return True
        return False

    def _list_json(
        self,
        *,
        summary: bool = False,
        workflow_type: Optional[str] = None,
        **filters,
    ) -> List[Dict[str, Any]]:
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR

        if workflow_type == "pipeline":
            bases = (PIPELINES_DIR,)
        else:
            bases = (PIPELINES_DIR, WORKFLOWS_DIR)

        merged_filters = dict(filters)
        if workflow_type is not None:
            merged_filters["workflow_type"] = workflow_type

        results: List[Dict[str, Any]] = []
        seen = set()
        for base in bases:
            if not base.exists():
                continue
            for f in base.glob("*.json"):
                if f.stem in seen:
                    continue
                seen.add(f.stem)
                assume_pl = workflow_type == "pipeline" or base == PIPELINES_DIR
                try:
                    if summary:
                        row = _workflow_json_list_meta_from_path(
                            f, assume_pipeline_type=assume_pl
                        )
                        if row is None:
                            with open(f, "r", encoding="utf-8") as fp:
                                data = json.load(fp)
                            row = _workflow_dict_to_summary_row(
                                data, assume_pipeline_type=assume_pl
                            )
                        data = row
                    else:
                        with open(f, "r", encoding="utf-8") as fp:
                            data = json.load(fp)
                    eff_wt = data.get("workflow_type") or data.get("type")
                    if eff_wt is None and assume_pl:
                        eff_wt = "pipeline"
                    if merged_filters.get("workflow_type") and eff_wt != merged_filters.get(
                        "workflow_type"
                    ):
                        continue
                    check = {k: v for k, v in merged_filters.items() if k != "workflow_type"}
                    if all(data.get(k) == v for k, v in check.items()):
                        results.append(data)
                except Exception:
                    continue
        return results

    def _patch_name_json(self, workflow_id: str, name: str) -> dict:
        """PATCH 名称（JSON 后端）。"""
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        for base in (PIPELINES_DIR, WORKFLOWS_DIR):
            p = base / f"{workflow_id}.json"
            if p.exists():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data["name"] = name
                    data["updated_at"] = datetime.now().isoformat()
                    tmp = p.with_suffix(p.suffix + ".tmp")
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
                    if p.exists():
                        p.unlink()
                    tmp.replace(p)
                    return {"ok": True, "revision": 0}
                except Exception as e:
                    logger.error("patch_name_json error: %s", e)
                    return {"ok": False, "revision": 0}
        return {"ok": False, "revision": 0}

    def _patch_edge_json(self, workflow_id: str, edge_id: str, port_mappings: dict) -> dict:
        """PATCH 边（JSON 后端）。"""
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        for base in (PIPELINES_DIR, WORKFLOWS_DIR):
            p = base / f"{workflow_id}.json"
            if p.exists():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    edges = data.get("edges", [])
                    found = False
                    for e in edges:
                        if isinstance(e, dict) and e.get("id") == edge_id:
                            e["portMappings"] = port_mappings if isinstance(port_mappings, list) else ([port_mappings] if port_mappings else [])
                            found = True
                            break
                    if not found:
                        return {"ok": False, "revision": 0, "error": "edge_not_found"}
                    data["updated_at"] = datetime.now().isoformat()
                    tmp = p.with_suffix(p.suffix + ".tmp")
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
                    if p.exists():
                        p.unlink()
                    tmp.replace(p)
                    return {"ok": True, "revision": 0}
                except Exception as e:
                    logger.error("patch_edge_json error: %s", e)
                    return {"ok": False, "revision": 0}
        return {"ok": False, "revision": 0}

    def _patch_node_config_json(self, workflow_id: str, node_id: str, config: dict) -> dict:
        """PATCH 节点 config（JSON 后端）。"""
        from utils.storage_paths import PIPELINES_DIR, WORKFLOWS_DIR
        for base in (PIPELINES_DIR, WORKFLOWS_DIR):
            p = base / f"{workflow_id}.json"
            if p.exists():
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    nodes = data.get("nodes", [])
                    found = False
                    for n in nodes:
                        if isinstance(n, dict) and n.get("id") == node_id:
                            if "data" not in n:
                                n["data"] = {}
                            if not isinstance(n["data"], dict):
                                n["data"] = {}
                            n["data"]["config"] = config
                            found = True
                            break
                    if not found:
                        return {"ok": False, "revision": 0, "error": "node_not_found"}
                    data["updated_at"] = datetime.now().isoformat()
                    tmp = p.with_suffix(p.suffix + ".tmp")
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2, ensure_ascii=False, default=str)
                    if p.exists():
                        p.unlink()
                    tmp.replace(p)
                    return {"ok": True, "revision": 0}
                except Exception as e:
                    logger.error("patch_node_config_json error: %s", e)
                    return {"ok": False, "revision": 0}
        return {"ok": False, "revision": 0}


# ============================================================
# Sub-Workflow (Slot / Instance) Domain
# ============================================================

class _SubWorkflowBridge:
    """子工作流（插槽/实例）存储桥 - 消除 DB+JSON 混源。"""

    def load(self, sub_workflow_id: str) -> Optional[Dict[str, Any]]:
        """加载子工作流。查找顺序：instances → templates/clusters → templates/agents"""
        if _is_db():
            return self._load_db(sub_workflow_id)
        return self._load_json(sub_workflow_id)

    def save(self, sub_workflow_id: str, data: Dict[str, Any], *,
             force: bool = False, expected_revision: Optional[int] = None) -> Dict[str, Any]:
        """保存子工作流。返回 {"ok": bool, "revision": int, "conflict"?: bool}。"""
        if _is_db():
            return self._save_db(sub_workflow_id, data, force=force,
                                 expected_revision=expected_revision)
        ok = self._save_json(sub_workflow_id, data)
        return {"ok": ok, "revision": data.get("revision", 1)}

    def list_instances(self) -> List[Dict[str, Any]]:
        """列出所有实例。"""
        if _is_db():
            return self._list_db()
        return self._list_json()

    def count_instances(self) -> int:
        """子工作流（实例）条数。DB 走 COUNT(*)，JSON 走 INSTANCES_DIR 目录扫描。"""
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM workflow_instances"
                ).fetchone()
                return int((row or {}).get("c") or 0) if hasattr(row, "get") else int(row["c"] or 0)
            finally:
                conn.close()
        from utils.storage_paths import INSTANCES_DIR
        if not INSTANCES_DIR.exists():
            return 0
        return sum(1 for _ in INSTANCES_DIR.glob("*.json"))

    def delete(self, sub_workflow_id: str) -> bool:
        if _is_db():
            return self._delete_db(sub_workflow_id)
        return self._delete_json(sub_workflow_id)

    def exists(self, sub_workflow_id: str) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT 1 FROM workflow_instances WHERE id = ?", (sub_workflow_id,)
                ).fetchone()
                return row is not None
            finally:
                conn.close()
        from utils.storage_paths import INSTANCES_DIR
        if (INSTANCES_DIR / f"{sub_workflow_id}.json").exists():
            return True
        return self._find_template(sub_workflow_id) is not None

    # ---- DB implementation ----

    def _load_db(self, sub_workflow_id: str) -> Optional[Dict[str, Any]]:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM workflow_instances WHERE id = ?", (sub_workflow_id,)
            ).fetchone()
            if row:
                return self._row_to_dict(row)
            # 2026-06-18 fix: workflow_instances 未命中时回退到 workflow_versions。
            # 复合节点的 subWorkflowId 指向的版本快照可能仅在 workflow_versions 中存在，
            # 而 _save_sub_workflow() 写入两张表但可能因清理/迁移导致 instances 行缺失。
            import json as _json
            ver_row = conn.execute(
                "SELECT graph FROM workflow_versions WHERE workflow_id = ? ORDER BY id DESC LIMIT 1",
                (sub_workflow_id,),
            ).fetchone()
            if ver_row and ver_row[0]:
                try:
                    graph = _json.loads(ver_row[0]) if isinstance(ver_row[0], str) else ver_row[0]
                    if isinstance(graph, dict):
                        graph.setdefault("id", sub_workflow_id)
                        return graph
                except Exception:
                    pass
            # Fallback: check templates (still JSON for read-only seeds)
            return self._load_template_json(sub_workflow_id)
        finally:
            conn.close()

    def _save_db(self, sub_workflow_id: str, data: Dict[str, Any], *,
                 force: bool = False, expected_revision: Optional[int] = None) -> Dict[str, Any]:
        """保存子工作流到 PG — revision OCC（同主工作流逻辑）。"""
        conn = _get_conn()
        try:
            now = datetime.now().isoformat()
            data = _normalize_canvas_graph(data, context="_SubWorkflowBridge._save_db")
            tenant_id = _resolve_workflow_tenant_id(data)
            data["tenant_id"] = tenant_id
            graph = json.dumps(data, ensure_ascii=False, default=str)
            name = data.get("name", "Untitled")
            description = data.get("description", "")
            entity_type = data.get("entity_type", data.get("type", "cluster"))
            parent_workflow_id = data.get("parent_workflow_id")

            if parent_workflow_id == sub_workflow_id:
                logger.warning(
                    "save_sub_workflow: parent_workflow_id == self (%s), 重置为 NULL",
                    sub_workflow_id,
                )
                parent_workflow_id = None
                data = dict(data)
                data["parent_workflow_id"] = None
                graph = json.dumps(data, ensure_ascii=False, default=str)

            workflow_id = parent_workflow_id or sub_workflow_id
            version = str(data.get("version", "1"))

            if force or expected_revision is None:
                conn.execute("""
                    INSERT INTO workflow_instances (id, workflow_id, version, name, description,
                        entity_type, parent_workflow_id, graph, created_at, updated_at,
                        tenant_id, revision)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name, description=excluded.description,
                        entity_type=excluded.entity_type, parent_workflow_id=excluded.parent_workflow_id,
                        graph=excluded.graph, updated_at=excluded.updated_at,
                        tenant_id=excluded.tenant_id,
                        revision = workflow_instances.revision + 1
                """, (
                    sub_workflow_id, workflow_id, version, name, description,
                    entity_type, parent_workflow_id, graph,
                    data.get("created_at", now), now, tenant_id,
                ))
            else:
                cur = conn.execute("""
                    UPDATE workflow_instances SET
                        name=?, description=?, entity_type=?, parent_workflow_id=?,
                        graph=?, updated_at=?, tenant_id=?, revision = revision + 1
                    WHERE id=? AND revision=?
                """, (
                    name, description, entity_type, parent_workflow_id,
                    graph, now, tenant_id, sub_workflow_id, expected_revision,
                ))
                if cur.rowcount == 0:
                    row = conn.execute(
                        "SELECT revision FROM workflow_instances WHERE id=?",
                        (sub_workflow_id,),
                    ).fetchone()
                    current_rev = row["revision"] if row else 0
                    logger.warning(
                        "[revision冲突] sub_workflow=%s expected=%d actual=%d",
                        sub_workflow_id, expected_revision, current_rev,
                    )
                    conn.rollback()
                    return {"ok": False, "revision": current_rev, "conflict": True}

            conn.commit()
            row = conn.execute(
                "SELECT revision FROM workflow_instances WHERE id=?",
                (sub_workflow_id,),
            ).fetchone()
            new_rev = row["revision"] if row else 1
            return {"ok": True, "revision": new_rev}
        except Exception as e:
            logger.error("save_sub_workflow DB error: %s", e)
            conn.rollback()
            return {"ok": False, "revision": 0, "error": str(e)}
        finally:
            conn.close()

    def _delete_db(self, sub_workflow_id: str) -> bool:
        conn = _get_conn()
        try:
            cur = conn.execute("DELETE FROM workflow_instances WHERE id = ?", (sub_workflow_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def _list_db(self) -> List[Dict[str, Any]]:
        conn = _get_conn()
        try:
            rows = conn.execute(
                "SELECT id, name, description, entity_type, workflow_id, version,"
                " created_at, updated_at, parent_workflow_id, revision, graph"
                " FROM workflow_instances ORDER BY updated_at DESC"
            ).fetchall()
            return [self._row_to_dict_meta(r) for r in rows]
        finally:
            conn.close()

    def _row_to_dict_meta(self, row) -> Dict[str, Any]:
        """list_instances 专用轻量转换，仅解析 graph 中的元数据字段。"""
        result: Dict[str, Any] = {}
        result["id"] = row["id"]
        result["name"] = row["name"]
        result["description"] = row["description"] or ""
        result["workflow_id"] = row["workflow_id"]
        result["version"] = row["version"]
        result["type"] = row["entity_type"]
        result["entity_type"] = row["entity_type"]
        result["created_at"] = row["created_at"]
        result["updated_at"] = row["updated_at"]
        result["revision"] = row.get("revision", 1) if hasattr(row, "get") else row["revision"]
        db_parent = row.get("parent_workflow_id") if hasattr(row, "get") else row["parent_workflow_id"]
        if db_parent and db_parent != row["id"]:
            result["parent_workflow_id"] = db_parent
        else:
            result["parent_workflow_id"] = None
        # 从 graph JSON 提取列表展示所需的元数据字段
        graph = _json_parse(row["graph"]) if row["graph"] else {}
        if isinstance(graph, dict):
            for key in ("agent_type", "cluster_type", "status", "source_template_id"):
                if key in graph:
                    result[key] = graph[key]
        return result

    def _row_to_dict(self, row) -> Dict[str, Any]:
        graph = _json_parse(row["graph"])
        if isinstance(graph, dict):
            result = graph.copy()
        else:
            result = {}
        result["id"] = row["id"]
        result["name"] = row["name"]
        result["description"] = row["description"] or ""
        result["workflow_id"] = row["workflow_id"]
        result["version"] = row["version"]
        result["entity_type"] = row["entity_type"]
        result["created_at"] = row["created_at"]
        result["updated_at"] = row["updated_at"]
        result["revision"] = row.get("revision", 1) if hasattr(row, "get") else row["revision"]
        db_parent = row.get("parent_workflow_id") if hasattr(row, "get") else row["parent_workflow_id"]
        if db_parent and db_parent != row["id"]:
            result["parent_workflow_id"] = db_parent
        elif "parent_workflow_id" not in result:
            result["parent_workflow_id"] = None
        return _normalize_canvas_graph(result, context="_SubWorkflowBridge._row_to_dict")

    # ---- JSON implementation ----

    def _load_json(self, sub_workflow_id: str) -> Optional[Dict[str, Any]]:
        from utils.storage_paths import INSTANCES_DIR
        p = INSTANCES_DIR / f"{sub_workflow_id}.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return _normalize_canvas_graph(json.load(f), context="_SubWorkflowBridge._load_json")
        return self._load_template_json(sub_workflow_id)

    def _load_template_json(self, sub_workflow_id: str) -> Optional[Dict[str, Any]]:
        """从模板目录加载（只读回退）。"""
        from utils.storage_paths import TEMPLATES_CLUSTERS_DIR, TEMPLATES_AGENTS_DIR
        for base in (TEMPLATES_CLUSTERS_DIR, TEMPLATES_AGENTS_DIR):
            if not base.exists():
                continue
            for type_dir in base.iterdir():
                if not type_dir.is_dir():
                    continue
                p = type_dir / f"{sub_workflow_id}.json"
                if p.exists():
                    with open(p, "r", encoding="utf-8") as f:
                        return _normalize_canvas_graph(json.load(f), context="_SubWorkflowBridge._load_template_json")
        return None

    def _find_template(self, sub_workflow_id: str) -> Optional[Path]:
        from utils.storage_paths import TEMPLATES_CLUSTERS_DIR, TEMPLATES_AGENTS_DIR
        for base in (TEMPLATES_CLUSTERS_DIR, TEMPLATES_AGENTS_DIR):
            if not base.exists():
                continue
            for type_dir in base.iterdir():
                if not type_dir.is_dir():
                    continue
                p = type_dir / f"{sub_workflow_id}.json"
                if p.exists():
                    return p
        return None

    def _save_json(self, sub_workflow_id: str, data: Dict[str, Any]) -> bool:
        from utils.storage_paths import INSTANCES_DIR
        INSTANCES_DIR.mkdir(parents=True, exist_ok=True)
        p = INSTANCES_DIR / f"{sub_workflow_id}.json"
        tmp = p.with_suffix(p.suffix + ".tmp")
        try:
            data = _normalize_canvas_graph(data, context="_SubWorkflowBridge._save_json")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
            if p.exists():
                p.unlink()
            tmp.replace(p)
            return True
        except Exception as e:
            logger.error("save_sub_workflow JSON error: %s", e)
            if tmp.exists():
                tmp.unlink()
            return False

    def _delete_json(self, sub_workflow_id: str) -> bool:
        from utils.storage_paths import INSTANCES_DIR
        p = INSTANCES_DIR / f"{sub_workflow_id}.json"
        if p.exists():
            p.unlink()
            return True
        return False

    def _list_json(self) -> List[Dict[str, Any]]:
        from utils.storage_paths import INSTANCES_DIR
        results = []
        if INSTANCES_DIR.exists():
            for f in INSTANCES_DIR.glob("*.json"):
                try:
                    with open(f, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                    results.append(data)
                except Exception:
                    continue
        return results

    def list_templates(self, level: str = None, type_name: str = None) -> List[Dict[str, Any]]:
        """列出模板。level='cluster'|'agent'|None, type_name 为子类型目录名。
        模板始终来自文件系统（它们是只读种子数据）。"""
        from utils.storage_paths import TEMPLATES_CLUSTERS_DIR, TEMPLATES_AGENTS_DIR
        results = []
        dirs_to_scan = []
        if level == "cluster" or level is None:
            if type_name:
                d = TEMPLATES_CLUSTERS_DIR / type_name
                if d.exists():
                    dirs_to_scan.append(d)
            elif TEMPLATES_CLUSTERS_DIR.exists():
                dirs_to_scan.extend(
                    d for d in TEMPLATES_CLUSTERS_DIR.iterdir() if d.is_dir()
                )
        if level == "agent" or level is None:
            if type_name:
                d = TEMPLATES_AGENTS_DIR / type_name
                if d.exists():
                    dirs_to_scan.append(d)
            elif TEMPLATES_AGENTS_DIR.exists():
                dirs_to_scan.extend(
                    d for d in TEMPLATES_AGENTS_DIR.iterdir() if d.is_dir()
                )
        for d in dirs_to_scan:
            for f in d.glob("*.json"):
                try:
                    with open(f, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                    data.setdefault("id", f.stem)
                    results.append(data)
                except Exception:
                    continue
        return results

    def save_template(self, template_id: str, data: Dict[str, Any],
                      level: str = "agent", type_name: str = "custom") -> bool:
        """保存模板到文件系统。模板始终写入模板目录。"""
        from utils.storage_paths import TEMPLATES_CLUSTERS_DIR, TEMPLATES_AGENTS_DIR
        if level == "cluster":
            target_dir = TEMPLATES_CLUSTERS_DIR / type_name
        else:
            target_dir = TEMPLATES_AGENTS_DIR / type_name
        target_dir.mkdir(parents=True, exist_ok=True)
        p = target_dir / f"{template_id}.json"
        try:
            tmp = p.with_suffix(p.suffix + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
            if p.exists():
                p.unlink()
            tmp.replace(p)
            return True
        except Exception as e:
            logger.error("save_template error: %s", e)
            return False
