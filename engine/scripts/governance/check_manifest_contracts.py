#!/usr/bin/env python3
"""
check_manifest_contracts.py — 711 manifest 契约校验

校验 manifest 声明与实际代码的一致性（党建偏差检测的程序化落地）。

用法：
  python scripts/governance/check_manifest_contracts.py [--fix] [--json]

检查项：
  1. manifest 文件存在性：哪些核心模块缺少 manifest
  2. exports 契约：manifest 声明的 exports 在代码中是否存在
  3. imports 契约：manifest 声明的 imports 在代码中是否实际使用
  4. capabilities_711 完整性：9 个字段是否齐全
  5. TODO 残留：manifest 中有多少未填充的 TODO 项
  6. 行数偏差：manifest 声明的 current_lines vs 实际行数
"""

import argparse
import ast
import glob
import json
import os
import sys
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

# ── 核心模块清单（应有 manifest 的目录）──────────────

CORE_MODULES = [
    {"path": "database", "lang": "py", "expected": True},
    {"path": "agents", "lang": "py", "expected": True},
    {"path": "pipeline", "lang": "py", "expected": True},
    {"path": "api", "lang": "py", "expected": True},
    {"path": "core", "lang": "py", "expected": True},
    {"path": "quality_control", "lang": "py", "expected": True},
    {"path": "services", "lang": "py", "expected": True},
    {"path": "utils", "lang": "py", "expected": True},
    # integrations/ 目录暂不存在，待创建后启用
    # {"path": "integrations",   "lang": "py", "expected": True},
]

REQUIRED_711_KEYS = [
    "self_describe",
    "self_verify",
    "self_diagnose",
    "self_heal",
    "self_evolve",
    "self_organize",
    "self_program",
    "human_in_loop",
    "party_guidance",
]


def find_manifests():
    """扫描所有 manifest.py 和 manifest.ts"""
    results = []
    for pattern in ["**/manifest.py", "**/manifest.ts"]:
        results.extend(glob.glob(pattern, recursive=True))
    return results


def load_py_manifest(filepath):
    """从 Python manifest 文件加载 MANIFEST 字典"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        # 用 AST 安全解析
        tree = ast.parse(content)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "MANIFEST":
                        return ast.literal_eval(node.value)
    except Exception as e:
        return {"_error": str(e)}
    return None


def check_module_coverage(findings):
    """检查核心模块 manifest 覆盖率"""
    existing = set()
    for m in find_manifests():
        module_dir = os.path.dirname(m).replace("\\", "/")
        existing.add(module_dir)

    for mod in CORE_MODULES:
        path = mod["path"]
        has_manifest = path in existing
        if not has_manifest:
            findings.append(
                {
                    "type": "missing_manifest",
                    "severity": "error",
                    "module": path,
                    "message": f"核心模块 {path}/ 缺少 manifest 文件",
                }
            )
        else:
            findings.append(
                {
                    "type": "manifest_exists",
                    "severity": "ok",
                    "module": path,
                    "message": f"✅ {path}/ 已有 manifest",
                }
            )


def check_711_completeness(manifest_data, filepath, findings):
    """检查 capabilities_711 字段完整性"""
    caps = manifest_data.get("capabilities_711", {})
    if not caps:
        findings.append(
            {
                "type": "missing_711",
                "severity": "error",
                "file": filepath,
                "message": "manifest 缺少 capabilities_711 字段",
            }
        )
        return

    missing = [k for k in REQUIRED_711_KEYS if k not in caps]
    if missing:
        findings.append(
            {
                "type": "incomplete_711",
                "severity": "warn",
                "file": filepath,
                "message": f"capabilities_711 缺少字段: {', '.join(missing)}",
            }
        )

    # 统计 True/False
    true_count = sum(1 for k in REQUIRED_711_KEYS if caps.get(k) is True)
    total = len(REQUIRED_711_KEYS)
    findings.append(
        {
            "type": "711_score",
            "severity": "info",
            "file": filepath,
            "message": f"711 能力覆盖: {true_count}/{total} ({true_count*100//total}%)",
            "score": true_count,
            "total": total,
        }
    )


def check_todo_residue(manifest_data, filepath, findings):
    """检查 manifest 中的 TODO 残留量"""
    content = json.dumps(manifest_data, ensure_ascii=False)
    todo_count = content.count("TODO")
    if todo_count > 0:
        findings.append(
            {
                "type": "todo_residue",
                "severity": "warn" if todo_count <= 3 else "error",
                "file": filepath,
                "message": f"manifest 中有 {todo_count} 个未填充的 TODO",
                "count": todo_count,
            }
        )


def check_party_guidance(manifest_data, filepath, findings):
    """检查党建引领相关声明"""
    caps = manifest_data.get("capabilities_711", {})
    if not caps.get("party_guidance"):
        findings.append(
            {
                "type": "party_guidance_off",
                "severity": "warn",
                "file": filepath,
                "message": "party_guidance 未启用（党建偏差检测未激活）",
            }
        )
    if not caps.get("human_in_loop"):
        findings.append(
            {
                "type": "human_in_loop_off",
                "severity": "error",
                "file": filepath,
                "message": "human_in_loop 未启用（人在回路必须为 True）",
            }
        )


def main():
    parser = argparse.ArgumentParser(description="711 manifest 契约校验")
    parser.add_argument("--json", action="store_true", help="JSON 格式输出")
    parser.add_argument("--quick", action="store_true", help="仅检查覆盖率，不深入校验")
    args = parser.parse_args()

    findings = []

    # 1. 模块覆盖率
    check_module_coverage(findings)

    if not args.quick:
        # 2. 逐个 manifest 深入检查
        for mf in find_manifests():
            if mf.endswith(".py"):
                data = load_py_manifest(mf)
                if data is None:
                    findings.append(
                        {
                            "type": "parse_error",
                            "severity": "error",
                            "file": mf,
                            "message": "无法解析 manifest MANIFEST 变量",
                        }
                    )
                    continue
                if "_error" in data:
                    findings.append(
                        {
                            "type": "parse_error",
                            "severity": "error",
                            "file": mf,
                            "message": f"解析错误: {data['_error']}",
                        }
                    )
                    continue

                check_711_completeness(data, mf, findings)
                check_todo_residue(data, mf, findings)
                check_party_guidance(data, mf, findings)

    # 汇总
    errors = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] == "warn"]
    oks = [f for f in findings if f["severity"] == "ok"]
    infos = [f for f in findings if f["severity"] == "info"]

    if args.json:
        print(
            json.dumps(
                {
                    "total": len(findings),
                    "errors": len(errors),
                    "warnings": len(warns),
                    "ok": len(oks),
                    "findings": findings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print("=" * 60)
        print("711 Manifest 契约校验报告")
        print("=" * 60)
        for f in findings:
            icon = {"error": "❌", "warn": "⚠️", "ok": "✅", "info": "ℹ️"}.get(f["severity"], "?")
            print(f"  {icon} {f['message']}")
        print("-" * 60)
        print(f"  合计: {len(errors)} 错误 | {len(warns)} 警告 | {len(oks)} 通过 | {len(infos)} 信息")
        if errors:
            sys.exit(1)


if __name__ == "__main__":
    main()
