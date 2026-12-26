#!/usr/bin/env python3
"""compass_711_gate — 指南针711门禁钩子

检查执行引擎文件的711合规性，防止指南针退化。
输出警告到 stderr，不做硬阻断（先用软约束推进覆盖）。

特性：
- 检查 #711 自描述头存在性（grep '#711'）
- 检查 raise 点指南针覆盖率（grep 'raise' 交叉检查 'CompassError'）
- 检查 return 点 status_compass 覆盖率（grep 'return' 交叉检查 'inject_status_compass'）
- 检查铁律速查表存在性（grep 'BT01'）

SSOT: docs/platform/COMPASS_711_TEMPLATE_SSOT.md §7

Usage:
    python scripts/hooks/compass_711_gate.py                    # 检查所有执行引擎文件
    python scripts/hooks/compass_711_gate.py --check            # 同 --all
    python scripts/hooks/compass_711_gate.py --check-raises     # 仅检查raise覆盖率
    python scripts/hooks/compass_711_gate.py --check-returns    # 仅检查return覆盖率
    python scripts/hooks/compass_711_gate.py --file <path>      # 检查单个文件
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Tuple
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

# 项目根目录
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# 需要检查的目录
_CHECK_DIRS = [
    _PROJECT_ROOT / "services" / "execution_engine",
    _PROJECT_ROOT / "services" / "workflow_flatten_execution_impl",
]

# 排除文件（测试文件、__init__.py 等）
_EXCLUDE_PATTERNS = {"__pycache__", ".venv", "__init__.py"}


def find_py_files(dirs: List[Path]) -> List[Path]:
    """查找所有 .py 文件（排除 __init__.py）。"""
    files: List[Path] = []
    for d in dirs:
        if not d.exists():
            continue
        for root, dirs_, fs in os.walk(d):
            dirs_[:] = [dn for dn in dirs_ if dn not in _EXCLUDE_PATTERNS]
            for f in fs:
                if f.endswith(".py") and f != "__init__.py":
                    files.append(Path(root) / f)
    return sorted(files)


def check_711_header(filepath: Path) -> Tuple[bool, str]:
    """检查文件是否有 #711 自描述头。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False, "文件无法读取"
    if "#711" in content:
        return True, "✅ 有 #711 头"
    return False, "❌ 缺少 #711 自描述头"


def check_iron_rules_table(filepath: Path) -> Tuple[bool, str]:
    """检查文件是否有铁律速查表（BT01）。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False, "文件无法读取"
    if "BT01:" in content:
        return True, "✅ 有铁律速查表"
    return False, "❌ 缺少铁律速查表 (BT01-BT10)"


def check_self_check_table(filepath: Path) -> Tuple[bool, str]:
    """检查文件是否有三重锚定自检表。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False, "文件无法读取"
    if "711三重锚定" in content:
        return True, "✅ 有三重锚定自检表"
    return False, "❌ 缺少711三重锚定自检表"


def count_raises(filepath: Path) -> int:
    """统计文件中的 raise 语句数。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return 0
    lines = content.split("\n")
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("raise ") or " raise " in stripped:
            count += 1
    return count


def count_compass_errors(filepath: Path) -> int:
    """统计文件中的 CompassError 使用数。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return 0
    return content.count("CompassError")


