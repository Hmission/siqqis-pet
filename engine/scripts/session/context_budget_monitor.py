# <!-- D-FORMAT:v1 -->
"""
上下文预算监控器

量化 AI 辅助开发中的 token 使用效率：
  - 扫描代码库并估计每个文件的 token 数量
  - 识别最大的 token 消耗者（大文件 / 索引）
  - 给定固定 token 预算时推荐应读取的文件
  - （可选）比较「整文件读取」成本 vs 搜索工具成本

用法：
  python scripts/session/context_budget_monitor.py                     # 按 token 数 Top-N
  python scripts/session/context_budget_monitor.py --top 20           # Top 20
  python scripts/session/context_budget_monitor.py --budget 50000      # 按预算推荐文件
  python scripts/session/context_budget_monitor.py --json              # 机器可读 JSON
"""

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

# 项目根目录（脚本在 scripts/ 下，parent.parent 即项目根）
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# ── Token 估算 ──────────────────────────────────────────────────────
# 根据主要语言混合调整：英文代码 ~4，中英混合 ~2.5，中文为主 ~1.5
CHARS_PER_TOKEN = 2.5


def estimate_tokens(text: str) -> int:
    """根据字符长度粗略估算 token 数。"""
    return max(1, int(len(text) / CHARS_PER_TOKEN))


def estimate_tokens_for_file(path: Path) -> Optional[int]:
    """估算单个文件的 token 数（读取失败返回 None）。"""
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        return estimate_tokens(content)
    except Exception:
        return None


# ── 文件扫描 ─────────────────────────────────────────────────────────

# 扫描时跳过的目录（含项目特有）
SKIP_DIRS = {
    "__pycache__",
    ".git",
    "node_modules",
    ".cache",
    "output",
    "logs",
    ".cursor",
    ".worktrees",
    "backups",
    "data",
    "temp_backup",
    "dist",
    "venv",
    ".venv",
    "human_review",
}

# 参与扫描的文件扩展名（含前端）
SCAN_EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".html",
    ".css",
    ".md",
    ".json",
    ".yaml",
    ".yml",
}


def scan_all_files() -> List[Dict]:
    """遍历项目树，返回每个匹配文件的 token 估算。"""
    results = []
    for ext in SCAN_EXTENSIONS:
        for path in PROJECT_ROOT.rglob(f"*{ext}"):
            parts = path.relative_to(PROJECT_ROOT).parts
            if any(d in SKIP_DIRS for d in parts):
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
                lines = content.count("\n") + 1
                tokens = estimate_tokens(content)
                results.append(
                    {
                        "path": str(path.relative_to(PROJECT_ROOT)),
                        "lines": lines,
                        "chars": len(content),
                        "tokens": tokens,
                        "ext": ext,
                    }
                )
            except Exception:
                pass
    return results


# ── 预算推荐 ────────────────────────────────────────────────────────


def recommend_files(budget_tokens: int) -> List[Dict]:
    """
    给定 token 预算，返回值得读取的文件，按信息密度启发式排序
    （短 + 高优先级优先）。
    """
    all_files = scan_all_files()

    # 针对本项目的优先级模式（高优在前，中优在后）
    priority_patterns = [
        # 高优
        r"docs/platform/.*\.md",
        r"scripts/agent_router.*\.py",
        r"config/.*\.json",
        r"\.cursor/rules/.*\.mdc",
        # 中优
        r"scripts/.*\.py",
        r"api/.*\.py",
        r"services/.*\.py",
    ]

    for f in all_files:
        priority = 0
        for i, pat in enumerate(priority_patterns):
            if re.search(pat, f["path"].replace("\\", "/")):
                priority = len(priority_patterns) - i
                break
        f["priority"] = priority
        f["density"] = priority * 100 + max(0, 500 - f["lines"])

    all_files.sort(key=lambda x: x["density"], reverse=True)

    # 贪心背包
    selected = []
    remaining = budget_tokens
    for f in all_files:
        if f["tokens"] <= remaining:
            selected.append(f)
            remaining -= f["tokens"]

    return selected


# ── 格式化 ───────────────────────────────────────────────────────────


def format_top_files(files: List[Dict], n: int) -> str:
    files.sort(key=lambda x: x["tokens"], reverse=True)
    top = files[:n]
    lines = [
        f"Token 消耗 — Top {n}:",
        f"{'文件路径':55s} | {'行数':>6s} | {'Tokens':>8s} | {'KB':>6s}",
        "-" * 85,
    ]
    total = sum(f["tokens"] for f in files)
    for f in top:
        kb = round(f["chars"] / 1024, 1)
        pct = f["tokens"] / total * 100 if total > 0 else 0
        lines.append(f"{f['path']:55s} | {f['lines']:6d} | {f['tokens']:8d} | {kb:6.1f}  ({pct:.1f}%)")
    lines.append(f"\n总计: {len(files)} 文件, {total:,} tokens")
    return "\n".join(lines)


# ── Main ─────────────────────────────────────────────────────────────

BUDGET_CACHE = PROJECT_ROOT / "data" / "governance" / "context_budget.json"


def write_budget_cache(files: List[Dict]) -> Path:
    """将扫描结果写入 context_budget.json 供 gate perception 使用。"""
    files_sorted = sorted(files, key=lambda x: x["tokens"], reverse=True)
    total_tokens = sum(f["tokens"] for f in files)
    payload = {
        "total_files": len(files),
        "total_tokens": total_tokens,
        "top_consumer": files_sorted[0]["path"] if files_sorted else "",
        "top5": files_sorted[:5],
        "updated_at": __import__("datetime").datetime.now().isoformat(),
    }
    BUDGET_CACHE.parent.mkdir(parents=True, exist_ok=True)
    BUDGET_CACHE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return BUDGET_CACHE


def main():
    json_mode = "--json" in sys.argv
    write_mode = "--write" in sys.argv

    if "--budget" in sys.argv:
        idx = sys.argv.index("--budget")
        budget = int(sys.argv[idx + 1]) if idx + 1 < len(sys.argv) else 50000
        selected = recommend_files(budget)
        if json_mode:
            print(json.dumps(selected, ensure_ascii=False, indent=2))
        else:
            total_tokens = sum(f["tokens"] for f in selected)
            print(f"预算 {budget:,} tokens — 推荐 {len(selected)} 文件 ({total_tokens:,} tokens):")
            for f in selected[:30]:
                print(f"  {f['path']:55s} | {f['tokens']:>6d} tokens")
            if len(selected) > 30:
                print(f"  ... 还有 {len(selected) - 30} 个文件")
        return

    # 默认: Top N
    n = 20
    if "--top" in sys.argv:
        idx = sys.argv.index("--top")
        n = int(sys.argv[idx + 1]) if idx + 1 < len(sys.argv) else 20

    files = scan_all_files()

    if write_mode:
        cache_path = write_budget_cache(files)
        print(f"✅ 已写入 {cache_path} ({len(files)} 文件, {sum(f['tokens'] for f in files):,} tokens)")
        return

    if json_mode:
        files.sort(key=lambda x: x["tokens"], reverse=True)
        print(json.dumps(files[:n], ensure_ascii=False, indent=2))
    else:
        print(format_top_files(files, n))


if __name__ == "__main__":
    main()
