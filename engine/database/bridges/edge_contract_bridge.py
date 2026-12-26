# D-FORMAT:v1
"""Edge Contract (711 链路契约) 存储桥。"""

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from .common import _is_db, _get_conn, _json_parse
from utils.storage_roots import get_data_root

logger = logging.getLogger(__name__)


class _EdgeContractBridge:
    """流水线边契约存储桥（711 链路完整性）。

    契约级别: L0-无契约, L1-类型契约, L2-字段契约, L3-值域契约
    """

    def save(self, edge_id: str, data: Dict[str, Any]) -> bool:
        now = datetime.now().isoformat()
        data.setdefault("updated_at", now)
        data.setdefault("created_at", now)
        if _is_db():
            conn = _get_conn()
            try:
                contract_json = json.dumps(data.get("contract", {}), ensure_ascii=False)
                conn.execute("""
                    INSERT INTO edge_contracts
                        (edge_id, workflow_id, source_node, source_handle,
                         target_node, target_handle, contract, level,
                         created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(edge_id) DO UPDATE SET
                        contract=excluded.contract,
                        level=excluded.level,
                        created_by=excluded.created_by,
                        updated_at=excluded.updated_at
                """, (
                    edge_id,
                    data.get("workflow_id", ""),
                    data.get("source_node", ""),
                    data.get("source_handle", ""),
                    data.get("target_node", ""),
                    data.get("target_handle", ""),
                    contract_json,
                    data.get("level", "L0"),
                    data.get("created_by", "system"),
                    data["created_at"],
                    data["updated_at"],
                ))
                conn.commit()
                return True
            except Exception as e:
                logger.error("save edge_contract DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()
        p = get_data_root() / "edge_contracts" / f"{edge_id}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({**data, "edge_id": edge_id}, f, ensure_ascii=False, indent=2)
        return True

    def load(self, edge_id: str) -> Optional[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    "SELECT * FROM edge_contracts WHERE edge_id = ?", (edge_id,)
                ).fetchone()
                if not row:
                    return None
                return self._row_to_dict(row)
            finally:
                conn.close()
        p = get_data_root() / "edge_contracts" / f"{edge_id}.json"
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def load_by_workflow(self, workflow_id: str) -> List[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM edge_contracts WHERE workflow_id = ?", (workflow_id,)
                ).fetchall()
                return [self._row_to_dict(r) for r in rows]
            finally:
                conn.close()
        cdir = get_data_root() / "edge_contracts"
        if not cdir.exists():
            return []
        results = []
        for f in cdir.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    d = json.load(fp)
                if d.get("workflow_id") == workflow_id:
                    results.append(d)
            except Exception:
                continue
        return results

    def load_by_node(self, workflow_id: str, node_id: str,
                     direction: str = "both") -> List[Dict[str, Any]]:
        """加载与指定节点相关的契约。direction: incoming/outgoing/both"""
        all_contracts = self.load_by_workflow(workflow_id)
        results = []
        for c in all_contracts:
            if direction in ("incoming", "both") and c.get("target_node") == node_id:
                results.append(c)
            if direction in ("outgoing", "both") and c.get("source_node") == node_id:
                results.append(c)
        return results

    def list_all(self) -> List[Dict[str, Any]]:
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute("SELECT * FROM edge_contracts ORDER BY updated_at DESC").fetchall()
                return [self._row_to_dict(r) for r in rows]
            finally:
                conn.close()
        cdir = get_data_root() / "edge_contracts"
        if not cdir.exists():
            return []
        results = []
        for f in cdir.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    results.append(json.load(fp))
            except Exception:
                continue
        return results

    def delete(self, edge_id: str) -> bool:
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("DELETE FROM edge_contracts WHERE edge_id = ?", (edge_id,))
                conn.commit()
                return True
            except Exception as e:
                logger.error("delete edge_contract DB error: %s", e)
                conn.rollback()
                return False
            finally:
                conn.close()
        p = get_data_root() / "edge_contracts" / f"{edge_id}.json"
        if p.exists():
            p.unlink()
            return True
        return False

    @staticmethod
    def _row_to_dict(row) -> Dict[str, Any]:
        return {
            "edge_id": row["edge_id"],
            "workflow_id": row["workflow_id"],
            "source_node": row["source_node"],
            "source_handle": row["source_handle"],
            "target_node": row["target_node"],
            "target_handle": row["target_handle"],
            "contract": _json_parse(row["contract"]) or {},
            "level": row["level"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
