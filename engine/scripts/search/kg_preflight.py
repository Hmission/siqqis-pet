#!/usr/bin/env python3
"""kg_preflight — 产品知识图谱预检（自包含，不依赖外部构建链/PostgreSQL）。

读产品 KG 产物（engine/data/knowledge_graph.json + doc_index.json），按任务描述检索节点并给出策略：
  - kg_sufficient：命中足够相关节点
  - fallback_grep / fallback_glob：图谱缺失或无命中，建议回退文本检索
用法：
  python engine/scripts/search/kg_preflight.py "修改 memory 注入逻辑" --json
  python engine/scripts/search/kg_preflight.py --file memory_bridge.py --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ENGINE / "data"


def _tokens(q: str) -> List[str]:
    text = str(q or "").strip()
    if not text:
        return []
    out, seen = [], set()
    for m in re.findall(r"[A-Za-z0-9_./-]{2,}", text):
        t = m.lower()
        if t not in seen:
            seen.add(t); out.append(t)
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) <= 4:
            cand = [run]
        else:
            cand = [run[i:i + 2] for i in range(len(run) - 1)]
        for t in cand:
            if t not in seen:
                seen.add(t); out.append(t)
    return out[:16]


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def preflight(query: str = "", *, file: Optional[str] = None, data_dir: Optional[Path] = None) -> Dict[str, Any]:
    base = Path(data_dir) if data_dir is not None else DEFAULT_DATA
    graph_path = base / "knowledge_graph.json"
    doc_index_path = base / "doc_index.json"
    graph = _load_json(graph_path)
    doc_index = _load_json(doc_index_path)
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list) or not graph.get("nodes"):
        return {
            "ok": True,
            "query": query,
            "graph": {"available": False, "reason": "graph_missing", "data_dir": str(base).replace("\\", "/")},
            "nodes": [],
            "impact": None,
            "strategy": "fallback_grep",
            "grep_suggestion": f'rg -n "{file or query}" .' if (file or query) else 'rg -n "<关键词>" .',
            "confidence": 0.0,
            "tier_used": "none",
        }
    tokens = _tokens(file or query)
    qlow = (file or query or "").strip().lower()
    nodes = graph.get("nodes") or []
    scored: List[tuple] = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        label = str(n.get("label") or "")
        path = str(n.get("path") or (n.get("meta") or {}).get("path") or "")
        hay_id, hay_label, hay_path = nid.lower(), label.lower(), path.lower()
        score = 0
        if qlow:
            if qlow == hay_label or qlow == hay_path:
                score += 120
            elif qlow in hay_label or qlow in hay_path:
                score += 60
        for tok in tokens:
            if tok in hay_label:
                score += 30
            if tok in hay_path:
                score += 22
            if tok in hay_id:
                score += 18
        if score > 0:
            scored.append((score, nid, n, path))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked = scored[:8]

    # doc_index fallback (titles) when graph misses
    if not picked and isinstance(doc_index, list):
        for e in doc_index:
            if not isinstance(e, dict):
                continue
            hay = f"{e.get('doc_id','')} {e.get('title','')} {e.get('path','')}".lower()
            score = sum(20 for tok in tokens if tok in hay) + (60 if qlow and qlow in hay else 0)
            if score > 0:
                picked.append((score, str(e.get("doc_id") or ""), {
                    "id": str(e.get("doc_id") or ""), "type": "doc", "label": str(e.get("title") or ""),
                    "module": str(e.get("module") or ""), "path": str(e.get("path") or ""),
                }, str(e.get("path") or "")))
        picked.sort(key=lambda x: (-x[0], x[1]))
        picked = picked[:8]

    out_nodes = []
    for score, nid, n, path in picked:
        out_nodes.append({
            "id": nid,
            "type": str(n.get("type") or ""),
            "label": str(n.get("label") or ""),
            "module": str(n.get("module") or ""),
            "path": path,
            "score": score,
        })

    impact = None
    if out_nodes and not file:
        top = out_nodes[0]["id"]
        edges = graph.get("edges") or []
        out_deg = [e for e in edges if isinstance(e, dict) and e.get("source") == top]
        in_deg = [e for e in edges if isinstance(e, dict) and e.get("target") == top]
        impact = {
            "root": top,
            "outgoing": len(out_deg),
            "incoming": len(in_deg),
            "relations": sorted({str(e.get("relation") or "") for e in out_deg + in_deg}),
        }

    strategy = "kg_sufficient" if len(out_nodes) >= 1 else "fallback_grep"
    confidence = 0.0 if not out_nodes else round(min(0.95, 0.5 + 0.08 * len(out_nodes) + 0.02 * min(20, out_nodes[0]["score"] // 20)), 2)
    grep_target = " ".join(tokens[:3]) if tokens else (file or query)
    return {
        "ok": True,
        "query": query,
        "file": file,
        "graph": {
            "available": True,
            "built_at": graph.get("built_at"),
            "node_count": len(graph.get("nodes") or []),
            "edge_count": len(graph.get("edges") or []),
        },
        "nodes": out_nodes,
        "impact": impact,
        "strategy": strategy,
        "grep_suggestion": f'rg -n "{grep_target}" .' if strategy != "kg_sufficient" else "",
        "confidence": confidence,
        "tier_used": "product_kg",
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="产品知识图谱预检")
    ap.add_argument("query", nargs="?", default="")
    ap.add_argument("--file", default=None)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--strategy", action="store_true", help="只输出策略块")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = preflight(args.query, file=args.file, data_dir=Path(args.data_dir) if args.data_dir else None)
    payload = {"strategy": res["strategy"], "confidence": res["confidence"], "grep_suggestion": res["grep_suggestion"]} if args.strategy else res
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[kg_preflight] strategy={res['strategy']} nodes={len(res['nodes'])} confidence={res['confidence']} graph_available={res['graph']['available']}")
        for n in res["nodes"][:5]:
            print(f"  - {n['type']:<10} {n['label']}  ({n['path']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
