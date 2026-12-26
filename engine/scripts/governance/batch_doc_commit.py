#!/usr/bin/env python3
"""batch_doc_commit.py — 文档治理PhaseA批量提交 (safe_commit.py 封装)

将剩余的 ADR D-FORMAT 修复 + INDEX.md + Engine README.md 分批提交。

用法:
    python scripts/governance/batch_doc_commit.py       # 执行全部分批
    python scripts/governance/batch_doc_commit.py --dry-run  # 试运行预览
"""

import glob
import os
import re
import subprocess
import sys
import time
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
SAFE_COMMIT = ROOT / "scripts" / "governance" / "safe_commit.py"
ADR_DIR = ROOT / "docs" / "adr"

# 已提交的ADR文件列表（从 git log 验证）
ALREADY_COMMITTED = {
    "ADR-0024", "ADR-0225", "ADR-0227_9D_QODER_MEMORY_BRIDGE",
    "ADR-0227_COMPOSITE_OUTPUT_DECLARATIVE_ROUTING", "ADR-0230",
    "ADR-0234_EDITING_BOARD_TASK_CONTEXT_MENU",
    "ADR-0234_EDITING_BOARD_UI_SEVEN_ITEM_OPTIMIZATION",
    "ADR-0235", "ADR-0236-L2", "ADR-0236-L4", "ADR-0236-L5",
    "ADR-0243", "ADR-0244", "ADR-0245", "ADR-0246",
    "ADR-0246_HUMAN_QC_DEAD_CODE_CLEANUP",
    "ADR-0247-nginx-http2-upgrade", "ADR-0247_PITFALL_AUTO_INJECT",
    "ADR-0341_DOC_GOVERNANCE_BATCH_REPAIR",
}


def adr_stem(fpath: str) -> str:
    """提取 ADR 文件名去扩展名"""
    return Path(fpath).stem


def is_already_committed(fpath: str) -> bool:
    """判断 ADR 文件是否已在之前提交"""
    stem = adr_stem(fpath)
    for committed in ALREADY_COMMITTED:
        if stem.startswith(committed) or committed.startswith(stem):
            return True
    return False


def get_uncommitted_adrs() -> list[str]:
    """获取未提交的已修改 ADR 文件列表"""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", "docs/adr/ADR-*.md"],
        capture_output=True, text=True, cwd=ROOT, timeout=30
, encoding="utf-8", errors="replace"    )
    files = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        # M  docs/adr/ADR-xxx.md
        parts = line.split(None, 1)
        if len(parts) == 2:
            fpath = parts[1]
            # 跳过已提交的
            if not is_already_committed(fpath):
                files.append(fpath)
    return sorted(files)


def get_new_index_files() -> list[str]:
    """获取新建的 INDEX.md 文件列表"""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", "docs/**/INDEX.md"],
        capture_output=True, text=True, cwd=ROOT, timeout=30
, encoding="utf-8", errors="replace"    )
    files = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        # ?? docs/xxx/INDEX.md
        parts = line.split(None, 1)
        if len(parts) == 2:
            fpath = parts[1]
            # 排除已提交的 adr/INDEX.md
            if fpath != "docs/adr/INDEX.md":
                files.append(fpath)
    return sorted(files)