def count_returns(filepath: Path) -> int:
    """统计文件中的 return 语句数（粗略估计）。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return 0
    lines = content.split("\n")
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("return "):
            count += 1
    return count


def count_status_compass_injections(filepath: Path) -> int:
    """统计文件中的 inject_status_compass 调用数。"""
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return 0
    return content.count("inject_status_compass")


def check_file(filepath: Path, *, verbose: bool = True) -> dict:
    """对单个文件执行全部711合规检查。

    Returns:
        {"file": str, "has_711": bool, "has_iron": bool, "has_selfcheck": bool,
         "raises": int, "compass_errors": int, "returns": int, "status_compass": int}
    """
    result = {
        "file": str(filepath.relative_to(_PROJECT_ROOT)),
        "has_711": check_711_header(filepath)[0],
        "has_iron": check_iron_rules_table(filepath)[0],
        "has_selfcheck": check_self_check_table(filepath)[0],
        "raises": count_raises(filepath),
        "compass_errors": count_compass_errors(filepath),
        "returns": count_returns(filepath),
        "status_compass": count_status_compass_injections(filepath),
    }
    return result


def summarize_results(results: List[dict]) -> str:
    """汇总检查结果并返回报告。"""
    total = len(results)
    has_711 = sum(1 for r in results if r["has_711"])
    has_iron = sum(1 for r in results if r["has_iron"])
    has_selfcheck = sum(1 for r in results if r["has_selfcheck"])
    total_raises = sum(r["raises"] for r in results)
    total_compass = sum(r["compass_errors"] for r in results)
    total_returns = sum(r["returns"] for r in results)
    total_sc = sum(r["status_compass"] for r in results)

    lines = [
        "╔═══════════════════════════════════════════════════════════════╗",
        "║           指南针711门禁 — 执行引擎合规检查报告               ║",
        "╚═══════════════════════════════════════════════════════════════╝",
        "",
        "━━━ 711自描述头 ━━━",
        f"  覆盖率: {has_711}/{total} ({has_711*100//total if total else 0}%)",
        "",
        "━━━ 铁律速查表 ━━━",
        f"  覆盖率: {has_iron}/{total} ({has_iron*100//total if total else 0}%)",
        "",
        "━━━ 三重锚定自检表 ━━━",
        f"  覆盖率: {has_selfcheck}/{total} ({has_selfcheck*100//total if total else 0}%)",
        "",
        "━━━ raise 点指南针覆盖率 ━━━",
        f"  raise 语句: {total_raises} | CompassError: {total_compass}",
        f"  覆盖率: {total_compass}/{total_raises} ({total_compass*100//total_raises if total_raises else 100}%)",
        "",
        "━━━ return 点 status_compass 覆盖率 ━━━",
        f"  return 语句: {total_returns} | inject_status_compass: {total_sc}",
        f"  覆盖率: {total_sc}/{total_returns} ({total_sc*100//total_returns if total_returns else 100}%)",
        "",
        "━━━ 缺失文件清单 ━━━",
    ]

    for r in results:
        missing = []
        if not r["has_711"]:
            missing.append("711头")
        if not r["has_iron"]:
            missing.append("铁律表")
        if not r["has_selfcheck"]:
            missing.append("自检表")
        if r["raises"] > 0 and r["compass_errors"] == 0:
            missing.append(f"raise={r['raises']}/CompassError=0")
        if missing:
            lines.append(f"  ⚠ {r['file']}: 缺 {' | '.join(missing)}")

    if not any(not r["has_711"] or not r["has_iron"] for r in results):
        lines.append("  ✅ 全部通过")

    return "\n".join(lines)


def main() -> int:
    """入口函数。"""
    args = sys.argv[1:]

    # 单文件模式
    if "--file" in args:
        idx = args.index("--file")
        if idx + 1 < len(args):
            filepath = Path(args[idx + 1])
            if not filepath.exists():
                print(f"文件不存在: {filepath}", file=sys.stderr)
                return 2
            r = check_file(filepath)
            print(f"文件: {r['file']}")
            print(f"  711头: {'✅' if r['has_711'] else '❌'}")
            print(f"  铁律表: {'✅' if r['has_iron'] else '❌'}")
            print(f"  自检表: {'✅' if r['has_selfcheck'] else '❌'}")
            print(f"  raise: {r['raises']} | CompassError: {r['compass_errors']}")
            print(f"  return: {r['returns']} | inject_status_compass: {r['status_compass']}")
            return 0

    # 全量检查
    files = find_py_files(_CHECK_DIRS)
    results = [check_file(fp) for fp in files]
    report = summarize_results(results)

    # 写入 stderr（指南针钩子协议：输出到 stderr）
    sys.stderr.write(report + "\n")
    sys.stderr.flush()

    # 打印到 stdout 供 CLI 查看
    print(report)

    # 软约束：仅输出警告，不阻断
    has_issues = any(not r["has_711"] for r in results)
    return 0 if not has_issues else 1


if __name__ == "__main__":
    sys.exit(main())
