#!/usr/bin/env python3
"""Git 钩子安装器与漂移哨兵 — 治「改了 .githooks 却没人执行」。

背景（2026-09-14 复盘实测）：Git 实际执行的是 `.git/hooks/pre-commit`，而仓库规范件在
`.githooks/pre-commit`；本机 `.git/hooks/pre-commit` 停在 2026-09-06 的旧拷贝，
两份差 2568 字节 —— 意味着 9/6 之后加进 `.githooks/` 的所有检查（含 B6 硬拦）
在本机**静默不执行**。全仓此前没有任何安装脚本，也没人校验两份是否一致：
典型的「有器官、无神经」。

为什么不用 `git config core.hooksPath .githooks`：那是改本机 git 配置，
按治理纪律不由智能体代改；改由开发者自行执行（本脚本会打印命令供复制）。

用法：
  python scripts/governance/install_git_hooks.py            # 安装/同步（幂等）
  python scripts/governance/install_git_hooks.py --check    # 只检查漂移，漂移则 rc=1
退出码：0 一致/安装成功 · 1 漂移或失败 · 2 环境异常
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / ".githooks"
DST_DIR = ROOT / ".git" / "hooks"

# 需要安装的钩子（.githooks 下的名字 → .git/hooks 下的名字）
HOOKS = ("pre-commit", "post-commit", "pre-commit-data-check")


def _digest(path: Path) -> str:
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def status() -> list[dict]:
    rows = []
    for name in HOOKS:
        src = SRC_DIR / name
        if not src.exists():
            continue
        dst = DST_DIR / name
        rows.append({
            "hook": name,
            "src_exists": True,
            "dst_exists": dst.exists(),
            "src_digest": _digest(src),
            "dst_digest": _digest(dst),
            "in_sync": dst.exists() and _digest(src) == _digest(dst),
            "src_size": src.stat().st_size,
            "dst_size": dst.stat().st_size if dst.exists() else 0,
        })
    return rows


def install() -> tuple[int, int]:
    if not SRC_DIR.is_dir():
        print(f"[hooks] 规范件目录不存在: {SRC_DIR}", file=sys.stderr)
        return 0, 1
    DST_DIR.mkdir(parents=True, exist_ok=True)

    ok = drifted = 0
    for name in HOOKS:
        src = SRC_DIR / name
        if not src.exists():
            continue
        dst = DST_DIR / name
        if dst.exists() and _digest(src) == _digest(dst):
            ok += 1
            print(f"[hooks] 已同步（跳过）: {name}")
            continue
        # 保留旧的漂移件以便回溯，不做静默删除
        if dst.exists():
            bak = dst.with_suffix(dst.suffix + ".stale")
            shutil.copy2(dst, bak)
            print(f"[hooks] 旧生效件已备份: {bak.relative_to(ROOT)}")
        shutil.copy2(src, dst)
        try:
            dst.chmod(dst.stat().st_mode | 0o755)
        except OSError:
            pass  # Windows 无 exec 位语义
        if _digest(src) != _digest(dst):
            print(f"❌ [hooks] 安装后仍不一致: {name}", file=sys.stderr)
            drifted += 1
        else:
            print(f"[hooks] ✅ 已安装: {name} ({src.stat().st_size} bytes)")
            drifted += 1
    return ok, drifted


def main() -> int:
    # 2026-09-25 RETRO 清仓：GBK 控制台下 ✅/❌ 打印会 UnicodeEncodeError（rc=1 被
    # B6 健康检查误读为“钩子漂移”）——先自保 stdout/stderr 编码，再谈漂移语义。
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Git 钩子安装器与漂移哨兵")
    ap.add_argument("--check", action="store_true", help="只检查漂移（不写），漂移则退出码 1")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args()

    if not (ROOT / ".git").exists():
        print("[hooks] 非 git 工作树，跳过", file=sys.stderr)
        return 2

    rows = status()
    bad = [r for r in rows if not r["in_sync"]]

    if args.json:
        import json

        print(json.dumps({"in_sync": not bad, "hooks": rows}, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            mark = "✅" if r["in_sync"] else "❌"
            print(
                f"{mark} {r['hook']:22s} .githooks={r['src_size']:>6}B  "
                f".git/hooks={r['dst_size']:>6}B  "
                f"{'一致' if r['in_sync'] else '漂移' + ('（生效件缺失）' if not r['dst_exists'] else '')}"
            )

    if args.check:
        if bad:
            print(
                "\n❌ 钩子漂移：Git 执行的是 .git/hooks 里的旧拷贝，"
                "你在 .githooks 里加的检查不会生效。\n"
                "   修复: python scripts/governance/install_git_hooks.py",
                file=sys.stderr,
            )
            return 1
        print("\n钩子全部同步。")
        return 0

    ok, changed = install()
    print(f"[hooks] 完成：新装/更新 {changed} 个，已同步 {ok} 个。")
    print(
        "[hooks] 可选（更彻底，需你自己决定）：把 Git 直接指向规范件，免以后再同步 —\n"
        "        git config core.hooksPath .githooks"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
