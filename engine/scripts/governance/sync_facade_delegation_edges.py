# D-FORMAT:v1
"""
将门面 → 实现体 映射写入 config/capability_manifest.json；
可选合并 data/knowledge_graph.json（不跑全量 build 时使用）。

用法:
  python scripts/governance/sync_facade_delegation_edges.py
  python scripts/governance/sync_facade_delegation_edges.py --also-kg
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.governance.facade_delegation import (  # noqa: E402
    load_json,
    merge_facade_edges_into_manifest,
    merge_facade_into_knowledge_graph_doc,
    save_json,
)

MANIFEST_PATH = PROJECT_ROOT / "config" / "capability_manifest.json"
KG_PATH = PROJECT_ROOT / "data" / "knowledge_graph.json"


def main() -> int:
    ap = argparse.ArgumentParser(description="同步 facade_delegates_to 到 manifest / 可选 KG")
    ap.add_argument("--also-kg", action="store_true", help="合并已有 knowledge_graph.json（追加边并去重）")
    args = ap.parse_args()

    manifest = load_json(MANIFEST_PATH)
    n, _ = merge_facade_edges_into_manifest(manifest, project_root=PROJECT_ROOT)
    save_json(MANIFEST_PATH, manifest)
    print(f"[OK] capability_manifest: {n} 条 facade_delegates_to -> {MANIFEST_PATH.relative_to(PROJECT_ROOT)}")

    if args.also_kg:
        if not KG_PATH.exists():
            print(f"[WARN] 未找到 {KG_PATH}，请先运行 build_all_indexes.py --only graph")
            return 1
        doc = load_json(KG_PATH)
        n_try, total = merge_facade_into_knowledge_graph_doc(doc, project_root=PROJECT_ROOT)
        save_json(KG_PATH, doc)
        print(
            f"[OK] knowledge_graph: 尝试追加 {n_try} 条 facade_delegates_to，边总数 {total} -> {KG_PATH.relative_to(PROJECT_ROOT)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
