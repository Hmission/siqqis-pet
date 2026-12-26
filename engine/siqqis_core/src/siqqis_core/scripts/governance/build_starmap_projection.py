#!/usr/bin/env python3
"""Build data/starmap/nodes.jsonl + edges.jsonl from manifests + SIQQIS_SELF_STARMAP.md (idempotent, zero-LLM).

product 域节点（scope≠mother）按 config/deployed_services.json 形态门排除（SIQQIS_SELF_STARMAP §4.2）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DOC_LINK = re.compile(r"\]\((docs/platform/[A-Za-z0-9_./-]+\.md)(?:#[^)]*)?\)")


def _repo_root() -> Path:
    p = Path(__file__).resolve()
    for parent in [p, *p.parents]:
        if (parent / "config" / "capability_manifest.json").exists():
            return parent
    raise RuntimeError("cannot locate repo root")


def _stable_id(kind: str, key: str) -> str:
    h = hashlib.sha256(f"{kind}:{key}".encode("utf-8")).hexdigest()[:16]
    return f"{kind}_{h}"


def _signal_ref_from_line(line: str) -> str:
    """信号行 → 节点 ref：表格行取第 1 列信号名（剥 markdown 粗体标记）；非表格行保持整行。

    ORRERY-SIGNAL-REF-v2（2026-09-17）：旧实现把整行 markdown 表格文本当 ref（240 字符
    截断），边端点又用 hash snid——与全图「边端点=ref」口径不一 → signal kind 恒被
    starmap_query 孤儿判定误伤。本函数与 check_starmap_bidirectional_alignment
    ._signal_ref_from_line 同源（测试锁两处一致）。
    """
    s = line.strip()
    if s.startswith("|"):
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cells and cells[0]:
            name = cells[0].replace("**", "").strip()
            if name:
                return name
    return s


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())


def _checks_or_unknown(cap: dict[str, Any]) -> dict[str, Any] | None:
    """ADR-0400 D3：缺 711 证据就是 None，不是七盏绿灯。

    旧实现在此兜底七个 True，使 87/87 能力节点恒绿，而 truth_source/owner 全空。
    """
    checks = cap.get("711_checks")
    return checks if isinstance(checks, dict) else None


class StarmapDeclarationError(ValueError):
    """星图声明结构损坏；必须失败闭合，不能静默丢失声明。"""


class SupplementDeclarationConflict(StarmapDeclarationError):
    """补充声明与既有声明争用同一能力 ID；必须显式失败，不能静默丢声明。"""

    def __init__(self, conflicts: list[dict[str, str]]) -> None:
        self.conflicts = conflicts
        ids = ", ".join(sorted({str(c["id"]) for c in conflicts}))
        super().__init__(f"duplicate starmap declaration id(s): {ids}")


def _validate_declaration_document(document: Any, source: str) -> None:
    """Validate the declaration shape before merging or producing any output."""
    if not isinstance(document, dict):
        raise StarmapDeclarationError(f"{source}: root must be an object")
    dimensions = document.get("dimensions")
    if not isinstance(dimensions, dict):
        raise StarmapDeclarationError(f"{source}: dimensions must be an object")
    for dim_name, block in dimensions.items():
        if not isinstance(block, dict):
            raise StarmapDeclarationError(f"{source}: dimensions.{dim_name} must be an object")
        capabilities = block.get("capabilities")
        if not isinstance(capabilities, list):
            raise StarmapDeclarationError(
                f"{source}: dimensions.{dim_name}.capabilities must be a list"
            )
        for index, capability in enumerate(capabilities):
            if not isinstance(capability, dict):
                raise StarmapDeclarationError(
                    f"{source}: dimensions.{dim_name}.capabilities[{index}] must be an object"
                )
            cap_id = capability.get("id")
            if not isinstance(cap_id, str) or not cap_id.strip():
                raise StarmapDeclarationError(
                    f"{source}: dimensions.{dim_name}.capabilities[{index}].id "
                    "must be a non-empty string"
                )


def _merge_supplement_declarations(cap_data: dict[str, Any], sup: dict[str, Any]) -> None:
    """合并补充声明；任何重名冲突先完整收集，再失败闭合。"""
    dims = cap_data.setdefault("dimensions", {})
    owners: dict[str, str] = {}
    conflicts: list[dict[str, str]] = []
    for dim_name, block in dims.items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities") or []:
            if not isinstance(cap, dict) or not cap.get("id"):
                continue
            cid = str(cap["id"])
            incoming = f"capability_manifest:{dim_name}"
            if cid in owners:
                conflicts.append({"id": cid, "existing": owners[cid], "incoming": incoming})
            else:
                owners[cid] = incoming

    additions: list[tuple[str, dict[str, Any]]] = []
    for dim_name, block in (sup.get("dimensions") or {}).items():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities") or []:
            if not isinstance(cap, dict) or not cap.get("id"):
                continue
            cid = str(cap["id"])
            if cid in owners:
                conflicts.append(
                    {
                        "id": cid,
                        "existing": owners[cid],
                        "incoming": f"starmap_supplement:{dim_name}",
                    }
                )
                continue
            owners[cid] = f"starmap_supplement:{dim_name}"
            additions.append((str(dim_name), cap))

    if conflicts:
        raise SupplementDeclarationConflict(conflicts)
    for dim_name, cap in additions:
        target = dims.setdefault(dim_name, {"name": dim_name, "capabilities": []})
        target.setdefault("capabilities", []).append(cap)


def _build_truth_report(cap_records: list[dict[str, Any]]) -> dict[str, Any]:
    """声明绑定与探针执行证据分开；builder 不执行探针，probe_live 恒为 0。"""
    real_probes = {
        "file_fresh", "file_nonempty", "json_field", "glob_count", "function_exists",
        "http_ready", "port_listen", "process_alive", "heartbeat_fresh",
    }
    total = len(cap_records)
    bound = sum(
        1 for cap in cap_records
        if cap.get("truth_source") and cap.get("owner") not in (None, "", "unknown_owner")
    )
    declared_live = existence_only = unknown_probe = 0
    checks_known = 0
    for cap in cap_records:
        hp = cap.get("health_probe")
        method = hp.get("method") if isinstance(hp, dict) else None
        if method in real_probes:
            declared_live += 1
        elif method == "file_exists":
            existence_only += 1
        else:
            unknown_probe += 1
        if isinstance(cap.get("711_checks"), dict):
            checks_known += 1

    binding_rate = round(bound / total, 3) if total else None
    evidence_health = {
        "status": "UNKNOWN",
        "truth_bound": bound,
        "binding_rate": binding_rate,
        "checks_711_known": checks_known,
        "checks_711_unknown": total - checks_known,
        "probe_declared_live": declared_live,
        "probe_existence_only": existence_only,
        "probe_unknown": unknown_probe,
        "probe_execution_status": "NOT_RUN",
        "probe_executed": 0,
        "probe_live": 0,
        "liveness_rate": None,
    }
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "capabilities": total,
        "truth_bound": bound,
        "binding_rate": binding_rate,
        "probe_live": 0,
        "probe_declared_live": declared_live,
        "probe_existence_only": existence_only,
        "probe_unknown": unknown_probe,
        "liveness_rate": None,
        "declared_liveness_rate": round(declared_live / total, 3) if total else None,
        "structural_health": {
            "status": "MEASURED",
            "capabilities": total,
            "note": "projection declaration count only; graph structure is scored by starmap_query",
        },
        "evidence_health": evidence_health,
        "note": "builder 只投影声明，不执行探针；probe_live=0，未执行证据为 UNKNOWN（ADR-0402 U2）",
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Build data/starmap/{nodes,edges}.jsonl")
    ap.add_argument(
        "--allow-shrink",
        action="store_true",
        help="承认图规模下降（旧图先整份留痕到 nodes_pre_shrink.jsonl）",
    )
    args = ap.parse_args(argv)

    root = _repo_root()
    cap_path = root / "config" / "capability_manifest.json"
    obs_path = root / "config" / "observability_manifest.json"
    starmap_doc = root / "docs" / "platform" / "SIQQIS_SELF_STARMAP.md"
    sig_path = root / "docs" / "platform" / "SIQQIS_ORRERY_SIGNAL_INVENTORY.md"
    out_dir = root / "data" / "starmap"
    nodes_path = out_dir / "nodes.jsonl"
    edges_path = out_dir / "edges.jsonl"

    for req in (cap_path, obs_path, starmap_doc):
        if not req.exists():
            print("missing input", req, file=sys.stderr)
            return 1

    sup_path = root / "config" / "starmap_supplement.json"
    try:
        cap_data = json.loads(cap_path.read_text(encoding="utf-8"))
        _validate_declaration_document(cap_data, str(cap_path))
        sup: dict[str, Any] = {}
        if sup_path.exists():
            sup = json.loads(sup_path.read_text(encoding="utf-8"))
            _validate_declaration_document(sup, str(sup_path))
        obs_data = json.loads(obs_path.read_text(encoding="utf-8"))
        _merge_supplement_declarations(cap_data, sup)
    except (OSError, UnicodeError, json.JSONDecodeError, StarmapDeclarationError) as exc:
        print(f"[starmap_projection] 星图声明损坏、冲突或不可读：{exc}", file=sys.stderr)
        return 1
    starmap_body = starmap_doc.read_text(encoding="utf-8")
    sig_body = sig_path.read_text(encoding="utf-8") if sig_path.exists() else ""

    # ── ADR-0380 × SIQQIS_SELF_STARMAP §4.2 · 形态门联动：product 域节点不产 ──────
    # 不加这条，product 域节点（实体在业务仓/已裁剪）会以「母仓孤儿」形态出现在星图上
    # ——「没做」与「不该由母仓做」同形，正是 ADR-0380 要治的病。读不到声明表就拒写：
    # 拒交一张把跨仓接缝当欠账的图。
    try:
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from utils.deployed_services import capability_node_scope as _node_scope
    except Exception as exc:  # noqa: BLE001
        print(
            f"[starmap_projection] 读不到部署形态声明表 deployed_services（{type(exc).__name__}: {exc}）"
            "→ 本轮拒写：product 域节点会被误画成母仓孤儿（SIQQIS_SELF_STARMAP §4.2）",
            file=sys.stderr,
        )
        return 1

    skipped_out_of_scope: list[str] = []

    capability_ids: set[str] = set()
    file_to_cap: dict[str, str] = {}
    cap_records: list[dict[str, Any]] = []  # keep for 2nd pass (edges)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    dims = cap_data.get("dimensions") or {}
    if isinstance(dims, dict):
        for _dn, block in dims.items():
            caps = (block or {}).get("capabilities") if isinstance(block, dict) else None
            if not isinstance(caps, list):
                continue
            for cap in caps:
                if not isinstance(cap, dict):
                    continue
                cid = cap.get("id")
                if not cid:
                    continue
                if _node_scope(str(cid)) != "mother":
                    skipped_out_of_scope.append(str(cid))
                    continue
                capability_ids.add(str(cid))
                cap_file = cap.get("file")
                if isinstance(cap_file, str) and cap_file:
                    file_to_cap[cap_file.replace("\\", "/")] = str(cid)
                cap_records.append(cap)
                nid = _stable_id("cap", str(cid))
                nodes.append(
                    {
                        "id": nid,
                        "kind": "capability",
                        "ref": str(cid),
                        "starmap_node_id": cap.get("starmap_node_id"),
                        "truth_source": cap.get("truth_source"),
                        "upstream_doc": cap.get("upstream_doc"),
                        "owner": cap.get("owner"),
                        "lifecycle": cap.get("lifecycle"),
                        "activation_state": cap.get("activation_state"),
                        "health_probe": cap.get("health_probe"),
                        "711_dim": str(cap.get("dimension") or "governance"),
                        "711_checks": _checks_or_unknown(cap),
                    }
                )

    # ── ADR-0402 U2：声明绑定与探针执行证据分开，不把方法声明冒充已执行活性。 ──
    truth_report = _build_truth_report(cap_records)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "truth_report.json").write_text(json.dumps(truth_report, ensure_ascii=False, indent=2), encoding="utf-8")

    # ───── 2nd pass · capability→capability 饲料链边（feeds / depends_on）─────
    # 从 downstream/upstream 匹配 (id) 或 (file path → cap id)
    # G.8 · projection v1.2 · 支持剥 `::anchor` 子锚 · 让 `file.py::submit_work` /
    # `file.py::_root` 等子锚 token 命中宿主文件 → 宿主 capability · 避免孤儿。
    def _resolve_target(token: str) -> str | None:
        t = str(token or "").replace("\\", "/").strip()
        if not t:
            return None
        if t in capability_ids:
            return t
        if t in file_to_cap:
            return file_to_cap[t]
        # 剥离 "<file>::<anchor>" / "<cap_id>::<anchor>" 子锚 · 回落到宿主
        if "::" in t:
            head = t.split("::", 1)[0].strip()
            if head in capability_ids:
                return head
            if head in file_to_cap:
                return file_to_cap[head]
        return None

    # G.7 · projection 多节点拓扑 · 让 capability 的 upstream/downstream 中
    # 未登记为 capability 的 URL 路由 / 模板 / docs / 源文件 / 数据产物 / 目录占位也建节点与边 ·
    # 避免新 manifest 大量落入 capability_orphan_in_starmap（ORDER-STARMAP-OPS-002 / v1.2）。
    _SOURCE_EXTS = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".mts")
    _TEMPLATE_EXTS = (".html", ".htm", ".jinja", ".jinja2", ".j2")
    _DATA_EXTS = (
        ".json",
        ".jsonl",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".csv",
        ".tsv",
        ".txt",
        ".log",
        ".lock",
        ".db",
        ".sqlite",
    )

    def _classify_nonref(token: str) -> tuple[str, str] | None:
        """Return (kind, ref) for non-capability token, or None to skip.
        kinds: route / template / doc / source_ref / data_artifact / source_dir
        """
        t = str(token or "").replace("\\", "/").strip()
        if not t:
            return None
        # 剥显式类型前缀 · route: / template: ··· 兼容两种格式（manifest 中 95 处 route: 前缀）
        if ":" in t:
            # 只有 prefix:/rest 这种格式才剥（避免误剥 url 里的 :port 等）
            parts = t.split(":", 1)
            if len(parts) == 2 and parts[0].isalpha() and parts[1].startswith("/"):
                t = parts[1].strip()
        # 剥子锚 · 保留宿主路径做分类（anchor 不自成节点 · 只在 ref 上标记）
        if "::" in t:
            t = t.split("::", 1)[0].strip()
            if not t:
                return None
        low = t.lower()
        # source_dir · 目录占位（粒度粗 · 是债务标记 · SMP-PROJ-05 排队还）
        if t.endswith("/"):
            return ("source_dir", t)
        # doc: markdown under docs/
        if low.endswith(".md") and (t.startswith("docs/") or "/docs/" in t):
            return ("doc", t)
        # template
        if any(low.endswith(ext) for ext in _TEMPLATE_EXTS):
            return ("template", t)
        # source_ref · 未登记 capability 的源文件占位
        if any(low.endswith(ext) for ext in _SOURCE_EXTS):
            return ("source_ref", t)
        # data_artifact · 配置 / 日志 / 状态 / 缓存等数据产物
        if any(low.endswith(ext) for ext in _DATA_EXTS):
            return ("data_artifact", t)
        # route · URL 路径（以 / 起始 · 非文件扩展）
        if t.startswith("/") and "." not in t.split("/")[-1]:
            return ("route", t)
        return None

    aux_nodes: dict[tuple[str, str], str] = {}  # (kind, ref) → node_id

    def _ensure_aux_node(kind: str, ref: str) -> str:
        key = (kind, ref)
        if key in aux_nodes:
            return aux_nodes[key]
        nid = _stable_id(kind, ref)
        nodes.append({"id": nid, "kind": kind, "ref": ref})
        aux_nodes[key] = nid
        return nid

    for cap in cap_records:
        cid = str(cap.get("id"))
        for ds in cap.get("downstream") or []:
            if not isinstance(ds, str):
                continue
            tgt = _resolve_target(ds)
            if tgt and tgt != cid:
                edges.append(
                    {
                        "id": _stable_id("edge", f"cap|{cid}|feeds|{tgt}"),
                        "kind": "feeds",
                        "from": cid,
                        "to": tgt,
                        "from_kind": "capability",
                        "to_kind": "capability",
                    }
                )
                continue
            cls = _classify_nonref(ds)
            if not cls:
                continue
            kind, ref = cls
            _ensure_aux_node(kind, ref)
            edge_kind = {
                "route": "exposes_route",
                "template": "renders_template",
                "doc": "depends_on_doc",
                "source_ref": "references_source",
                "data_artifact": "writes_data",
                "source_dir": "writes_dir",
            }[kind]
            edges.append(
                {
                    "id": _stable_id("edge", f"cap|{cid}|{edge_kind}|{ref}"),
                    "kind": edge_kind,
                    "from": cid,
                    "to": ref,
                    "from_kind": "capability",
                    "to_kind": kind,
                }
            )
        for up in cap.get("upstream") or []:
            if not isinstance(up, str):
                continue
            tgt = _resolve_target(up)
            if tgt and tgt != cid:
                edges.append(
                    {
                        "id": _stable_id("edge", f"cap|{cid}|depends_on|{tgt}"),
                        "kind": "depends_on",
                        "from": cid,
                        "to": tgt,
                        "from_kind": "capability",
                        "to_kind": "capability",
                    }
                )
                continue
            cls = _classify_nonref(up)
            if not cls:
                continue
            kind, ref = cls
            _ensure_aux_node(kind, ref)
            edge_kind = {
                "route": "consumed_from_route",
                "template": "consumed_from_template",
                "doc": "documented_by",
                "source_ref": "consumed_from_source",
                "data_artifact": "reads_data",
                "source_dir": "reads_dir",
            }[kind]
            edges.append(
                {
                    "id": _stable_id("edge", f"cap|{cid}|{edge_kind}|{ref}"),
                    "kind": edge_kind,
                    "from": cid,
                    "to": ref,
                    "from_kind": "capability",
                    "to_kind": kind,
                }
            )

    # ── ADR-0380 W4c · SSOT 喂数口：共享产物的写者必须进星图 ──────────────
    # 为何需要：`writes_data` 边原本只能由 capability 的 downstream 声明生成，而实测
    # 共享产物的 4 个写者文件一个都没登记成 capability（config/capability_manifest.json
    # 87 条记录里查不到）→ 星图对「谁写了这个文件」一律答不上（报告 §0 P5）。
    # 口径：写者文件已登记 capability → 边从 capability 出发；未登记 → 边从 source_ref
    # 出发并带 provenance="ssot_sink"，让读图的人能看出这条边的证据等级。
    # 写者清单只读 utils.writer_liveness.SHARED_ARTIFACT_SINKS，不在本文件另立一份；
    # 读不到就拒写：宁可不出图，也不交一张静默缺边的图（出口 fail-closed）。
    try:
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from utils.writer_liveness import SHARED_ARTIFACT_SINKS as _SINKS
    except Exception as exc:  # noqa: BLE001
        print(
            f"[starmap_projection] 读不到 SHARED_ARTIFACT_SINKS（{type(exc).__name__}: {exc}）"
            "→ 本轮拒写：星图若静默缺少 writes_data 边，就是拿一看起来正常的盲图当成果",
            file=sys.stderr,
        )
        return 1

    for art_rel, sink in sorted((_SINKS or {}).items()):
        art_ref = str(art_rel).replace("\\", "/")
        _ensure_aux_node("data_artifact", art_ref)
        for w in sorted(str(x) for x in (sink.get("writers") or [])):
            w_file = w.split("::")[0].strip().replace("\\", "/")
            if not w_file:
                continue
            cid = file_to_cap.get(w_file)
            if cid:
                frm, frm_kind, prov = cid, "capability", "manifest_capability"
            else:
                _ensure_aux_node("source_ref", w_file)
                frm, frm_kind, prov = w_file, "source_ref", "ssot_sink"
            edges.append(
                {
                    "id": _stable_id("edge", f"sink|{w}|{art_ref}"),
                    "kind": "writes_data",
                    "from": frm,
                    "to": art_ref,
                    "from_kind": frm_kind,
                    "to_kind": "data_artifact",
                    "provenance": prov,
                    "writer": w,
                }
            )

    panels = obs_data.get("panels") or []
    if isinstance(panels, list):
        for pan in panels:
            if not isinstance(pan, dict):
                continue
            pid = pan.get("panel_id")
            if not pid:
                continue
            if _node_scope(str(pid)) != "mother":
                skipped_out_of_scope.append(str(pid))
                continue
            pnid = _stable_id("panel", str(pid))
            nodes.append(
                {
                    "id": pnid,
                    "kind": "panel",
                    "ref": str(pid),
                    "starmap_node_id": pan.get("starmap_node_id"),
                    "signal_source": pan.get("signal_source"),
                    "capability_ref": pan.get("capability_ref"),
                    "owner": str(pan.get("owner") or "governance_panel"),
                    "lifecycle": str(pan.get("lifecycle") or "active"),
                    "711_dim": "governance",
                }
            )
            cref = pan.get("capability_ref")
            if cref and str(cref) in capability_ids:
                edges.append(
                    {
                        "id": _stable_id("edge", f"panel|{pid}|backs|{cref}"),
                        "kind": "observed_by",
                        "from": str(cref),
                        "to": str(pid),
                        "from_kind": "capability",
                        "to_kind": "panel",
                    }
                )

            # panel --consumes--> capability（via upstream_signals 文件匹配；
            # 格式 "<file>::<symbol>" 或纯 "<file>" 或纯 "<cap_id>"）
            for sig in pan.get("upstream_signals") or []:
                if not isinstance(sig, str):
                    continue
                token = sig.split("::", 1)[0].replace("\\", "/").strip()
                if not token:
                    continue
                tgt = None
                if token in capability_ids:
                    tgt = token
                elif token in file_to_cap:
                    tgt = file_to_cap[token]
                if tgt and tgt != cref:  # 不与 observed_by 重复
                    edges.append(
                        {
                            "id": _stable_id("edge", f"panel|{pid}|consumes|{tgt}"),
                            "kind": "consumes",
                            "from": str(pid),
                            "to": tgt,
                            "from_kind": "panel",
                            "to_kind": "capability",
                        }
                    )

    doc_refs: set[str] = set()
    for m in _DOC_LINK.findall(starmap_body):
        doc_path = m
        if doc_path in doc_refs:
            continue
        doc_refs.add(doc_path)
        dnid = _stable_id("doc", doc_path)
        nodes.append({"id": dnid, "kind": "doc", "ref": doc_path})

    # capability --documents--> doc（upstream_doc 命中 doc 节点）
    for cap in cap_records:
        ud = str(cap.get("upstream_doc") or "").replace("\\", "/").strip()
        if ud and ud in doc_refs:
            cid = str(cap.get("id"))
            edges.append(
                {
                    "id": _stable_id("edge", f"cap|{cid}|documents|{ud}"),
                    "kind": "documents",
                    "from": cid,
                    "to": ud,
                    "from_kind": "capability",
                    "to_kind": "doc",
                }
            )

    # G.9 · orrery signal 接线 · v1.3（2026-09-17 ref 口径修复）·
    # (a) 精化检测：排除"状态列=已接 且无 未接天体仪/设计提案" 的误伤行（北斗七星式）
    # (b) ref 口径：表格行取第 1 列信号名（剥 **）· 旧实现整行 markdown 文本当 ref
    #     （240 截断）且边端点用 hash snid——与全图「边端点=ref」口径不一 → 恒被孤儿误判
    # (c) 建 signal --proposes--> capability 边（优先 route→cap 反查）；否则 proposes_route
    if sig_body:
        route_to_cap: dict[str, str] = {}
        for e in edges:
            if e.get("kind") == "exposes_route":
                route_to_cap[str(e["to"])] = str(e["from"])
        _api_rx = re.compile(r"(/api/siqqis/[A-Za-z0-9_\-/]+)")
        for line in sig_body.splitlines():
            s = line.strip()
            if "/api/siqqis" not in s:
                continue
            if "未接" not in s and "设计提案" not in s:
                continue
            # markdown 表格行 · 第 5 列（索引 4）是"状态"
            if s.startswith("|"):
                cells = [c.strip() for c in s.strip("|").split("|")]
                status_cell = cells[4] if len(cells) >= 5 else ""
                # 状态=已接 · 且本行无"未接天体仪"/"设计提案" · 判为误伤（回退列措辞）
                if "已接" in status_cell and "未接天体仪" not in status_cell and "设计提案" not in s:
                    continue
            ref = _signal_ref_from_line(s)
            snid = _stable_id("signal", ref)
            nodes.append({"id": snid, "kind": "signal", "ref": ref})
            for api_raw in _api_rx.findall(s):
                api = api_raw.rstrip("/")
                target_cap = route_to_cap.get(api)
                if target_cap:
                    edges.append(
                        {
                            "id": _stable_id("edge", f"signal|{snid}|proposes|{target_cap}"),
                            "kind": "proposes",
                            "from": ref,
                            "to": target_cap,
                            "from_kind": "signal",
                            "to_kind": "capability",
                        }
                    )
                    continue
                _ensure_aux_node("route", api)
                edges.append(
                    {
                        "id": _stable_id("edge", f"signal|{snid}|proposes_route|{api}"),
                        "kind": "proposes_route",
                        "from": ref,
                        "to": api,
                        "from_kind": "signal",
                        "to_kind": "route",
                    }
                )

    def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )

    # 去重 · 按 stable id 保留首次出现顺序
    seen_node_ids: set[str] = set()
    nodes_dedup: list[dict[str, Any]] = []
    for n in nodes:
        nid = str(n.get("id") or "")
        if nid and nid not in seen_node_ids:
            seen_node_ids.add(nid)
            nodes_dedup.append(n)
    seen_edge_ids: set[str] = set()
    edges_dedup: list[dict[str, Any]] = []
    for e in edges:
        eid = str(e.get("id") or "")
        if eid and eid not in seen_edge_ids:
            seen_edge_ids.add(eid)
            edges_dedup.append(e)
    nodes = nodes_dedup
    edges = edges_dedup

    # 【防缩守卫】本产物不在 git 里，写坏就没有下一次可对账。上轮实测：上游
    # capability_manifest 被一次全量重建洗小时，这里从 1653 节点跟着变成 283，
    # 而当时没有任何一处出声。现在规模掉了就必须指名数字并显式放行。
    old_nodes, old_edges = _count_jsonl(nodes_path), _count_jsonl(edges_path)
    if old_nodes and len(nodes) < old_nodes:
        msg = (
            f"[starmap_projection] 拒写：本轮算出 nodes={len(nodes)} edges={len(edges)}，"
            f"而在盘已有 nodes={old_nodes} edges={old_edges}（少 {old_nodes - len(nodes)} 个节点）。"
        )
        if not args.allow_shrink:
            print(
                msg + " 先查上游 config/capability_manifest.json 是不是被洗小了；"
                "确认这是真缩减再加 --allow-shrink。",
                file=sys.stderr,
            )
            return 2
        (out_dir / "nodes_pre_shrink.jsonl").write_text(
            nodes_path.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8"
        )
        print(
            msg + f" 已按 --allow-shrink 放行，旧图留痕到 {out_dir / 'nodes_pre_shrink.jsonl'}",
            file=sys.stderr,
        )

    _write_jsonl(nodes_path, nodes)
    _write_jsonl(edges_path, edges)
    print(
        json.dumps(
            {
                "ok": True,
                "nodes": len(nodes),
                "edges": len(edges),
                "out": str(out_dir),
                "skipped_out_of_scope": sorted(skipped_out_of_scope),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
