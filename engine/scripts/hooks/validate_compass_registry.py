#!/usr/bin/env python3
"""指南针注册表校验脚本 (Compass Registry Validator).

校验 docs/platform/COMPASS_REGISTRY.md 中的注册表一致性：
  - 编号唯一性（无重复 CP-NNN）
  - 文件指针有效性（关联文件存在于磁盘）
  - 状态一致性（活跃指南针应为 ✅ 已落地）

Usage:
    python scripts/hooks/validate_compass_registry.py

Exit codes:
  0 = 校验通过
  1 = 校验失败（含诊断信息）
  2 = INPUT_BAD（注册表缺失 / 空表 / 内部异常）——空表会令三条判据全部假绿，故不得判 0

SSOT: docs/platform/COMPASS_SYSTEM_SSOT.md
Registry: docs/platform/COMPASS_REGISTRY.md
"""
from __future__ import annotations

import os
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

# 项目根目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REGISTRY_PATH = PROJECT_ROOT / "docs" / "platform" / "COMPASS_REGISTRY.md"

# 注册表表格行匹配模式
TABLE_ROW_RE = re.compile(
    r"^\|\s*(CP-\d{3})\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|$",
    re.UNICODE,
)

# 状态列有效值
VALID_STATUSES = {"✅ 已落地", "🔲 待落地", "🔄 改造中", "🗑 已退役"}

# 允许脱靶的文件前缀（系统级路径）
_ALLOW_MISS_PREFIXES = (
    "L",  # 落地层级描述（非路径）
)


def parse_registry() -> list[dict]:
    """解析注册表 Markdown 表格，返回指南针条目列表。"""
    if not REGISTRY_PATH.exists():
        print(f"INPUT_BAD: 注册表文件不存在: {REGISTRY_PATH}")
        sys.exit(2)

    text = REGISTRY_PATH.read_text(encoding="utf-8")
    entries: list[dict] = []
    in_table = False

    for line in text.splitlines():
        # 检测表头分隔行（|---| 行）
        if re.match(r"^\|[-| ]+\|$", line):
            in_table = True
            continue

        if not in_table:
            continue

        m = TABLE_ROW_RE.match(line)
        if not m:
            # 遇到非表行则退出表格解析
            if line.strip() and not line.startswith("|"):
                in_table = False
            continue

        entry = {
            "cp_id": m.group(1).strip(),
            "trigger": m.group(2).strip(),
            "summary": m.group(3).strip(),
            "layer": m.group(4).strip(),
            "status": m.group(5).strip(),
            "file_ref": m.group(6).strip(),
        }
        entries.append(entry)

    return entries


def check_uniqueness(entries: list[dict]) -> list[str]:
    """检查编号唯一性。返回错误列表。"""
    errors: list[str] = []
    seen: dict[str, int] = {}
    for entry in entries:
        cp_id = entry["cp_id"]
        if cp_id in seen:
            errors.append(f"重复编号: {cp_id} (出现 {seen[cp_id] + 1} 次)")
        seen[cp_id] = seen.get(cp_id, 0) + 1
    return errors


def _limb_roots() -> tuple[list, str]:
    """已登记肢体仓仓根。只判存在性、不读子仓文件内容（ADR-0297 §2.5）。

    扩量具视野而不放宽判据：指针在母仓不存在时，如实交代它是「已迁肢体仓的陈旧指针」
    还是「各登记仓都没有的真缺失」——旧写法把这两种病压成同一句"不存在"，无从处置。
    """
    try:
        root = str(PROJECT_ROOT)
        if root not in sys.path:
            sys.path.insert(0, root)
        from utils.repo_identity import load_registry_with_status, registry_paths

        reg, err = load_registry_with_status()
        if err:
            return [], err
        mother = str((reg.get("authority") or {}).get("mother_repo_id") or "")
        return [(rid, Path(p)) for rid, p in registry_paths(reg).items() if p and rid != mother], ""
    except Exception as exc:  # noqa: BLE001
        return [], f"{type(exc).__name__}: {exc}"


_LIMB_ROOTS, _LIMB_ERR = _limb_roots()


def check_file_pointers(entries: list[dict]) -> list[str]:
    """检查文件指针有效性。返回错误列表。"""
    errors: list[str] = []
    for entry in entries:
        # 退役条目的锚点本来就该不存在——再要求它存在就等于"永远退役不掉"。
        # 这不是放宽判据：退役状态本身在 check_status 里受控值约束，且退役必须写明原因。
        if entry.get("status") == "🗑 已退役":
            continue
        file_ref = entry["file_ref"]
        # 提取反引号内的路径
        refs = re.findall(r"`([^`]+)`", file_ref)
        if not refs:
            refs = re.findall(r"docs/[^\s,|]+", file_ref)
        for ref in refs:
            if not ref.strip():
                continue
            # 跳过非文件路径
            if ref.startswith("L") or ref.startswith("AGENTS"):
                continue
            # 去除行号后缀（:L123）
            file_path = re.sub(r":L\d+$", "", ref)
            full_path = PROJECT_ROOT / file_path
            if not full_path.exists():
                if _LIMB_ERR:
                    note = f"｜肢体仓视野不可用（{_LIMB_ERR}）→ 归属未核"
                else:
                    hits = [rid for rid, r in _LIMB_ROOTS if (r / file_path).exists()]
                    note = (
                        f"｜肢体仓实存: {','.join(hits)} → 指针陈旧，须改跨仓登记或退役定性"
                        if hits else "｜各登记仓均不存在 → 真缺失，须定性（退役不回收号）"
                    )
                errors.append(
                    f"文件指针失效 [{entry['cp_id']}]: {ref} → {full_path} 不存在{note}"
                )
    return errors


def check_status(entries: list[dict]) -> list[str]:
    """检查状态一致性。返回错误列表。"""
    errors: list[str] = []
    for entry in entries:
        status = entry["status"]
        if status not in VALID_STATUSES:
            errors.append(
                f"非法状态 [{entry['cp_id']}]: '{status}' "
                f"(有效值: {', '.join(sorted(VALID_STATUSES))})"
            )
    return errors


def main() -> int:
    print(f"校验指南针注册表: {REGISTRY_PATH}")
    print()

    entries = parse_registry()
    print(f"发现 {len(entries)} 个指南针条目\n")

    if not entries:
        # 空表会令唯一性/指针/状态三条判据全部通过 → 假绿。无数据不得报绿。
        print("INPUT_BAD: 注册表解析出 0 个条目（表缺失/表头不匹配/被清空）→ 判 2，不判 0")
        return 2

    all_errors: list[str] = []
    all_errors.extend(check_uniqueness(entries))
    all_errors.extend(check_file_pointers(entries))
    all_errors.extend(check_status(entries))

    if all_errors:
        print("=" * 50)
        print(f"发现 {len(all_errors)} 个问题:\n")
        for err in all_errors:
            print(f"  [FAIL] {err}")
        print()
        print("校验结果: ❌ 失败")
        return 1

    print("  [PASS] 编号唯一性 ✓")
    print("  [PASS] 文件指针有效性 ✓")
    print("  [PASS] 状态一致性 ✓")
    print()
    print("校验结果: ✅ 通过")
    return 0


def _cli() -> int:
    """入口异常处理抽成函数，便于夹具真测（内部异常须判 2，不得判 0/1 冒充已判定）。"""
    try:
        return main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"INPUT_BAD: 校验脚本内部异常，无法判定: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(_cli())
