"""产品知识图谱视图（core 路由）：/api/siqqis/kg/{summary,search,node,rebuild}。

读 `engine/data/knowledge_graph.json`（build_product_kg.py 产出）；不在此现建图（rebuild 显式触发子进程）。
缺图/坏图 → available=false + reason，不造零；搜索命中按标签/路径/id 评分，空查询返回结构化概览条目。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

ENGINE = Path(__file__).resolve().parents[5]
DATA_DIR = ENGINE / "data"
GRAPH = DATA_DIR / "knowledge_graph.json"
MANIFEST = DATA_DIR / "knowledge_graph" / "manifest.json"
BUILD_SCRIPT = ENGINE / "scripts" / "search" / "build_product_kg.py"
SCHEMA_SUMMARY = "siqqis.kg_summary.v1"
SCHEMA_SEARCH = "siqqis.kg_search.v1"
SCHEMA_NODE = "siqqis.kg_node.v1"
SCHEMA_REBUILD = "siqqis.kg_rebuild.v1"
BUILD_TIMEOUT_S = 120
TYPE_ORDER = {"repo": 0, "module": 1, "doc": 2, "code_unit": 3, "memory": 4}

_cache: Dict[str, Any] = {"key": None, "graph": None}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def clear_cache() -> None:
    _cache["key"] = None
    _cache["graph"] = None


def _load_graph(graph_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    path = Path(graph_path) if graph_path is not None else GRAPH
    if not path.is_file():
        return None
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return None
    if graph_path is None and _cache["key"] == key and isinstance(_cache["graph"], dict):
        return _cache["graph"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        return None
    if graph_path is None:
        _cache["key"] = key
        _cache["graph"] = data
    return data


def graph_info(graph_path: Optional[Path] = None) -> Dict[str, Any]:
    data = _load_graph(graph_path)
    if data is None:
        return {"available": False, "reason": "graph_missing", "built_at": None, "node_count": None,
                "edge_count": None, "by_type": None, "by_relation": None}
    stats = data.get("stats") if isinstance(data.get("stats"), dict) else {}
    nodes = data.get("nodes") or []
    edges = data.get("edges") or []
    by_type = stats.get("by_type")
    if not isinstance(by_type, dict):
        by_type = {}
        for n in nodes:
            if isinstance(n, dict):
                t = str(n.get("type") or "unknown")
                by_type[t] = by_type.get(t, 0) + 1
    by_relation = stats.get("by_relation")
    if not isinstance(by_relation, dict):
        by_relation = {}
        for e in edges:
            if isinstance(e, dict):
                r = str(e.get("relation") or "unknown")
                by_relation[r] = by_relation.get(r, 0) + 1
    return {
        "available": True,
        "reason": None,
        "built_at": data.get("built_at"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "by_type": by_type,
        "by_relation": by_relation,
    }


def _query_tokens(q: str) -> List[str]:
    text = str(q or "").strip()
    if not text:
        return []
    out, seen = [], set()
    for m in re.findall(r"[A-Za-z0-9_./-]{2,}", text):
        t = m.lower()
        if t not in seen:
            seen.add(t); out.append(t)
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        cand = [run] if len(run) <= 4 else [run[i:i + 2] for i in range(len(run) - 1)]
        for t in cand:
            if t not in seen:
                seen.add(t); out.append(t)
    return out[:16]


def summary_view(graph_path: Optional[Path] = None, manifest_path: Optional[Path] = None) -> Dict[str, Any]:
    info = graph_info(graph_path)
    if not info.get("available"):
        return {"ok": True, "schema": SCHEMA_SUMMARY, "generated_at": _now_iso(), **info, "top_modules": [], "doc_index_count": None}
    data = _load_graph(graph_path) or {}
    nodes = [n for n in (data.get("nodes") or []) if isinstance(n, dict)]
    mod_counts: Dict[str, int] = {}
    for n in nodes:
        mod = str(n.get("module") or "")
        if mod:
            mod_counts[mod] = mod_counts.get(mod, 0) + 1
    top_modules = [{"id": m, "node_count": c} for m, c in sorted(mod_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:12]]
    mpath = Path(manifest_path) if manifest_path is not None else MANIFEST
    m_built = None
    try:
        if mpath.is_file():
            m_built = json.loads(mpath.read_text(encoding="utf-8")).get("built_at")
    except (OSError, ValueError):
        m_built = None
    doc_index_count = None
    dpath = (Path(graph_path).parent if graph_path is not None else DATA_DIR) / "doc_index.json"
    try:
        if dpath.is_file():
            doc_index_count = len(json.loads(dpath.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        doc_index_count = None
    return {
        "ok": True,
        "schema": SCHEMA_SUMMARY,
        "generated_at": _now_iso(),
        **info,
        "manifest_built_at": m_built,
        "doc_index_count": doc_index_count,
        "top_modules": top_modules,
        "counts": {
            "nodes": len(nodes),
            "edges": len(data.get("edges") or []),
            "docs": (info.get("by_type") or {}).get("doc", 0),
            "code_units": (info.get("by_type") or {}).get("code_unit", 0),
            "modules": (info.get("by_type") or {}).get("module", 0),
            "repos": (info.get("by_type") or {}).get("repo", 0),
            "memories": (info.get("by_type") or {}).get("memory", 0),
        },
    }


def search_view(q: str = "", *, node_type: Optional[str] = None, limit: int = 20, graph_path: Optional[Path] = None) -> Dict[str, Any]:
    try:
        lim = max(1, min(int(limit or 20), 100))
    except (TypeError, ValueError):
        lim = 20
    info = graph_info(graph_path)
    base = {"ok": True, "schema": SCHEMA_SEARCH, "generated_at": _now_iso(), "graph": info,
            "query": {"q": q, "type": node_type, "limit": lim}, "items": [], "count": 0, "total_matched": 0}
    data = _load_graph(graph_path)
    if data is None:
        base["reason"] = "graph_missing"
        return base
    nodes = [n for n in (data.get("nodes") or []) if isinstance(n, dict)]
    nt = str(node_type or "").strip().lower()
    if nt:
        nodes = [n for n in nodes if str(n.get("type") or "").lower() == nt]
    tokens = _query_tokens(q)
    qlow = str(q or "").strip().lower()
    scored: List[tuple] = []
    if not tokens and not qlow:
        for n in nodes:
            scored.append(((0, TYPE_ORDER.get(str(n.get("type")), 9), str(n.get("label") or ""), str(n.get("id") or "")), n, 0))
    else:
        for n in nodes:
            nid = str(n.get("id") or "")
            label = str(n.get("label") or "")
            path = str(n.get("path") or (n.get("meta") or {}).get("path") or "")
            hay_id, hay_label, hay_path = nid.lower(), label.lower(), path.lower()
            score = 0
            if qlow:
                if qlow == hay_label or qlow == hay_id:
                    score += 120
                elif hay_label.startswith(qlow):
                    score += 80
                elif qlow in hay_label:
                    score += 55
                elif qlow in hay_path or qlow in hay_id:
                    score += 40
            for tok in tokens:
                if tok in hay_label:
                    score += 25
                if tok in hay_path:
                    score += 18
                if tok in hay_id:
                    score += 15
            if score > 0:
                scored.append(((-score, TYPE_ORDER.get(str(n.get("type")), 9), label.lower(), nid), n, score))
    scored.sort(key=lambda x: x[0])
    total_matched = len(scored)
    items = []
    for _, n, score in scored[:lim]:
        path = str(n.get("path") or (n.get("meta") or {}).get("path") or "")
        items.append({
            "id": str(n.get("id") or ""),
            "type": str(n.get("type") or ""),
            "label": str(n.get("label") or ""),
            "module": str(n.get("module") or ""),
            "path": path,
            "score": score,
        })
    base.update({"items": items, "count": len(items), "total_matched": total_matched})
    return base


def node_detail(node_id: str, *, graph_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    data = _load_graph(graph_path)
    if data is None or not str(node_id or "").strip():
        return None
    nodes = {str(n.get("id")): n for n in (data.get("nodes") or []) if isinstance(n, dict) and n.get("id")}
    node = nodes.get(str(node_id))
    if node is None:
        return None
    edges = [e for e in (data.get("edges") or []) if isinstance(e, dict)]

    def _brief(nid: str) -> Dict[str, Any]:
        n = nodes.get(nid) or {}
        return {"id": nid, "type": n.get("type"), "label": n.get("label"), "module": n.get("module"),
                "path": n.get("path") or (n.get("meta") or {}).get("path") or ""}

    out_edges = [{"relation": e.get("relation"), "confidence_level": e.get("confidence_level"), "neighbor": _brief(str(e.get("target") or ""))}
                 for e in edges if e.get("source") == node_id]
    in_edges = [{"relation": e.get("relation"), "confidence_level": e.get("confidence_level"), "neighbor": _brief(str(e.get("source") or ""))}
                for e in edges if e.get("target") == node_id]
    return {
        "ok": True,
        "schema": SCHEMA_NODE,
        "generated_at": _now_iso(),
        "node": node,
        "out_edges": out_edges[:100],
        "in_edges": in_edges[:100],
        "counts": {"out": len(out_edges), "in": len(in_edges)},
    }


def _parse_build_summary(stdout: str) -> Optional[Dict[str, Any]]:
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except ValueError:
        pass
    try:
        data = json.loads(text.splitlines()[-1])
        return data if isinstance(data, dict) else None
    except (ValueError, IndexError):
        return None


def run_build_now(*, root: Optional[Path] = None, timeout_s: int = BUILD_TIMEOUT_S) -> Dict[str, Any]:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = [sys.executable, str(BUILD_SCRIPT), "--json"]
    if root is not None:
        cmd += ["--root", str(root)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout_s, env=env, creationflags=flags)
        rc = r.returncode
        stdout = (r.stdout or "").strip()
        stderr = (r.stderr or "").strip()[:300]
    except subprocess.TimeoutExpired:
        return {"rebuilt": False, "rc": -9, "error": "build_timeout", "build": None}
    except Exception as exc:  # noqa: BLE001
        return {"rebuilt": False, "rc": -1, "error": f"{type(exc).__name__}: {exc}", "build": None}
    build_summary = _parse_build_summary(stdout) if rc == 0 else None
    return {"rebuilt": rc == 0, "rc": rc, "error": None if rc == 0 else (stderr or "build_failed"), "build": build_summary}


router = APIRouter(tags=["siqqis-core"])


@router.get("/api/siqqis/kg/summary")
def siqqis_kg_summary():
    return summary_view()


@router.get("/api/siqqis/kg/search")
def siqqis_kg_search(q: str = "", type: Optional[str] = Query(default=None), limit: int = 20):
    return search_view(q, node_type=type, limit=limit)


@router.get("/api/siqqis/kg/node")
def siqqis_kg_node(id: str = Query(..., min_length=1)):
    data = node_detail(id)
    if data is None:
        return JSONResponse(status_code=404, content={"ok": False, "schema": SCHEMA_NODE, "error": "node_not_found", "id": id})
    return data


@router.post("/api/siqqis/kg/rebuild")
async def siqqis_kg_rebuild(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    _ = body if isinstance(body, dict) else {}
    res = run_build_now()
    clear_cache()
    info = graph_info()
    view = {"ok": bool(res.get("rebuilt")), "schema": SCHEMA_REBUILD, "generated_at": _now_iso(), **res, "graph": info}
    return JSONResponse(status_code=200 if res.get("rebuilt") else 502, content=view)
