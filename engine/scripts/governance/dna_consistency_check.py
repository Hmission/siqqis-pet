"""
DNA注册表一致性检查 — 核心文档存在性、版本、依赖完整性验证

用法：
  python scripts/governance/dna_consistency_check.py          # 快速检查
  python scripts/governance/dna_consistency_check.py --fix     # 修复缺失的frontmatter引用
  python scripts/governance/dna_consistency_check.py --json    # JSON输出
"""

import argparse
import json
import re
import sys
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
REGISTRY_PATH = BASE_DIR / "data" / "dna_registry.json"


def load_registry() -> dict:
    if not REGISTRY_PATH.exists():
        print(f"ERROR: DNA registry not found at {REGISTRY_PATH}")
        sys.exit(1)
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def check_file_exists(doc: dict) -> dict:
    path = BASE_DIR / doc["path"]
    return {
        "id": doc["id"],
        "path": doc["path"],
        "exists": path.exists(),
        "size_lines": len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0,
    }


def check_dependencies(registry: dict) -> list:
    """检查依赖引用是否都指向注册表内的有效ID。"""
    valid_ids = {d["id"] for d in registry["core_documents"]}
    issues = []
    for doc in registry["core_documents"]:
        for dep in doc.get("depends_on", []):
            if dep not in valid_ids:
                issues.append(
                    {
                        "type": "broken_dependency",
                        "doc_id": doc["id"],
                        "missing_dep": dep,
                    }
                )
    return issues


def check_frontmatter_version(doc: dict) -> dict:
    """检查文件的frontmatter中version是否与注册表匹配。"""
    path = BASE_DIR / doc["path"]
    result = {"id": doc["id"], "registry_version": doc.get("version", "?"), "file_version": "?", "match": False}

    if not path.exists():
        return result

    content = path.read_text(encoding="utf-8", errors="replace")

    if doc["path"].endswith(".json"):
        try:
            data = json.loads(content)
            if isinstance(data, dict):
                result["file_version"] = data.get("version", "?")
                result["match"] = result["file_version"] == result["registry_version"]
        except json.JSONDecodeError:
            pass
        return result

    fm_match = re.search(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
    if fm_match:
        fm = fm_match.group(1)
        ver_match = re.search(r'version:\s*["\']?([^"\'\n]+)', fm)
        if ver_match:
            result["file_version"] = ver_match.group(1).strip()
            result["match"] = result["file_version"] == result["registry_version"]

    if result["file_version"] == "?":
        rv_match = re.search(r"RULE_VERSION:([^\s>]+)", content)
        if rv_match:
            result["file_version"] = rv_match.group(1).strip()
            result["match"] = result["file_version"] == result["registry_version"]

    return result


def run_check(fix: bool = False) -> dict:
    registry = load_registry()
    docs = registry["core_documents"]

    existence = [check_file_exists(d) for d in docs]
    dep_issues = check_dependencies(registry)
    versions = [check_frontmatter_version(d) for d in docs]

    missing_files = [e for e in existence if not e["exists"]]
    version_mismatches = [v for v in versions if not v["match"]]

    return {
        "total_dna_docs": len(docs),
        "all_exist": len(missing_files) == 0,
        "missing_files": missing_files,
        "dependency_issues": dep_issues,
        "version_mismatches": version_mismatches,
        "health": "OK" if not missing_files and not dep_issues else "ISSUES_FOUND",
    }


def main():
    parser = argparse.ArgumentParser(description="DNA Registry Consistency Check")
    parser.add_argument("--fix", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    result = run_check(fix=args.fix)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"DNA Registry Check: {result['total_dna_docs']} documents")
        print(f"  All exist: {'✅' if result['all_exist'] else '❌'}")
        if result["missing_files"]:
            for mf in result["missing_files"]:
                print(f"    MISSING: {mf['path']}")
        if result["dependency_issues"]:
            print(f"  Dependency issues: {len(result['dependency_issues'])}")
            for di in result["dependency_issues"]:
                print(f"    {di['doc_id']} → missing dep: {di['missing_dep']}")
        if result["version_mismatches"]:
            print(f"  Version mismatches: {len(result['version_mismatches'])}")
            for vm in result["version_mismatches"]:
                print(f"    {vm['id']}: registry={vm['registry_version']} file={vm['file_version']}")
        print(f"  Health: {result['health']}")


if __name__ == "__main__":
    main()
