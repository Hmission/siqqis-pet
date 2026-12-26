# -*- coding: utf-8 -*-
"""从真实链路证据推导 module_registry 的 chain_ids 归属提案。

背景：`data/module_registry.json` 是手写登记面（全仓无写方），8 个模块的 `chain_ids`
全空 → `annotate_chain_module` 把 59 条链全判未归属 → coverage=0 → 模块知识恒
UNEVALUATED。本脚本不发明语义：只把「链的节点里真实出现的文件路径 ∈ 模块 code_roots」
这条证据摊出来当提案，推不出的链一律留空（不硬塞）。

默认 --dry-run 只出提案表，不写盘；确认可信后再 --apply 落 chain_ids（并附证据键）。

用法：
  python scripts/platform/derive_module_chain_ids.py                 # 提案，不写盘
  python scripts/platform/derive_module_chain_ids.py --apply         # 落盘
  python scripts/platform/derive_module_chain_ids.py --json out.json  # 提案另存
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
try:
    sys.path.insert(0, str(REPO))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root

    DATA = get_data_root()
except Exception:  # noqa: BLE001
    DATA = REPO / "data"

REGISTRY_PATH = DATA / "module_registry.json"
CHAIN_MAP_PATH = DATA / "chain_map.json"
# 节点串里的文件路径形态：`services/x.py:Class.method` / `siqqis_core/src/.../y.ts` / config/z.json
# 逐段 `(?:…/)*` 强制每段以 / 结尾、末段单一量词，回溯线性；
# 写成 `([A-Za-z0-9_.\-]+/?)+\.…` 时对无扩展名的长标识（如 SIQQIS_8099_ALIGNMENT_UPGRADE_SPEC，32 字符）
# 会指数级分区而整轮挂死。
_FILE_RE = re.compile(
    r"(?:[\w.\-]+/)*[\w.\-]+\.(?:py|pyi|js|jsx|ts|tsx|json|md|sql|ps1|bat|html|css)\b"
)
# 模板/占位链特征：整串只有 {file}:{function} 这类骨架，没有真实路径
_TEMPLATE_MARK = re.compile(r"\{[^}]*\}")


def _chain_texts(chain: dict) -> list[str]:
    out: list[str] = []
    for key in ("nodes", "start", "end", "debug_entry", "breakpoints", "related_chains"):
        v = chain.get(key)
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, list):
            out.extend(str(x) for x in v)
    return out


def _mentions(chain: dict) -> list[str]:
    files: list[str] = []
    for text in _chain_texts(chain):
        for m in _FILE_RE.finditer(text):
            f = m.group(0).lstrip("./")
            if f not in files:
                files.append(f)
    return files


def _root_matches(root: str, file_path: str) -> bool:
    """code_roots 支持目录前缀、精确路径与通配（如 scripts/agent/exception_*.py）。"""
    r = root.replace("\\", "/")
    f = file_path.replace("\\", "/")
    if r.endswith("/"):
        return f.startswith(r) or f.startswith(r.lstrip("./"))
    if any(ch in r for ch in "*?["):
        return fnmatch.fnmatch(f, r) or fnmatch.fnmatch(f, r.lstrip("./"))
    return f == r or f.startswith(r + "/")


def derive(registry: dict, chains: list) -> dict:
    modules = [m for m in (registry.get("modules") or []) if m.get("id")]
    proposal: dict[str, dict] = {}
    untagged: dict[str, str] = {}
    for ch in chains:
        cid = str(ch.get("chain_id") or "").strip()
        if not cid:
            continue
        files = _mentions(ch)
        texts = _chain_texts(ch)
        if not files:
            # 只看非空字段：空 start/end 不该把"整串是 {file}:{function} 骨架"的模板链
            # 误判成"有文字但没文件证据"
            non_empty = [t for t in texts if t.strip()]
            only_template = bool(non_empty) and all(_TEMPLATE_MARK.search(t) for t in non_empty)
            untagged[cid] = "template_placeholder" if only_template else "no_file_evidence"
            continue
        owners: dict[str, list[str]] = {}
        for mod in modules:
            roots = [str(x) for x in (mod.get("code_roots") or [])]
            hit = sorted({f for f in files for r in roots if _root_matches(r, f)})
            if hit:
                owners[str(mod["id"])] = hit[:4]
        if owners:
            proposal[cid] = {"modules": sorted(owners), "evidence": owners}
        else:
            untagged[cid] = "files_outside_all_code_roots"
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "chains_total": len(chains),
        "proposed": proposal,
        "proposed_count": len(proposal),
        "untagged": untagged,
        "untagged_count": len(untagged),
        "multi_module_chains": sum(1 for v in proposal.values() if len(v["modules"]) > 1),
        "per_module": {
            str(m.get("id")): sum(1 for v in proposal.values() if m.get("id") in v["modules"]) for m in modules
        },
    }


def apply_to_registry(registry: dict, result: dict) -> dict:
    by_module: dict[str, list[str]] = {}
    for cid, v in result["proposed"].items():
        for mid in v["modules"]:
            by_module.setdefault(mid, []).append(cid)
    mods = registry.get("modules") or []
    for m in mods:
        mid = str(m.get("id"))
        m["chain_ids"] = sorted(set(by_module.get(mid, [])))
    registry["chain_ids_provenance"] = {
        "derived_by": "scripts/platform/derive_module_chain_ids.py",
        "derived_at": result["generated_at"],
        "basis": "chain 节点里真实出现的文件路径 ∈ 模块 code_roots；推不出即不登记",
        "untagged": result["untagged"],
    }
    return registry


def main() -> int:
    ap = argparse.ArgumentParser(description="推导 module_registry.chain_ids 归属提案")
    ap.add_argument("--apply", action="store_true", help="写回 module_registry.json（默认只出提案）")
    ap.add_argument("--json", default="", help="提案另存路径")
    args = ap.parse_args()

    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    chains = json.loads(CHAIN_MAP_PATH.read_text(encoding="utf-8"))
    result = derive(registry, chains)

    print(f"链总数={result['chains_total']} 提案可归属={result['proposed_count']} "
          f"不登记={result['untagged_count']} 跨模块链={result['multi_module_chains']}")
    print("每模块命中链数：", json.dumps(result["per_module"], ensure_ascii=False))
    print("不登记原因分布：", json.dumps({v: sum(1 for x in result['untagged'].values() if x == v)
                                       for v in set(result["untagged"].values())}, ensure_ascii=False))
    for cid in list(result["proposed"])[:6]:
        v = result["proposed"][cid]
        print(f"  {cid} -> {v['modules']} 依据 {json.dumps(v['evidence'], ensure_ascii=False)[:150]}")

    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print("提案另存：", args.json)
    if args.apply:
        apply_to_registry(registry, result)
        temp = REGISTRY_PATH.with_name(f".{REGISTRY_PATH.name}.tmp")
        temp.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
        Path(temp).replace(REGISTRY_PATH)
        print("已写回", REGISTRY_PATH)
    else:
        print("[dry-run] 未写盘；确认提案后加 --apply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