def get_new_readme_files() -> list[str]:
    """获取新建的 engine subsystem README.md 文件列表"""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", "docs/engine/subsystems/*/README.md"],
        capture_output=True, text=True, cwd=ROOT, timeout=30
, encoding="utf-8", errors="replace"    )
    files = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            files.append(parts[1])
    return sorted(files)


def batch_list(items: list[str], size: int) -> list[list[str]]:
    """将列表分批"""
    return [items[i:i+size] for i in range(0, len(items), size)]


def make_commit_message(batch_label: str, files: list[str]) -> str:
    """生成规范化的 commit message"""
    n = len(files)
    if "adr" in batch_label:
        # 提取 ADR 编号范围
        nums = []
        for f in files:
            m = re.search(r"ADR-(\d+)", f)
            if m:
                nums.append(int(m.group(1)))
        if nums:
            rng = f"{min(nums)}-{max(nums)}"
        else:
            rng = "misc"
        return f"docs(ADR-D-FORMAT): batch {batch_label} - fix {n} ADR headers ({rng})"
    elif "index" in batch_label:
        return f"docs(INDEX): batch {batch_label} - add {n} subdirectory INDEX.md"
    elif "readme" in batch_label:
        return f"docs(README): batch {batch_label} - add {n} engine subsystem README.md"
    return f"docs: batch {batch_label} - {n} files"


def call_safe_commit(message: str, files: list[str], dry_run: bool = False) -> bool:
    """调用 safe_commit.py 提交一批文件"""
    cmd = [sys.executable, str(SAFE_COMMIT)]
    cmd.extend(["-m", message])
    cmd.extend(files)

    if dry_run:
        print(f"\n[DRY-RUN] {'='*60}")
        print(f"  Message: {message}")
        print(f"  Files ({len(files)}):")
        for f in files:
            print(f"    ✓ {f}")
        return True

    print(f"\n{'='*60}")
    print(f"  ▶ safe_commit: {message}")
    print(f"  Files ({len(files)}): {', '.join(Path(f).name for f in files[:5])}...")
    print(f"{'='*60}")

    result = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=120, encoding="utf-8", errors="replace")
    # 打印输出
    if result.stdout:
        # 过滤输出，只显示关键行
        for line in result.stdout.split("\n"):
            line = line.strip()
            if line and not line.startswith("docs/"):
                print(f"  {line}")
    if result.stderr:
        for line in result.stderr.split("\n"):
            line = line.strip()
            if line:
                print(f"  [ERR] {line}")

    if result.returncode == 0:
        print(f"  ✅ 提交成功\n")
        return True
    else:
        print(f"  ❌ 提交失败 (rc={result.returncode})\n")
        return False


def main():
    dry_run = "--dry-run" in sys.argv

    print("=" * 60)
    print("  文档治理 PhaseA — 批量提交助手")
    print(f"  {'DRY-RUN 模式' if dry_run else '执行模式'}")
    print("=" * 60)

    # 收集未提交文件
    adr_files = get_uncommitted_adrs()
    index_files = get_new_index_files()
    readme_files = get_new_readme_files()

    print(f"\n  待提交文件统计:")
    print(f"    ADR D-FORMAT 修复: {len(adr_files)} 个")
    print(f"    子目录 INDEX.md:   {len(index_files)} 个")
    print(f"    Engine README.md:  {len(readme_files)} 个")
    print(f"    ─────────────────────")
    print(f"    合计:              {len(adr_files) + len(index_files) + readme_files.__len__()} 个")

    if not adr_files and not index_files and not readme_files:
        print("\n  ✅ 没有待提交的文件，万事大吉！")
        return 0

    # ── 分批策略 ──
    adr_batches = batch_list(adr_files, 8)   # ADR 8个/批
    index_batches = batch_list(index_files, 15)  # INDEX 15个/批
    readme_batches = batch_list(readme_files, 15)  # README 15个/批

    total_batches = len(adr_batches) + len(index_batches) + len(readme_batches)
    batch_no = 0
    success_count = 0

    # ── 执行 ADR 提交 ──
    for i, batch in enumerate(adr_batches, 1):
        batch_no += 1
        msg = make_commit_message(f"adr-{i}", batch)
        ok = call_safe_commit(msg, batch, dry_run)
        if ok:
            success_count += 1
        else:
            print(f"  ⚠️  批次 {batch_no} 失败，继续下一批")
        # 同一批内安全等待
        time.sleep(1)

    # ── 执行 INDEX.md 提交 ──
    for i, batch in enumerate(index_batches, 1):
        batch_no += 1
        msg = make_commit_message(f"index-{i}", batch)
        ok = call_safe_commit(msg, batch, dry_run)
        if ok:
            success_count += 1
        else:
            print(f"  ⚠️  批次 {batch_no} 失败，继续下一批")
        time.sleep(1)

    # ── 执行 README.md 提交 ──
    for i, batch in enumerate(readme_batches, 1):
        batch_no += 1
        msg = make_commit_message(f"readme-{i}", batch)
        ok = call_safe_commit(msg, batch, dry_run)
        if ok:
            success_count += 1
        else:
            print(f"  ⚠️  批次 {batch_no} 失败，继续下一批")
        time.sleep(1)

    # ── 汇总 ──
    print("\n" + "=" * 60)
    print(f"  提交汇总:")
    print(f"    总批次:   {total_batches}")
    print(f"    成功:     {success_count}")
    print(f"    失败:     {total_batches - success_count}")
    if success_count == total_batches:
        print(f"  ✅ 全部提交成功！")
    else:
        print(f"  ⚠️  部分批次失败，请检查上述日志")
    print("=" * 60)
    return 0 if success_count == total_batches else 1


if __name__ == "__main__":
    sys.exit(main())
