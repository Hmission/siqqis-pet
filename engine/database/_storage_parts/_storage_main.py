# ============================================================
# Pitfall / Agent Memory — 小型类，保留在主文件
# ============================================================
"""存储主片段：PitfallBridge/AuditBridge/ChangelogBridge/StorageBridge 与 storage 单例。

_storage_parts 装配片段（exec 注入），依赖 _common_bridge 预置的公共 import/symbol。
"""

class _PitfallBridge:
    """Pitfall 记忆存储桥。"""

    def load_pitfalls(self) -> List[Dict[str, Any]]:
        p = get_data_root() / "agent_memory" / "pitfalls.json"
        seed_records: List[Dict[str, Any]] = []
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            seed_records = data if isinstance(data, list) else data.get("pitfalls", [])
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute("SELECT * FROM pitfalls").fetchall()
                records = [
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "pitfall_type": r["pitfall_type"],
                        "domain": _json_parse(r["domain"]),
                        "specialists": _json_parse(r["specialists"]),
                        "problem": r["problem"],
                        "root_cause": r["root_cause"],
                        "fix": r["fix"],
                        "prevention": r["prevention"],
                        "check": r["check"],
                    }
                    for r in rows
                ]
                if records:
                    merged = {rec["id"]: rec for rec in records}
                    for rec in seed_records:
                        merged.setdefault(rec.get("id"), rec)
                    return list(merged.values())
            finally:
                conn.close()
        return seed_records


# ============================================================
# Action Audit — 小型类，保留在主文件
# ============================================================

class _AuditBridge:
    """操作审计存储桥。"""

    def list_qc_audit_records(self, days: int = 30) -> List[Dict[str, Any]]:
        """D3: 从 logs/audit_agents.jsonl 读取 qc_ 前缀记录，供 QC 指标 API 消费。"""
        from datetime import datetime, timezone, timedelta
        p = Path(__file__).resolve().parent.parent / "logs" / "audit_agents.jsonl"
        if not p.exists():
            return []
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        items: List[Dict[str, Any]] = []
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not rec.get("action", "").startswith("qc_"):
                        continue
                    ts_str = rec.get("ts", "")
                    if ts_str:
                        try:
                            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                            if ts.tzinfo is None:
                                ts = ts.replace(tzinfo=timezone.utc)
                            if ts < cutoff:
                                continue
                        except (ValueError, TypeError):
                            pass
                    items.append(rec)
        except OSError:
            pass
        return items

    def append_action(self, record: Dict[str, Any]) -> None:
        # 审计日志始终追加到 JSONL（简单且高效）
        p = get_data_root() / "king_evolution" / "action_audit.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


# ============================================================
# Changelog (数据治理审计) — 小型类，保留在主文件
# ============================================================

