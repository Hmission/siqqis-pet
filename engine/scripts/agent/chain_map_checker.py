"""
CHAIN-DOC-6: 链路自动扫描与一致性检查脚本。
扫描 SYSTEM_CHAIN_MAP.md 中定义的链路节点，检查文件和函数是否存在。
输出报告到 output/chain_check_report.json。
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from datetime import datetime, timezone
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CHAIN_MAP_FILE = PROJECT_ROOT / "docs" / "platform" / "SYSTEM_CHAIN_MAP.md"
OUTPUT_DIR = PROJECT_ROOT / "output"


def _extract_chain_nodes(content: str) -> list:
    """从 SYSTEM_CHAIN_MAP.md 提取所有链路节点引用 (file:function)。"""
    nodes = []
    # 匹配 `file.py:function` 或 `dir/file.py:function` 格式
    pattern = re.compile(r"`([a-zA-Z_/\\][a-zA-Z0-9_/\\.]+\.py):([a-zA-Z_][a-zA-Z0-9_]*)`")
    for match in pattern.finditer(content):
        file_path = match.group(1).replace("\\", "/")
        func_name = match.group(2)
        nodes.append({"file": file_path, "function": func_name, "raw": match.group(0)})
    return nodes


def _check_file_exists(file_path: str) -> bool:
    """检查文件是否存在。"""
    full_path = PROJECT_ROOT / file_path
    return full_path.exists()


_FACADE_IMPORT_RE = re.compile(r'importlib\.import_module\(\s*["\']([\w\.]+)["\']\s*\)')


def _detect_facade_targets(source: str) -> list[str]:
    """识别 facade 门面模式：importlib.import_module("x.y._impl._body") + globals() 注入。

    返回实现模块的相对文件路径列表（相对 PROJECT_ROOT）。
    """
    if "importlib.import_module" not in source:
        return []
    targets: list[str] = []
    for m in _FACADE_IMPORT_RE.finditer(source):
        module_dotted = m.group(1)
        rel_path = module_dotted.replace(".", "/") + ".py"
        if (PROJECT_ROOT / rel_path).exists():
            targets.append(rel_path)
    return targets


def _check_function_exists(file_path: str, func_name: str, _visited: set | None = None) -> bool:
    """用 AST 解析检查函数是否存在；支持 facade 门面穿透与 re-export 识别。"""
    full_path = PROJECT_ROOT / file_path
    if not full_path.exists():
        return False
    _visited = _visited if _visited is not None else set()
    if file_path in _visited:
        return False
    _visited.add(file_path)
    try:
        with open(full_path, "r", encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source, filename=str(full_path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name == func_name:
                    return True
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if item.name == func_name:
                            return True
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.asname == func_name or (alias.asname is None and alias.name == func_name):
                        return True
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == func_name:
                        return True
        for impl_rel in _detect_facade_targets(source):
            if _check_function_exists(impl_rel, func_name, _visited):
                return True
        return False
    except Exception:
        return False


def run_check() -> dict:
    """执行链路一致性检查。"""
    if not CHAIN_MAP_FILE.exists():
        return {"error": "SYSTEM_CHAIN_MAP.md 不存在", "nodes": []}

    with open(CHAIN_MAP_FILE, "r", encoding="utf-8") as f:
        content = f.read()

    nodes = _extract_chain_nodes(content)

    # 去重
    seen = set()
    unique_nodes = []
    for n in nodes:
        key = f"{n['file']}:{n['function']}"
        if key not in seen:
            seen.add(key)
            unique_nodes.append(n)

    results = {
        "check_time": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "total_nodes": len(unique_nodes),
        "ok": [],
        "file_missing": [],
        "function_missing": [],
        "summary": {},
    }

    for node in unique_nodes:
        file_exists = _check_file_exists(node["file"])
        if not file_exists:
            results["file_missing"].append(
                {
                    "file": node["file"],
                    "function": node["function"],
                    "status": "FILE_MISSING",
                }
            )
            continue

        func_exists = _check_function_exists(node["file"], node["function"])
        if not func_exists:
            results["function_missing"].append(
                {
                    "file": node["file"],
                    "function": node["function"],
                    "status": "FUNCTION_MISSING",
                }
            )
        else:
            results["ok"].append(
                {
                    "file": node["file"],
                    "function": node["function"],
                    "status": "OK",
                }
            )

    results["summary"] = {
        "ok_count": len(results["ok"]),
        "file_missing_count": len(results["file_missing"]),
        "function_missing_count": len(results["function_missing"]),
        "health": (
            "GREEN"
            if not results["file_missing"] and not results["function_missing"]
            else "RED" if results["file_missing"] else "YELLOW"
        ),
    }

    return results


def main():
    """主入口。"""
    print("=" * 60)
    print("  链路一致性检查 (chain_map_checker)")
    print("=" * 60)

    results = run_check()

    if "error" in results:
        print(f"\n❌ 错误: {results['error']}")
        sys.exit(1)

    print(f"\ncheck total: {results['total_nodes']}")
    print(f"  [OK] : {results['summary']['ok_count']}")
    print(f"  [FILE_MISSING] : {results['summary']['file_missing_count']}")
    print(f"  [FUNC_MISSING] : {results['summary']['function_missing_count']}")
    print(f"\nHealth: {results['summary']['health']}")

    if results["file_missing"]:
        print("\n--- FILE MISSING ---")
        for item in results["file_missing"]:
            print(f"  X {item['file']}:{item['function']}")

    if results["function_missing"]:
        print("\n--- FUNCTION MISSING ---")
        for item in results["function_missing"]:
            print(f"  ! {item['file']}:{item['function']}")

    # 保存报告
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = OUTPUT_DIR / "chain_check_report.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n报告已保存: {report_path}")


if __name__ == "__main__":
    main()
