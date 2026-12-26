#!/usr/bin/env python3
"""观测面自证机检 · 三段（A 静态 / B 活体 / C 台账）。

SSOT: docs/platform/SIQQIS_OBSERVABILITY_SELF_EVIDENCE_UPGRADE_PLAN.md §3 §4 W0
契约: 三条铁律
  O1 自证    —— 结论非空 ⇒ 证据非空；证据空 ⇒ 必须带 empty_reason
  O2 溯源 —— 每个星图 panel 必须有 surface_kind，projected 者还须有 data_source/writer/max_age_sec
  O3 陈旧即失效 —— 真源 mtime 超 max_age_sec ⇒ 读数必须显式 stale

三段职责（不重复实现，各管一段）：
  A 静态：AST 扫「变量计数 + 字面空明细」与「整块写死」两类签名 —— 离线、可进 pre-commit
  B 活体：对运行中 openapi 的观测端点跑三条不变量 —— 需服务，进 PATROL
  C 台账：manifest panel ↔ 契约表 ↔ 盘上真源 三方对账 —— 离线、可进 pre-commit

用法:
  python scripts/governance/observability_surface_check.py --static
  python scripts/governance/observability_surface_check.py --manifest
  python scripts/governance/observability_surface_check.py --live --base-url http://127.0.0.1:8888
  python scripts/governance/observability_surface_check.py --all --json
退出码: 0=通过；1=违反契约；2=环境不可用（INPUT_BAD，不静默放行）
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
import time
import urllib.request
from pathlib import Path

try:
    import sys as _g
    for _s in (_g.stdout, _g.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = ROOT / "config" / "observability_surface_contract.json"
MANIFEST_PATH = ROOT / "config" / "observability_manifest.json"
SCAN_DIRS = ("siqqis_core/src/siqqis_core/api", "siqqis_core/src/siqqis_core/services/siqqis")

COUNT_KEYS = ("total", "count", "num", "size")
DETAIL_KEYS = ("list", "items", "recent", "signals", "evidence", "entries",
               "records", "rows", "samples", "relations", "tiers", "nodes", "edges")
DECLARED_KEYS = ("empty_reason", "empty_message_cn", "data_source", "stale", "unavailable", "reason")

MANDATORY = ("surface_kind",)
PROJECTED_MANDATORY = ("data_source", "writer", "max_age_sec")
SURFACE_KINDS = ("projected", "registered", "client_rendered")

ALERT_VALS = {"alert", "engage", "block", "deny", "blocked", "quarantine", "critical", "warning"}
CLIENT_LIST_KEYS = ("signals", "evidence", "items", "details", "hits", "findings", "list", "recent")
REASON_KEYS = ("reason", "empty_reason", "empty_message_cn", "data_source", "source_meta",
               "note", "notes", "error", "degraded", "stale", "unavailable", "hint",
               "freshness_basis", "sources_available")


# ---------- 输出 ----------

def _emit(ok: bool, sections: list, payload: dict, as_json: bool, bad_input: bool = False) -> int:
    payload["ok"] = ok and not bad_input
    payload["input_bad"] = bad_input
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for line in sections:
            print(line)
        print("=>", "PASS" if payload["ok"] else ("INPUT_BAD" if bad_input else "FAIL"))
    if bad_input:
        return 2
    return 0 if payload["ok"] else 1


def _load_contract() -> tuple[dict, str]:
    if not CONTRACT_PATH.is_file():
        return {}, f"契约表不存在: {CONTRACT_PATH}"
    try:
        data = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {}, f"契约表不是合法 JSON: {type(e).__name__}: {e}"
    if data.get("schema") != "siqqis_core.observability_surface_contract.v1":
        return {}, f"契约表 schema={data.get('schema')!r} ≠ siqqis_core.observability_surface_contract.v1"
    if not isinstance(data.get("panels"), dict):
        return {}, "契约表缺 panels 对象"
    return data, ""


# ---------- A 静态 ----------

def _is_count_key(k: str) -> bool:
    kl = k.lower()
    return kl in COUNT_KEYS or kl.endswith("_count")


def _is_detail_key(k: str) -> bool:
    kl = k.lower()
    return any(t in kl for t in DETAIL_KEYS)


def _empty_literal(node) -> str:
    if isinstance(node, ast.List) and not node.elts:
        return "[]"
    if isinstance(node, ast.Dict) and not node.keys:
        return "{}"
    return ""


def _enclosing_func(tree: ast.AST, lineno: int) -> str:
    """最内层包含该行的函数名（起点头最大者）。"""
    best, best_start = "", -1
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(n, "end_lineno", n.lineno)
            if n.lineno <= lineno <= end and n.lineno > best_start:
                best, best_start = n.name, n.lineno
    return best


def scan_static() -> tuple[list, list]:
    """返回 (offenders, scanned_files)。offender = {file, line, rule, detail}。"""
    offenders: list = []
    scanned: list = []
    for d in SCAN_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for fp in sorted(base.rglob("*.py")):
            if "__pycache__" in fp.parts:
                continue
            try:
                src = fp.read_text(encoding="utf-8-sig", errors="replace")
                tree = ast.parse(src)
            except SyntaxError:
                continue
            rel = fp.relative_to(ROOT).as_posix()
            scanned.append(rel)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Dict):
                    continue
                pairs = [(k.value, v) for k, v in zip(node.keys, node.values)
                         if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                if len(pairs) < 2:
                    continue
                declared = any(k in DECLARED_KEYS for k, _ in pairs)
                if declared:
                    continue
                var_counts = [k for k, v in pairs
                              if _is_count_key(k) and not isinstance(v, ast.Constant)]
                literal_zero = [k for k, v in pairs
                                if _is_count_key(k) and isinstance(v, ast.Constant)
                                and v.value == 0 and not isinstance(v.value, bool)]
                empty_details = [(k, _empty_literal(v)) for k, v in pairs
                                 if _is_detail_key(k) and _empty_literal(v)]
                if var_counts and empty_details:
                    offenders.append({
                        "file": rel, "line": node.lineno, "rule": "R1",
                        "detail": f"变量计数{var_counts} + 字面空明细{empty_details}",
                        "func": _enclosing_func(tree, node.lineno),
                    })
                elif literal_zero and empty_details and len(pairs) >= 3:
                    offenders.append({
                        "file": rel, "line": node.lineno, "rule": "R2",
                        "detail": f"整块写死: 计数{literal_zero} 明细{empty_details}",
                        "func": _enclosing_func(tree, node.lineno),
                    })
    return offenders, scanned


def check_static(contract: dict) -> tuple[list, list, list]:
    """返回 (fail, legacy_reported, scanned)。"""
    offenders, scanned = scan_static()
    baseline = {(b.get("file"), int(b.get("line", 0))) for b in contract.get("static_baseline", [])}
    fail, legacy = [], []
    for o in offenders:
        key = (o["file"], o["line"])
        line = f'{o["file"]}:{o["line"]} [{o["rule"]}] {o["detail"]}'
        if key in baseline:
            legacy.append(line)
        else:
            fail.append(line)
    return fail, legacy, scanned


# ---------- B 活体 ----------

def _fetch(url: str, timeout: int = 25):
    r = urllib.request.urlopen(url, timeout=timeout)
    return json.loads(r.read().decode("utf-8", "replace"))


def _walk_invariants(obj, path: str, out: list, depth: int = 0) -> None:
    if depth > 7:
        return
    if isinstance(obj, dict):
        cnt = [(k, v) for k, v in obj.items()
               if isinstance(k, str) and _is_count_key(k)
               and isinstance(v, int) and not isinstance(v, bool) and v > 0]
        if cnt:
            empties = [k for k, v in obj.items()
                       if isinstance(k, str) and isinstance(v, list) and not v
                       and any(t in k.lower() for t in DETAIL_KEYS)]
            if empties:
                out.append(f"{path} 计数{cnt[:2]} 但明细空 {empties}")
        for vk in ("verdict", "posture", "mode"):
            v = obj.get(vk)
            if isinstance(v, str) and v.lower() in ALERT_VALS:
                sigs = [k for k in CLIENT_LIST_KEYS
                        if isinstance(obj.get(k), list) and not obj.get(k)]
                if sigs and not obj.get("empty_reason"):
                    out.append(f"{path}.{vk}={v!r} 但 {sigs} 空且无 empty_reason")
        for k, v in obj.items():
            _walk_invariants(v, f"{path}.{k}", out, depth + 1)
    elif isinstance(obj, list) and obj and depth < 3:
        _walk_invariants(obj[0], f"{path}[0]", out, depth + 1)


def _silent_zero(obj) -> bool:
    """全零/全空且无任何原因声明 —— O1 的第三形态（静默零）。"""
    if not isinstance(obj, dict):
        return False
    if any(k in obj for k in REASON_KEYS):
        return False
    nums, lists, flags = [], [], []

    def walk(o, depth=0):
        if depth > 3:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, bool):
                    if v and k not in ("ok", "success"):
                        flags.append(k)
                elif isinstance(v, (int, float)):
                    nums.append(v)
                elif isinstance(v, list):
                    lists.append(len(v))
                walk(v, depth + 1)
        elif isinstance(o, list):
            for x in o[:3]:
                walk(x, depth + 1)

    walk(obj)
    return not any(nums) and not any(lists) and not flags


def check_live(base_url: str, contract: dict) -> tuple[list, list, list]:
    """返回 (fail, unreachable, probed)。"""
    base = base_url.rstrip("/")
    try:
        spec = _fetch(base + "/openapi.json", timeout=20)
    except Exception as e:  # noqa: BLE001
        return [], [f"{base}/openapi.json 不可达: {type(e).__name__}: {e}"], []
    kw = tuple(contract.get("live_path_keywords") or ())
    paths = [p for p, ops in (spec.get("paths") or {}).items()
             if isinstance(ops, dict) and "get" in ops and "{" not in p
             and (not kw or any(k in p.lower() for k in kw))]
    fail, unreachable, probed = [], [], []
    for p in sorted(paths):
        try:
            data = _fetch(base + p)
        except Exception as e:  # noqa: BLE001
            unreachable.append(f"{p} {type(e).__name__}: {str(e)[:100]}")
            continue
        probed.append(p)
        viol: list = []
        _walk_invariants(data, "", viol)
        if _silent_zero(data):
            viol.append("静默全零（无 empty_reason/data_source 声明）")
        fail.extend(f"{p} | {x}" for x in viol)
    return fail, unreachable, probed


# ---------- C 台账 ----------

def check_manifest(contract: dict) -> tuple[list, list, int]:
    """返回 (fail, legacy_reported, panel_count)。"""
    if not MANIFEST_PATH.is_file():
        return ["observability_manifest.json 不存在"], [], 0
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"observability_manifest.json 不是合法 JSON: {type(e).__name__}"], [], 0
    panels = manifest.get("panels")
    if not isinstance(panels, list):
        return ["observability_manifest.json 缺 panels 列表"], [], 0
    entries = contract.get("panels") or {}
    baseline = set(contract.get("manifest_baseline") or [])
    fail, legacy = [], []
    for p in panels:
        pid = str(p.get("panel_id") or "")
        if not pid:
            fail.append("panel 缺 panel_id")
            continue
        ent = entries.get(pid)
        if not ent:
            (legacy if pid in baseline else fail).append(f"{pid} 无契约条目")
            continue
        kind = ent.get("surface_kind")
        if kind not in SURFACE_KINDS:
            fail.append(f"{pid} surface_kind={kind!r} 不在 {SURFACE_KINDS}")
            continue
        if kind in ("projected", "client_rendered"):
            if ent.get("data_source") is None:
                fail.append(f"{pid} {kind} 缺 data_source")
            if kind == "projected":
                for k in ("writer", "max_age_sec"):
                    if ent.get(k) is None:
                        fail.append(f"{pid} projected 缺 {k}")
            ds = str(ent.get("data_source") or "")
            if ds.startswith("code:"):
                ds = ds[len("code:"):]
            # endpoint: 前缀免路径校验（活体由 B 段覆盖）；其余一律当路径核存在
            if ds and not ds.startswith("endpoint:"):
                target = ROOT / ds.rstrip("/")
                if not target.exists():
                    fail.append(f"{pid} data_source 不存在: {ds}")
                elif kind == "projected":
                    max_age = int(ent.get("max_age_sec") or 0)
                    # max_age_sec=0 = 明确声明「请求时投影，无陈旧门」；>0 才核 mtime
                    if max_age > 0 and target.is_file():
                        age = time.time() - target.stat().st_mtime
                        if age > max_age:
                            fail.append(f"{pid} data_source 超龄: {int(age)}s > {max_age}s")
        else:
            if not (ent.get("notes") or ent.get("reason")):
                fail.append(f"{pid} registered 缺 notes/reason")
    panel_ids = {str(p.get("panel_id")) for p in panels}
    for pid in entries:
        if pid not in panel_ids:
            fail.append(f"契约条目 {pid} 在 manifest 中不存在（幽灵条目）")
    for pid in baseline:
        if pid in entries:
            legacy.append(f"{pid} 已有契约条目，应从 manifest_baseline 删行")
        elif pid not in panel_ids:
            fail.append(f"baseline 条目 {pid} 既无契约也无面板（失效基线未清）")
    return fail, legacy, len(panels)


# ---------- main ----------

def main() -> int:
    ap = argparse.ArgumentParser(description="观测面自证机检")
    ap.add_argument("--static", action="store_true", help="A 段：静态签名扫描")
    ap.add_argument("--live", action="store_true", help="B 段：活体不变量")
    ap.add_argument("--manifest", action="store_true", help="C 段：台账对账")
    ap.add_argument("--all", action="store_true", help="三段全跑")
    ap.add_argument("--base-url", default="http://127.0.0.1:8888")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not (args.static or args.live or args.manifest or args.all):
        ap.print_help()
        return 2

    contract, err = _load_contract()
    if err:
        return _emit(False, [], {"error": err}, args.json, bad_input=True)

    sections, payload = [], {}
    do_static = args.static or args.all
    do_live = args.live or args.all
    do_manifest = args.manifest or args.all

    if do_static:
        fail, legacy, scanned = check_static(contract)
        sections.append(f"[A 静态] 扫描 {len(scanned)} 文件 · 违反 {len(fail)} · 基线内 {len(legacy)}")
        for x in fail:
            sections.append("  FAIL " + x)
        for x in legacy:
            sections.append("  legacy " + x)
        payload["static"] = {"fail": fail, "legacy": legacy, "scanned": len(scanned)}

    if do_live:
        fail, unreachable, probed = check_live(args.base_url, contract)
        sections.append(f"[B 活体] 探测 {len(probed)} 端点 · 违反 {len(fail)} · 不可达 {len(unreachable)}")
        for x in fail:
            sections.append("  FAIL " + x)
        for x in unreachable:
            sections.append("  UNREACHABLE " + x)
        payload["live"] = {"fail": fail, "unreachable": unreachable, "probed": len(probed)}

    if do_manifest:
        fail, legacy, n = check_manifest(contract)
        sections.append(f"[C 台账] 面板 {n} · 违反 {len(fail)} · 基线内 {len(legacy)}")
        for x in fail:
            sections.append("  FAIL " + x)
        for x in legacy:
            sections.append("  legacy " + x)
        payload["manifest"] = {"fail": fail, "legacy": legacy, "panels": n}

    bad = False
    ok = True
    if do_live and not payload["live"]["probed"] and payload["live"]["unreachable"]:
        bad = True
    for key in ("static", "live", "manifest"):
        if key in payload and payload[key]["fail"]:
            ok = False
    return _emit(ok, sections, payload, args.json, bad_input=bad)


if __name__ == "__main__":
    sys.exit(main())