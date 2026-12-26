"""
CHAIN-DOC-7: 链路变更影响提示脚本。
根据 git diff 的变更文件列表，检查哪些已文档化的链路受影响。
可作为 pre-commit hook 或手动运行。

用法：
  python scripts/agent/chain_impact_hint.py              # 检查暂存区变更
  python scripts/agent/chain_impact_hint.py --staged      # 同上
  python scripts/agent/chain_impact_hint.py --diff HEAD~1 # 检查最近一次提交
"""

import sys, os  # noqa: E401  Windows中文编码修复

if sys.platform == "win32":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
CHAIN_MAP_FILE = PROJECT_ROOT / "docs" / "platform" / "SYSTEM_CHAIN_MAP.md"


def _get_changed_files(diff_ref: str = "--staged") -> list:
    """获取变更的 Python 文件列表。"""
    try:
        cmd = ["git", "diff", diff_ref, "--name-only", "--diff-filter=ACMR"]
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(PROJECT_ROOT), creationflags=_NO_WINDOW, encoding="utf-8", errors="replace")
        files = [f.strip() for f in result.stdout.strip().split("\n") if f.strip().endswith(".py")]
        return files
    except Exception:
        return []


def _load_chain_nodes() -> list:
    """从 SYSTEM_CHAIN_MAP.md 加载所有链路节点。"""
    if not CHAIN_MAP_FILE.exists():
        return []
    with open(CHAIN_MAP_FILE, "r", encoding="utf-8") as f:
        content = f.read()

    nodes = []
    # 提取 chain 标题
    current_chain = "unknown"
    chain_pattern = re.compile(r"### ((?:DC|BC|EC|MC|CC)-\d+)：(.+)")
    node_pattern = re.compile(r"`([a-zA-Z_/\\][a-zA-Z0-9_/\\.]+\.py):([a-zA-Z_][a-zA-Z0-9_]*)`")

    for line in content.split("\n"):
        chain_match = chain_pattern.match(line.strip())
        if chain_match:
            current_chain = f"{chain_match.group(1)}（{chain_match.group(2)}）"

        for match in node_pattern.finditer(line):
            file_path = match.group(1).replace("\\", "/")
            func_name = match.group(2)
            nodes.append(
                {
                    "chain": current_chain,
                    "file": file_path,
                    "function": func_name,
                }
            )

    return nodes


def check_impact(changed_files: list) -> list:
    """检查变更文件对哪些链路有影响。"""
    nodes = _load_chain_nodes()
    impacts = []

    for changed_file in changed_files:
        normalized = changed_file.replace("\\", "/")
        for node in nodes:
            if normalized == node["file"] or normalized.endswith(node["file"]):
                impacts.append(
                    {
                        "file": changed_file,
                        "function": node["function"],
                        "chain": node["chain"],
                    }
                )

    return impacts


def main():
    diff_ref = "--staged"
    if len(sys.argv) > 1:
        if sys.argv[1] == "--diff" and len(sys.argv) > 2:
            diff_ref = sys.argv[2]
        elif sys.argv[1] == "--staged":
            diff_ref = "--staged"
        else:
            diff_ref = sys.argv[1]

    changed_files = _get_changed_files(diff_ref)
    if not changed_files:
        print("没有检测到 Python 文件变更。")
        return

    print(f"检测到 {len(changed_files)} 个变更文件")
    impacts = check_impact(changed_files)

    if not impacts:
        print("✅ 无已文档化的链路受影响。")
        return

    print(f"\n⚠️  以下链路可能受影响（共 {len(impacts)} 处）：")
    seen = set()
    for imp in impacts:
        key = f"{imp['file']}:{imp['function']}→{imp['chain']}"
        if key not in seen:
            seen.add(key)
            print(f"  ⚠️  修改了 {imp['file']}:{imp['function']} → 影响链路 {imp['chain']}")

    print(f"\n请检查 docs/platform/SYSTEM_CHAIN_MAP.md 中对应链路是否需要更新。")


if __name__ == "__main__":
    main()
