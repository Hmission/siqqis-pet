#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
#GT scope_gate | 形态门执法点（GT03）| ADR-0384 E2
  SSOT: docs/adr/ADR-0384_DISCIPLINE_ENFORCEMENT_THREE_LAYER_CAPABILITY_RESTORE.md §三 L1
        docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md · config/deployed_services.json
  铁律: GT03 判型前先走形态门（先问"这器官属哪一仓"，再问"存不存在"）
        GT02 无数据不得常量顶替（判不出就返回 unregistered，不猜 in_scope）
        GT04 结论必标 fact/inference（本工具输出 verdict + evidence 来源）
  入口: 代理/巡检在断言"某文件在母仓缺失/从未落地"之前调用 → 出口: 三态判型 + 登记指引
  测试: tests/governance/test_scope_gate.py（含太极正对照与 .qoder 点开头路径负对照）

一句话：把 2026-09-06 三态判型（ADR-0376）的第①态"形态门"从文档纪律变成可执行 CLI，
让"某实体在母仓不存在"这类结论在说出口之前先过一道机器判型。

三态输出：
  in_scope     — 路径在母仓真实存在（属母仓此体，可正常评估）
  out_of_scope — 路径命中已登记的 product/business 器官探针 → **形态正确，非缺陷**，
                 母仓侧应投影 health=None + data_class=out_of_scope，不发缺失告警
  unregistered — 路径在母仓不存在**且**形态门无登记 → 禁止直接判"缺失/从未落地"，
                 必须先登记归属（补 config/deployed_services.json 的 capability_nodes
                 与 probe_paths）或补证据，再下结论

用法：
  python scripts/governance/scope_gate.py --path tests/services/workflow_flatten_execution_impl/test_cip_l1.py
  python scripts/governance/scope_gate.py --path a.py --path b.py --json
  python scripts/governance/scope_gate.py --organ taiji_engine
  python scripts/governance/scope_gate.py --path x.py --strict   # unregistered 时 exit 3（供 hook/CI 用）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Windows GBK 链路：三态判型标记（✅🚫❓）在 GBK stdout 上 UnicodeEncodeError 崩
# （exit 4 internal error，本机 PowerShell / hook 宿主调用均命中）→ 与
# .qoder/hooks/_guard_runner.py 同款防护：保持流编码 + errors=replace，
# 不强制 UTF-8（宿主按 GBK 解码时强制 UTF-8 会塌）。
for _s in (sys.stdout, sys.stderr):
    try:
        if _s.isatty():
            _s.reconfigure(encoding="utf-8", errors="replace")
        else:
            _s.reconfigure(encoding="gbk", errors="replace")
    except Exception:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

DEPLOY_TABLE = BASE_DIR / "config" / "deployed_services.json"

REGISTER_HINT = (
    "先登记再下结论（GT03）：在 config/deployed_services.json 的 capability_nodes 里补一条 "
    '{"scope": "product"|"mother", "probe_paths": [...], "evidence": "<实测探针与依据>"}，'
    "或补齐母仓实体后再评估；禁止把 unregistered 当成『实体缺失/从未落地』写进文档、ADR 或汇报。"
)


