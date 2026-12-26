"""
统一存储域清单解析与路径映射。

修改前置条件:
- 新增或调整域前先同步 config/storage_domain_inventory.json 的 target_relative 与 wave。

修改约束:
- 域解析只处理文件面路径，不在这里处理 DATABASE_URL。
- inventory 中的 target_relative 必须保持稳定，可用于本地默认根与 NAS 根对照。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from utils.storage_io import compute_storage_file_count, compute_storage_size, sha256_file
from utils.storage_paths import get_workflow_executions_root
from utils.storage_roots import (
    PROJECT_ROOT,
    get_agent_inbox_root,
    get_api_gateway_config_file,
    get_artifacts_root,
    get_auth_data_root,
    get_cluster_presets_root,
    get_data_root,
    get_governance_data_root,
    get_king_evolution_root,
    get_log_root,
    get_review_data_root,
    get_review_runtime_root,
    get_review_events_root,
    get_runtime_health_root,
    get_storage_contract_snapshot,
    get_tasks_data_root,
    get_video_tasks_root,
    resolve_storage_path,
)


INVENTORY_FILE = PROJECT_ROOT / "config" / "storage_domain_inventory.json"


def load_storage_inventory() -> Dict[str, Any]:
    return json.loads(INVENTORY_FILE.read_text(encoding="utf-8"))


def resolve_storage_domain_path(domain: Dict[str, Any]) -> Path:
    resolver = domain["resolver"]
    if resolver == "workflow_executions_root":
        return get_workflow_executions_root()
    if resolver == "auth_data_root":
        return get_auth_data_root()
    if resolver == "review_data_root":
        return get_review_data_root()
    if resolver == "api_gateway_config_file":
        return get_api_gateway_config_file()
    if resolver == "runtime_health_root":
        return get_runtime_health_root()
    if resolver == "tasks_data_root":
        return get_tasks_data_root()
    if resolver == "video_tasks_root":
        return get_video_tasks_root()
    if resolver == "artifacts_root":
        return get_artifacts_root()
    if resolver == "cluster_presets_root":
        return get_cluster_presets_root()
    if resolver == "agent_inbox_root":
        return get_agent_inbox_root()
    if resolver == "governance_data_root":
        return get_governance_data_root()
    if resolver == "king_evolution_root":
        return get_king_evolution_root()
    if resolver == "review_runtime_root":
        return get_review_runtime_root()
    if resolver == "review_events_root":
        return get_review_events_root()
    if resolver == "log_root":
        return get_log_root()
    if resolver == "data_relative":
        return get_data_root() / str(domain["relative_path"])
    if resolver == "storage_relative":
        return resolve_storage_path(None, default_relative=str(domain["relative_path"]))
    raise ValueError(f"unsupported resolver: {resolver}")


def resolve_storage_domain_local_default_path(domain: Dict[str, Any]) -> Path:
    return (PROJECT_ROOT / str(domain["target_relative"])).resolve()


def resolve_storage_domain_nas_path(domain: Dict[str, Any], nas_root: Path) -> Path:
    return (nas_root / str(domain["target_relative"])).resolve()


def sample_direct_children(path: Path, *, limit: int = 15) -> List[str]:
    if not path.exists() or not path.is_dir():
        return []
    children = []
    for child in sorted(path.iterdir(), key=lambda item: item.name):
        children.append(child.name)
        if len(children) >= limit:
            break
    return children


def build_storage_path_brief(path: Path, *, with_size: bool = False, with_hash: bool = False) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "path_type": "file" if path.is_file() else "dir",
    }
    if not path.exists():
        return entry
    stat = path.stat()
    entry["mtime"] = stat.st_mtime
    if path.is_file():
        entry["size_bytes"] = stat.st_size
        if with_hash:
            entry["sha256"] = sha256_file(path)
        return entry
    entry["sample_children"] = sample_direct_children(path)
    if with_size:
        entry["size_bytes"] = compute_storage_size(path)
        entry["file_count"] = compute_storage_file_count(path)
    return entry


def build_storage_inventory_report(*, with_size: bool) -> Dict[str, Any]:
    inventory = load_storage_inventory()
    domains_report = []
    for domain in inventory.get("domains", []):
        source_path = resolve_storage_domain_path(domain)
        entry: Dict[str, Any] = dict(domain)
        entry["source_path"] = str(source_path)
        entry.update(build_storage_path_brief(source_path, with_size=with_size, with_hash=source_path.is_file()))
        domains_report.append(entry)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "inventory_source": str(INVENTORY_FILE),
        "storage_contract": get_storage_contract_snapshot(),
        "domains": domains_report,
    }
