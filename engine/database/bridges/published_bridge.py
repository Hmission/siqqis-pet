# D-FORMAT:v1
"""Published Workflows + Version Snapshot 存储桥。"""

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from .common import _is_db, _get_conn, _json_parse

logger = logging.getLogger(__name__)


class _PublishedBridge:
    """已发布工作流存储桥。"""

    def save(self, cluster_id: str, data: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                tags_json = json.dumps(data.get("tags", []), ensure_ascii=False, default=str)
                input_schema = json.dumps(data.get("input_schema", {}), ensure_ascii=False, default=str)
                output_schema = json.dumps(data.get("output_schema", {}), ensure_ascii=False, default=str)
                now = datetime.now().isoformat()
                conn.execute("""
                    INSERT INTO published_workflows
                        (cluster_id, cluster_name, description, category,
                         source_workflow_id, source_workflow_version,
                         published_at, tags, input_schema, output_schema,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(cluster_id) DO UPDATE SET
                        cluster_name=excluded.cluster_name,
                        description=excluded.description,
                        category=excluded.category,
                        published_at=excluded.published_at,
                        tags=excluded.tags,
                        input_schema=excluded.input_schema,
                        output_schema=excluded.output_schema,
                        updated_at=excluded.updated_at
                """, (
                    cluster_id,
                    data.get("cluster_name", ""),
                    data.get("description", ""),
                    data.get("category", ""),
                    data.get("source_workflow_id"),
                    data.get("source_workflow_version", "1.0.0"),
                    data.get("published_at", now),
                    tags_json, input_schema, output_schema,
                    now, now,
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error("save_published DB error: %s", e)
                try:
                    conn.rollback()
                except Exception:
                    pass
                return False
            finally:
                conn.close()
        from utils.storage_paths import PUBLISHED_DIR_NEW
        PUBLISHED_DIR_NEW.mkdir(parents=True, exist_ok=True)
        p = PUBLISHED_DIR_NEW / f"{cluster_id}.json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        return True

    def load(self, cluster_id: str) -> Optional[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM published_workflows WHERE cluster_id = ?", (cluster_id,)
                ).fetchone()
                if not row:
                    return None
                return self._row_to_dict(row)
            finally:
                conn.close()
        from utils.storage_paths import PUBLISHED_DIR_NEW, PUBLISHED_DIR
        for d in (PUBLISHED_DIR_NEW, PUBLISHED_DIR):
            p = d / f"{cluster_id}.json"
            if p.exists():
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
        return None

    def list_all(self) -> List[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM published_workflows ORDER BY published_at DESC"
                ).fetchall()
                return [self._row_to_dict(r) for r in rows]
            finally:
                conn.close()
        from utils.storage_paths import PUBLISHED_DIR_NEW, PUBLISHED_DIR
        seen, results = {}, []
        for base in (PUBLISHED_DIR_NEW, PUBLISHED_DIR):
            if not base.exists():
                continue
            for f in base.glob("*.json"):
                if f.stem not in seen:
                    seen[f.stem] = True
                    try:
                        with open(f, "r", encoding="utf-8") as fp:
                            results.append(json.load(fp))
                    except Exception:
                        continue
        return results

    def delete(self, cluster_id: str) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("DELETE FROM published_workflows WHERE cluster_id = ?", (cluster_id,))
                conn.commit()
                return conn.total_changes > 0 if hasattr(conn, 'total_changes') else True
            except Exception as e:
                logger.error("delete_published DB error: %s", e)
                return False
            finally:
                conn.close()
        from utils.storage_paths import PUBLISHED_DIR_NEW, PUBLISHED_DIR
        found = False
        for base in (PUBLISHED_DIR_NEW, PUBLISHED_DIR):
            p = base / f"{cluster_id}.json"
            if p.exists():
                p.unlink()
                found = True
        return found

    @staticmethod
    def _row_to_dict(row) -> Dict[str, Any]:
        return {
            "cluster_id": row["cluster_id"],
            "cluster_name": row["cluster_name"],
            "description": row["description"] or "",
            "category": row["category"] or "",
            "source_workflow_id": row["source_workflow_id"],
            "source_workflow_version": row["source_workflow_version"] or "1.0.0",
            "published_at": row["published_at"] or "",
            "tags": _json_parse(row["tags"]) or [],
            "input_schema": _json_parse(row["input_schema"]) or {},
            "output_schema": _json_parse(row["output_schema"]) or {},
        }


class _VersionSnapshotBridge:
    """子工作流版本快照存储桥。"""

    def save(self, entity_id: str, data: Dict[str, Any]) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                version = str(data.get("version_number", data.get("version", "1")))
                nodes = data.get("nodes", [])
                edges = data.get("edges", [])
                graph = json.dumps(data, ensure_ascii=False, default=str)
                conn.execute("""
                    INSERT INTO workflow_versions (workflow_id, version, node_count, edge_count, "graph", change_log, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (entity_id, version, len(nodes), len(edges), graph, "entity_snapshot", datetime.now().isoformat()))
                conn.commit()
                return True
            except Exception as e:
                logger.warning("save_version_snapshot error: %s", e)
                try:
                    conn.rollback()
                except Exception:
                    pass
                return False
            finally:
                conn.close()
        from utils.storage_paths import INSTANCES_DIR
        vdir = INSTANCES_DIR / "versions" / entity_id
        vdir.mkdir(parents=True, exist_ok=True)
        existing = sorted(vdir.glob("v*.json"))
        n = 1
        for f in existing:
            try:
                k = int(f.stem.lstrip("v"))
                if k >= n:
                    n = k + 1
            except Exception:
                pass
        snap = {**data, "version_number": n, "version": f"1.0.{n}"}
        p = vdir / f"v{n}.json"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2, default=str)
        return True

    def list_versions(self, entity_id: str) -> List[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    'SELECT * FROM workflow_versions WHERE workflow_id = ? ORDER BY created_at DESC',
                    (entity_id,)
                ).fetchall()
                results = []
                for r in rows:
                    d = _json_parse(r["graph"]) or {}
                    d["version"] = r["version"]
                    d["created_at"] = r["created_at"]
                    results.append(d)
                return results
            finally:
                conn.close()
        from utils.storage_paths import INSTANCES_DIR
        vdir = INSTANCES_DIR / "versions" / entity_id
        if not vdir.exists():
            return []
        results = []
        for f in sorted(vdir.glob("v*.json"), reverse=True):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    results.append(json.load(fp))
            except Exception:
                continue
        return results

    def cleanup_old(self, entity_id: str, max_versions: int = 20) -> int:
        """清理超限的旧版本，返回删除数量。"""
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    'SELECT id FROM workflow_versions WHERE workflow_id = ? ORDER BY created_at DESC',
                    (entity_id,)
                ).fetchall()
                if len(rows) <= max_versions:
                    return 0
                old_ids = [r["id"] for r in rows[max_versions:]]
                placeholders = ",".join("?" * len(old_ids))
                conn.execute(f"DELETE FROM workflow_versions WHERE id IN ({placeholders})", old_ids)
                conn.commit()
                return len(old_ids)
            except Exception as e:
                logger.warning("cleanup_versions error: %s", e)
                return 0
            finally:
                conn.close()
        from utils.storage_paths import INSTANCES_DIR
        vdir = INSTANCES_DIR / "versions" / entity_id
        if not vdir.exists():
            return 0
        all_versions = sorted(vdir.glob("v*.json"), key=lambda p: p.stat().st_mtime)
        if len(all_versions) <= max_versions:
            return 0
        removed = 0
        for old_file in all_versions[:len(all_versions) - max_versions]:
            try:
                old_file.unlink()
                removed += 1
            except Exception:
                pass
        return removed
