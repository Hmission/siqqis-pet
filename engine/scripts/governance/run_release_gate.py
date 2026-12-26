#!/usr/bin/env python3
"""
run_release_gate.py — SIQQIS_CORE 发行基线闸口

目标：把“可安装、可启动、可健康检查、可对齐授权契约”收成一条
可本地执行、可 CI 挂载的最小发行 gate。

修改前置条件:
- 已读 docs/platform/SIQQIS_ENTERPRISE_RELEASE_BASELINE.md、config/release_profiles.json、commercial_release_manifest.json

修改约束:
- Gate 只验证发行基线，不替代全量业务回归；profile/max_class 以配置文件为准，不在脚本内硬编码发行边界
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List
from scripts.thinking.thinking_framework_pulse import suggest_for_context

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT_DIR = ROOT / "output"
PROFILES_PATH = ROOT / "config" / "release_profiles.json"
MANIFEST_PATH = ROOT / "scripts" / "governance" / "commercial_release_manifest.json"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from auth.license_contract import load_license_contract
from scripts.governance.check_commercial_release_paths import load_manifest, validate_manifest


@dataclass
class GateCheck:
    name: str
    ok: bool
    detail: str
    payload: Dict[str, Any] | None = None


def _load_profiles() -> Dict[str, Any]:
    return json.loads(PROFILES_PATH.read_text(encoding="utf-8"))


def _check_profile(profile: str) -> GateCheck:
    profiles = _load_profiles()
    data = profiles.get("profiles", {})
    if profile not in data:
        return GateCheck("profile", False, f"profile not found: {profile}")
    payload = data[profile]
    return GateCheck(
        "profile",
        True,
        f"{profile} (max_class={payload.get('max_class')}, status={payload.get('status')})",
        payload,
    )


def _check_manifest() -> GateCheck:
    data = load_manifest(MANIFEST_PATH)
    errors = validate_manifest(data)
    if errors:
        return GateCheck("manifest", False, "; ".join(errors))
    return GateCheck("manifest", True, f"{len(data.get('entries', []))} entries")


def _import_standalone_app():
    try:
        from siqqis_core.src.siqqis_core.api.serve import create_standalone_app

        return create_standalone_app
    except Exception:
        from siqqis_core.api.serve import create_standalone_app

        return create_standalone_app


def _check_runtime_health() -> GateCheck:
    create_standalone_app = _import_standalone_app()
    app = create_standalone_app()
    with TestClient(app) as client:
        health = client.get("/siqqis/health")
        if health.status_code != 200:
            return GateCheck("runtime_health", False, f"/siqqis/health -> {health.status_code}")
        admin = client.get("/siqqis/admin")
        if admin.status_code not in {200, 404}:
            return GateCheck("runtime_health", False, f"/siqqis/admin -> {admin.status_code}")
        payload = health.json()
        return GateCheck(
            "runtime_health",
            payload.get("status") == "ok",
            f"health ok, governance_score={payload.get('governance_score')}",
            payload,
        )


def _check_license_contract() -> GateCheck:
    contract = load_license_contract()
    summary = contract.to_summary()
    return GateCheck(
        "license_contract",
        True,
        f"{summary['sku']} env={summary['limits']['environments']} seat={summary['limits']['seats']}",
        summary,
    )


def _check_package_import() -> GateCheck:
    try:
        import siqqis_core.src.siqqis_core as repo_siqqis_core  # type: ignore

        version = getattr(repo_siqqis_core, "__version__", "unknown")
        return GateCheck("package_import", True, f"repo import ok (version={version})")
    except Exception as exc:
        return GateCheck("package_import", False, f"import failed: {exc}")


def _run_pytest() -> GateCheck:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests/platform/test_siqqis_core_release_baseline.py",
        "tests/dashboard/test_siqqis_core_siqqis_router_bridge.py",
        "-q",
    ]
    result = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    detail = (result.stdout or result.stderr).strip()
    if len(detail) > 500:
        detail = detail[:500] + "..."
    return GateCheck("pytest", result.returncode == 0, detail or f"exit={result.returncode}")


def run_gate(profile: str, include_pytest: bool) -> Dict[str, Any]:
    checks: List[GateCheck] = [
        _check_profile(profile),
        _check_manifest(),
        _check_package_import(),
        _check_runtime_health(),
        _check_license_contract(),
    ]
    if include_pytest:
        checks.append(_run_pytest())

    passed = all(check.ok for check in checks)
    report: Dict[str, Any] = {
        "timestamp": datetime.now().isoformat(),
        "profile": profile,
        "overall": "pass" if passed else "fail",
        "checks": [asdict(check) for check in checks],
    }
    if not passed:
        # 思考框架星图接线：release gate 红灯推荐 gate_diagnosis 节点
        # 锚: docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md §B
        report["recommended_framework_node"] = "gate_diagnosis"
        report["framework_hint"] = (
            "红灯先读门禁定义 · 问它担心什么 · " "python scripts/thinking/think_tool.py show gate_diagnosis"
        )
        context = " ".join(check.detail for check in checks if not check.ok)
        report["recommended_framework_nodes"] = suggest_for_context(context, top_n=2) if context else []
        report["framework_advisory"] = {
            "mode": "advisory",
            "hardening_ready": False,
            "note": "建议先观察 7 天误报率，再考虑硬门",
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SIQQIS_CORE release baseline gate.")
    parser.add_argument("--profile", default="enterprise-private", help="release profile name")
    parser.add_argument(
        "--with-pytest",
        action="store_true",
        help="also run the selected release smoke pytest suite",
    )
    parser.add_argument("--json-out", type=Path, help="optional JSON report path")
    args = parser.parse_args()

    report = run_gate(profile=args.profile, include_pytest=args.with_pytest)
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.json_out:
        out = args.json_out
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return 0 if report["overall"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
