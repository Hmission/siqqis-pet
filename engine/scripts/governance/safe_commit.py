#!/usr/bin/env python3
"""safe_commit.py — 原子化 stage + commit (消除 TOCTOU 竞态)

替代分离的 safe_stage.py + git commit -m 两步调用。
同一 Python 进程内持 index_lock 完成 stage→commit 全流程，
消除「stage 后、commit 前」被其他窗口 raw git add 插入的 TOCTOU 间隙。

历史血案（TOCTOU 间隙导致 commit message 语义漂移）：
- 2026-04-21 commit 1ee48ee6 — T-α 的 frp 修复被广面 pathspec 带走
- 2026-05-23 commit 53b81b0ff — ADR-0139 v4 修复被 NSSM 窗口吞噬
- 2026-06-09 commit d7a65e05e — 剪辑台 4 文件被 ADR-0199 窗口 commit 吞噬
- 2026-06-09 commit 175249723 — ADR-0200 四文件被 PATROL-4 消息覆盖
- 根因: safe_stage + git commit 是两次独立 Bash 调用，中间 index_lock 是 advisory 锁
  只拦截 git_governance_async.py，不拦截 Qoder Bash 工具的 raw git add

工具行为：
1. acquire_index_lock (TTL=60s，给 commit + pre-commit hooks 留足时间)
2. 精确 reset 暂存区残留（保护他窗口已声明的路径）
3. git add -- <精确路径>
3b. --own-hunks 裁剪：同文件里混着别的窗口未提交改动时，只暂存声明归属的 hunk
    （不动工作区，别人的改动原样留在未暂存区）
4. git diff --cached --name-only 校验 staged set == 输入 set
5. 写 intended_stage.json（所有权声明）
6. 写 agent_owner_registry claim（双轨桥接）
7. 写 audit: safe_stage_ok
8. git commit -m "<message>"（同一进程，锁未释放）
8b. post-commit 回验：git diff-tree HEAD 校验 committed files == expected；不匹配则 reset --soft 自动重试（max 2）
9. release_index_lock (commit 成功)
10. 写 audit: safe_commit_ok

用法：
    python scripts/governance/safe_commit.py -m "<subject>" -m "" -m "<body>" "<path1>"...
    python scripts/governance/safe_commit.py -m "<single-line>" "<path1>"...
    python scripts/governance/safe_commit.py --dry-run -m "<msg>" "<path1>"...
    python scripts/governance/safe_commit.py --agent kal-073d5c34 -m "<msg>" "<path1>"...
    # 一个文件里只提自己那段（old 侧行号区间，分号分隔）：
    python scripts/governance/safe_commit.py -m "<msg>" --own-hunks "daemon/governance.py:1-600" "daemon/governance.py"

退出码：
    0  stage + commit 全部成功（含合法删除：index 里有、工作区已移除的 tracked 文件）
    1  stage 失败 / commit 失败 / 文件不存在且也不是已跟踪文件的删除
    2  锁获取失败（被其他进程持有）
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打 🔒/❌ 即 UnicodeEncodeError；
# 守卫类脚本判成败只信退出码，故导入段先钉死 UTF-8（家规先例: safe_stage.py / hook_health.py）。
# 不依赖 `from safe_stage import` 的被动副作用：那条 import 一旦被重构掉，崩溃就会回来。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# sys.path 确保独立运行时也能导入
_ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
if str(_ROOT_FOR_IMPORT) not in sys.path:
    sys.path.insert(0, str(_ROOT_FOR_IMPORT))

# 复用 safe_stage 内部函数（不重复实现）
from scripts.governance.safe_stage import (  # noqa: E402
    ROOT,
    AUDIT_PATH,
    _audit,
    _normalize,
    _other_session_claims,
    _partition_deletions,
    _resolve_agent_id,
    _reset_paths,
    _rollback_partial_stage,
    _run_git,
    _stage_paths,
    _staged_now,
    _sync_registry_claim,
    _write_intended_stage,
)
from scripts.governance.index_lock import (  # noqa: E402
    acquire_index_lock,
    release_index_lock,
)

# 原子化操作使用更长的 TTL（commit + pre-commit hooks 可能需要 30-45s）
_ATOMIC_TTL = 60


def failure_digest(stdout: str, stderr: str, budget: int = 600) -> str:
    """失败理由的取法：先 stderr 尾部再 stdout 尾部 —— 绝不用「开头 N 字」。

    血证（ADR-0377 §11 D8 / W8-N）：旧实现只打 `combined[:300]`，而 combined 开头是
    git 命令回显（多行 commit message 能到 1500 字），于是真正的拦截原因（pre-commit 判定、
    `Author identity unknown` 等）永远落在预算之外 —— 连败两笔都看不见理由，只能去审计文件里
    翻并发窗口的旧记录。观测面取头部还是尾部，不是排版问题，是能不能闭环的问题。
    """
    parts = []
    for label, text in (("stderr", stderr), ("stdout", stdout)):
        t = (text or "").strip()
        if t:
            parts.append("[%s 尾部] %s" % (label, t[-budget:]))
    return "\n".join(parts) or "(git 既无 stdout 也无 stderr —— 查进程是否根本没跑起来)"


def identity_preflight() -> tuple:
    """提交前先问 git 自己「你知道作者是谁吗」，不要等到 commit 撞墙再猜。

    判据只认 `git var GIT_AUTHOR_IDENT` 的实测结果，不去读 config 猜（config 空但 env 有值也合法）。
    解析不出来时给的是「用 env 传」而不是「git config --global 设上」—— 本仓红线：不改 git config。
    """
    try:
        r = _run_git(["var", "GIT_AUTHOR_IDENT"])
        return True, (r.stdout or "").strip()
    except Exception as exc:  # noqa: BLE002
        # 只取原始错误首行：git 自带的建议文本里写着 `git config --global user.email ...`，
        # 整块抄进来就等于在本仓红线的旁边递上一把锤子（实测抓到）。
        first = (str(exc).strip().splitlines() or [""])[0][:160]
        return False, ("git 无法解析作者身份（本机 config 里没有 user.*）。按本仓惯例用一次性环境变量传入，"
                       "不要改 git config：GIT_AUTHOR_NAME / GIT_AUTHOR_EMAIL / "
                       "GIT_COMMITTER_NAME / GIT_COMMITTER_EMAIL。原始错误：%s" % first)


def _commit(message: str, *, no_verify: bool = False, allow_empty: bool = False) -> dict:
    """执行 git commit，返回 {ok, stdout, stderr}。"""
    args = ["commit", "-m", message]
    if no_verify:
        args.append("--no-verify")
    if allow_empty:
        args.append("--allow-empty")
    try:
        result = _run_git(args)
        return {"ok": True, "stdout": result.stdout, "stderr": result.stderr}
    except RuntimeError as exc:
        return {"ok": False, "stdout": "", "stderr": str(exc)}


def _committed_files() -> list[str]:
    """返回 HEAD commit 包含的文件列表（相对于仓库根目录）。

    用于 post-commit 回验：对比实际入库文件与预期文件是否一致，
    防止预提交钩子执行期间其他窗口修改 .git/index 导致的语义漂移。
    """
    try:
        result = _run_git(["diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"])
        return [f.strip() for f in result.stdout.strip().split("\n") if f.strip()]
    except RuntimeError:
        return []


def main() -> int:
    parser = argparse.ArgumentParser(
        description="原子化 stage + commit · 同一进程持锁消除 TOCTOU 竞态",
    )
    parser.add_argument("paths", nargs="+", help="要提交的精确文件路径（必须全在仓库内）")
    parser.add_argument(
        "-m", "--message", action="append", default=[], dest="messages",
        help="commit message（可重复传 -m，第一段=subject，空段=段落分隔）",
    )
    parser.add_argument("--agent", default=None, help="agent_id（默认从 env 读取）")
    parser.add_argument("--dry-run", action="store_true", help="只校验 stage，不执行 commit")
    parser.add_argument("--no-verify", action="store_true", help="跳过 pre-commit hooks（逃生口）")
    parser.add_argument("--allow-empty", action="store_true", help="允许空 commit")
    parser.add_argument(
        "--own-hunks", action="append", default=[], dest="own_hunks",
        metavar="<path>:<lo>-<hi>[;<lo>-<hi>…]",
        help="只提交该文件里落在给定 old 侧行号区间的 hunk（同文件混有他窗未提交改动时用）",
    )
    args = parser.parse_args()

    if not args.messages:
        parser.error("至少需要一个 -m <message>（多段消息可重复传 -m）")
    message = "\n\n".join(args.messages)

    agent_id = _resolve_agent_id(args.agent)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # ── 输入清洗 + 校验 ──
    paths = [_normalize(p) for p in args.paths]
    # 十八期根因修：pre-commit 钩子会给每个 staged 代码文件无条件重压并 git add 它的 .gz 伴侣
    #   （.githooks/pre-commit:_gz_needs_add 还专门带一条“上一轮回滚后 .gz 未 staged 必须补 add”分支）。
    #   而 .gz 在 stage 前往往仍与 HEAD 同内容 → 无 diff → 不进 expected → 钩子一压就冒进 actual
    #   → 被误判「他窗污染 index」并自动回滚（实锤连踩三回，每次靠重跑碰运气）。
    #   正解：与钩子对齐，把已存在的 .gz 伴侣预先计入清单，不留时序赌局。
    _companions = []
    for _p in paths:
        if _p.endswith((".js", ".mjs", ".css")):
            _gz = _p + ".gz"
            if _gz not in paths and os.path.isfile(_gz):
                _companions.append(_gz)
    paths += _companions
    expected = set(paths)
    try:
        own_hunks = _parse_own_hunks(args.own_hunks)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    for hp in own_hunks:
        if hp not in expected:
            print(f"❌ --own-hunks 指向的路径不在本次提交清单里：{hp}（应同时作为位置参数传入）",
                  file=sys.stderr)
            return 1
    removed, missing = _partition_deletions(paths)
    if removed:
        print(f"🗑 合法删除（index 里有、工作区已移除）：{removed} → 将 stage 为 deletion")
    if missing:
        print(f"❌ 文件不存在：{missing}", file=sys.stderr)
        _audit({
            "ts": ts, "agent_id": agent_id,
            "event": "safe_commit_missing_files",
            "paths": paths, "missing": missing,
        })
        return 1

    # ── Step 1: 获取 index 排他锁 (TTL=60s) ──
    lock_holder = f"{agent_id}@{os.getpid()}"
    if not acquire_index_lock(lock_holder, ttl=_ATOMIC_TTL, force=False):
        print("❌ [safe_commit] index 被其他进程锁住，无法获取", file=sys.stderr)
        _audit({
            "ts": ts, "agent_id": agent_id,
            "event": "safe_commit_lock_failed",
        })
        return 2

    lock_acquired_ts = ts

    # 自获锁起即入 try/finally：锁行 print 也不例外。
    # 血证(2026-10-04)：本行 print 原落在 try 之外 + 非 UTF-8 管道 → UnicodeEncodeError 自爆，
    # 把跨仓共享的全局 index_lock 泄漏在原地（TTL 60s 内所有仓提交全被 rc=2 拒）。
    try:
        print(f"🔒 [safe_commit] index lock acquired (TTL={_ATOMIC_TTL}s, holder={lock_holder})")
        return _do_atomic_stage_commit(
            paths=paths,
            expected=expected,
            message=message,
            agent_id=agent_id,
            ts=ts,
            dry_run=args.dry_run,
            no_verify=args.no_verify,
            allow_empty=args.allow_empty,
            own_hunks=own_hunks,
        )
    finally:
        release_index_lock(reason="safe_commit_finally")


_HUNK_HDR = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _parse_own_hunks(specs: list[str]) -> dict[str, list[tuple[int, int]]]:
    """`--own-hunks <path>:10-20;35` → {path: [(10,20),(35,35)]}（行号为 old 侧）。"""
    out: dict[str, list[tuple[int, int]]] = {}
    for spec in specs or []:
        path, sep, rest = spec.partition(":")
        if not sep or not path.strip():
            raise ValueError(f"--own-hunks 需形如 <path>:<lo>-<hi>[;<lo>-<hi>…]，收到：{spec!r}")
        ivs = out.setdefault(_normalize(path.strip()), [])
        for part in rest.split(";"):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                lo, hi = part.split("-", 1)
                ivs.append((int(lo), int(hi)))
            else:
                n = int(part)
                ivs.append((n, n))
        if not ivs:
            raise ValueError(f"--own-hunks 未解析出任何行号区间：{spec!r}")
    return out


def _filter_patch(diff_text: str, intervals: list[tuple[int, int]]) -> tuple[str, int, int]:
    """从 unified diff 里只留下 old 侧与 intervals 相交的 hunk。返回 (patch, 保留, 裁掉)。

    剔掉 `index ` 指纹行：裁 hunk 后 post-image hash 已与实际不符，
    留着会让 `git apply --cached` 直接拒收。

    设计成纯函数是为了能真测试（IO 部分只是它的薄壳）。
    """
    header: list[str] = []
    hunks: list[list] = []
    cur: list | None = None
    for line in (diff_text or "").splitlines():
        m = _HUNK_HDR.match(line)
        if m:
            cur = [int(m.group(1)), int(m.group(2) or 1), [line]]
            hunks.append(cur)
        elif cur is not None:
            cur[2].append(line)
        elif not line.startswith("index "):
            header.append(line)
    keep: list[list[str]] = []
    dropped = 0
    for start, length, body in hunks:
        lo, hi = start, start + max(length, 1) - 1
        if any(a <= hi and lo <= b for a, b in intervals):
            keep.append(body)
        else:
            dropped += 1
    if not keep:
        return "", 0, dropped
    patch = "\n".join(header + [l for h in keep for l in h])
    return patch + "\n", len(keep), dropped


def _stage_own_hunks(path: str, intervals: list[tuple[int, int]]) -> tuple[int, int, str]:
    """把 path 的暂存内容裁成「只有声明归属的 hunk」。返回 (保留, 裁掉, 错误)。

    存在理由（ADR-0379 §9.5 血证）：`git add -- <file>` 是**整文件**粒度，同一个文件里
    若还留着别的窗口未提交的改动，就会被一起提交 —— 上窗因此吞过 118 行删除。
    本函数让「一个文件里只提自己那段」成为可能，且**不动工作区**：别人的 hunk
    原样留在未暂存区，由其自己的窗口继续提交。

    做法：从索引撤回该路径 → 读 `git diff HEAD -- path` → 交给 _filter_patch 筛选
    → `git apply --cached --recount -`。工作区全程不动。
    """
    _reset_paths([path])
    diff_text = _run_git(["diff", "--unified=3", "--", path]).stdout or ""
    patch, kept, dropped = _filter_patch(diff_text, intervals)
    total = kept + dropped
    if not total:
        return 0, 0, ""
    if not dropped:                      # 整文件都属本次 → 无需裁剪
        _stage_paths([path])
        return kept, 0, ""
    if not kept:                         # 一段都不是我的 → 保持未暂存
        return 0, dropped, f"{path}: 声明区间内无任何 hunk，已整体不提交"
    try:
        _run_git(["apply", "--cached", "--recount", "-"], stdin_data=patch)
    except RuntimeError as exc:
        return kept, dropped, f"{path}: git apply --cached 失败 → {exc}"
    return kept, dropped, ""


def _unchanged_tracked(candidates: set) -> set:
    """挑出「已被 git 跟踪且内容等于 HEAD」的路径 —— 对它们 `git add` 本就无事可做。

    ADR-0377 W8-O：这类路径不会出现在 `git diff --cached` 里，旧 Step 4 把它们与
    「真 add 失败」报成同一句，害调用方去查锁/权限/并发这些根本不存在的东西。
    未跟踪的新文件不算「无变化」（它们必须被 stage），所以先用 ls-files 收窄到已跟踪集。
    """
    if not candidates:
        return set()
    listed = _run_git(["ls-files", "--", *sorted(candidates)]).stdout or ""
    tracked = {_normalize(l) for l in listed.splitlines() if l.strip()}
    if not tracked:
        return set()
    changed_out = _run_git(["diff", "HEAD", "--name-only", "--", *sorted(tracked)]).stdout or ""
    changed = {_normalize(l) for l in changed_out.splitlines() if l.strip()}
    return tracked - changed


def _do_atomic_stage_commit(
    *,
    paths: list[str],
    expected: set[str],
    message: str,
    agent_id: str,
    ts: str,
    dry_run: bool,
    no_verify: bool,
    allow_empty: bool,
    own_hunks: dict[str, list[tuple[int, int]]] | None = None,
) -> int:
    """在锁保护下执行 stage → commit 全流程。由 main() 的 finally 确保锁释放。"""

    # ── Step 2: 精确 reset 暂存区残留 ──
    current_staged = _staged_now()
    if current_staged:
        unexpected = current_staged - expected
        if unexpected:
            other_claims = _other_session_claims(agent_id)
            safe_to_reset = unexpected - other_claims
            protected = unexpected & other_claims

            if protected:
                print(f"⚠️  检测到 {len(protected)} 个文件被其他窗口声明，保留其暂存：")
                for p in sorted(protected)[:10]:
                    print(f"   🔒 {p}")

            to_reset = list(unexpected)
            if to_reset:
                if dry_run:
                    print(f"[dry-run] 将精确 reset {len(to_reset)} 个文件（保护 {len(protected)} 个他窗口声明）")
                else:
                    print(f"→ 精确 reset {len(to_reset)} 个非本次目标文件（保护 {len(protected)} 个他窗口声明）")
                    _reset_paths(to_reset)

    # ── Step 3: git add ──
    if dry_run:
        print(f"[dry-run] 将 stage {len(paths)} 个文件：")
        for p in paths:
            print(f"   ✓ {p}")
        print(f"[dry-run] commit message: {message[:60]}...")
        return 0

    _pre_staged = _staged_now()
    try:
        _stage_paths(paths)
    except RuntimeError as exc:
        print(f"❌ git add 失败：{exc}", file=sys.stderr)
        # N3 根治：旧实现在这里直接 return 1，把半途 stage 的内容留在索引里，
        # 下一个窗口一声 raw git commit 就全带走——工具自己制造它要防的事故。
        rolled_back = _rollback_partial_stage(_pre_staged)
        _audit({
            "ts": ts, "agent_id": agent_id,
            "event": "safe_commit_git_add_failed",
            "paths": paths, "error": str(exc),
            "rolled_back": rolled_back,
        })
        return 1

    # ── Step 3b: hunk 级归属裁剪（--own-hunks）──
    if own_hunks:
        for hp, ivs in own_hunks.items():
            kept, dropped, err = _stage_own_hunks(hp, ivs)
            if err:
                print(f"❌ hunk 裁剪失败：{err}", file=sys.stderr)
                # 不能就这么退出：Step 3 已把整份清单 stage 了，留一个「半暂存索引」
                # 在这里，下一个窗口一声 raw git commit 就会把它们一起带走 ——
                # 这正是本工具要防的那类事，不能自己制造它。
                # N3 后统一用差集回滚：仅回滚本次真 stage 上去的，不误删他窗受保护暂存。
                rolled_back = _rollback_partial_stage(_pre_staged)
                print("↩︎ 已回滚本次 stage，索引恢复原状（工作区未动）")
                _audit({
                    "ts": ts, "agent_id": agent_id,
                    "event": "safe_commit_own_hunks_failed",
                    "path": hp, "intervals": ivs, "kept": kept, "dropped": dropped,
                    "error": err, "rolled_back": rolled_back,
                })
                return 1
            if dropped:
                print(f"✂️  {hp}: 保留 {kept} 个归属 hunk，裁掉 {dropped} 个未声明归属的（工作区未动）")

    # ── Step 4: 校验 staged set == expected ──
    actual_staged = _staged_now()
    if actual_staged != expected:
        extra = actual_staged - expected
        missing_after = expected - actual_staged
        # 【ADR-0377 W8-O】旧写法把「已被跟踪且内容等于 HEAD」报成「少了（add 失败）」：
        # git add 对无变化的文件本就无事可做，不会出现在 diff --cached 里——两者同形时
        # 调用方会去查锁、权限、并发这些根本不存在的问题。
        nochange = _unchanged_tracked(missing_after) if missing_after else set()
        real_missing = missing_after - nochange
        if nochange:
            print(f"ℹ️  {len(nochange)} 个路径已跟踪且与 HEAD 一致 → git add 无事可做（不是失败）：")
            for p in sorted(nochange)[:10]:
                print(f"   · {p}")
        if extra or real_missing:
            print(f"❌ staged set 与输入不符！")
            if extra:
                print(f"  多出（race 嫌疑）：{sorted(extra)[:10]}")
            if real_missing:
                print(f"  少了（真 add 失败）：{sorted(real_missing)}")
            _audit({
                "ts": ts, "agent_id": agent_id,
                "event": "safe_commit_staged_mismatch",
                "expected": sorted(expected),
                "actual": sorted(actual_staged),
                "extra": sorted(extra),
                "missing": sorted(real_missing),
                "unchanged_tracked": sorted(nochange),
            })
            return 1
        # 只剩下「无变化」这一类 → 本轮没东西可提
        if not actual_staged and not allow_empty:
            print("❌ 本轮目标路径全部无内容变化，拒绝空提交（确需空提交请加 --allow-empty）")
            _audit({
                "ts": ts, "agent_id": agent_id,
                "event": "safe_commit_nothing_to_commit",
                "paths": paths, "unchanged_tracked": sorted(nochange),
            })
            return 1
        expected = set(actual_staged)  # 下一步以实际暂存面为准（无变化项已确认不是失败）
        print(f"→ 继续提交实际有变化的 {len(actual_staged)} 个路径（已剔除 {len(nochange)} 个无变化项）")

    # ── Step 5: 写 intended_stage.json ──
    declaration_path = _write_intended_stage(agent_id, paths, ts)

    # ── Step 6: 双轨桥接 agent_owner_registry ──
    _sync_registry_claim(agent_id, paths)

    # ── Step 7: audit safe_stage_ok ──
    _audit({
        "ts": ts, "agent_id": agent_id,
        "event": "safe_stage_ok",
        "paths": sorted(paths),
        "count": len(paths),
    })

    print(f"✅ 已精确 stage {len(paths)} 个文件（agent={agent_id}）：")
    for p in sorted(paths):
        print(f"   ✓ {p}")

    # ── Step 7b: 作者身份预检（失败理由必须指名补救方式，不再让 git 静默拦）──
    _id_ok, _id_note = identity_preflight()
    if not _id_ok:
        print(f"❌ [identity] {_id_note}", file=sys.stderr)
        _audit({
            "ts": ts, "agent_id": agent_id,
            "event": "safe_commit_identity_unresolved",
            "paths": sorted(paths), "detail": _id_note[:400],
        })
        return 1
    print(f"→ 作者身份：{_id_note}")

    # ── Step 8: git commit + post-commit 回验（同一进程，锁未释放，最多重试 2 次）──
    POST_VERIFY_MAX_ATTEMPTS = 2
    success = False
    for attempt in range(1, POST_VERIFY_MAX_ATTEMPTS + 1):
        if attempt > 1:
            print(f"   ↻ 重试 commit (attempt {attempt}/{POST_VERIFY_MAX_ATTEMPTS})...")
        else:
            print(f"\n→ git commit -m \"{message[:60]}{'...' if len(message) > 60 else ''}\"")

        commit_result = _commit(message, no_verify=no_verify, allow_empty=allow_empty)

        if not commit_result["ok"]:
            combined = f"{commit_result['stdout']}\n{commit_result['stderr']}"
            if "nothing to commit" in combined:
                print("ℹ️ 无变更需提交（working tree clean）")
                _audit({
                    "ts": ts, "agent_id": agent_id,
                    "event": "safe_commit_nothing_to_commit",
                    "paths": sorted(paths),
                })
                return 0

            digest = failure_digest(commit_result["stdout"], commit_result["stderr"])
            print(f"❌ git commit 失败：\n{digest}", file=sys.stderr)
            _audit({
                "ts": ts, "agent_id": agent_id,
                "event": "safe_commit_failed",
                "paths": sorted(paths),
                "message": message[:200],
                "error": combined[:500],
                "error_digest": digest[:1500],
            })
            return 1

        # ── Step 8b [NEW]: post-commit 回验 ──
        # 防止预提交钩子执行期间（30-45s）其他窗口的进程修改 .git/index
        committed = set(_committed_files())
        if committed == expected:
            success = True
            break

        # 不匹配：记录并回滚
        verify_ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(f"⚠️  [safe_commit] 提交内容被污染！预提交钩子执行期间其他窗口修改了 index。")
        print(f"   预期({len(expected)}): {sorted(expected)}")
        print(f"   实际({len(committed)}): {sorted(committed)}")
        _audit({
            "ts": verify_ts, "agent_id": agent_id,
            "event": "safe_commit_post_verify_mismatch",
            "attempt": attempt,
            "expected": sorted(expected),
            "actual": sorted(committed),
        })
        try:
            _run_git(["reset", "--soft", "HEAD~1"])
            print(f"   ↩ 已回滚 HEAD~1")
        except RuntimeError as exc:
            print(f"❌ 回滚失败：{exc}", file=sys.stderr)
            _audit({
                "ts": verify_ts, "agent_id": agent_id,
                "event": "safe_commit_post_verify_rollback_failed",
                "error": str(exc),
            })
            return 1

        # 回滚后修复 stage
        actual_staged = _staged_now()
        if actual_staged != expected:
            print(f"   ↻ 回滚后 staged set 不符，正在修复...")
            to_reset = list(actual_staged - expected)
            if to_reset:
                _reset_paths(to_reset)
            _stage_paths(paths)

    if not success:
        print(f"❌ 重试 {POST_VERIFY_MAX_ATTEMPTS} 次后仍被污染，已回滚，请人工介入。")
        _audit({
            "ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "agent_id": agent_id,
            "event": "safe_commit_post_verify_exhausted",
            "max_attempts": POST_VERIFY_MAX_ATTEMPTS,
        })
        return 1

    # ── Step 9: 锁由 finally 释放 ──
    # ── Step 10: audit safe_commit_ok ──
    commit_ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _audit({
        "ts": commit_ts, "agent_id": agent_id,
        "event": "safe_commit_ok",
        "paths": sorted(paths),
        "count": len(paths),
        "message": message[:200],
    })

    print(f"✅ commit 成功（原子化 stage+commit，锁已释放）")
    print(f"audit: {AUDIT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
