#!/usr/bin/env python
"""
字段统一检查脚本 — 扫描所有节点执行器的 _active_execution_out 返回值，
与 SSOT 路由值表对比，不匹配则报错退出。

SSOT: docs/engine/TAIJI_ENGINE_ARCHITECTURE_SSOT.md §3
合法路由值: execution-out-N, qc-retry-out, loop-iterate

用法: python scripts/governance/check_field_unification.py
pre-commit: 在 .githooks/pre-commit 中调用
ADR-0348 配套检查机制
"""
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

# SSOT 合法路由值（execution-out-N 为通配）
VALID_HANDLES = {
    "execution-out-0",
    "execution-out-1",
    "execution-out-2",
    "qc-retry-out",
    "loop-iterate",
}

# 通配模式：execution-out-N（N=0,1,2,...）
EXEC_OUT_PATTERN = re.compile(r'^execution-out-\d+$')


def check_executor_files(base_dir: str = "services/node_executors") -> list:
    """扫描所有执行器文件中的 _active_execution_out 返回值。"""
    violations = []
    base = Path(base_dir)
    if not base.exists():
        return [f"目录不存在: {base_dir}"]

    for py_file in base.glob("*.py"):
        if py_file.name.startswith("__"):
            continue
        content = py_file.read_text(encoding="utf-8")
        # 找所有 _active_execution_out 的值
        matches = re.finditer(
            r'"_active_execution_out"\s*:\s*"([^"]+)"',
            content
        )
        for m in matches:
            handle = m.group(1)
            # 检查是否合法
            if handle in VALID_HANDLES:
                continue
            if EXEC_OUT_PATTERN.match(handle):
                continue
            # 不合法
            line_no = content[:m.start()].count("\n") + 1
            violations.append(
                f"❌ {py_file.name}:{line_no} — 非法路由值: '{handle}'\n"
                f"   合法值: execution-out-N, qc-retry-out, loop-iterate\n"
                f"   SSOT: docs/engine/TAIJI_ENGINE_ARCHITECTURE_SSOT.md §3"
            )

    return violations


def check_ssot_consistency() -> list:
    """检查 loop_counter_executor 是否对齐 SSOT L530（loop-iterate）。"""
    violations = []
    lc_file = Path("services/node_executors/loop_counter_executor.py")
    if not lc_file.exists():
        return [f"文件不存在: {lc_file}"]

    content = lc_file.read_text(encoding="utf-8")
    # SSOT L530: loop_counter_executor → _active_execution_out="loop-iterate"
    # 首次执行分支应返回 loop-iterate
    if '"loop-iterate"' not in content:
        violations.append(
            "❌ loop_counter_executor.py 缺少 'loop-iterate' 路由值\n"
            "   SSOT L530 要求首次执行返回 loop-iterate\n"
            "   ADR-0348 已修复，如仍缺失说明回退了"
        )

    # force_pass 应走 execution-out-1（ADR-0347）
    # 找 force_pass 分支的 return 块，取其中的 _active_execution_out
    force_pass_match = re.search(
        r'# force_pass.*?"_active_execution_out"\s*:\s*"([^"]+)"',
        content,
        re.DOTALL
    )
    if force_pass_match:
        handle = force_pass_match.group(1)
        if handle != "execution-out-1":
            violations.append(
                f"❌ loop_counter_executor.py force_pass 分支路由值: '{handle}'\n"
                f"   ADR-0347 要求 force_pass 走 execution-out-1（到人审）\n"
                f"   execution-out-0 会到 QC审计 → 死循环"
            )

    return violations


def main():
    print("🔍 字段统一检查 (ADR-0348 配套)")
    print(f"   SSOT: docs/engine/TAIJI_ENGINE_ARCHITECTURE_SSOT.md §3")
    print(f"   合法路由值: execution-out-N, qc-retry-out, loop-iterate")
    print()

    all_violations = []

    # 1. 扫描所有执行器返回值
    print("1. 扫描执行器 _active_execution_out 返回值...")
    v1 = check_executor_files()
    all_violations.extend(v1)
    if not v1:
        print("   ✅ 全部合法")
    print()

    # 2. SSOT 一致性检查
    print("2. SSOT 一致性检查 (loop_counter)...")
    v2 = check_ssot_consistency()
    all_violations.extend(v2)
    if not v2:
        print("   ✅ 对齐 SSOT")
    print()

    if all_violations:
        print(f"❌ 发现 {len(all_violations)} 个违规:")
        for v in all_violations:
            print(f"   {v}")
        sys.exit(1)
    else:
        print("✅ 字段统一检查通过")
        sys.exit(0)


if __name__ == "__main__":
    main()
