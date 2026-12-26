# D-FORMAT:v1
"""
门面 importlib 转发 → 实现体 映射（自描述 / 知识图谱边）

扫描 api/*.py、services/*.py 中 `_impl = importlib.import_module("...")` 模式，
产出 (facade_path, impl_path) 对，供：
- build_knowledge_graph 追加 relation=facade_delegates_to
- sync_facade_delegation_edges 写入 capability_manifest.connectivity_graph.edges

修改约束:
- 仅识别 api.* / services.* 且目标文件存在的委托
- code_id 规则须与 build_all_indexes.build_knowledge_graph 一致
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

_RE_IMPL_LINE = re.compile(
    r"^\s*_impl\s*=\s*importlib\.import_module\s*\(\s*[\"']([^\"']+)[\"']\s*\)\s*(?:#.*)?$",
    re.MULTILINE,
)


def filepath_to_code_id(filepath: str) -> str:
    """与 build_knowledge_graph 中 code 节点 id 生成一致。"""
    return "code_" + filepath.replace("/", "_").replace(".", "_")


def impl_module_to_filepath(impl_mod: str) -> str:
    """如 api.foo_impl._bar_body -> api/foo_impl/_bar_body.py"""
    parts = impl_mod.split(".")
    if len(parts) < 2:
        return ""
    return "/".join(parts[:-1]) + "/" + parts[-1] + ".py"


def list_facade_impl_pairs(project_root: Optional[Path] = None) -> List[Tuple[str, str]]:
    """
    返回 [(facade_rel_path, impl_rel_path), ...]，已排序去重。
    """
    root = project_root or PROJECT_ROOT
    pairs: List[Tuple[str, str]] = []
    for sub in ("api", "services"):
        d = root / sub
        if not d.is_dir():
            continue
        for py in sorted(d.glob("*.py")):
            if "_impl" in py.name:
                continue
            try:
                text = py.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            m = _RE_IMPL_LINE.search(text)
            if not m:
                continue
            imp = m.group(1).strip()
            if not (imp.startswith("api.") or imp.startswith("services.")):
                continue
            impl_fp = impl_module_to_filepath(imp)
            if not impl_fp:
                continue
            fac_fp = str(py.relative_to(root)).replace("\\", "/")
            impl_abs = root / impl_fp.replace("/", os.sep)
            if not impl_abs.exists():
                continue
            pairs.append((fac_fp, impl_fp.replace("\\", "/")))
    return sorted(set(pairs))


def append_facade_edges_to_kg(
    filepath_to_code_id: Dict[str, str],
    edges: List[Dict[str, str]],
    *,
    project_root: Optional[Path] = None,
) -> int:
    """
    向 edges 追加 facade_delegates_to（不去重；调用方在 build 里统一去重）。
    仅当 facade 与 impl 均在 code_index 中存在时追加。
    """
    root = project_root or PROJECT_ROOT
    added = 0
    for fac_fp, impl_fp in list_facade_impl_pairs(root):
        src = filepath_to_code_id.get(fac_fp)
        tgt = filepath_to_code_id.get(impl_fp)
        if not src or not tgt:
            continue
        edges.append({"source": src, "target": tgt, "relation": "facade_delegates_to"})
        added += 1
    return added


def build_manifest_edge_records(pairs: Iterable[Tuple[str, str]]) -> List[Dict[str, Any]]:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out: List[Dict[str, Any]] = []
    for fac, impl in pairs:
        out.append(
            {
                "from": fac,
                "to": impl,
                "type": "facade_delegates_to",
                "verified": True,
                "last_check": ts,
                "status": "connected",
            }
        )
    return out


def merge_facade_edges_into_manifest(
    manifest: Dict[str, Any], *, project_root: Optional[Path] = None
) -> Tuple[int, List[Dict[str, Any]]]:
    """
    原地更新 manifest：移除旧 facade_delegates_to，写入当前扫描结果。
    返回 (新增边条数, 新边列表)
    """
    root = project_root or PROJECT_ROOT
    pairs = list_facade_impl_pairs(root)
    new_edges = build_manifest_edge_records(pairs)
    cg = manifest.setdefault("connectivity_graph", {})
    edges = cg.setdefault("edges", [])
    edges[:] = [e for e in edges if e.get("type") != "facade_delegates_to"]
    edges.extend(new_edges)
    manifest["last_scan"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return len(new_edges), new_edges


def load_json(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def filepath_to_code_id_from_kg_nodes(nodes: List[Dict[str, Any]]) -> Dict[str, str]:
    """从 KG 节点 meta.path 反查 filepath -> code_id。"""
    out: Dict[str, str] = {}
    for n in nodes:
        if n.get("type") != "code_unit":
            continue
        meta = n.get("meta") or {}
        p = meta.get("path")
        if isinstance(p, str) and p:
            out[p.replace("\\", "/")] = n["id"]
    return out


def merge_facade_into_knowledge_graph_doc(
    doc: Dict[str, Any],
    *,
    project_root: Optional[Path] = None,
) -> Tuple[int, int]:
    """
    向已加载的 KG 追加 facade_delegates_to 并对全边去重 (source, target, relation|type)。
    返回 (尝试追加条数, 去重后边总数)。
    """
    root = project_root or PROJECT_ROOT
    nodes = doc.get("nodes") or []
    edges = list(doc.get("edges") or [])
    fmap = filepath_to_code_id_from_kg_nodes(nodes)
    n_try = append_facade_edges_to_kg(fmap, edges, project_root=root)
    seen: Set[Tuple[str, str, str]] = set()
    unique: List[Dict[str, str]] = []
    for e in edges:
        rel = e.get("relation") or e.get("type", "")
        key = (e.get("source", ""), e.get("target", ""), rel)
        if key in seen:
            continue
        seen.add(key)
        unique.append(e)
    doc["edges"] = unique
    return n_try, len(unique)
