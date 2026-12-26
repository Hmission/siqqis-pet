"""Cross-Server Router Mount Lint · ADR-0130

对每个跨服务迁移的 router 做双向对账：源 server 注释存在性 + 目标 server 注册可验证性。

用法：
    python scripts/governance/lint_cross_server_router_mount.py
    python scripts/governance/lint_cross_server_router_mount.py --verbose

SSOT of migration tracking table: docs/adr/ADR-0130-cross-server-router-mount-contract.md
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


# ── SSOT · 路由迁移清单 ──
# 每个迁移条目格式：(router_module, from_server, to_server, source_file, target_file, required_route_path)
# 条件 1: 源注释必须含 "已迁移到" + to_server
# 条件 2: target_file 内必须包含 router_module 字样（注册点）
# 条件 3: target_file 启动自检必须检 required_route_path
_MIGRATION_REGISTRY: List[Dict[str, Any]] = [
    {
        "router_module": "api.archive_endpoints",
        "from_server": "8000",
        "to_server": "8010",
        "source_file": "human_review/api/review_endpoints.py",
        "target_file": "human_review/api/archive_app.py",
        "required_route_path": "/api/archive/pages",
    },
    {
        "router_module": "api.billing_user_endpoints",
        "from_server": "8000",
        "to_server": "8060",
        "source_file": "human_review/api/review_endpoints.py",
        "target_file": "start_billing_server.py",
        "required_route_path": "/api/billing/me/summary",
    },
    {
        "router_module": "api.meiyu_endpoints",
        "from_server": "8000",
        "to_server": "8053",
        "source_file": "human_review/api/review_endpoints.py",
        "target_file": "start_meiyu_server.py",
        "required_route_path": "/api/meiyu",
    },
    {
        "router_module": "api.dazhi_endpoints",
        "from_server": "8000",
        "to_server": "8055",
        "source_file": "human_review/api/review_endpoints.py",
        "target_file": "start_lab_server.py",
        "required_route_path": "/api/dazhi",
    },
    {
        "router_module": "api.director_endpoints",
        "from_server": "8000",
        "to_server": "8055",
        "source_file": "human_review/api/review_endpoints.py",
        "target_file": "start_lab_server.py",
        "required_route_path": "/api/director",
    },
    {
        "router_module": "api.settings_online_users",
        "from_server": "8080",
        "to_server": "8060",
        "source_file": "api/settings_app.py",
        "target_file": "start_billing_server.py",
        "required_route_path": "/api/admin/online-users",
    },
]


def _read_text_safe(relpath: str) -> str:
    p = (REPO_ROOT / relpath)
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8")


def _check_source_comment(entry: Dict[str, Any]) -> Tuple[bool, str]:
    """件 1：源文件中是否存在含 '已迁移到' + to_server 的注释行"""
    text = _read_text_safe(entry["source_file"])
    if not text:
        return False, f"源文件 {entry['source_file']} 不存在"
    module = entry["router_module"]
    to_server = entry["to_server"]
    # 查找 router_module 相关的注释行（含 "已迁移到" 与 to_server）
    pattern = re.compile(
        rf"已迁移到.*?{re.escape(to_server)}", re.IGNORECASE
    )
    if pattern.search(text):
        return True, "OK"
    # 若没找到，检查是否还有 import/include 行未被注释（尚未迁出）
    active_import = re.compile(rf"^\s*(from|import)\s+{re.escape(module)}", re.MULTILINE).search(text)
    if active_import:
        return True, "ACTIVE"  # 尚未迁出，正常运行中
    return False, f"MISSING: 源文件无 '已迁移到 {to_server}' 注释，也未发现活跃 import"


def _check_target_registration(entry: Dict[str, Any]) -> Tuple[bool, str]:
    """件 2：目标文件是否包含 router_module 的注册点"""
    text = _read_text_safe(entry["target_file"])
    if not text:
        return False, f"目标文件 {entry['target_file']} 不存在"
    module = entry["router_module"]
    if module in text:
        return True, "OK"
    return False, f"MISSING: 目标文件未包含 {module}"


def _check_startup_selfcheck(entry: Dict[str, Any]) -> Tuple[bool, str]:
    """件 3：目标文件是否包含 required_route_path 的启动自检"""
    text = _read_text_safe(entry["target_file"])
    if not text:
        return False, "N/A (file missing)"
    route = entry["required_route_path"]
    if route in text:
        return True, "OK"
    return False, f"UNVERIFIED: 目标文件未包含 '{route}' 的启动自检"


def run_lint(verbose: bool = False) -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    passed = 0
    failed = 0
    warnings = 0

    for entry in _MIGRATION_REGISTRY:
        ok1, msg1 = _check_source_comment(entry)
        ok2, msg2 = _check_target_registration(entry)
        ok3, msg3 = _check_startup_selfcheck(entry)

        # 件 1 + 件 2 是硬必需；件 3 是警告
        hard_ok = ok1 and ok2
        if not hard_ok:
            failed += 1
        elif not ok3:
            warnings += 1
        else:
            passed += 1

        status = "PASS" if hard_ok and ok3 else ("WARN" if hard_ok and not ok3 else "FAIL")
        result = {
            "router_module": entry["router_module"],
            "from": entry["from_server"],
            "to": entry["to_server"],
            "status": status,
            "checks": {
                "source_comment": msg1,
                "target_registration": msg2,
                "startup_selfcheck": msg3,
            },
        }
        results.append(result)
        if verbose or status != "PASS":
            print(f"[{status}] {entry['router_module']} ({entry['from_server']} → {entry['to_server']})")
            print(f"       source_comment:      {msg1}")
            print(f"       target_registration: {msg2}")
            print(f"       startup_selfcheck:   {msg3}")

    summary = {
        "total": len(results),
        "passed": passed,
        "warnings": warnings,
        "failed": failed,
        "results": results,
    }
    return summary


def main():
    verbose = "--verbose" in sys.argv
    summary = run_lint(verbose=verbose)
    failures = summary["failed"]
    print(f"\n=== lint_cross_server_router_mount: {summary['passed']} PASS / {summary['warnings']} WARN / {failures} FAIL ===")
    # ADR-0130 §决策 3: 默认 warning-only 一周，不 exit(1)
    # 转 blocking 后改为: if failures: sys.exit(1)
    if failures and os.getenv("SIQQIS_LINT_MOUNT_BLOCKING", "").lower() in ("1", "true", "yes"):
        sys.exit(1)


if __name__ == "__main__":
    main()
