#!/usr/bin/env python3
"""namespace_collision_check.py — pre-commit 命名空间碰撞门禁

由 .githooks/pre-commit 调用，检测 scripts/ 目录下 .py 文件的命名空间阴影风险。

背景（ADR-0230 + 谛听审计）:
  `scripts/__init__.py` + `scripts/utils/__init__.py` 使 `scripts.utils` 成为合法包。
  当 sys.path[0] 是 `scripts/` 时（如 _body.py 的 parent 深度计算错误），
  `from utils.X` 被解析为 `scripts.utils.X` → 命名空间碰撞 → ModuleNotFoundError。

检测规则:
  1. 只检查 scripts/ 目录树内的 .py 文件
  2. 搜索 `from utils.` 或 `import utils` 导入语句
  3. 文件内未包含 `sys.path.insert(0,` 保护 → 高危 → 阻断
  4. 硬编码的合法例外（如仅 re-export 的门面文件，本身不 import utils）

逃生口:
  SIQQIS_SKIP_NAMESPACE_CHECK=1  跳过本门禁
  SIQQIS_ALLOW_NS_COLLISION_FILE=<path>  白名单文件（冒号分隔）

退出码:
  0  安全：无碰撞风险或已修复
  1  阻断：存在未受保护的 utils 导入
"""

from __future__ import annotations

import os
import re
import subprocess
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

ROOT = Path(__file__).resolve().parents[2]

# ── 硬编码合法例外 ──
# 这些文件不含 from utils.X 但有 sys.path.insert，或本身就是纯重导出门面
_HARDCODED_SAFE: set[str] = set()

# ── utils 导入检测正则 ──
_UTILS_IMPORT_RE = re.compile(
    r'^\s*(?:from\s+utils\.|import\s+utils\b)',
    re.MULTILINE,
)

# ── sys.path 保护检测 ──
# 任何形式的 sys.path.insert(0, ...) 视为已有保护
_SYSPATH_GUARD_RE = re.compile(r'sys\.path\.insert\(0,\s*')


def _run_git(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        creationflags=0x08000000 if sys.platform == "win32" else 0, encoding="utf-8", errors="replace",
    )


def _get_staged_scripts_files() -> list[str]:
    """获取暂存区中 scripts/ 下的 .py 文件"""
    result = _run_git(["diff", "--cached", "--name-only"])
    if result.returncode != 0:
        print("[ns-collision] ⚠️ git diff 失败，跳过检查", file=sys.stderr)
        return []

    files: list[str] = []
    for line in result.stdout.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        # 只检查 scripts/ 目录树
        if line.startswith("scripts/") and line.endswith(".py"):
            files.append(line)
    return files


def _check_file(filepath: str) -> tuple[bool, str]:
    """检查单文件是否有未受保护的 utils 导入

    Returns:
        (is_safe, reason) — 若安全返回 (True, "")；否则 (False, 违规描述)
    """
    full_path = ROOT / filepath
    if not full_path.exists():
        return True, ""  # 文件已删除

    try:
        content = full_path.read_text(encoding="utf-8")
    except Exception:
        return True, ""  # 无法读取，不阻断

    # 检测 utils 导入
    imports = _UTILS_IMPORT_RE.findall(content)
    if not imports:
        return True, ""

    # 检测 sys.path 保护
    has_guard = bool(_SYSPATH_GUARD_RE.search(content))
    if has_guard:
        return True, ""

    # 无保护 + 有 utils 导入 → 风险
    detail_lines: list[str] = []
    for line_no, line in enumerate(content.splitlines(), 1):
        if _UTILS_IMPORT_RE.match(line):
            detail_lines.append(f"    {filepath}:{line_no}: {line.strip()}")
    reason = f"文件 {filepath} 使用 utils 导入但缺少 sys.path.insert(0, 保护\n" + "\n".join(detail_lines)
    return False, reason


def _is_allowlisted(filepath: str) -> bool:
    """检查文件是否在逃生白名单中"""
    allowlist_env = os.environ.get("SIQQIS_ALLOW_NS_COLLISION_FILE", "")
    if allowlist_env:
        allowed = set(allowlist_env.split(":"))
        return filepath in allowed
    return False


def main() -> int:
    # 逃生口
    if os.environ.get("SIQQIS_SKIP_NAMESPACE_CHECK") == "1":
        print("[ns-collision] ⏭️ SIQQIS_SKIP_NAMESPACE_CHECK=1，跳过命名空间碰撞检查")
        return 0

    staged = _get_staged_scripts_files()
    if not staged:
        return 0  # 无 scripts 文件变更

    violations: list[str] = []
    for filepath in staged:
        if filepath in _HARDCODED_SAFE:
            continue
        if _is_allowlisted(filepath):
            print(f"[ns-collision] ⏭️ 白名单跳过: {filepath}")
            continue

        is_safe, reason = _check_file(filepath)
        if not is_safe:
            violations.append(reason)

    if violations:
        print("╔══════════════════════════════════════════════╗")
        print("║  ❌ 命名空间碰撞风险！阻断提交              ║")
        print("║                                              ║")
        print("║  scripts/ 下的文件使用了 from utils.X 导入   ║")
        print("║  但缺少 sys.path.insert(0, ...) 保护。       ║")
        print("║                                              ║")
        print("║  scripts/__init__.py + scripts/utils/ 使     ║")
        print("║  'utils' 被阴影→项目 utils/ 无法解析。       ║")
        print("║                                              ║")
        print("║  修复: 在文件顶部 import 区添加:             ║")
        print("║    import sys, os                             ║")
        print("║    _PROJ = os.path.dirname(...N次...)         ║")
        print("║    if _PROJ not in sys.path:                  ║")
        print("║        sys.path.insert(0, _PROJ)              ║")
        print("║                                              ║")
        print("║  逃生口:                                      ║")
        print("║    SIQQIS_SKIP_NAMESPACE_CHECK=1                ║")
        print("║    SIQQIS_ALLOW_NS_COLLISION_FILE=<path>        ║")
        print("╚══════════════════════════════════════════════╝")
        for v in violations:
            print(v)
            print()

        print(f"[ns-collision]  共 {len(violations)} 个文件存在碰撞风险", file=sys.stderr)
        return 1

    print(f"[ns-collision] ✅ 通过: {len(staged)} 个 scripts/*.py 文件无命名空间碰撞风险")
    return 0


if __name__ == "__main__":
    sys.exit(main())
