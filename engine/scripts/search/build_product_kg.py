#!/usr/bin/env python3
"""产品知识图谱构建（自包含、stdlib-only）：仓/模块/文档/代码单元/本地记忆 → 产品 KG。

产出（与既有 Wenpu 查询层布局对齐，供 engine/kg_wenpu.py、kg_query.py、core /api/siqqis/kg/* 消费）：
  <data>/knowledge_graph.json      全量图（schema siqqis.knowledge_graph.v1）
  <data>/kg_lite.json              lite 层（schema kg_lite.v1，默认查询数据源）
  <data>/kg_skeleton.json          骨架层（schema kg_skeleton.v1，≤72 节点：仓/模块/关键文档/入口代码）
  <data>/doc_index.json            文档标题索引（doc_id/title/path/module/type/status）
  <data>/kg_slices/_index.json + {module}.json  模块分片（nodes/edges/symbol_nodes/symbol_edges）
  <data>/knowledge_graph/manifest.json          构建清单（计数/sha256/built_at/来源）

边界：只读本地文件与本地记忆库（engine/data/agent_memory/memories.db，若存在）；不访问网络；不改业务数据。
用法：
  python engine/scripts/search/build_product_kg.py --json
  python engine/scripts/search/build_product_kg.py --root <repo> --out <data_dir> --no-memory --json
  python engine/scripts/search/build_product_kg.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = ENGINE.parent
DEFAULT_OUT = ENGINE / "data"
SKELETON_MAX_NODES = 72
MEMORY_NODE_LIMIT = 300
DOC_CODE_EDGE_LIMIT = 400
MAX_DOC_BYTES = 512 * 1024

ROOT_DOCS = ("README.md", "install.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md")
SELECTED_CODE = (
    "engine/kg_wenpu.py",
    "engine/scripts/ops/siqqis_core_supervisor.py",
    "engine/scripts/governance/product_invariants_probe.py",
    "engine/scripts/governance/repo_link.py",
    "engine/scripts/governance/repo_pulse.py",
    "engine/scripts/governance/siqqis_core_store_sentinel.py",
    "engine/scripts/governance/governance_health_check.py",
    "engine/scripts/governance/migrate_core_table_names.py",
    "engine/scripts/agent/memory_cli.py",
    "engine/scripts/search/build_product_kg.py",
    "engine/scripts/search/kg_confidence.py",
    "engine/scripts/search/kg_query.py",
    "engine/scripts/search/kg_preflight.py",
    "engine/scripts/search/knowledge_graph_query.py",
)
SKELETON_KEY_DOCS = (
    "README.md", "install.md", "CHANGELOG.md",
    "docs/design/SINGLE_RELEASE_PACKAGE.md", "docs/design/CORE_RUNTIME.md",
    "docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md", "docs/ui/EMBODIMENT_MEMORY_CONTRACT.md",
    "docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md", "docs/ui/MODEL_CONFIG_CONTRACT.md",
    "docs/BRAND_NEUTRALITY_CONTRACT.md",
)
SKELETON_KEY_CODE = (
    "apps/pet/main.js",
    "apps/pet/embodiment/core_lifecycle.js",
    "apps/pet/embodiment/embodiment_bridge.js",
    "engine/siqqis_core/src/siqqis_core/api/serve.py",
    "engine/siqqis_core/src/siqqis_core/api/siqqis_core_router.py",
    "engine/siqqis_core/src/siqqis_core/services/siqqis/core_scheduler.py",
    "engine/siqqis_core/src/siqqis_core/services/siqqis/projects_body.py",
    "engine/siqqis_core/src/siqqis_core/services/siqqis/memory_body.py",
    "engine/siqqis_core/src/siqqis_core/services/siqqis/kg_body.py",
    "engine/scripts/ops/siqqis_core_supervisor.py",
    "engine/database/bridges/memory_bridge.py",
    "engine/scripts/search/build_product_kg.py",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _posix(p: Path | str) -> str:
    return str(p).replace("\\", "/")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def doc_module(rel: str) -> str:
    if rel.startswith("docs/design/"):
        return "docs-design"
    if rel.startswith("docs/ui/"):
        return "docs-ui"
    if rel.startswith("docs/ai/"):
        return "docs-ai"
    return "docs-other"


def code_module(rel: str) -> str:
    if rel.startswith("engine/siqqis_core/"):
        return "core"
    if rel.startswith("engine/database/"):
        return "core-database"
    if rel.startswith("engine/scripts/") or rel == "engine/kg_wenpu.py":
        return "core-scripts"
    if rel.startswith("apps/pet/"):
        return "pet"
    if rel.startswith("tests/"):
        return "tests"
    if rel.startswith("scripts/"):
        return "ops-scripts"
    return "misc"


def _collect_docs(root: Path) -> List[Path]:
    out = set()
    for name in ROOT_DOCS:
        p = root / name
        if p.is_file():
            out.add(p)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for p in docs_dir.rglob("*.md"):
            if any(part.startswith(".") for part in p.relative_to(root).parts):
                continue
            out.add(p)
    return sorted(out, key=lambda p: _posix(p.relative_to(root)))


def _collect_code(root: Path) -> List[Path]:
    out = set()
    globs = (
        "engine/siqqis_core/src/siqqis_core/**/*.py",
        "engine/database/**/*.py",
        "tests/*.py",
        "scripts/*.py",
    )
    for pattern in globs:
        for p in root.glob(pattern):
            if "__pycache__" in p.parts:
                continue
            if p.is_file():
                out.add(p)
    pet_dir = root / "apps" / "pet"
    if pet_dir.is_dir():
        for p in pet_dir.rglob("*.js"):
            parts = p.relative_to(root).parts
            if any(x in parts for x in ("vendor", "node_modules", "petpacks", "dist", "tmp")):
                continue
            if p.is_file():
                out.add(p)
    for rel in SELECTED_CODE:
        p = root / rel
        if p.is_file():
            out.add(p)
    return sorted(out, key=lambda p: _posix(p.relative_to(root)))


def _read_text(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_DOC_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _doc_title(text: str, fallback: str) -> str:
    for line in text.splitlines()[:30]:
        m = re.match(r"^#\s+(.+?)\s*$", line)
        if m:
            return m.group(1)[:120]
    return fallback


def _doc_status(text: str) -> str:
    m = re.search(r"^status:\s*(.+)$", text[:2000], re.MULTILINE)
    if m:
        return m.group(1).strip().strip('"').strip("'")[:40]
    return "active"


def _load_registry(root: Path) -> Tuple[Optional[Dict[str, Any]], str]:
    p = root / "engine" / "config" / "repo_registry.json"
    if not p.is_file():
        return None, "registry_missing"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data, ""
    except (OSError, ValueError):
        pass
    return None, "registry_invalid"


def _resolve_py_import(dotted: str, root: Path, rel_set: set) -> Optional[str]:
    d = dotted.strip().strip(".")
    if not d:
        return None
    base = d.replace(".", "/")
    for cand in (
        f"engine/{base}.py",
        f"engine/siqqis_core/src/{base}.py",
        f"engine/{base}/__init__.py",
        f"engine/siqqis_core/src/{base}/__init__.py",
    ):
        if cand in rel_set:
            return cand
    return None


_PY_FROM_RE = re.compile(r"^\s*from\s+([A-Za-z_][\w.]*)\s+import\s+([^\n#]+)")
_PY_IMPORT_RE = re.compile(r"^\s*import\s+([A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)*)")
_JS_REQ_RE = re.compile(r"require\(\s*[\"'](\.[^\"']+)[\"']\s*\)")


def _py_import_targets(text: str) -> List[str]:
    out: List[str] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0]
        m = _PY_FROM_RE.match(line)
        if m:
            mod, names = m.group(1), m.group(2)
            out.append(mod)
            for nm in names.replace("(", " ").replace(")", " ").split(","):
                nm = nm.strip().split(" as ")[0].strip()
                if nm and nm != "*" and re.match(r"^[A-Za-z_]\w*$", nm):
                    out.append(f"{mod}.{nm}")
            continue
        m2 = _PY_IMPORT_RE.match(line)
        if m2:
            for part in m2.group(1).split(","):
                p = part.strip().split(" as ")[0].strip()
                if p:
                    out.append(p)
    return out


def _js_import_targets(rel: str, text: str) -> List[str]:
    out: List[str] = []
    parent = Path(rel).parent
    for m in _JS_REQ_RE.finditer(text):
        spec = m.group(1)
        try:
            target = (parent / spec).as_posix()
        except Exception:
            continue
        parts: List[str] = []
        for seg in target.split("/"):
            if seg == "..":
                if parts:
                    parts.pop()
            elif seg and seg != ".":
                parts.append(seg)
        joined = "/".join(parts)
        if not joined.endswith(".js"):
            joined += ".js"
        out.append(joined)
    return out


def _load_memories(root: Path, memory_db: Optional[Path], limit: int = MEMORY_NODE_LIMIT) -> List[Dict[str, Any]]:
    db = memory_db if memory_db is not None else (root / "engine" / "data" / "agent_memory" / "memories.db")
    if not db.is_file():
        return []
    try:
        uri = f"file:{_posix(db)}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, title, scope, project_id, kind, updated_at FROM core_memories "
            "WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]
    except Exception:  # noqa: BLE001 — 记忆库缺失/坏不得阻断图谱构建
        return []


def build(
    root: Path = DEFAULT_ROOT,
    out_dir: Optional[Path] = None,
    *,
    include_memory: bool = True,
    memory_db: Optional[Path] = None,
) -> Dict[str, Any]:
    t0 = time.time()
    root = Path(root).resolve()
    data_dir = Path(out_dir).resolve() if out_dir is not None else (root / "engine" / "data")
    built_at = _now_iso()
    nodes: Dict[str, Dict[str, Any]] = {}
    rels: List[Tuple[str, str, str, str]] = []  # (src,tgt,relation,confidence)

    def add_node(nid: str, ntype: str, label: str, module: str, path: str, meta: Optional[Dict[str, Any]] = None) -> None:
        nodes[nid] = {
            "id": nid,
            "type": ntype,
            "label": label,
            "module": module,
            "path": path,
            "meta": {"path": path, "module": module, **(meta or {})},
        }

    def add_rel(src: str, tgt: str, relation: str, confidence: str = "extracted") -> None:
        if src and tgt and src != tgt:
            rels.append((src, tgt, relation, confidence))

    # ── 1) repos ──
    registry, reg_err = _load_registry(root)
    repos_cfg = [r for r in ((registry or {}).get("repos") or []) if isinstance(r, dict) and str(r.get("id") or "").strip()]
    mother_id = str(((registry or {}).get("authority") or {}).get("mother_repo_id") or "").strip()
    mother_cfg = next((r for r in repos_cfg if r.get("role") == "mother"), None)
    if not mother_id:
        mother_id = str((mother_cfg or {}).get("id") or "siqqis_core-mother")
    mother_node_id = f"repo:{mother_id}"
    add_node(
        mother_node_id, "repo", str((mother_cfg or {}).get("name") or "硅炁 siqqis"), "repos", _posix(root),
        {"role": "mother", "kind": "mother", "tier": "full", "lifecycle": "active", "repo_id": mother_id},
    )
    repo_node_ids = {mother_node_id}
    for r in repos_cfg:
        rid = str(r.get("id") or "").strip()
        if not rid or rid == mother_id or r.get("role") == "mother":
            continue
        nid = f"repo:{rid}"
        repo_node_ids.add(nid)
        add_node(
            nid, "repo", str(r.get("name") or rid), "repos", str(r.get("path") or ""),
            {"role": r.get("role") or "limb", "kind": r.get("kind"), "tier": r.get("tier"),
             "lifecycle": r.get("lifecycle"), "repo_id": rid},
        )

    # ── 2) docs ──
    doc_index: List[Dict[str, Any]] = []
    doc_texts: Dict[str, str] = {}
    doc_rel_to_id: Dict[str, str] = {}
    for fp in _collect_docs(root):
        rel = _posix(fp.relative_to(root))
        text = _read_text(fp)
        nid = f"doc:{rel}"
        mod = doc_module(rel)
        title = _doc_title(text, fp.stem)
        status = _doc_status(text)
        add_node(nid, "doc", title, mod, rel, {"doc_id": nid, "title": title, "status": status, "type": "doc"})
        doc_rel_to_id[rel] = nid
        doc_texts[nid] = text
        doc_index.append({"doc_id": nid, "title": title, "path": rel, "module": mod, "type": "doc", "status": status})

    # ── 3) code units ──
    code_files = _collect_code(root)
    code_rel_set = {_posix(p.relative_to(root)) for p in code_files}
    code_rel_to_id: Dict[str, str] = {}
    code_texts: Dict[str, str] = {}
    for fp in code_files:
        rel = _posix(fp.relative_to(root))
        text = _read_text(fp)
        nid = f"code:{rel}"
        mod = code_module(rel)
        add_node(nid, "code_unit", fp.name, mod, rel, {"path": rel, "language": "python" if rel.endswith(".py") else "javascript", "module": mod})
        code_rel_to_id[rel] = nid
        code_texts[nid] = text

    # ── 4) memories (optional) ──
    mem_rows = _load_memories(root, memory_db) if include_memory else []
    memory_node_ids: List[str] = []
    for m in mem_rows:
        mid = str(m.get("id") or "").strip()
        if not mid:
            continue
        nid = f"memory:{mid}"
        title = str(m.get("title") or "").strip() or "(记忆)"
        add_node(nid, "memory", title[:120], "memory", "", {
            "scope": m.get("scope"), "project_id": m.get("project_id") or "", "kind": m.get("kind") or "note",
            "updated_at": m.get("updated_at"),
        })
        memory_node_ids.append(nid)

    # ── 5) modules ──
    modules = sorted({n["module"] for n in nodes.values()})
    for mod in modules:
        add_node(f"module:{mod}", "module", mod, mod, "", {"type": "module"})
    for mod in modules:
        if mod not in ("repos", "memory"):
            add_rel(f"module:{mod}", mother_node_id, "belongs_to", "extracted")
        else:
            add_rel(f"module:{mod}", mother_node_id, "belongs_to", "extracted")

    # ── 6) structural edges ──
    for nid, n in nodes.items():
        if n["type"] in ("doc", "code_unit", "memory"):
            add_rel(nid, f"module:{n['module']}", "belongs_to", "extracted")
    for nid in memory_node_ids:
        pid = str((nodes[nid].get("meta") or {}).get("project_id") or "").strip()
        if pid and f"repo:{pid}" in nodes:
            add_rel(nid, f"repo:{pid}", "relates", "inferred")

    # doc -> doc references
    link_re = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
    for nid, text in doc_texts.items():
        src_rel = nid[4:]
        parent = Path(src_rel).parent
        for m in link_re.finditer(text):
            raw = m.group(1).split("#", 1)[0].strip()
            if not raw or raw.startswith(("http://", "https://", "mailto:")):
                continue
            if not raw.lower().endswith(".md"):
                continue
            raw = raw.lstrip("/")
            try:
                target_rel = (parent / raw).as_posix() if not m.group(1).startswith("/") else raw
            except Exception:
                continue
            parts: List[str] = []
            for seg in target_rel.split("/"):
                if seg == "..":
                    if parts:
                        parts.pop()
                elif seg and seg != ".":
                    parts.append(seg)
            norm = "/".join(parts)
            tid = doc_rel_to_id.get(norm)
            if tid:
                add_rel(nid, tid, "references_doc", "extracted")

    # code -> code imports
    for rel, nid in code_rel_to_id.items():
        text = code_texts.get(nid) or ""
        if rel.endswith(".py"):
            for dotted in _py_import_targets(text):
                tgt_rel = _resolve_py_import(dotted, root, code_rel_set)
                if tgt_rel and tgt_rel in code_rel_to_id:
                    add_rel(nid, code_rel_to_id[tgt_rel], "imports", "extracted")
        elif rel.endswith(".js"):
            for tgt_rel in _js_import_targets(rel, text):
                if tgt_rel in code_rel_to_id:
                    add_rel(nid, code_rel_to_id[tgt_rel], "imports", "extracted")

    # doc -> code mentions (bounded, inferred)
    code_by_base = [(rel, nid) for rel, nid in code_rel_to_id.items() if len(Path(rel).name) >= 8]
    doc_code_edges = 0
    for doc_id, text in doc_texts.items():
        if not text or doc_code_edges >= DOC_CODE_EDGE_LIMIT:
            break
        if doc_id[4:].startswith(("docs/design/", "docs/ui/", "docs/ai/")) or doc_id[4:] in ("README.md", "install.md"):
            for rel, code_id in code_by_base:
                base = Path(rel).name
                if base in text:
                    add_rel(doc_id, code_id, "documents", "inferred")
                    doc_code_edges += 1
                    if doc_code_edges >= DOC_CODE_EDGE_LIMIT:
                        break

    # ── 7) finalize edges (dedupe, filtered) ──
    edge_map: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for src, tgt, relation, conf in rels:
        if src not in nodes or tgt not in nodes or src == tgt:
            continue
        key = (src, tgt, relation)
        if key not in edge_map:
            edge_map[key] = {"source": src, "target": tgt, "relation": relation, "confidence_level": conf, "weight": 1}
    edges = [edge_map[k] for k in sorted(edge_map.keys())]
    node_list = [nodes[k] for k in sorted(nodes.keys())]

    by_type: Dict[str, int] = {}
    for n in node_list:
        by_type[n["type"]] = by_type.get(n["type"], 0) + 1
    by_relation: Dict[str, int] = {}
    for e in edges:
        by_relation[e["relation"]] = by_relation.get(e["relation"], 0) + 1
    stats = {
        "total_nodes": len(node_list),
        "total_edges": len(edges),
        "by_type": dict(sorted(by_type.items())),
        "by_relation": dict(sorted(by_relation.items())),
    }
    counts = {
        "nodes": len(node_list),
        "edges": len(edges),
        "docs": by_type.get("doc", 0),
        "code_units": by_type.get("code_unit", 0),
        "modules": by_type.get("module", 0),
        "repos": by_type.get("repo", 0),
        "memories": by_type.get("memory", 0),
    }
    module_index = []
    for mod in modules:
        mn = sum(1 for n in node_list if n["module"] == mod)
        module_index.append({"id": mod, "label": mod, "node_count": mn})

    # ── 8) skeleton (<= SKELETON_MAX_NODES) ──
    skel_ids: List[str] = []
    for nid in sorted(repo_node_ids):
        skel_ids.append(nid)
    for mod in modules:
        skel_ids.append(f"module:{mod}")
    doc_order = []
    for rel in SKELETON_KEY_DOCS:
        if rel in doc_rel_to_id and doc_rel_to_id[rel] not in skel_ids:
            doc_order.append(doc_rel_to_id[rel])
    for rel, nid in sorted(doc_rel_to_id.items()):
        if nid not in doc_order and nid not in skel_ids:
            doc_order.append(nid)
    for nid in doc_order:
        if len(skel_ids) >= SKELETON_MAX_NODES:
            break
        if nid not in skel_ids:
            skel_ids.append(nid)
    for rel in SKELETON_KEY_CODE:
        if len(skel_ids) >= SKELETON_MAX_NODES:
            break
        nid = code_rel_to_id.get(rel)
        if nid and nid not in skel_ids:
            skel_ids.append(nid)
    skel_set = set(skel_ids)
    skel_nodes = [nodes[nid] for nid in skel_ids if nid in nodes]
    skel_edges = [e for e in edges if e["source"] in skel_set and e["target"] in skel_set]

    # ── 9) slices per module ──
    slice_index: Dict[str, Any] = {}
    slices: Dict[str, Dict[str, Any]] = {}
    for mod in modules:
        m_nodes = [n for n in node_list if n["module"] == mod]
        m_ids = {n["id"] for n in m_nodes}
        m_edges = [e for e in edges if e["source"] in m_ids or e["target"] in m_ids]
        fname = f"{mod}.json"
        slices[fname] = {
            "schema": "siqqis.kg_slice.v1",
            "module": mod,
            "nodes": m_nodes,
            "edges": m_edges,
            "symbol_nodes": [],
            "symbol_edges": [],
        }
        doc_count = sum(1 for n in m_nodes if n["type"] == "doc")
        slice_index[mod] = {
            "file": fname,
            "node_count": len(m_nodes),
            "edge_count": len(m_edges),
            "doc_count": doc_count,
            "doc_nodes": doc_count,
            "symbol_count": 0,
        }

    full_doc = {"schema": "siqqis.knowledge_graph.v1", "built_at": built_at, "nodes": node_list, "edges": edges, "stats": stats}
    lite_doc = {
        "schema": "kg_lite.v1",
        "built_at": built_at,
        "nodes": node_list,
        "edges": edges,
        "module_index": module_index,
        "stats": stats,
        "governance_coverage": {"modules": len(modules), "docs": counts["docs"], "repos": counts["repos"]},
    }
    skel_doc = {
        "schema": "kg_skeleton.v1",
        "built_at": built_at,
        "nodes": skel_nodes,
        "edges": skel_edges,
        "module_index": module_index,
        "stats": {"total_nodes": len(skel_nodes), "total_edges": len(skel_edges), "source_nodes": len(node_list), "source_edges": len(edges)},
    }

    files: Dict[str, str] = {}
    _write_json(data_dir / "knowledge_graph.json", full_doc); files["knowledge_graph.json"] = _sha256(data_dir / "knowledge_graph.json")
    _write_json(data_dir / "kg_lite.json", lite_doc); files["kg_lite.json"] = _sha256(data_dir / "kg_lite.json")
    _write_json(data_dir / "kg_skeleton.json", skel_doc); files["kg_skeleton.json"] = _sha256(data_dir / "kg_skeleton.json")
    _write_json(data_dir / "doc_index.json", doc_index); files["doc_index.json"] = _sha256(data_dir / "doc_index.json")
    slices_dir = data_dir / "kg_slices"
    _write_json(slices_dir / "_index.json", slice_index); files["kg_slices/_index.json"] = _sha256(slices_dir / "_index.json")
    for fname, doc in slices.items():
        _write_json(slices_dir / fname, doc)

    manifest = {
        "schema": "siqqis.product_kg.manifest.v1",
        "built_at": built_at,
        "root": _posix(root),
        "out_dir": _posix(data_dir),
        "counts": counts,
        "skeleton_nodes": len(skel_nodes),
        "stats": stats,
        "files": files,
        "sources": {
            "repo_registry": "engine/config/repo_registry.json" if registry is not None else (reg_err or "registry_missing"),
            "docs": counts["docs"],
            "code_units": counts["code_units"],
            "memory_db": _posix(memory_db or (root / "engine" / "data" / "agent_memory" / "memories.db")) if include_memory else None,
            "memories_indexed": counts["memories"],
        },
        "duration_ms": int((time.time() - t0) * 1000),
    }
    _write_json(data_dir / "knowledge_graph" / "manifest.json", manifest)
    return {"ok": True, "built_at": built_at, "root": _posix(root), "out_dir": _posix(data_dir), "counts": counts,
            "skeleton_nodes": len(skel_nodes), "stats": stats, "duration_ms": manifest["duration_ms"]}


def check(root: Path = DEFAULT_ROOT, out_dir: Optional[Path] = None) -> Dict[str, Any]:
    root = Path(root).resolve()
    data_dir = Path(out_dir).resolve() if out_dir is not None else (root / "engine" / "data")
    manifest_path = data_dir / "knowledge_graph" / "manifest.json"
    problems: List[str] = []
    if not manifest_path.is_file():
        return {"ok": False, "problems": ["manifest_missing"], "out_dir": _posix(data_dir)}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "problems": [f"manifest_invalid:{type(exc).__name__}"], "out_dir": _posix(data_dir)}
    for rel, digest in (manifest.get("files") or {}).items():
        fp = data_dir / rel
        if not fp.is_file():
            problems.append(f"missing:{rel}")
        elif _sha256(fp) != digest:
            problems.append(f"digest_mismatch:{rel}")
    for rel in ("knowledge_graph.json", "kg_lite.json", "kg_skeleton.json", "doc_index.json", "kg_slices/_index.json"):
        fp = data_dir / rel
        if not fp.is_file():
            problems.append(f"missing:{rel}")
            continue
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            problems.append(f"invalid_json:{rel}")
            continue
        if rel == "kg_skeleton.json" and len(doc.get("nodes") or []) > SKELETON_MAX_NODES:
            problems.append(f"skeleton_too_large:{len(doc.get('nodes') or [])}")
    return {"ok": not problems, "problems": problems, "out_dir": _posix(data_dir), "built_at": manifest.get("built_at"), "counts": manifest.get("counts")}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="构建产品知识图谱（docs/repos/code/memory）")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--out", default=None)
    ap.add_argument("--memory-db", default=None)
    ap.add_argument("--no-memory", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root)
    out = Path(args.out) if args.out else None
    if args.check:
        res = check(root, out)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else f"[kg] check {'PASS' if res['ok'] else 'FAIL'} problems={res.get('problems')}")
        return 0 if res["ok"] else 1
    res = build(root, out, include_memory=not args.no_memory, memory_db=Path(args.memory_db) if args.memory_db else None)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        c = res["counts"]
        print(f"[kg] built nodes={c['nodes']} edges={c['edges']} docs={c['docs']} code={c['code_units']} modules={c['modules']} repos={c['repos']} memories={c['memories']} skeleton={res['skeleton_nodes']} ({res['duration_ms']}ms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
