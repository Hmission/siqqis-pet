"""
E9: 自动测试钩子 — return 时自动发现并运行关联测试。
Wave 48: 增加前端 build check、改动风险分级。
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_BASE = Path(__file__).resolve().parent.parent.parent


def _assess_blast_radius(changed_files: list) -> str:
    """评估改动风险等级。high: siqqis_core/ 或 governance_policy; medium: api/ 或 services/; 其他 low。"""
    for f in changed_files or []:
        p = f.replace("\\", "/")
        if p.startswith("siqqis_core/") or p == "config/governance_policy.json":
            return "high"
    for f in changed_files or []:
        p = f.replace("\\", "/")
        if p.startswith("api/") or p.startswith("services/"):
            return "medium"
    return "low"


def auto_test_hook(ctx: dict) -> dict | None:
    """仅在非治理 return 且有变更文件时触发。"""
    if ctx.get("source") == "governance":
        return None

    changed_files = ctx.get("changed_files")
    if not changed_files:
        return None

    try:
        from scripts.search.find_related_tests import diagnose_related_tests, find_tests_for_files

        tests = find_tests_for_files(changed_files)
        if not tests:
            diag = diagnose_related_tests(changed_files)
            return {
                "skipped": True,
                "reason": "no_related_tests",
                "mapping_status": diag.get("mapping_status", "unknown"),
                "unmapped": diag.get("unmapped", [])[:5],
                "risk_level": _assess_blast_radius(changed_files),
            }

        # 运行发现的测试（最多10个文件，超时60秒）
        test_paths = [str(_BASE / t) for t in tests[:10]]
        result = subprocess.run(
            ["python", "-m", "pytest"] + test_paths + ["-v", "--tb=line", "-q"],
            capture_output=True,
            text=True,
            cwd=str(_BASE),
            timeout=60,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )

        # 解析结果
        passed = failed = 0
        for line in result.stdout.splitlines():
            if "passed" in line:
                m = re.search(r"(\d+) passed", line)
                if m:
                    passed = int(m.group(1))
            if "failed" in line:
                m = re.search(r"(\d+) failed", line)
                if m:
                    failed = int(m.group(1))

        out = {
            "tests_found": len(tests),
            "tests_run": len(test_paths),
            "passed": passed,
            "failed": failed,
            "exit_code": result.returncode,
            "test_files": tests[:10],
            "risk_level": _assess_blast_radius(changed_files),
        }
        try:
            diag = diagnose_related_tests(changed_files)
            if diag.get("unmapped"):
                out["mapping_gaps"] = diag["unmapped"][:5]
        except Exception:  # noqa: BLE001 — 诊断永不阻断主流程
            pass

        # Wave 48: 前端 build check — 若变更含 .tsx/.ts/.css 则执行 tsc --noEmit
        has_frontend = any(p.endswith((".tsx", ".ts", ".css")) for p in (changed_files or []))
        if has_frontend:
            try:
                tsc = subprocess.run(
                    ["npx", "tsc", "--noEmit"],
                    cwd=str(_BASE / "human_review" / "web_ui"),
                    capture_output=True,
                    text=True,
                    timeout=60,
                    creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
                )
                if tsc.returncode != 0:
                    out["build_check"] = "failed"
                    out["build_errors"] = tsc.stderr or tsc.stdout or ""
                else:
                    out["build_check"] = "passed"
            except subprocess.TimeoutExpired:
                out["build_check"] = "timeout"
            except Exception as e:
                out["build_check"] = "error"
                out["build_errors"] = str(e)

        # Wave B: static URL 字面量 lint — 若变更含 HTML/Jinja 模板则跑 lint
        has_template = any(p.endswith((".html", ".jinja", ".j2")) for p in (changed_files or []))
        if has_template:
            try:
                lint_proc = subprocess.run(
                    ["python", str(_BASE / "scripts" / "governance" / "lint_static_url_helper.py"), "--json"],
                    capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
                )
                if lint_proc.returncode == 0:
                    lint_out = json.loads(lint_proc.stdout)
                    if lint_out.get("summary", {}).get("total_violations", 0) > 0:
                        out["static_lint_violations"] = lint_out["summary"]["total_violations"]
                        out["static_lint_detail"] = lint_out["violations"][:5]  # 只报前5
                else:
                    out["static_lint_error"] = lint_proc.stderr or lint_proc.stdout or ""
            except Exception as e:
                out["static_lint_error"] = str(e)

        # Wave T5: 本地 nginx 域级 static 反代对齐 lint（report-only）
        has_nginx_changes = any(p.replace("\\", "/").startswith("nginx/") for p in (changed_files or []))
        if has_template or has_nginx_changes:
            try:
                subprocess.run(
                    ["python", str(_BASE / "scripts" / "governance" / "lint_local_nginx_domain_static.py")],
                    capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
                )
                report_path = _BASE / "data" / "governance" / "local_nginx_static_audit.json"
                if report_path.exists():
                    report = json.loads(report_path.read_text(encoding="utf-8"))
                    if report.get("summary", {}).get("missing", 0) > 0:
                        out["nginx_static_lint_missing"] = report["summary"]["missing"]
                        missing = [k for k, v in report.get("results", {}).items()
                                   if v.get("status") == "missing"]
                        if missing:
                            out["nginx_static_lint_detail"] = missing
            except Exception as e:
                out["nginx_static_lint_error"] = str(e)

        # Wave I: 域级 static helper 正确性审计（misroute > 0 → exit=1）
        # 触发条件：模板变更 或 helper 脚本变更
        has_helper_change = any(p.replace("\\", "/").endswith("review_static_serving.py") for p in (changed_files or []))
        if has_template or has_helper_change:
            try:
                misroute_proc = subprocess.run(
                    ["python", str(_BASE / "scripts" / "governance" / "audit_domain_static_misroute.py"), "--strict"],
                    capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
                )
                if misroute_proc.returncode != 0:
                    out["domain_static_misroute_fail"] = True
                    audit_path = _BASE / "data" / "governance" / "domain_static_misroute_audit.json"
                    if audit_path.exists():
                        audit = json.loads(audit_path.read_text(encoding="utf-8"))
                        out["domain_static_misroute_count"] = audit.get("summary", {}).get("misroute", 0)
                        out["domain_static_misroute_detail"] = audit.get("misroute", [])[:5]
                    else:
                        out["domain_static_misroute_detail"] = misroute_proc.stdout[-500:]
            except Exception as e:
                out["domain_static_misroute_error"] = str(e)

        # Wave C: partial fetch origin audit — ADR-0125
        # 只在有 JS 或 HTML 改动时跑（软警告，不阻断）
        has_js_or_html = any(
            p.endswith(('.js', '.html')) for p in (changed_files or [])
        )
        if has_js_or_html:
            try:
                audit_proc = subprocess.run(
                    ["python", str(_BASE / "scripts" / "testing" / "audit_partial_fetch_origin.py"), "--json"],
                    capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
                )
                if audit_proc.returncode != 0:
                    try:
                        audit_result = json.loads(audit_proc.stdout)
                        out["partial_fetch_origin_violations"] = audit_result.get("violation_count", "?")
                        out["partial_fetch_origin_detail"] = audit_result.get("violations", [])[:5]
                    except Exception:
                        out["partial_fetch_origin_warn"] = "audit script error"
            except Exception as e:
                out["partial_fetch_origin_warn"] = str(e)

        return out

    except subprocess.TimeoutExpired:
        return {
            "error": "tests timed out (60s)",
            "risk_level": _assess_blast_radius(ctx.get("changed_files") or []),
        }
    except Exception as e:
        logger.warning("auto_test_hook failed: %s", e)
        return {
            "error": str(e),
            "risk_level": _assess_blast_radius(ctx.get("changed_files") or []),
        }
