"""
E7: 架构一致性校验器 — 检查代码实际依赖是否符合架构约束。
用法：
  python scripts/governance/check_architecture_consistency.py                  # 全量检查
  python scripts/governance/check_architecture_consistency.py --files api/x.py # 增量检查
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent

# 架构约束：各模块允许依赖的模块列表
ALLOWED_DEPENDENCIES = {
    "api": {
        "services",
        "agents",
        "pipeline",
        "utils",
        "models",
        "database",
        "events",
        "api_gateway",
        "human_review",
        "config",
        "scripts",
    },
    "services": {"utils", "models", "database", "pipeline", "config", "agents", "events", "api_gateway"},
    "pipeline": {"services", "utils", "models", "agents", "config", "database"},
    "agents": {"services", "utils", "models", "pipeline", "config", "api_gateway"},
    "utils": {"models", "config"},
    "models": {"config"},
    "database": {"config", "models", "utils"},
    "events": {"utils", "models", "services", "config"},
    "human_review": {
        "api",
        "services",
        "utils",
        "models",
        "pipeline",
        "agents",
        "database",
        "events",
        "config",
        "api_gateway",
        "scripts",
    },
    "api_gateway": {"utils", "models", "config", "services"},
    "scripts": {
        "utils",
        "models",
        "config",
        "services",
        "database",
        "agents",
        "pipeline",
        "api",
        "events",
        "api_gateway",
        "human_review",
    },
    "tests": None,  # 测试不受限制
}

PROJECT_MODULES = set(ALLOWED_DEPENDENCIES.keys())

# 复用公共 import 正则（code-hygiene: 禁止复制）
from scripts.search.build_code_dependency_graph import IMPORT_RE as _IMPORT_RE


def check_file(filepath: str) -> list[dict]:
    """检查单个文件的架构合规性。"""
    violations = []
    full = _BASE / filepath
    if not full.exists() or not filepath.endswith(".py"):
        return violations

    parts = filepath.replace("\\", "/").split("/")
    source_module = parts[0] if parts[0] in PROJECT_MODULES else None
    if not source_module:
        return violations

    allowed = ALLOWED_DEPENDENCIES.get(source_module)
    if allowed is None:
        return violations  # 不受限制

    try:
        text = full.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return violations

    for i, line in enumerate(text.splitlines(), 1):
        m = _IMPORT_RE.match(line.strip())
        if not m:
            continue
        module_str = m.group(1) or m.group(2)
        if not module_str:
            continue
        target_top = module_str.split(".")[0]
        if target_top not in PROJECT_MODULES:
            continue
        if target_top == source_module:
            continue
        if target_top not in allowed:
            violations.append(
                {
                    "file": filepath,
                    "line": i,
                    "source_module": source_module,
                    "target_module": target_top,
                    "import_path": module_str,
                    "message": f"{source_module}→{target_top} 不在允许的依赖列表中",
                }
            )

    return violations


def check_all() -> list[dict]:
    """全量检查。"""
    all_violations = []
    for py_path in sorted(_BASE.rglob("*.py")):
        rel_parts = py_path.relative_to(_BASE).parts
        skip = {"node_modules", ".git", "__pycache__", ".pytest_cache", "venv", ".venv", "dist", "build", "data"}
        if any(p in skip for p in rel_parts):
            continue
        rel = str(py_path.relative_to(_BASE)).replace("\\", "/")
        all_violations.extend(check_file(rel))
    return all_violations


def main():
    parser = argparse.ArgumentParser(description="架构一致性校验器")
    parser.add_argument("--files", nargs="+", help="要检查的文件列表")
    args = parser.parse_args()

    if args.files:
        violations = []
        for f in args.files:
            violations.extend(check_file(f))
    else:
        violations = check_all()

    result = {
        "total_violations": len(violations),
        "violations": violations[:20],
        "has_violations": len(violations) > 0,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(1 if violations else 0)


if __name__ == "__main__":
    main()
