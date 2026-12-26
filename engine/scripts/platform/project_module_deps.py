"""
把 data/code_dependency_graph.json 的文件级依赖投影为模块级依赖图。

输出: data/module_dependency_graph.json
  {
    "generated_at": "...",
    "nodes": [{"id": "creative_center", "tier": "business", "files": N}, ...],
    "edges": [{"source": "creative_center", "target": "dispatch_center", "weight": 12, "files": [...]}, ...],
    "module_files": {"creative_center": [...], ...},
    "unmatched_files_sample": [...]
  }

修改前置条件: data/module_registry.json 存在；data/code_dependency_graph.json 存在
修改约束: 仅生成/覆写 data/module_dependency_graph.json；不修改其他数据
"""

from __future__ import annotations

import fnmatch
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent

try:
    import sys as _sys

    if str(REPO) not in _sys.path:
        _sys.path.insert(0, str(REPO))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root

    DATA = get_data_root()
except Exception:
    DATA = REPO / "data"

REGISTRY = DATA / "module_registry.json"
DEP_GRAPH = DATA / "code_dependency_graph.json"
OUT = DATA / "module_dependency_graph.json"


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _normalize(p: str) -> str:
    return p.replace("\\", "/").lstrip("./")


def _module_dir_prefixes(code_roots: list[str]) -> set[str]:
    """从 code_roots 提取顶层目录前缀，用于 target_dir 归属判定。"""
    out: set[str] = set()
    for root in code_roots or []:
        r = _normalize(root)
        head = r.split("/", 1)[0]
        if head:
            out.add(head)
    return out


def _file_matches_module(file_path: str, code_roots: list[str]) -> bool:
    """判断文件是否落入某 module 的 code_roots 中（支持 glob、目录前缀、文件完整路径）。"""
    fp = _normalize(file_path)
    for root in code_roots or []:
        r = _normalize(root)
        if not r:
            continue
        if any(ch in r for ch in "*?["):
            if fnmatch.fnmatch(fp, r):
                return True
            continue
        if r.endswith("/"):
            if fp.startswith(r):
                return True
            continue
        if fp == r or fp.startswith(r + "/"):
            return True
    return False


def main() -> None:
    registry = _load(REGISTRY)
    dep = _load(DEP_GRAPH)

    modules = registry.get("modules", [])
    module_ids = [m["id"] for m in modules]
    module_tier = {m["id"]: m.get("tier", "") for m in modules}
    module_code_roots = {m["id"]: m.get("code_roots", []) for m in modules}
    module_dir_prefixes = {mid: _module_dir_prefixes(cr) for mid, cr in module_code_roots.items()}

    file_deps = dep.get("file_deps", {})
    module_files: dict[str, list[str]] = {mid: [] for mid in module_ids}
    unmatched: list[str] = []

    for fp in file_deps.keys():
        hits = [mid for mid in module_ids if _file_matches_module(fp, module_code_roots[mid])]
        if not hits:
            unmatched.append(fp)
            continue
        for mid in hits:
            module_files[mid].append(fp)

    edge_weight: dict[tuple[str, str], int] = Counter()
    edge_samples: dict[tuple[str, str], list[str]] = defaultdict(list)

    for mid, files in module_files.items():
        for fp in files:
            targets = file_deps.get(fp, [])
            target_mids: set[str] = set()
            for td in targets:
                td_n = _normalize(td).split("/", 1)[0]
                for other_mid, prefixes in module_dir_prefixes.items():
                    if other_mid == mid:
                        continue
                    if td_n in prefixes:
                        target_mids.add(other_mid)
            for other_mid in target_mids:
                key = (mid, other_mid)
                edge_weight[key] += 1
                if len(edge_samples[key]) < 6:
                    edge_samples[key].append(fp)

    nodes = [
        {
            "id": mid,
            "tier": module_tier.get(mid, ""),
            "files": len(module_files[mid]),
        }
        for mid in module_ids
    ]
    edges = [
        {
            "source": src,
            "target": tgt,
            "weight": w,
            "files": edge_samples.get((src, tgt), []),
        }
        for (src, tgt), w in sorted(edge_weight.items(), key=lambda kv: -kv[1])
    ]

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": {"dep_graph": _display_path(DEP_GRAPH), "registry": _display_path(REGISTRY)},
        "nodes": nodes,
        "edges": edges,
        "module_files": module_files,
        "summary": {
            "total_modules": len(nodes),
            "total_edges": len(edges),
            "matched_files": sum(len(v) for v in module_files.values()),
            "unmatched_files": len(unmatched),
        },
        "unmatched_files_sample": unmatched[:40],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {_display_path(OUT)}: {len(nodes)} modules, {len(edges)} edges, "
        f"matched={out['summary']['matched_files']} unmatched={out['summary']['unmatched_files']}"
    )


if __name__ == "__main__":
    main()
