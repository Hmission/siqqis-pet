"""开工前 git alignment 预检 — 防多写入源（VPN 抖动/多 worktree/daemon/分身）重复劳动。

触发场景（L8-05 多写入源撞车）：
  断网重启、切换会话、dev 窗口与 daemon 并存等 — HEAD 可能已被 6 小时内推进，
  若闷头干可能重复实现已 commit 的工作。

用法：开工前 30s 执行。
    python scripts/governance/git_alignment_precheck.py
    python scripts/governance/git_alignment_precheck.py --hours 12  # 扩大窗口

输出：
  - 最近 N 小时的 HEAD 推进 commit（作者 / 时间 / stat）
  - 如有 != 当前作者的 commit，高亮警告（可能是别的写入源产物）
  - 建议：若发现重合主题，先 git log --grep/扫 ledger，再决定"跟上"或"重做"

零副作用（只读 git 元数据），不写盘、不改 state。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timedelta, timezone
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


def _run(cmd: list[str]) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout or "", r.stderr or ""
    except FileNotFoundError:
        return 127, "", "git not found"


def _recent_commits(hours: int) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rc, out, _ = _run(
        [
            "git",
            "log",
            f"--since={since}",
            "--pretty=format:%h\x01%ae\x01%ai\x01%s",
            "HEAD",
        ]
    )
    commits: list[dict] = []
    if rc != 0:
        return commits
    for ln in out.splitlines():
        parts = ln.split("\x01")
        if len(parts) != 4:
            continue
        commits.append(
            {
                "hash": parts[0],
                "author_email": parts[1],
                "at": parts[2],
                "subject": parts[3],
            }
        )
    return commits


def _current_author() -> str:
    _, out, _ = _run(["git", "config", "user.email"])
    return (out or "").strip()


def main() -> int:
    ap = argparse.ArgumentParser(description="开工前 git alignment 预检")
    ap.add_argument("--hours", type=int, default=6, help="查看最近 N 小时（默认 6）")
    ap.add_argument("--quiet", action="store_true", help="无新 commit 时不打印")
    args = ap.parse_args()

    commits = _recent_commits(args.hours)
    current = _current_author()

    if not commits:
        if not args.quiet:
            print(f"[alignment] HEAD 近 {args.hours}h 无推进 — 可以直接开工")
        return 0

    foreign = [c for c in commits if c["author_email"] != current]

    print(f"[alignment] HEAD 近 {args.hours}h 推进 {len(commits)} 个 commit（当前作者 {current}）：")
    for c in commits[:20]:
        tag = "  " if c["author_email"] == current else "!!"
        print(f"  {tag} {c['hash']}  {c['at']}  [{c['author_email']}]  {c['subject'][:80]}")
    if len(commits) > 20:
        print(f"  ... 省略 {len(commits) - 20} 条")

    if foreign:
        print()
        print(
            f"[alignment] ⚠ 检出 {len(foreign)} 条**非当前作者** commit — 可能是别的写入源（daemon / 分身 / VPN 重启后同步）"
        )
        print("[alignment] 建议：")
        print("  1) 扫主题：git log --grep='<你即将做的主题关键词>' --since=\"{}h ago\"".format(args.hours))
        print("  2) 扫 ledger §留给下一班：docs/platform/SESSION_TECH_DEBT_LEDGER_*.md")
        print("  3) 看活体 drift 报告：data/governance/pseudo_stability_report.json")
        print("  4) 如主题重合 → 认领前跑 git diff <commit> 评估'跟上还是重做'")
        return 2
    print()
    print("[alignment] 全部是自己的 commit — 可以直接开工，无撞车风险")
    return 0


if __name__ == "__main__":
    sys.exit(main())