def _norm(raw) -> str:
    """归一相对路径（不得用 lstrip('./')：会把 .qoder/... 误剥成 qoder/...）。"""
    s = str(raw or "").strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def classify_path(rel_path: str) -> dict:
    """对单个仓内相对路径做三态判型。返回 dict（verdict/node/match_kind/evidence/exists）。"""
    p = _norm(rel_path)
    result = {
        "path": p,
        "exists": (BASE_DIR / p).exists() if p else False,
        "verdict": "unregistered",
        "node": None,
        "scope": None,
        "match_kind": "",
        "evidence": "",
        "action": "",
    }
    if not p:
        result["action"] = "空路径，无法判型"
        return result

    from utils.deployed_services import (
        capability_node_evidence,
        capability_node_scope,
        find_capability_node_by_path,
    )

    if result["exists"]:
        # 在母仓存在 → 属母仓此体（即便命中 product 探针，也以存在性为准并出声提示冲突）
        node, kind = find_capability_node_by_path(p)
        result["verdict"] = "in_scope"
        result["node"] = node
        result["match_kind"] = kind
        if node and capability_node_scope(node) != "mother":
            result["action"] = (
                f"路径在母仓存在但已登记为 scope={capability_node_scope(node)}（{node}）——"
                "登记与实体冲突，需核对 deployed_services.json 是否过期（GT10 文档=实体）"
            )
            result["evidence"] = capability_node_evidence(node)
        return result

    node, kind = find_capability_node_by_path(p)
    if node:
        scope = capability_node_scope(node)
        result["node"] = node
        result["scope"] = scope
        result["match_kind"] = kind
        result["evidence"] = capability_node_evidence(node)
        if scope != "mother":
            result["verdict"] = "out_of_scope"
            result["action"] = (
                f"形态门外（{node} · scope={scope} · 判据={kind}）：母仓无此实体属**形态正确**，"
                "投影 health=None + data_class=out_of_scope，不发缺失告警、不计入链聚合/盲区计数"
            )
        else:
            result["verdict"] = "unregistered"
            result["action"] = (
                f"命中母仓侧登记（{node}）但文件不存在 → 属**断供**而非形态门外："
                "修生产者或接对路径（三态判型第②态），不得当形态门外放行"
            )
        return result

    result["verdict"] = "unregistered"
    result["action"] = REGISTER_HINT
    return result


def classify_organ(node_id: str) -> dict:
    from utils.deployed_services import (
        capability_node_evidence,
        capability_node_probe_paths,
        capability_node_scope,
    )

    scope = capability_node_scope(node_id)
    probes = capability_node_probe_paths(node_id)
    return {
        "organ": node_id,
        "scope": scope,
        "probe_paths": probes,
        "evidence": capability_node_evidence(node_id),
        "verdict": "out_of_scope" if scope != "mother" else "in_scope",
        "note": (
            "已登记为母仓外器官" if scope != "mother"
            else "登记为母仓此体（或该 node_id 未登记，默认 mother —— 判定前请确认登记是否存在）"
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="形态门执法点（GT03）：路径/器官 → in_scope | out_of_scope | unregistered")
    ap.add_argument("--path", action="append", default=[], help="仓内相对路径（可重复）")
    ap.add_argument("--organ", action="append", default=[], help="能力节点 id（可重复）")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--strict", action="store_true", help="出现 unregistered 时 exit 3（供 hook/CI 用）")
    args = ap.parse_args()

    if not args.path and not args.organ:
        ap.print_help()
        return 0

    if not DEPLOY_TABLE.exists():
        print(f"[scope_gate] 形态门 SSOT 不存在: {DEPLOY_TABLE} —— 无法判型（GT02：不猜默认值）")
        return 4

    rows = [classify_path(p) for p in args.path]
    organs = [classify_organ(o) for o in args.organ]
    has_unregistered = any(r["verdict"] == "unregistered" for r in rows)

    if args.json:
        print(json.dumps({"paths": rows, "organs": organs, "register_hint": REGISTER_HINT},
                         ensure_ascii=False, indent=2))
    else:
        for r in rows:
            mark = {"in_scope": "✅", "out_of_scope": "🚫", "unregistered": "❓"}[r["verdict"]]
            print(f"{mark} {r['verdict']:13s} {r['path']}")
            if r["node"]:
                print(f"     器官: {r['node']} | scope={r['scope']} | 判据={r['match_kind']} | exists={r['exists']}")
            if r["action"]:
                print(f"     处置: {r['action']}")
        for o in organs:
            print(f"🔎 organ {o['organ']}: scope={o['scope']} verdict={o['verdict']} probes={len(o['probe_paths'])}")
            print(f"     {o['note']}")
        if has_unregistered:
            print("\n" + REGISTER_HINT)

    return 3 if (args.strict and has_unregistered) else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # 判型工具自身不得变成阻断源，但必须出声（GT01）
        sys.stderr.write(f"[scope_gate] internal error: {type(exc).__name__}: {exc}\n")
        raise SystemExit(4)
