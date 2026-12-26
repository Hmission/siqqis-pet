"""
为 data/chain_map.json 每条链路写入 module 字段（来自 data/module_registry.json）。

用法:
  python scripts/platform/annotate_chain_module.py [--dry-run]

修改前置条件: 已存在 data/module_registry.json 与 data/chain_map.json
修改约束: 仅追加/更新 chain 的 module 键；不删改既有链路字段
"""

from __future__ import annotations

import argparse
import json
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

REGISTRY_PATH = DATA / "module_registry.json"
CHAIN_MAP_PATH = DATA / "chain_map.json"
COVERAGE_PATH = DATA / "chain_module_coverage.json"


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def _build_chain_to_modules(registry: dict) -> dict[str, list[str]]:
    """chain_id -> 归属模块 id 列表（跨模块链可多值）。"""
    out: dict[str, list[str]] = {}
    for mod in registry.get("modules", []):
        mid = mod.get("id")
        if not mid:
            continue
        for cid in mod.get("chain_ids") or []:
            out.setdefault(cid, []).append(mid)
    for cid, mids in out.items():
        out[cid] = sorted(set(mids))
    return out


def _chain_node_files(chain: dict) -> list[str]:
    """摊出链节点里出现的文件路径（与 derive_module_chain_ids 同一形态门，不另起口径）。"""
    try:
        from scripts.platform.derive_module_chain_ids import _mentions
    except Exception:
        return []
    return _mentions(chain)


def _chain_scope(chain: dict, mother_id: str) -> tuple[str, str]:
    """按**声明的域归属**判链的仓域（ADR-0377 铁律2：肢体不进母仓治理分）。

    三态：mother（节点文件全部落在母仓自有域）/ foreign（全部落在已声明外域）/
    undetermined（没有文件证据、或两种域混在一起）。判不了就 undetermined，
    绝不按"某仓恰好有同名文件"降级（整树拷贝会把它判成外域＝消音器）。
    """
    files = _chain_node_files(chain)
    if not files:
        return "undetermined", "no_file_evidence"
    try:
        from utils.repo_identity import foreign_domain_reason
    except Exception:
        return "undetermined", "domain_module_unavailable"
    states = [(bool(foreign_domain_reason(f)), f) for f in files]
    in_mother = [f for foreign, f in states if not foreign and (REPO / f).exists()]
    foreign_only = [f for foreign, f in states if foreign]
    if in_mother and not foreign_only:
        return "mother", mother_id
    if foreign_only and not in_mother:
        return "foreign", foreign_only[0]
    if foreign_only and in_mother:
        return "mixed", f"{mother_id}+foreign"
    return "undetermined", "files_absent_everywhere"


def main() -> None:
    parser = argparse.ArgumentParser(description="Annotate chain_map.json with module ids")
    parser.add_argument("--dry-run", action="store_true", help="只打印统计，不写文件")
    args = parser.parse_args()

    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    chain_to_modules = _build_chain_to_modules(registry)
    chains = json.loads(CHAIN_MAP_PATH.read_text(encoding="utf-8"))

    tagged_ids: set[str] = set()
    for ch in chains:
        cid = ch.get("chain_id")
        if cid in chain_to_modules:
            mids = chain_to_modules[cid]
            ch["module"] = mids
            tagged_ids.add(cid)
        else:
            ch["module"] = None

    untagged = [c.get("chain_id") for c in chains if c.get("module") is None]

    # 链的仓域分账（只出账，不改覆盖率口径）：母仓治理分只该量母仓jurisdiction 的链
    try:
        from utils.repo_identity import load_registry

        _reg = load_registry()
        _mother = str((_reg.get("authority") or {}).get("mother_repo_id") or "siqqis_core-mother")
    except Exception:
        _mother = "siqqis_core-mother"
    scope_rows = {str(c.get("chain_id")): _chain_scope(c, _mother) for c in chains}
    scope_split = {k: sum(1 for v in scope_rows.values() if v[0] == k) for k in ("mother", "foreign", "mixed", "undetermined")}

    chains_by_module: dict[str, list[str]] = {m["id"]: [] for m in registry.get("modules", [])}
    for cid, mids in chain_to_modules.items():
        for mid in mids:
            if mid in chains_by_module:
                chains_by_module[mid].append(cid)
    for mid in chains_by_module:
        chains_by_module[mid] = sorted(set(chains_by_module[mid]))

    coverage = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_chains": len(chains),
        "tagged_chains": len(tagged_ids),
        "untagged_chains": len(untagged),
        "coverage_ratio": round(len(tagged_ids) / len(chains), 4) if chains else 0.0,
        "chains_by_module": chains_by_module,
        "untagged_chain_ids": sorted(untagged),
        # 分域账（2026-10-21）：覆盖率口径一字未动，这里只把"该由谁的分来量"点名出来。
        # 下一步登记 chain_ids 只能圈 mother/mixed 里的母仓链；undetermined 是链图内容欠账
        # （节点空/无文件证据），必须先填实才谈得上 100% 覆盖。
        "scope_split": scope_split,
        "chains_by_scope": {
            k: sorted(cid for cid, v in scope_rows.items() if v[0] == k)
            for k in ("mother", "foreign", "mixed", "undetermined")
        },
        "scope_evidence": {cid: {"scope": v[0], "basis": v[1]} for cid, v in scope_rows.items()},
    }

    if args.dry_run:
        print(json.dumps(coverage, ensure_ascii=False, indent=2))
        return

    CHAIN_MAP_PATH.write_text(
        json.dumps(chains, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    COVERAGE_PATH.write_text(
        json.dumps(coverage, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {_display_path(CHAIN_MAP_PATH)} ({len(chains)} chains, {len(tagged_ids)} tagged)")
    print(f"Wrote {_display_path(COVERAGE_PATH)}")


if __name__ == "__main__":
    main()