class _ChangelogBridge:
    """操作审计变更日志桥（数据治理）。"""

    def append(self, domain: str, operation: str, entity_id: str, summary: str = "") -> None:
        """记录数据变更到审计日志。"""
        record = {
            "ts": datetime.now().isoformat(),
            "domain": domain,
            "operation": operation,
            "entity_id": entity_id,
            "summary": summary,
            "backend": _get_backend(),
        }
        if _is_db():
            conn = _get_conn()
            try:
                conn.execute("""
                    INSERT INTO data_changelog (ts, domain, operation, entity_id, summary, backend)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (record["ts"], domain, operation, entity_id, summary, _get_backend()))
                conn.commit()
            except Exception as e:
                logger.error("append_changelog DB error: %s", e)
                conn.rollback()
            finally:
                conn.close()
        else:
            p = get_data_root() / "data_changelog.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def list_recent(self, limit: int = 50) -> list:
        """查询最近的变更日志。"""
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM data_changelog ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
        p = get_data_root() / "data_changelog.jsonl"
        if not p.exists():
            return []
        lines = p.read_text(encoding="utf-8").strip().split("\n")
        results = []
        for line in reversed(lines[-limit:]):
            try:
                results.append(json.loads(line))
            except Exception:
                continue
        return results


# ============================================================
# Singleton facade
# ============================================================

class StorageBridge:
    """统一存储门面，提供所有域的同步访问接口。

    BRIDGE_LAYER(ADR-0226): 本类方法均为委托封装（self._xxx.method()），
    静态调用图无法穿透 self._workflow 等属性解析到具体实现类，
    导致大量 orphan 误报。所有方法均有实际调用方（API路由/服务层）。
    """

    def __init__(self):
        self._workflow = _WorkflowBridge()
        self._sub_workflow = _SubWorkflowBridge()
        self._governance = _GovernanceBridge()
        self._agent = _AgentBridge()
        self._index = _IndexBridge()
        self._pitfall = _PitfallBridge()
        self._audit = _AuditBridge()
        self._changelog = _ChangelogBridge()
        self._execution = _ExecutionBridge()
        self._published = _PublishedBridge()
        self._version_snapshot = _VersionSnapshotBridge()
        self._edge_contract = _EdgeContractBridge()
        self._siqqis_core = _SiqqisCoreMetricsBridge()
        self._auth_domain = _AuthBridge()
        self._course_open_platform = _CourseOpenPlatformBridge()
        self._kg = None  # ADR-0211: 惰性初始化 KG bridge (延迟 import 避免循环依赖)

    @property
    def auth_domain(self) -> _AuthBridge:
        """多租户认证域（PostgreSQL auth_* 表）。需 STORAGE_BACKEND=postgres。"""
        return self._auth_domain

    @property
    def course_open_platform(self) -> _CourseOpenPlatformBridge:
        """课程开放平台域（Provider/Course/Version/Review/Entitlement）。"""
        return self._course_open_platform

    @property
    def kg(self):
        """ADR-0211: KG PostgreSQL 桥接层（惰性 import，避免 PG 不可用时初始化失败）。"""
        if self._kg is None:
            from database.bridges.kg_bridge import get_kg_bridge
            self._kg = get_kg_bridge()
        return self._kg

    @property
    def backend(self) -> str:
        return _get_backend()

    @property
    def is_db(self) -> bool:
        return _is_db()

    # ---- Workflow ----
    def load_workflow(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        return self._workflow.load(workflow_id)

    def save_workflow(self, workflow_id: str, data: Dict[str, Any], *,
                      force: bool = False, expected_revision: Optional[int] = None) -> dict:
        """返回 {"ok": bool, "revision": int, "conflict": bool}。"""
        return self._workflow.save(workflow_id, data, force=force,
                                   expected_revision=expected_revision)

    def list_workflows(
        self,
        *,
        summary: bool = False,
        workflow_type: Optional[str] = None,
        **filters,
    ) -> List[Dict[str, Any]]:
        return self._workflow.list_all(
            summary=summary, workflow_type=workflow_type, **filters
        )

    def count_workflows(self, *, workflow_type: Optional[str] = None) -> int:
        """只要总数时调用此接口；避免 list_workflows 返回完整 graph。"""
        return self._workflow.count(workflow_type=workflow_type)

    def delete_workflow(self, workflow_id: str) -> bool:
        return self._workflow.delete(workflow_id)

    def workflow_exists(self, workflow_id: str) -> bool:
        return self._workflow.exists(workflow_id)

    def patch_workflow_name(self, workflow_id: str, name: str) -> dict:
        """PATCH 仅更新流水线名称。返回 {"ok": bool, "revision": int}。"""
        return self._workflow.patch_name(workflow_id, name)

    def patch_workflow_edge(self, workflow_id: str, edge_id: str, port_mappings) -> dict:
        """PATCH 仅更新指定边的 portMappings。返回 {"ok": bool, "revision": int}。"""
        return self._workflow.patch_edge(workflow_id, edge_id, port_mappings)

    def patch_workflow_node_config(self, workflow_id: str, node_id: str, config: dict) -> dict:
        """PATCH 仅更新指定节点的 config。返回 {"ok": bool, "revision": int}。"""
        return self._workflow.patch_node_config(workflow_id, node_id, config)

    # ---- Sub-workflow (Slot/Instance) ----
    def load_sub_workflow(self, sub_workflow_id: str) -> Optional[Dict[str, Any]]:
        data = self._sub_workflow.load(sub_workflow_id)
        if data is not None:
            # ADR-0202 §2.4: 存储层统一规范化，所有调用方自动获得规范化合约
            # BUG-005 根因修复：RAW 画布格式（composite_custom 等）在加载时转换
            try:
                from services.workflow_contract_normalizer import normalize_canvas_contracts

                nodes = data.get("nodes") or []
                edges = data.get("edges") or []
                if nodes:
                    normalized_nodes, normalized_edges, _ = normalize_canvas_contracts(nodes, edges)
                    data = {**data, "nodes": normalized_nodes, "edges": normalized_edges}
            except Exception:
                pass  # 规范化失败不阻断加载
        return data

    def save_sub_workflow(self, sub_workflow_id: str, data: Dict[str, Any], *,
                          force: bool = False, expected_revision: Optional[int] = None) -> Dict[str, Any]:
        if not _OFFICIAL_SUB_WORKFLOW_CHANNEL.get(False):
            logger.warning(
                "[WRITE_CHAIN_GUARD] save_sub_workflow('%s') called outside "
                "_save_sub_workflow channel. Use api.workflow_io_helpers._save_sub_workflow.",
                sub_workflow_id,
            )
            from utils.env_flags import truthy
            if truthy(os.environ.get("PIPELINE_STRICT_WRITE_GUARD")):
                raise RuntimeError(
                    f"Direct save_sub_workflow('{sub_workflow_id}') is prohibited. "
                    "Use _save_sub_workflow from api.workflow_io_helpers."
                )
        return self._sub_workflow.save(sub_workflow_id, data, force=force,
                                       expected_revision=expected_revision)

    def list_sub_workflows(self) -> List[Dict[str, Any]]:
        return self._sub_workflow.list_instances()

    def count_sub_workflows(self) -> int:
        """只要总数时调用此接口；避免 list_sub_workflows 返回完整 graph。"""
        return self._sub_workflow.count_instances()

    def delete_sub_workflow(self, sub_workflow_id: str) -> bool:
        return self._sub_workflow.delete(sub_workflow_id)

    def sub_workflow_exists(self, sub_workflow_id: str) -> bool:
        return self._sub_workflow.exists(sub_workflow_id)

    # ---- Execution ----
    def save_execution(self, exec_id: str, data: Dict[str, Any]) -> bool:
        if not _OFFICIAL_EXECUTION_CHANNEL.get(False):
            logger.warning(
                "[WRITE_CHAIN_GUARD] save_execution('%s') called outside "
                "persist_execution_authority_record channel.",
                exec_id,
            )
            from utils.env_flags import truthy
            if truthy(os.environ.get("PIPELINE_STRICT_WRITE_GUARD")):
                raise RuntimeError(
                    f"Direct save_execution('{exec_id}') is prohibited. "
                    "Use persist_execution_authority_record from "
                    "services.execution_authority_store, or mark the caller "
                    "as an official channel with _OFFICIAL_EXECUTION_CHANNEL."
                )
        return self._execution.save_execution(exec_id, data)

    def load_execution(self, exec_id: str) -> Optional[Dict[str, Any]]:
        return self._execution.load_execution(exec_id)

    def delete_execution(self, exec_id: str) -> bool:
        return self._execution.delete_execution(exec_id)

    def list_executions(
        self,
        workflow_id: str = None,
        source: str = None,
        limit: int = 50,
        full_document: bool = False,
        status: Optional[str] = None,
        eligibility: Optional[str] = None,
        completed_after: Optional[str] = None,
        viewer: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        """列出执行记录。

        viewer（可选）· 视频中心可见性过滤：当传入时，按 SSOT 谓词
        `auth.visibility_predicate.build_visibility_sql_where` 下推 SQL（DB 侧）
        或 Python 侧过滤（JSON 文件侧），确保 public / 同租 / 本租 admin 的规则。
        不传则保持历史行为（全库返回 · 仅内部脚本/迁移使用；HTTP 端点必传）。
        """
        return self._execution.list_executions(
            workflow_id,
            source=source,
            limit=limit,
            full_document=full_document,
            status=status,
            eligibility=eligibility,
            completed_after=completed_after,
            viewer=viewer,
        )

    def list_execution_qc_results(self, limit: int = 500) -> List[Dict[str, Any]]:
        """D3: 执行质检结果列表，供 QC 指标 API 消费。"""
        return self._execution.list_execution_qc_results(limit=limit)

    def count_executions(self) -> int:
        """执行记录总数。仅要 count 时必须走此接口，不可用 list_executions(limit=大) 代替。"""
        return self._execution.count_executions()

    # ---- Governance ----
    def load_governance_check(self) -> Dict[str, Any]:
        return self._governance.load_latest_check()

    def save_governance_check(self, data: Dict[str, Any]) -> bool:
        return self._governance.save_check(data)

    def append_metrics(self, record: Dict[str, Any]) -> None:
        return self._governance.append_metrics(record)

    def append_log_alert(self, record: Dict[str, Any]) -> None:
        return self._governance.append_log_alert(record)

    def list_log_alerts_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self._governance.list_log_alerts_recent(limit)

    # ---- Agent ----
    def load_system_state(self) -> Dict[str, Any]:
        return self._agent.load_system_state()

    def save_system_state(self, data: Dict[str, Any]) -> bool:
        return self._agent.save_system_state(data)

    def load_routing_state(self) -> Dict[str, Any]:
        return self._agent.load_routing_state()

    def save_routing_state(self, data: Dict[str, Any]) -> bool:
        return self._agent.save_routing_state(data)

    def append_routing_log(self, record: Dict[str, Any]) -> None:
        return self._agent.append_routing_log(record)

    def list_routing_log(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self._agent.list_routing_log(limit)

    def list_inbox(self, status: str = "pending") -> List[Dict[str, Any]]:
        return self._agent.list_inbox(status)

    def save_inbox_message(self, msg: Dict[str, Any]) -> bool:
        return self._agent.save_inbox_message(msg)

    # ---- Index (read-only) ----
    def load_knowledge_graph(self) -> Dict[str, Any]:
        return self._index.load_knowledge_graph()

    def load_doc_index(self) -> Dict[str, Any]:
        return self._index.load_doc_index()

    def load_code_index(self) -> Dict[str, Any]:
        return self._index.load_code_index()

    def load_block_index(self) -> Dict[str, Any]:
        return self._index.load_block_index()

    def load_chain_map(self) -> Dict[str, Any]:
        return self._index.load_chain_map()

    def load_potential_index(self) -> Dict[str, Any]:
        return self._index.load_potential_index()

    def save_chain_map(self, chains: List[Dict[str, Any]]) -> None:
        return self._index.save_chain_map(chains)

    # ---- Pitfall ----
    def load_pitfalls(self) -> List[Dict[str, Any]]:
        return self._pitfall.load_pitfalls()

    # ---- Audit ----
    def append_action(self, record: Dict[str, Any]) -> None:
        return self._audit.append_action(record)

    def list_qc_audit_records(self, days: int = 30) -> List[Dict[str, Any]]:
        """D3: QC 审计记录（qc_ 前缀），供 QC 指标 API 消费。"""
        return self._audit.list_qc_audit_records(days=days)

    # ---- Workflow Version Snapshot ----
    def save_workflow_version(self, workflow_id: str, data: Dict[str, Any], change_log: str = "") -> bool:
        """保存工作流版本快照。DB 模式写 workflow_versions 表，JSON 模式写版本目录。"""
        version = str(data.get("version_number", data.get("version", "1")))
        if _is_db():
            conn = _get_conn()
            try:
                nodes = data.get("nodes", [])
                edges = data.get("edges", [])
                graph = json.dumps(data, ensure_ascii=False, default=str)
                conn.execute("""
                    INSERT INTO workflow_versions (workflow_id, version, node_count, edge_count, "graph", change_log, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (workflow_id, version, len(nodes), len(edges), graph, change_log, datetime.now().isoformat()))
                conn.commit()
                return True
            except Exception as e:
                logger.warning("save_workflow_version error: %s", e)
                try:
                    conn.rollback()
                except Exception:
                    pass
                return False
            finally:
                conn.close()
        from utils.storage_paths import VERSIONS_DIR_NEW
        vdir = VERSIONS_DIR_NEW / workflow_id
        vdir.mkdir(parents=True, exist_ok=True)
        vname = f"v{version.replace('.', '_')}.json"
        snapshot = {**data, "change_log": change_log, "snapshot_created_at": datetime.now().isoformat()}
        p = vdir / vname
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, ensure_ascii=False, indent=2, default=str)
            return True
        except Exception as e:
            logger.warning("save_workflow_version JSON error: %s", e)
            return False

    def list_workflow_versions(self, workflow_id: str) -> List[Dict[str, Any]]:
        """列出工作流的所有版本快照。"""
        if _is_db():
            conn = _get_conn()
            try:
                rows = conn.execute(
                    'SELECT * FROM workflow_versions WHERE workflow_id = ? ORDER BY created_at DESC',
                    (workflow_id,)
                ).fetchall()
                results = []
                for r in rows:
                    d = _json_parse(r["graph"]) or {}
                    d["snapshot_id"] = str(r["id"])
                    d["version"] = r["version"]
                    d["node_count"] = r["node_count"]
                    d["edge_count"] = r["edge_count"]
                    d["change_log"] = r["change_log"]
                    d["snapshot_created_at"] = r["created_at"]
                    results.append(d)
                return results
            finally:
                conn.close()
        from utils.storage_paths import VERSIONS_DIR_NEW, VERSIONS_DIR
        vdir = None
        for base in (VERSIONS_DIR_NEW, VERSIONS_DIR):
            d = base / workflow_id
            if d.exists():
                vdir = d
                break
        if not vdir:
            return []
        results = []
        for f in vdir.glob("v*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    if isinstance(data, dict):
                        data.setdefault("snapshot_id", str(data.get("version") or f.stem.removeprefix("v").replace("_", ".")))
                    results.append(data)
            except Exception:
                continue
        results.sort(key=lambda x: x.get("version_number", 0), reverse=True)
        return results

    def load_workflow_version_by_snapshot_id(self, workflow_id: str, snapshot_id: str) -> Optional[Dict[str, Any]]:
        """按快照唯一标识加载工作流版本。"""
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    'SELECT * FROM workflow_versions WHERE workflow_id = ? AND id = ? LIMIT 1',
                    (workflow_id, snapshot_id)
                ).fetchone()
                if not row:
                    return None
                d = _json_parse(row["graph"]) or {}
                d["snapshot_id"] = str(row["id"])
                d["version"] = row["version"]
                d["change_log"] = row["change_log"]
                d["snapshot_created_at"] = row["created_at"]
                return d
            finally:
                conn.close()
        return self.load_workflow_version(workflow_id, snapshot_id)

    def load_workflow_version(self, workflow_id: str, version: str) -> Optional[Dict[str, Any]]:
        """加载工作流的特定版本快照。"""
        if _is_db():
            conn = _get_conn()
            try:
                row = conn.execute(
                    'SELECT * FROM workflow_versions WHERE workflow_id = ? AND version = ? ORDER BY created_at DESC LIMIT 1',
                    (workflow_id, version)
                ).fetchone()
                if not row:
                    return None
                d = _json_parse(row["graph"]) or {}
                d["snapshot_id"] = str(row["id"])
                d["version"] = row["version"]
                d["change_log"] = row["change_log"]
                d["snapshot_created_at"] = row["created_at"]
                return d
            finally:
                conn.close()
        from utils.storage_paths import VERSIONS_DIR_NEW, VERSIONS_DIR
        vname = f"v{version.replace('.', '_')}.json"
        for base in (VERSIONS_DIR_NEW, VERSIONS_DIR):
            p = base / workflow_id / vname
            if p.exists():
                with open(p, "r", encoding="utf-8") as f:
                    return json.load(f)
        return None

    # ---- Changelog (数据治理审计) ----
    def append_changelog(self, domain: str, operation: str, entity_id: str, summary: str = "") -> None:
        return self._changelog.append(domain, operation, entity_id, summary)

    def list_changelog(self, limit: int = 50) -> list:
        return self._changelog.list_recent(limit)

    # ---- Edge Contracts (711 链路契约) ----
    def save_edge_contract(self, edge_id: str, data: Dict[str, Any]) -> bool:
        return self._edge_contract.save(edge_id, data)

    def load_edge_contract(self, edge_id: str) -> Optional[Dict[str, Any]]:
        return self._edge_contract.load(edge_id)

    def load_edge_contracts_by_workflow(self, workflow_id: str) -> List[Dict[str, Any]]:
        return self._edge_contract.load_by_workflow(workflow_id)

    def load_edge_contracts_by_node(self, workflow_id: str, node_id: str,
                                     direction: str = "both") -> List[Dict[str, Any]]:
        return self._edge_contract.load_by_node(workflow_id, node_id, direction)

    def list_edge_contracts(self) -> List[Dict[str, Any]]:
        return self._edge_contract.list_all()

    def delete_edge_contract(self, edge_id: str) -> bool:
        return self._edge_contract.delete(edge_id)

    # ---- Templates ----
    def list_templates(self, level: str = None, type_name: str = None) -> List[Dict[str, Any]]:
        return self._sub_workflow.list_templates(level=level, type_name=type_name)

    def save_template(self, template_id: str, data: Dict[str, Any],
                      level: str = "agent", type_name: str = "custom") -> bool:
        return self._sub_workflow.save_template(template_id, data, level=level, type_name=type_name)

    # ---- Published Workflows ----
    def save_published(self, cluster_id: str, data: Dict[str, Any]) -> bool:
        return self._published.save(cluster_id, data)

    def load_published(self, cluster_id: str) -> Optional[Dict[str, Any]]:
        return self._published.load(cluster_id)

    def list_published(self) -> List[Dict[str, Any]]:
        return self._published.list_all()

    def delete_published(self, cluster_id: str) -> bool:
        return self._published.delete(cluster_id)

    # ---- Version Snapshots ----
    def save_version_snapshot(self, entity_id: str, data: Dict[str, Any]) -> bool:
        return self._version_snapshot.save(entity_id, data)

    def list_version_snapshots(self, entity_id: str) -> List[Dict[str, Any]]:
        return self._version_snapshot.list_versions(entity_id)

    def cleanup_version_snapshots(self, entity_id: str, max_versions: int = 20) -> int:
        return self._version_snapshot.cleanup_old(entity_id, max_versions)

    # ---- SIQQIS_CORE Metrics (全维度数据) ----
    def save_siqqis_core_metric(self, metric_type: str, score: float, data: Dict[str, Any]) -> int:
        return self._siqqis_core.save_snapshot(metric_type, score, data)

    def get_siqqis_core_latest(self, metric_type: str) -> Optional[Dict[str, Any]]:
        return self._siqqis_core.get_latest(metric_type)

    def get_siqqis_core_latest_all(self) -> Dict[str, Dict[str, Any]]:
        return self._siqqis_core.get_latest_all()

    def get_siqqis_core_history(self, metric_type: str, hours: int = 24) -> list:
        return self._siqqis_core.get_history(metric_type, hours)

    # ---- Health Check (711 自诊断) ----
    def health_check(self) -> Dict[str, Any]:
        """数据库健康检查，返回状态信息。"""
        result = {
            "backend": _get_backend(),
            "status": "healthy",
            "timestamp": datetime.now().isoformat(),
            "checks": {},
        }
        if not _is_db():
            result["checks"]["data_dir"] = str(get_data_root())
            result["checks"]["data_dir_exists"] = get_data_root().exists()
            if not get_data_root().exists():
                result["status"] = "unhealthy"
            return result
        
        conn = _get_conn()
        try:
            conn.execute("SELECT 1")
            result["checks"]["connectivity"] = "ok"
            if _is_pg():
                tables = conn.execute(
                    "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = 'public'"
                ).fetchall()
                result["checks"]["table_count"] = len(tables)
            try:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM workflows").fetchone()
                result["checks"]["workflow_count"] = row["cnt"]
            except Exception:
                result["checks"]["workflow_count"] = "error"
            try:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM workflow_instances").fetchone()
                result["checks"]["sub_workflow_count"] = row["cnt"]
            except Exception:
                result["checks"]["sub_workflow_count"] = "error"
        except Exception as e:
            result["status"] = "unhealthy"
            result["checks"]["connectivity"] = f"error: {e}"
        finally:
            try:
                conn.close()
            except Exception:
                pass
        
        return result


    # ─────────────────────────────────────────────────────────────
    # Track D: 多租户文件路径桥接，封装 utils.storage_paths.path_for
    # 让调用方无需 import storage_paths；后续引入 quota / cache 也在此扩展。
    # ─────────────────────────────────────────────────────────────
    def path_for(
        self,
        kind: str,
        tenant_id: Optional[str],
        *parts: str,
        group_id: Optional[str] = None,
    ) -> Path:
        """租户 / 可选用户组作用域文件路径。与 utils.storage_paths.path_for 等价。"""
        from utils.storage_paths import path_for as _path_for  # 延迟导入避免循环
        return _path_for(kind, tenant_id, *parts, group_id=group_id)

    def ensure_path_for(
        self,
        kind: str,
        tenant_id: Optional[str],
        *parts: str,
        group_id: Optional[str] = None,
    ) -> Path:
        """租户作用域文件路径（自动 mkdir）。"""
        from utils.storage_paths import ensure_path_for as _ensure
        return _ensure(kind, tenant_id, *parts, group_id=group_id)


# 全局单例
storage = StorageBridge()
