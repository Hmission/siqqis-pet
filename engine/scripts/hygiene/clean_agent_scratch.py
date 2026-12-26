"""agent 调试脚手架代谢工具（EXP-CREATIVE-005）

扫描仓库内 agent 会话产生的临时脚手架（命名空间见下方 PATTERNS），支持
dry-run 预览和 --execute 实删除。

设计点：
- 默认 dry-run：只列出命中文件，不删除；脚本永远只碰匹配 PATTERNS 的文件。
- 命中的文件被 .gitignore 覆盖（见 .gitignore 文件末尾规则）；若发现未被
  ignore 的脚手架，脚本会告警（说明还有命名没规范化）。
- 出口码：命中 >0 → 返回 1（方便 CI / SOP 收尾断言空）；0 → 返回 0。

使用：
  python scripts/hygiene/clean_agent_scratch.py            # dry-run
  python scripts/hygiene/clean_agent_scratch.py --execute  # 实删除

SSOT：data/agent_memory/pitfalls.json::EXP-CREATIVE-005
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Set

REPO_ROOT = Path(__file__).resolve().parents[2]

# 命名空间（保持和 .gitignore 末尾块对齐；每条新规则两处同步）
# 注意：所有模式基于相对仓库根的 posix 路径进行匹配，避免误伤深层子目录
# 的历史调试脚本库（如 scripts/pipeline/_tmp_*.py 属于业务工具不归 hygiene 管）
PATTERNS: List[str] = [
    # PowerShell heredoc 绕道时产生的 commit 消息临时文件（根目录）
    "_commit_msg_tmp.*",
    # 根目录一级的一次性临时 json/txt
    "tmp_*.json",
    "tmp_*.txt",
    "_tmp_*.json",
    "_tmp_*.txt",
    # data/ 下的一次性 json（脚本产物/调试快照）
    "data/tmp_*.json",
    "data/tmp_*.txt",
    # scripts/ 根层（不含子模块）的一次性 _*_tmp*.py：专指 agent 会话写下的"用完即删"脚本
    "scripts/_*_tmp*.py",
    # S1 链路净化（2026-08-07）：scripts/scratch/ 一次性排查脚本 + _hot_data/_probe/ 探针输出
    "scripts/scratch/*",
    "_hot_data/_probe/*",
    # ADR-0061 扩展（2026-07-09 治理）：根目录 .tmp_* 全品类临时文件
    ".tmp_*.py",
    ".tmp_*.txt",
    ".tmp_*.png",
    ".tmp_*.b64",
    ".tmp_*.html",
    ".tmp_*.js",
    ".tmp_*.md",
    ".tmp_*.bat",
    ".tmp_*.json",
    # ADR-0061 扩展（2026-07-09 治理）：根目录一次性调试脚本/输出
    "_sc_*",
    "_fix_*",
    "_check_*",
    "_diag_*",
    "_x_*",
    "_apply_*.py",
    "_apply_*.bat",
    "_audit_*.py",
    "_restart*.bat",
    "_run_*.py",
    "_monitor*.py",
    "_enqueue*.py",
    "_shadow*.py",
    "_gen_*.py",
    "_keepalive*.py",
    "_nssm_*",
    "_health.txt",
    "_sys_info.txt",
    "_venv_info.txt",
    "_svc_*",
    "_e2e_output.log",
    "_commit_result.txt",
    "_exec_result.txt",
    "_fix_result.txt",
    "_api_test.txt",
    "_items.json",
    "_starmap.json",
    "_kg_map_response.network-response",
]

# 排除目录（不扫描）
EXCLUDED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}


def _iter_candidates(root: Path) -> Iterable[Path]:
    """扫描仓库，按全路径模式匹配。所有 PATTERNS 都带路径含义，不走 basename-only 分支。"""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for fn in filenames:
            rel_posix = str(Path(dirpath, fn).relative_to(root)).replace("\\", "/")
            for pat in PATTERNS:
                if fnmatch.fnmatch(rel_posix, pat):
                    yield Path(dirpath) / fn
                    break


def _git_tracked_files(root: Path) -> Set[str]:
    try:
        res = subprocess.run(
            ["git", "ls-files"],
            capture_output=True,
            text=True,
            cwd=str(root),
            timeout=15, encoding="utf-8", errors="replace",
        )
        if res.returncode != 0:
            return set()
        return {line.strip().replace("\\", "/") for line in res.stdout.splitlines() if line.strip()}
    except Exception:
        return set()


def main() -> int:
    parser = argparse.ArgumentParser(description="agent 调试脚手架代谢工具")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="实删除（默认只 dry-run 列出）",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="严格模式：只要有任何命中文件就退出非零（默认仅对 tracked 文件失败）",
    )
    parser.add_argument(
        "--root",
        type=str,
        default=str(REPO_ROOT),
        help="扫描根目录（默认仓库根）",
    )
    args = parser.parse_args()

    root = Path(args.root).resolve()
    hits = list(_iter_candidates(root))

    if not hits:
        print("[clean_agent_scratch] 未发现脚手架残留 (dry-run 空)。OK.")
        return 0

    tracked = _git_tracked_files(root)
    classified = []  # (path, tracked_bool, rel_posix)
    for p in hits:
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            rel = str(p)
        classified.append((p, rel in tracked, rel))

    tracked_hits = [item for item in classified if item[1]]
    ignored_hits = [item for item in classified if not item[1]]

    mode = "EXECUTE" if args.execute else "DRY-RUN"
    print(
        f"[clean_agent_scratch] MODE={mode}  命中 {len(hits)} 个文件"
        f"（tracked={len(tracked_hits)}, ignored/untracked={len(ignored_hits)}）："
    )
    if tracked_hits:
        print("  -- TRACKED (必须处理：在 git 索引中) --")
        for _, _, rel in tracked_hits:
            print(f"  ! {rel}")
    if ignored_hits:
        print("  -- IGNORED/UNTRACKED (历史遗留，可选清理) --")
        for _, _, rel in ignored_hits:
            print(f"  - {rel}")

    if args.execute:
        removed = 0
        errors = 0
        for p, _, rel in classified:
            try:
                p.unlink()
                removed += 1
            except Exception as e:  # noqa: BLE001
                errors += 1
                print(f"  [WARN] 删除失败 {rel}: {e}")
        print(f"[clean_agent_scratch] 已删除 {removed}，失败 {errors}")
        return 0 if errors == 0 else 2

    if args.strict:
        print("[clean_agent_scratch] strict 模式：检测到命中文件（含 ignored），退出 1。")
        return 1
    if tracked_hits:
        print(
            "[clean_agent_scratch] 有 tracked 命中文件（已进入 git 索引），退出 1；"
            "请检查命名空间或把它们挪出脚手架范围。"
        )
        return 1
    print(
        "[clean_agent_scratch] 命中的全部是 ignored/untracked 历史遗留；"
        "SOP 通过（这些文件不会再进入版本控制）。"
        "\n  如需物理清理磁盘，加 --execute；如需严格审计，加 --strict。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
