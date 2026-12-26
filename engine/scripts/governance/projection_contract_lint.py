"""
projection_contract_lint.py — L2 业务智能体 projection_contract.json schema lint（W1-03 首版）

依 docs/platform/SIQQIS_BUSINESS_AGENT_AI_NATIVE_UPGRADE_SSOT.md v0.3 §三.2 字段表 +
config/schema/projection_contract.schema.json 做 JSON Schema 校验 + 语义兜底校验。

策略：
- jsonschema 可选依赖；缺失时降级为手写关键字段存在性校验（不丢严重检查）。
- 对 w0_skeleton 状态放行空数组，但必要 _meta / agent_id / rbac_callers 仍强制。
- 对 v1_production 及以上状态，rbac_callers / tool_whitelist 必须非空（allowlist 有意义）。
- 顺带校验 mdc_ref 文件存在、parent_version 格式、write_paths 不写入禁区。

CLI：
  python scripts/governance/projection_contract_lint.py              # 扫全部
  python scripts/governance/projection_contract_lint.py --pack dispatch.queue_strategy_pack.v1
  python scripts/governance/projection_contract_lint.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_PATH = PROJECT_ROOT / "config" / "schema" / "projection_contract.schema.json"
PACKS_ROOT = PROJECT_ROOT / "data" / "siqqis_core_capability_exports" / "capability_packs"

DENY_WRITE_PREFIXES = (".cursor/rules/", "config/rl/", "scripts/")


def _load_schema() -> Dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _try_jsonschema_validate(schema: Dict[str, Any], data: Dict[str, Any]) -> List[str]:
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return []
    errs: List[str] = []
    validator = jsonschema.Draft7Validator(schema)
    for err in validator.iter_errors(data):
        path = ".".join(str(p) for p in err.absolute_path) or "<root>"
        errs.append(f"schema[{path}]: {err.message}")
    return errs


_REQUIRED_TOP = [
    "_meta",
    "agent_id",
    "agent_kind",
    "version",
    "projected_from",
    "injected_artifacts",
    "distilled_notes",
    "tool_whitelist",
    "rbac_callers",
    "rbac_read_paths",
    "rbac_write_paths",
    "rbac_egress_allowlist",
    "rbac_pii_sensitivity",
    "max_steps",
    "max_tokens_per_episode",
    "refresh_policy",
    "revoke_conditions",
]


def _fallback_shape_check(data: Dict[str, Any]) -> List[str]:
    """jsonschema 缺失时的手写兜底校验。"""
    errs: List[str] = []
    for key in _REQUIRED_TOP:
        if key not in data:
            errs.append(f"shape: 缺必要顶层字段 '{key}'")
    meta = data.get("_meta") or {}
    for key in ("schema", "schema_version", "status", "capability_pack_ref", "agent_id", "mdc_ref"):
        if key not in meta:
            errs.append(f"shape: _meta 缺字段 '{key}'")
    return errs


def _semantic_check(pack_dir: Path, data: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    errs: List[str] = []
    warns: List[str] = []
    status = (data.get("_meta") or {}).get("status", "w0_skeleton")
    agent_id = data.get("agent_id")

    if status != "w0_skeleton":
        if not data.get("tool_whitelist"):
            errs.append(f"semantic[{agent_id}]: v1+ 状态 tool_whitelist 不得为空（L2 必须声明工具边界）")
        if not data.get("rbac_callers"):
            errs.append(f"semantic[{agent_id}]: rbac_callers 不得为空")
        if not data.get("rbac_write_paths"):
            warns.append(f"semantic[{agent_id}]: v1+ 通常需要至少 1 条可写路径（trace 落盘）")

    for wp in data.get("rbac_write_paths") or []:
        for deny in DENY_WRITE_PREFIXES:
            if wp.startswith(deny):
                errs.append(
                    f"semantic[{agent_id}]: rbac_write_paths 命中禁区前缀 '{deny}' （改 .cursor/rules/**、config/rl/**、scripts/** 须 king/奴家，不投业务智能体）：{wp}"
                )
    mdc_ref = (data.get("_meta") or {}).get("mdc_ref")
    if mdc_ref and not (PROJECT_ROOT / mdc_ref).exists():
        warns.append(f"semantic[{agent_id}]: mdc_ref 指向文件不存在：{mdc_ref}")

    parent = data.get("parent_version")
    version = data.get("version", "")
    if parent is not None and isinstance(parent, str):
        if not parent.startswith("v") or not parent[1:].isdigit():
            errs.append(f"semantic[{agent_id}]: parent_version 非法 '{parent}'（应 'v<整数>' 或 null）")
        elif version.startswith("v") and version[1:].isdigit():
            if int(version[1:]) <= int(parent[1:]):
                errs.append(f"semantic[{agent_id}]: version '{version}' 必须大于 parent_version '{parent}'")

    cap_ref = (data.get("_meta") or {}).get("capability_pack_ref") or ""
    if cap_ref and cap_ref != pack_dir.name:
        warns.append(f"semantic[{agent_id}]: _meta.capability_pack_ref '{cap_ref}' 与目录名 '{pack_dir.name}' 不一致")

    return errs, warns


def lint_single(contract_path: Path, schema: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    try:
        data = json.loads(contract_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return False, {"path": str(contract_path), "errors": [f"json_decode: {exc}"], "warnings": []}
    schema_errs = _try_jsonschema_validate(schema, data)
    if not schema_errs:
        schema_errs = _fallback_shape_check(data)
    sem_errs, sem_warns = _semantic_check(contract_path.parent, data)
    all_errs = schema_errs + sem_errs
    ok = len(all_errs) == 0
    return ok, {
        "path": str(contract_path.relative_to(PROJECT_ROOT)),
        "agent_id": data.get("agent_id"),
        "status": (data.get("_meta") or {}).get("status"),
        "errors": all_errs,
        "warnings": sem_warns,
    }


def scan_all(pack_filter: str | None = None) -> Tuple[bool, List[Dict[str, Any]]]:
    if not PACKS_ROOT.exists():
        return True, []
    schema = _load_schema()
    reports: List[Dict[str, Any]] = []
    ok_all = True
    for pack_dir in sorted(PACKS_ROOT.iterdir()):
        if not pack_dir.is_dir():
            continue
        if pack_filter and pack_dir.name != pack_filter:
            continue
        contract = pack_dir / "projection_contract.json"
        if not contract.exists():
            continue
        ok, rep = lint_single(contract, schema)
        ok_all = ok_all and ok
        reports.append(rep)
    return ok_all, reports


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="projection_contract.json schema + 语义 lint（W1-03 首版）")
    parser.add_argument("--pack", default=None, help="仅跑指定 capability_pack 目录名")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    parser.add_argument("--strict-warn", action="store_true", help="警告升级为错误")
    args = parser.parse_args(argv)

    ok, reports = scan_all(pack_filter=args.pack)
    if args.strict_warn:
        for r in reports:
            if r.get("warnings"):
                r["errors"].extend([f"(warn->err) {w}" for w in r["warnings"]])
                r["warnings"] = []
                ok = False

    if args.json:
        print(json.dumps({"ok": ok, "count": len(reports), "reports": reports}, ensure_ascii=False, indent=2))
    else:
        print(f"scanned {len(reports)} pack(s)")
        for r in reports:
            status = "OK" if not r["errors"] else "FAIL"
            print(f"[{status}] {r['agent_id']} @ {r['path']} (status={r['status']})")
            for e in r["errors"]:
                print(f"   - err: {e}")
            for w in r["warnings"]:
                print(f"   - warn: {w}")
        print("[ok] projection_contract_lint PASS" if ok else "[fail] projection_contract_lint FAIL")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())
