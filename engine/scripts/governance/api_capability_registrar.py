"""
API 能力登记器 — 把 `code_routes → capability_manifest` 的登记工作批量化。

背景：声明漂移 C4（代码注册的 API 路由未登记进 capability_manifest）是系统性欠账，
每条路由手工登记成本高。本工具幂等地把每个含路由注册的 API 文件登记为一个
capability 条目，落在合法维度 `self_programming` 下、以 `domain=api_surface` 区分业务轴。

用法：
    python scripts/governance/api_capability_registrar.py --dry-run
    python scripts/governance/api_capability_registrar.py --apply

设计约束：
- 幂等：已登记过的 (source_file / capability id) 不重复添加
- 最小字段：id / file / type=module / tier=auxiliary / health_probe=file_exists
- 下游 downstream：保留前 5 条路由做证据锚（避免 manifest 膨胀）
- 只在 `dimensions.self_programming` 下以 `domain=api_surface` 追加，**不**自建越界维度桶
- **不**重写同桶其它能力的评分明细（只追加本域新增条目）
- 两轴正交：`dimension` 受 config/skill_tree_dimensions.json 的 12 维枚举约束，`domain` 自由
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

MANIFEST_PATH = _ROOT / "config" / "capability_manifest.json"

# 两轴正交：dimension 必须是 12 维枚举内的值（受扫描器值域门约束）；
# api_surface 是业务域不是能力性质，旧写法拿它当维度自建桶＝越界注入通道。
API_DIMENSION = "self_programming"
API_DOMAIN = "api_surface"

# 能力清单的唯一落盘口与守卫异常都在扫描器（ADR-0377 §11 D20：守卫装在入口上，
# 不是装在某一个写者身上）· import 不进来就该出声，不得静默回到自己 write_text。
from scripts.agent.capability_scanner import (  # noqa: E402
    MANIFEST_GUARD_ERRORS,
    write_manifest_file,
)

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "domain": "api_surface",
    "capabilities": [
        {
            "id": "api_capability_registrar",
            "type": "script",
            "tier": "auxiliary",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/governance/api_capability_registrar.py",
            },
            "upstream": ["scripts/governance/blind_spot_probe.py"],
            "downstream": ["config/capability_manifest.json"],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "CLI 治理脚本 (--dry-run / --apply) · 批量 code_routes → capability_manifest 登记 · "
                    "产物写 config/capability_manifest.json · 与 undeclared_capabilities_ledger / "
                    "blind_spot_probe / starmap_alignment_report 同治理链 · 无独立 governance REST。"
                    "SOP §八 C8 元元治理铁律已覆盖。"
                ),
            },
        }
    ],
}


_GENERIC_STEMS = {"endpoints", "router", "app", "routes", "api", "main"}


def _id_from_file(rel_path: str) -> str:
    """派生稳定 id；对太泛的 stem（如 endpoints）加父目录前缀避免全仓重名。

    api/video_task_endpoints.py -> video_task_endpoints
    events/endpoints.py         -> events_endpoints
    api_gateway/metrics/endpoints.py -> metrics_endpoints
    """
    p = Path(rel_path)
    stem = re.sub(r"[^a-zA-Z0-9_]", "_", p.stem).strip("_")
    if stem.lower() in _GENERIC_STEMS and p.parent.name:
        parent_token = re.sub(r"[^a-zA-Z0-9_]", "_", p.parent.name).strip("_")
        if parent_token:
            stem = f"{parent_token}_{stem}"
    return stem or "unknown_api_capability"


def _importers_of(source_file: str, *, limit: int = 3) -> list[str]:
    """按真实 import 图求上游：仓内哪些文件 import 了这个模块（限 limit 条，排序稳定）。

    为什么需要（2026-09-15 实测）：生成型条目（router/API 面）的 id 由运行时发现产生，
    源码里没有字面锚，人工补不了；只能由**生成器自己**按证据填——否则永远单侧。
    """
    try:
        import ast as _ast

        root = Path(__file__).resolve().parents[2]
        mod = source_file[: -len(".py")].replace("/", ".")
        if mod.endswith(".__init__"):
            mod = mod[: -len(".__init__")]
        mod_top = mod.split(".")[0]
        exact: set[str] = set()
        via_top: set[str] = set()
        skip = {".git", "__pycache__", "node_modules", "tmp", "_archive", "data", "site-packages"}
        for p in root.rglob("*.py"):
            if any(s in p.parts for s in skip):
                continue
            rel = p.relative_to(root).as_posix()
            if rel == source_file:
                continue
            try:
                tree = _ast.parse(p.read_text(encoding="utf-8-sig", errors="replace"))
            except SyntaxError:
                continue
            for n in _ast.walk(tree):
                names: list[str] = []
                if isinstance(n, _ast.Import):
                    names = [a.name for a in n.names]
                elif isinstance(n, _ast.ImportFrom) and not n.level and n.module:
                    names = [n.module]
                for nm in names:
                    if nm == mod or nm.startswith(mod + "."):
                        exact.add(rel)
                    elif mod_top and nm.split(".")[0] == mod_top:
                        # 顶层名匹配过宽（任何 import api_gateway.* 都会命中）——
                        # 故只作**无精确命中时的兜底**，不得与精确结果同级。
                        via_top.add(rel)
        # 先精确、无果才兜底
        return sorted(exact or via_top)[:limit]
    except Exception:  # noqa: BLE001 - 上游推断失败不得阻断注册
        return []


def _build_capability_entry(source_file: str, routes: list[str]) -> dict[str, Any]:
    routes_sorted = sorted(routes)
    return {
        "id": _id_from_file(source_file),
        "file": source_file,
        "type": "module",
        "tier": "auxiliary",
        "health_probe": {"method": "file_exists", "target": source_file},
        # 2026-09-15 修正：旧版把 upstream 写死为 []，于是**所有生成型 API 条目天生单侧**
        # （实测：3 条 dual_brain 路由条目 + 多个注册条目均因此“左右不同步”且无法从源码补）。
        # 现改为按**真实 import 图**填：谁 import 了这个 router 文件，谁就是它的上游。
        "upstream": _importers_of(source_file)[:3],
        "downstream": [f"route:{r}" for r in routes_sorted[:5]],
        "notes": f"{len(routes_sorted)} route(s) registered; top 5 listed",
    }


def _collect_unregistered() -> dict[str, list[str]]:
    """返回 {source_file: [route, ...]}，只含未登记的条目。"""
    from scripts.governance.blind_spot_probe import _extract_registered_routes

    code_routes = _extract_registered_routes()
    manifest_ids: set[str] = set()
    manifest_files: set[str] = set()
    manifest_text = ""
    if MANIFEST_PATH.exists():
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            for dim in manifest.get("dimensions", {}).values():
                for cap in dim.get("capabilities", []):
                    cid = cap.get("id", "")
                    if cid:
                        manifest_ids.add(cid)
                    cf = cap.get("file", "")
                    if cf:
                        manifest_files.add(cf)
            manifest_text = MANIFEST_PATH.read_text(encoding="utf-8", errors="replace")
        except Exception:
            pass

    unregistered: dict[str, list[str]] = {}
    for route, source_file in code_routes.items():
        route_stem = route.strip("/").replace("/", "_").replace("-", "_")
        if source_file in manifest_files or route_stem in manifest_ids:
            continue
        if source_file in manifest_text:
            continue
        unregistered.setdefault(source_file, []).append(route)
    return unregistered


def _ensure_api_surface_dimension(manifest: dict[str, Any]) -> dict[str, Any]:
    """API 表面条目落合法维度 self_programming，以 domain=api_surface 区分业务轴。

    旧写法自建 dims["api_surface"] 桶 → 越出 config/skill_tree_dimensions.json 的 12 维枚举，
    且属不经源码声明的注入通道（扫描器值域门管不到它）。两轴正交：dimension 受枚举约束、domain 自由。
    """
    dims = manifest.setdefault("dimensions", {})
    bucket = dims.get(API_DIMENSION)
    if not bucket:
        bucket = {
            "name": API_DIMENSION,
            "capabilities": [],
            "score": {"T1_exists": 0, "T2_healthy": 0, "T3_integrated": 0, "total": 0},
            "score_detail_lines": [],
        }
        dims[API_DIMENSION] = bucket
    bucket.setdefault("capabilities", [])
    return bucket


def _api_entries(bucket: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in bucket.get("capabilities", []) if c.get("domain") == API_DOMAIN]


def _existing_cap_ids(api_dim: dict[str, Any]) -> set[str]:
    return {c.get("id", "") for c in _api_entries(api_dim) if c.get("id")}


def _existing_cap_files(api_dim: dict[str, Any]) -> set[str]:
    return {c.get("file", "") for c in _api_entries(api_dim) if c.get("file")}


def apply_changes(dry_run: bool) -> dict[str, Any]:
    if not MANIFEST_PATH.exists():
        return {"ok": False, "error": "capability_manifest.json not found"}
    raw = MANIFEST_PATH.read_text(encoding="utf-8")
    manifest = json.loads(raw)

    unregistered = _collect_unregistered()
    api_dim = _ensure_api_surface_dimension(manifest)
    existing_ids = _existing_cap_ids(api_dim)
    existing_files = _existing_cap_files(api_dim)

    new_entries: list[dict[str, Any]] = []
    skipped: list[str] = []
    for source_file, routes in sorted(unregistered.items()):
        cap = _build_capability_entry(source_file, routes)
        cap["domain"] = API_DOMAIN
        if cap["id"] in existing_ids or cap["file"] in existing_files:
            skipped.append(source_file)
            continue
        new_entries.append(cap)
        existing_ids.add(cap["id"])
        existing_files.add(cap["file"])

    if new_entries and not dry_run:
        api_dim["capabilities"].extend(new_entries)
        # 只追加本域明细：整桶重写会把同桶其它能力的评分伪造成 T1=T2=T3=1
        api_dim.setdefault("score_detail_lines", []).extend(
            f"{c['id']}: T1=1 T2=1 T3=1 ({c['file']})" for c in new_entries
        )
        manifest["last_scan"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        stats = manifest.setdefault("scan_stats", {})
        stats["api_surface_capabilities"] = len(_api_entries(api_dim))
        # 【必须走统一落盘口】旧写法自己 write_text，于是扫描器上的 C2/C9 守卫对这本写者
        # 形同不存在（ADR-0377 §11 D20）。守卫只装在入口上才有意义。
        write_manifest_file(manifest)

    return {
        "ok": True,
        "dry_run": dry_run,
        "candidates": len(unregistered),
        "new_entries": len(new_entries),
        "skipped_existing": len(skipped),
        "sample_new": [c["id"] for c in new_entries[:8]],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="API 能力登记器")
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true", help="仅显示将要登记的条目，不改 manifest")
    g.add_argument("--apply", action="store_true", help="实际写入 manifest")
    args = parser.parse_args()
    try:
        result = apply_changes(dry_run=args.dry_run)
    except MANIFEST_GUARD_ERRORS as exc:
        # C9 / C2 守卫：指名病灶后以 rc=2 出声，不刷 traceback
        print(f"[api_capability_registrar] [GUARD-REJECT {type(exc).__name__}] {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
