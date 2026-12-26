#!/usr/bin/env python3
"""Five drift checks for capability ↔ observability ↔ starmap doc ↔ connectivity;
write data/governance/starmap_alignment_report.json.

第 5 型 (ORDER-STARMAP-OPS-001 加入): `capability_orphan_in_starmap` — 能力节点
在 data/starmap/{nodes,edges}.jsonl 中无任何入/出边，形成信息孤岛。
通常原因：upstream/downstream 仅登记文件路径，没有任何能力 id 能匹配（file→cap
反向表查不到） → 该能力无法被 builder 连入任何骨架边。治理方向：给能力的
upstream/downstream 加入至少一条可解析 cap_id (直接填 id 或填已登记的 file 路径)。

v1.3 (2026-09-17 · SIQQIS_SELF_STARMAP §4.2)：product 域节点（config/deployed_services.json
capability_nodes 声明 scope≠mother）不计孤儿/漂移；orrery signal 提案匹配改按 ref
（旧实现按 snid 前缀收集边·与 build 侧 ref 口径修复同步）。
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _signal_ref_from_line(line: str) -> str:
    """信号行 → 节点 ref：与 build_starmap_projection._signal_ref_from_line 同源。

    ref = 表格行第 1 列信号名（剥 markdown 粗体）；非表格行保持整行。
    两处实现由 tests/governance/test_starmap_signal_product_scope.py 锁一致。
    """
    s = line.strip()
    if s.startswith("|"):
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cells and cells[0]:
            name = cells[0].replace("**", "").strip()
            if name:
                return name
    return s


def _repo_root() -> Path:
    p = Path(__file__).resolve()
    for parent in [p, *p.parents]:
        if (parent / "config" / "capability_manifest.json").exists():
            return parent
    raise RuntimeError("cannot locate repo root")


def _collect_capability_ids(data: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    dims = data.get("dimensions") or {}
    if not isinstance(dims, dict):
        return out
    for block in dims.values():
        if not isinstance(block, dict):
            continue
        caps = block.get("capabilities")
        if not isinstance(caps, list):
            continue
        for cap in caps:
            if isinstance(cap, dict) and cap.get("id"):
                out.add(str(cap["id"]))
    return out


def main() -> int:
    root = _repo_root()
    cap_path = root / "config" / "capability_manifest.json"
    obs_path = root / "config" / "observability_manifest.json"
    starmap_doc = root / "docs" / "platform" / "SIQQIS_SELF_STARMAP.md"
    orrery_inv = root / "docs" / "platform" / "SIQQIS_ORRERY_SIGNAL_INVENTORY.md"
    report_path = root / "data" / "governance" / "starmap_alignment_report.json"

    if not cap_path.exists() or not obs_path.exists():
        print("missing manifest", file=sys.stderr)
        return 1
    if not starmap_doc.exists():
        print("missing", starmap_doc, file=sys.stderr)
        return 1

    cap_data = json.loads(cap_path.read_text(encoding="utf-8"))
    obs_data = json.loads(obs_path.read_text(encoding="utf-8"))
    starmap_text = starmap_doc.read_text(encoding="utf-8")
    orrery_text = orrery_inv.read_text(encoding="utf-8") if orrery_inv.exists() else ""

    # ─ SIQQIS_SELF_STARMAP §4.2 · 形态门：product 域节点不计孤儿/漂移（ADR-0380 纪律）──
    # 读不到声明表就拒写报告：拒交一份把跨仓接缝当母仓欠账的对账单。
    try:
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from utils.deployed_services import capability_node_scope as _node_scope
    except Exception as exc:  # noqa: BLE001
        print(
            f"[starmap_alignment] 读不到部署形态声明表 deployed_services（{type(exc).__name__}: {exc}）"
            "→ 本轮拒写报告：product 域节点会被误报成母仓欠账（SIQQIS_SELF_STARMAP §4.2）",
            file=sys.stderr,
        )
        return 1

    cap_ids = _collect_capability_ids(cap_data)

    capability_not_on_siqqis: list[dict[str, Any]] = []
    dims = cap_data.get("dimensions") or {}
    if isinstance(dims, dict):
        for block in dims.values():
            if not isinstance(block, dict):
                continue
            caps = block.get("capabilities")
            if not isinstance(caps, list):
                continue
            for cap in caps:
                if not isinstance(cap, dict) or not cap.get("id"):
                    continue
                if _node_scope(str(cap["id"])) != "mother":
                    continue
                obs = cap.get("observability_surface") or {}
                if not isinstance(obs, dict):
                    obs = {}
                dp = str(obs.get("siqqis_panel") or "").strip().lower()
                api = str(obs.get("api_endpoint") or "").strip().lower()
                rat = str(obs.get("rationale_if_none") or "").strip()
                api_norm = api if api not in ("", "none") else ""
                dp_norm = dp if dp not in ("", "none") else ""
                if not dp_norm and not api_norm:
                    if not rat or rat.lower() in ("none", ""):
                        capability_not_on_siqqis.append(
                            {"id": cap["id"], "reason": "observability_surface 全空且无有效 rationale"}
                        )

    panel_not_backed_by_capability: list[dict[str, Any]] = []
    for pan in obs_data.get("panels") or []:
        if not isinstance(pan, dict):
            continue
        cref = pan.get("capability_ref")
        pid = pan.get("panel_id")
        if str(pid or "") and _node_scope(str(pid)) != "mother":
            continue
        if not cref:
            panel_not_backed_by_capability.append({"panel_id": pid, "reason": "capability_ref 空"})
        elif str(cref) not in cap_ids:
            panel_not_backed_by_capability.append(
                {"panel_id": pid, "capability_ref": cref, "reason": "capability_ref 在 manifest 中不存在"}
            )

    capability_doc_orphan_from_starmap: list[dict[str, Any]] = []
    if isinstance(dims, dict):
        for block in dims.values():
            if not isinstance(block, dict):
                continue
            caps = block.get("capabilities")
            if not isinstance(caps, list):
                continue
            for cap in caps:
                if not isinstance(cap, dict) or not cap.get("id"):
                    continue
                if _node_scope(str(cap["id"])) != "mother":
                    continue
                ud = str(cap.get("upstream_doc") or "").replace("\\", "/")
                if not ud.startswith("docs/platform/"):
                    continue
                if ud not in starmap_text and ud.split("/")[-1] not in starmap_text:
                    capability_doc_orphan_from_starmap.append(
                        {
                            "id": cap["id"],
                            "upstream_doc": ud,
                            "reason": "upstream_doc 未在 SIQQIS_SELF_STARMAP.md 文本中出现",
                        }
                    )

    # ORDER-STARMAP-OPS-003 · orrery signal detector v1.3 ·
    # signal 在 data/starmap/edges.jsonl 里有 proposes / proposes_route 出边（from=ref）·
    # 代表"已在星图登记接线提案 · 等待工程实现" · 不算 unconsumed drift ·
    # 与真·无迹可寻的 unconsumed 分开。这样避免"设计备忘"与"真孤儿"混淆。
    proposed_signals: set[str] = set()
    edges_path_for_sig = root / "data" / "starmap" / "edges.jsonl"
    if edges_path_for_sig.exists():
        try:
            for ln in edges_path_for_sig.open(encoding="utf-8"):
                ln = ln.strip()
                if not ln:
                    continue
                ed = json.loads(ln)
                if ed.get("kind") in ("proposes", "proposes_route"):
                    fr = ed.get("from")
                    if isinstance(fr, str) and fr:
                        proposed_signals.add(fr)
        except Exception:
            pass

    orrery_signal_unconsumed: list[dict[str, Any]] = []
    for line in orrery_text.splitlines():
        if "/api/siqqis" not in line:
            continue
        if "已接" in line and "未接天体仪" not in line and "待接线" not in line:
            continue
        if "未接天体仪" in line or "待接线" in line or "（设计提案·待接线）" in line or "未接；" in line:
            # 若该 signal 在星图里已有 proposes 接线 · 视为"已登记提案" · 不计 drift
            if _signal_ref_from_line(line) in proposed_signals:
                continue
            orrery_signal_unconsumed.append({"line": line.strip()[:300]})

    # 第 5 型 drift · capability_orphan_in_starmap · 能力节点在 star map 中无入无出
    capability_orphan_in_starmap: list[dict[str, Any]] = []
    nodes_path = root / "data" / "starmap" / "nodes.jsonl"
    edges_path = root / "data" / "starmap" / "edges.jsonl"
    if nodes_path.exists() and edges_path.exists():
        try:
            starmap_nodes = [json.loads(l) for l in nodes_path.open(encoding="utf-8") if l.strip()]
            starmap_edges = [json.loads(l) for l in edges_path.open(encoding="utf-8") if l.strip()]
        except json.JSONDecodeError:
            starmap_nodes = []
            starmap_edges = []

        touched: set[str] = set()
        for e in starmap_edges:
            frm = str(e.get("from") or "")
            to = str(e.get("to") or "")
            if frm:
                touched.add(frm)
            if to:
                touched.add(to)

        # 维度反向表 · 用于标注孤儿所在维度（帮排队治理）
        dim_of: dict[str, str] = {}
        if isinstance(dims, dict):
            for d_id, block in dims.items():
                caps = (block or {}).get("capabilities") if isinstance(block, dict) else None
                if not isinstance(caps, list):
                    continue
                for cap in caps:
                    if isinstance(cap, dict) and cap.get("id"):
                        dim_of[str(cap["id"])] = d_id

        for n in starmap_nodes:
            if str(n.get("kind")) != "capability":
                continue
            ref = str(n.get("ref") or "")
            if not ref:
                continue
            if ref in touched:
                continue
            capability_orphan_in_starmap.append(
                {
                    "id": ref,
                    "dimension": dim_of.get(ref, "?"),
                    "reason": "nodes.jsonl 中该能力节点无任何入/出边 · upstream/downstream 未引用任何已登记能力 id",
                }
            )

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "drifts": {
            "capability_not_on_siqqis": capability_not_on_siqqis,
            "panel_not_backed_by_capability": panel_not_backed_by_capability,
            "capability_doc_orphan_from_starmap": capability_doc_orphan_from_starmap,
            "orrery_signal_unconsumed": orrery_signal_unconsumed,
            "capability_orphan_in_starmap": capability_orphan_in_starmap,
        },
        "counts": {
            "capability_not_on_siqqis": len(capability_not_on_siqqis),
            "panel_not_backed_by_capability": len(panel_not_backed_by_capability),
            "capability_doc_orphan_from_starmap": len(capability_doc_orphan_from_starmap),
            "orrery_signal_unconsumed": len(orrery_signal_unconsumed),
            "capability_orphan_in_starmap": len(capability_orphan_in_starmap),
        },
    }
    # capability_orphan · 按维度分布（供治理排队）
    if capability_orphan_in_starmap:
        dim_counter: dict[str, int] = defaultdict(int)
        for item in capability_orphan_in_starmap:
            dim_counter[str(item.get("dimension"))] += 1
        report["orphan_by_dimension"] = dict(sorted(dim_counter.items(), key=lambda x: -x[1]))

    total = sum(report["counts"].values())
    report["total_drifts"] = total

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "report": str(report_path), "total_drifts": total}, ensure_ascii=False))

    _append_timeline_snapshot(root)

    return 0


def _timeline_writer_path() -> Path:
    """timeline 写方实现路径 · 直接指真身，不经 `scripts/governance/starmap_query.py` compat shim。

    W5c：旧写法打的是 shim（shim 再 spawn 一次真身），一个写链多一层解释器启动，
    且 shim 与真身的参数面可以各自漂移 —— 本波血证就是真身 CLI 拒收 `--event snapshot`
    而 shim 照旧转发。写方指真身：少一层、少一个能静默失配的接缝。
    """
    return Path(__file__).resolve().with_name("starmap_query.py")


def _append_timeline_snapshot(root: Path) -> None:
    """追加一条 timeline 快照。

    ADR-0400 D3：本函数只重新打分，不重建图，故 event=snapshot 而非 build。
    旧标签 build 让消费方误以为图每天被重建，实际 nodes.jsonl 可陈旧数月。
    任何异常都不得阻断 alignment 主流程（治理链不可脆）。

    W5c：失败必须留声。旧实现 `stdout/stderr=DEVNULL + check=False` 把 argparse 的
    exit 2（真身拒收 `--event snapshot`）吞成静默 void → `starmap_timeline.jsonl`
    冻结 39h，而对账单每小时照常刷新，观测面上"写方没排班"与"写方写失败"同形。
    """
    try:
        argv = [
            sys.executable,
            str(_timeline_writer_path()),
            "snapshot",
            "--event",
            "snapshot",
            "--note",
            "auto-snapshot after alignment (re-score only, graph not rebuilt)",
        ]
        proc = subprocess.run(
            argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-3:]
            print(
                f"[starmap_alignment] timeline snapshot writer rc={proc.returncode}: "
                + " | ".join(tail),
                file=sys.stderr,
            )
    except Exception as exc:  # noqa: BLE001
        print(f"[starmap_alignment] timeline snapshot writer raised {type(exc).__name__}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
