"""
services/ 跨域导入边界守卫 (W4 pre-commit gate)

检测 services/ 内部子域之间的顶层 from services.<other_domain> import。
支持三种模式:
  1. 默认 → 打印全部违规 + exit(N)
  2. --baseline → 保存当前违规为基线
  3. --check → 与基线对比，仅拦截新增违规

设计原则（ADR-0223 W4）:
  - 顶层跨域导入破坏域隔离，应通过 Facade / L3 delegate 拦截
  - 函数体内延迟导入是合法设计，不计违规
  - Facade 文件（_facade.py）是域对外的合法入口
  - contracts/utils/database/core 等公共基础层允许跨域

用法:
  python scripts/governance/check_cross_domain_imports.py
  python scripts/governance/check_cross_domain_imports.py --baseline
  python scripts/governance/check_cross_domain_imports.py --check
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
BASELINE_FILE = BASE_DIR / "data" / "governance" / "cross_domain_baseline.json"

ALLOWED_DOMAINS = frozenset({
    "contracts", "utils", "database", "api_gateway",
    "models", "core", "pipeline", "config",
})

FACADE_PATTERNS = ("_facade.py", "facade")
DEFERRED_INDENT = (" ", "	")


def get_domains():
    services_dir = BASE_DIR / "services"
    if not services_dir.exists():
        return {}
    domains = {}
    for entry in sorted(services_dir.iterdir()):
        if not entry.is_dir() or entry.name.startswith("_") or entry.name.startswith("."):
            continue
        py_files = [pf for pf in entry.rglob("*.py") if not pf.name.startswith("__")]
        if py_files:
            domains[entry.name] = py_files
    return domains


def is_deferred(line: str) -> bool:
    return line and line[0] in DEFERRED_INDENT


def find_violations(domains=None):
    if domains is None:
        domains = get_domains()
    domain_names = set(domains.keys())
    violations = []
    for domain, py_files in domains.items():
        for py_file in py_files:
            rel_path = str(py_file.relative_to(BASE_DIR)).replace(chr(92), "/")
            if any(pat in py_file.name for pat in FACADE_PATTERNS):
                continue
            try:
                content = py_file.read_text(encoding="utf-8")
            except Exception:
                continue
            for lineno, line in enumerate(content.splitlines(), 1):
                stripped = line.strip()
                if is_deferred(line):
                    continue
                if not stripped.startswith("from services."):
                    continue
                parts = stripped.split()
                if len(parts) < 2:
                    continue
                target = parts[1]
                if not target.startswith("services."):
                    continue
                target_parts = target.split(".")
                if len(target_parts) < 2:
                    continue
                target_domain = target_parts[1]
                if target_domain == domain:
                    continue
                if target_domain in ALLOWED_DOMAINS:
                    continue
                if target_domain not in domain_names:
                    continue
                violations.append((rel_path, lineno, stripped[:150]))
    return violations


def print_violations(violations, title="跨域导入违规"):
    if not violations:
        print(f"[OK] {title}: 无违规")
        return
    print(f"[FAIL] {title}: {len(violations)} 个违规")
    print("-" * 80)
    for filepath, lineno, line in violations:
        print(f"  {filepath}:{lineno}")
        print(f"    {line}")
    print("-" * 80)


def load_baseline():
    if not BASELINE_FILE.exists():
        return set()
    try:
        data = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return set()
    return {tuple(v) for v in data.get("violations", [])}


def save_baseline(violations):
    BASELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(violations),
        "violations": [list(v) for v in violations],
    }
    BASELINE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[BASELINE] 已保存 {len(violations)} 个违规为基线 → {BASELINE_FILE}")


def check_against_baseline(violations):
    baseline = load_baseline()
    current_set = {tuple(v) for v in violations}
    new_violations = current_set - baseline
    fixed_violations = baseline - current_set
    if fixed_violations:
        print(f"[INFO] 已修复的跨域导入: {len(fixed_violations)} 个")
        for fp, ln, line in sorted(fixed_violations):
            print(f"  OK {fp}:{ln}")
    if not new_violations:
        print("[OK] 无新增跨域导入违规")
        return 0
    print(f"[FAIL] 发现 {len(new_violations)} 个新增跨域导入违规")
    print("-" * 80)
    for fp, ln, line in sorted(new_violations):
        print(f"  NEW {fp}:{ln}")
        print(f"    {line}")
    print("-" * 80)
    print("修复方式: 1) L3 delegate 2) Facade 路由 3) --baseline")
    return len(new_violations)


def main():
    if "--baseline" in sys.argv:
        violations = find_violations()
        save_baseline(violations)
        return 0
    if "--check" in sys.argv:
        violations = find_violations()
        return check_against_baseline(violations)
    violations = find_violations()
    print_violations(violations)
    return len(violations)


if __name__ == "__main__":
    sys.exit(main())
