"""
chain_map_lint.py — data/chain_map.json 结构化 lint（W0 首版）

对齐 SIQQIS_BUSINESS_AGENT_AI_NATIVE_UPGRADE_SSOT v0.3 §四.2 + SIQQIS_BUSINESS_AGENT_EXECUTION_WAVES W0-07：
  - 通用校验：chain_id 唯一 + 非空、nodes 非空、start/end 非空
  - 新增校验：type=biz_chain 的每条必须严格含七段 nodes
      ["INTENT","RECON","PLAN","GATE_A","EXEC","GATE_C","RETURN"]
    且 start=INTENT / end=RETURN

用法：
  python scripts/governance/chain_map_lint.py
  python scripts/governance/chain_map_lint.py --json
  python scripts/governance/chain_map_lint.py --biz-only
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CHAIN_MAP_PATH = PROJECT_ROOT / "data" / "chain_map.json"

BIZ_CHAIN_TYPE = "biz_chain"
BIZ_CHAIN_STD_NODES: List[str] = [
    "INTENT",
    "RECON",
    "PLAN",
    "GATE_A",
    "EXEC",
    "GATE_C",
    "RETURN",
]
BIZ_CHAIN_STD_START = "INTENT"
BIZ_CHAIN_STD_END = "RETURN"


def _load_chain_map() -> List[Dict[str, Any]]:
    if not CHAIN_MAP_PATH.exists():
        raise FileNotFoundError(f"chain_map.json not found: {CHAIN_MAP_PATH}")
    raw = json.loads(CHAIN_MAP_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"chain_map.json 顶层必须是 list，当前为 {type(raw).__name__}")
    return raw


def _lint_common(chain: Dict[str, Any], idx: int, strict: bool) -> Tuple[List[str], List[str]]:
    """通用校验。返回 (errors, warnings)。

    W0 现实考量：存量 77 条 chain 里相当多 entry（M1/M2/M0.MEM 等）历史上就不带
    nodes/start/end 字段；本 lint 作为 W0 首版只对 biz_chain 强制，存量这几项走
    soft-warn（--strict 才升级为 error）。
    """
    errs: List[str] = []
    warns: List[str] = []
    cid = chain.get("chain_id")
    if not cid or not isinstance(cid, str):
        errs.append(f"[#{idx}] chain_id 缺失或非字符串")

    bucket = errs if strict else warns
    if not chain.get("nodes"):
        bucket.append(f"[#{idx}] {cid}: nodes 为空")
    if not chain.get("start"):
        bucket.append(f"[#{idx}] {cid}: start 为空")
    if not chain.get("end"):
        bucket.append(f"[#{idx}] {cid}: end 为空")
    return errs, warns


def _lint_biz_chain(chain: Dict[str, Any], idx: int) -> List[str]:
    errs: List[str] = []
    cid = chain.get("chain_id", f"#{idx}")
    nodes = chain.get("nodes")
    if nodes != BIZ_CHAIN_STD_NODES:
        errs.append(
            f"{cid}: biz_chain nodes 不符合七段标准\n" f"  expected: {BIZ_CHAIN_STD_NODES}\n" f"  actual:   {nodes}"
        )
    if chain.get("start") != BIZ_CHAIN_STD_START:
        errs.append(f"{cid}: biz_chain start 应为 '{BIZ_CHAIN_STD_START}'，当前 '{chain.get('start')}'")
    if chain.get("end") != BIZ_CHAIN_STD_END:
        errs.append(f"{cid}: biz_chain end 应为 '{BIZ_CHAIN_STD_END}'，当前 '{chain.get('end')}'")
    if not cid.startswith("biz_chain."):
        errs.append(f"{cid}: biz_chain 类型的 chain_id 应以 'biz_chain.' 前缀命名")
    return errs


def run_lint(biz_only: bool = False, strict: bool = False) -> Tuple[bool, Dict[str, Any]]:
    chains = _load_chain_map()
    all_errors: List[str] = []
    all_warnings: List[str] = []

    seen_ids: Dict[str, int] = {}
    biz_count = 0
    for idx, chain in enumerate(chains):
        cid = chain.get("chain_id")
        if cid:
            if cid in seen_ids:
                all_errors.append(f"chain_id 重复：'{cid}' (第 {seen_ids[cid]} 和第 {idx} 项)")
            else:
                seen_ids[cid] = idx

        if biz_only and chain.get("type") != BIZ_CHAIN_TYPE:
            continue

        if not biz_only:
            errs, warns = _lint_common(chain, idx, strict=strict)
            all_errors.extend(errs)
            all_warnings.extend(warns)

        if chain.get("type") == BIZ_CHAIN_TYPE:
            biz_count += 1
            all_errors.extend(_lint_biz_chain(chain, idx))

    ok = len(all_errors) == 0
    report = {
        "ok": ok,
        "total_chains": len(chains),
        "biz_chain_count": biz_count,
        "errors": all_errors,
        "warnings": all_warnings,
        "strict": strict,
    }
    return ok, report


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="chain_map.json 结构化 lint")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("--biz-only", action="store_true", help="只跑 biz_chain 校验，跳过通用校验")
    parser.add_argument(
        "--strict", action="store_true", help="严格模式：存量 chain 的 nodes/start/end 缺失升级为 error"
    )
    args = parser.parse_args(argv)

    ok, report = run_lint(biz_only=args.biz_only, strict=args.strict)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"total_chains    = {report['total_chains']}")
        print(f"biz_chain_count = {report['biz_chain_count']}")
        print(f"warnings        = {len(report['warnings'])}")
        if ok:
            print("[ok] chain_map_lint PASS")
        else:
            print("[fail] chain_map_lint FAIL:")
            for e in report["errors"]:
                print("  -", e)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())
