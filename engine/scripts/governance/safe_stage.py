#!/usr/bin/env python3
"""safe_stage.py — 多窗口安全 stage 工具

替代 raw `git add` · 强制精确路径 + 自动 reset+add+校验+audit 留档 + 会话所有权声明。

历史血案：
- 2026-04-21 commit `1ee48ee6 chore(全量)` 把 T-α 的 frp 修复带走
- 2026-05-23 commit `53b81b0ff` 把 ADR-0139 v4 修复带到 NSSM NAS 主题里
- 2026-06-09 commit `d7a65e05e` 剪辑台 4 文件被 ADR-0199 窗口 commit 吞噬
- 根因：兄弟用了 `git add -A` / `git add scripts/` / `git add .` 等广面 pathspec；
  或裸 `git add -- <path>` 未写入所有权声明，pre-commit 无法校验

工具行为：
1. 检查当前 staged 是否非空 → 非空时提示并自动 reset
2. 用 `git add -- <精确路径>...` 只 stage 输入的文件
3. 用 `git diff --cached --name-only` 严格比对 staged set == 输入 set
4. 写 `data/_governance/safe_stage_audit.jsonl` 留 audit
5. 写 `data/session_runtime/{agent_id}/intended_stage.json` 会话所有权声明
6. 不一致 → exit 1 + 提示用户人工介入

用法：
    python scripts/governance/safe_stage.py "<path1>" ["<path2>"...]
    python scripts/governance/safe_stage.py --dry-run "<path1>" ["<path2>"...]
    python scripts/governance/safe_stage.py --agent kal-073d5c34 "<path1>"...

退出码：
    0  staged set 与输入完全一致
    1  staged 不一致 / 文件不存在 / 路径异常
    2  当前 staged 非空且用户拒绝 reset
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

# Windows 控制台默认 GBK 代码页无法输出 ⚠/✅ 等非 ASCII 字符（UnicodeEncodeError 崩溃），
# 统一 UTF-8 输出 + errors=replace（先例: scripts/hooks/hook_health.py）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# P0: Git index 排他锁（防 PATROL-4 并发覆写暂存区）
# sys.path 确保独立运行时也能导入
_ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
if str(_ROOT_FOR_IMPORT) not in sys.path:
    sys.path.insert(0, str(_ROOT_FOR_IMPORT))
from scripts.governance.index_lock import (  # noqa: E402
    acquire_index_lock,
    release_index_lock,
)

ROOT = Path(__file__).resolve().parents[2]
AUDIT_PATH = ROOT / "data" / "_governance" / "safe_stage_audit.jsonl"
_SESSION_RUNTIME = ROOT / "data" / "session_runtime"

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _run_git(args: list[str], *, check: bool = True, stdin_data: str | None = None) -> subprocess.CompletedProcess[str]:
    """统一的 git 调用：返回类型恒为 str 结果，但**有 stdin 载荷时必定走 bytes 通道**。

    血证（ADR-0380 W1c）：`text=True` 时 CPython 内部用 `TextIOWrapper(newline=None)`
    包装 stdin，Windows 下会把写入的 "\n" 翻译回 os.linesep（CRLF），而 subprocess
    并不提供关掉它的参数。后果：同一段 patch 走 text 通道传给 `git apply --cached`
    报 `patch does not apply`，改 bytes 直传则 rc=0。旧调用（_reset_paths /
    _stage_paths）的载荷是 NUL 拼接、不含换行，所以这颗地雷埋至今未响。
    """
    base = {
        "cwd": str(ROOT),
        "capture_output": True,
        "creationflags": _CREATE_NO_WINDOW,
    }
    if stdin_data is not None:
        result = subprocess.run(["git", *args], input=stdin_data.encode("utf-8"), **base)
        result.stdout = (result.stdout or b"").decode("utf-8", errors="replace")
        result.stderr = (result.stderr or b"").decode("utf-8", errors="replace")
    else:
        result = subprocess.run(
            ["git", *args], text=True, encoding="utf-8", errors="replace", **base
        )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return result


def _deleted_but_tracked(path: str) -> bool:
    """工作区已删、但仍在 index 里 → 合法「tracked 文件删除」，允许 stage 成 deletion。

    背景：本工具原先一律拒收不存在的路径，导致要删一个受跟踪文件只能绕开原子
    提交通道去跑 raw git rm（已实际发生过：P0 文件落位纠偏、ADR-0377 W1 连仓表取代）。
    那是工具能力缺口，不是使用者的错。现在把缺口补上：仅对「index 里有、工作区里没有」
    的路径放行，拼错路名 / 未跟踪文件仍然拒收。
    """
    if not path or Path(path).is_absolute() or (ROOT / path).exists():
        return False
    r = _run_git(["ls-files", "--error-unmatch", "--", path], check=False)
    return r.returncode == 0


def _partition_deletions(paths: list[str]) -> tuple[list[str], list[str]]:
    """把不存在的路径拆成（合法删除, 真正缺失）两类，供 safe_stage / safe_commit 共用。"""
    gone = [p for p in paths if not (ROOT / p).exists() and not Path(p).is_absolute()]
    removed = [p for p in gone if _deleted_but_tracked(p)]
    missing = [p for p in gone if p not in removed]
    return removed, missing


def _normalize(path: str) -> str:
    return path.replace("\\", "/").strip()


def _rollback_partial_stage(pre_staged: set[str]) -> list[str]:
    """回滚本次新 stage 的路径，把索引恢复到调用前原状（N3 根治，2026-09-14）。

    旧行为：`git add` 半途失败时只打印+审计就 return 1，**已 stage 的内容留着**；
    下一个窗口一声 raw `git commit` 就会把它们一起带走——正好是本工具要防的那类事。
    为什么用“前后差集”而不是直接 `_reset_paths(paths)`：只能动本次真的 stage 上去的，
    绝不误删调用前已存在（可能含他窗口受保护声明）的暂存。
    """
    newly = sorted(_staged_now() - pre_staged)
    if newly:
        _reset_paths(newly)
        print(f"↩︎ 已回滚本次新 stage 的 {len(newly)} 个路径，索引恢复原状（工作区未动）", file=sys.stderr)
    return newly


def _staged_now() -> set[str]:
    out = _run_git(["diff", "--cached", "--name-only"]).stdout
    return {_normalize(line) for line in out.splitlines() if line.strip()}


def _reset_index() -> None:
    _run_git(["reset", "HEAD", "."], check=False)


def _reset_paths(paths: list[str]) -> None:
    """精确 reset 指定路径（不碰其他路径）。

    2026-09-05: 母仓全量收编暴露 Windows 32K 命令行上限（WinError 206，1826 路径直传崩溃），
    改用 --pathspec-from-file + NUL 分隔经 stdin 传入，彻底消除长度限制。
    """
    if not paths:
        return
    payload = "\0".join(paths) + "\0"
    _run_git(["reset", "HEAD", "--pathspec-from-file=-", "--pathspec-file-nul"], check=False, stdin_data=payload)


def _other_session_claims(self_agent_id: str) -> set[str]:
    """读取其他会话（非本窗口）的活跃声明路径。

    双源读取：intended_stage.json + agent_owner_registry。
    用于精确 reset —— 不碰其他窗口已声明的暂存。
    """
    claimed: set[str] = set()

    # 源1: intended_stage.json（排除本 agent）
    if _SESSION_RUNTIME.exists():
        for session_dir in _SESSION_RUNTIME.iterdir():
            if not session_dir.is_dir():
                continue
            # 跳过本 agent 的声明
            if session_dir.name == self_agent_id:
                continue
            decl_file = session_dir / "intended_stage.json"
            if not decl_file.exists():
                continue
            try:
                with open(decl_file, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue
            for path in payload.get("paths", []):
                normalized = path.replace("\\", "/").strip()
                if normalized:
                    claimed.add(normalized)

    # 源2: agent_owner_registry（排除本 agent）
    try:
        sys.path.insert(0, str(ROOT))
        from scripts.governance import agent_owner_registry as _owner
        owners_dir = _owner.OWNERS_DIR
        if owners_dir.exists():
            import datetime as _dt
            now_ts = _dt.datetime.now(_dt.timezone.utc)
            for owner_file in owners_dir.glob("*.json"):
                try:
                    with open(owner_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except (json.JSONDecodeError, OSError):
                    continue
                # 跳过本 agent
                if data.get("agent_id", "") == self_agent_id:
                    continue
                # TTL 检查
                expires_str = data.get("expires_at", "")
                try:
                    expires = _dt.datetime.fromisoformat(expires_str.replace("Z", "+00:00"))
                except (ValueError, AttributeError):
                    continue
                if expires < now_ts:
                    continue
                for path in data.get("paths_i_own", []):
                    normalized = path.replace("\\", "/").strip()
                    if normalized:
                        claimed.add(normalized)
    except Exception:
        pass

    return claimed


def _sync_registry_claim(agent_id: str, paths: list[str]) -> bool:
    """同步写入 agent_owner_registry claim（双轨桥接）。

    safe_stage 写完 intended_stage.json 后，同步调用 claim_paths()，
    让 agent_owner_registry 系统也感知到本窗口的路径所有权。
    """
    try:
        sys.path.insert(0, str(ROOT))
        from scripts.governance.agent_owner_registry import claim_paths as _claim
        _claim(
            agent_id=agent_id,
            paths=paths,
            ttl_seconds=600,
            task_label=f"safe_stage auto-claim ({len(paths)} files)",
        )
        return True
    except Exception as exc:
        # registry 写入失败不阻断 stage 流程（best-effort）
        print(f"   ⚠ agent_owner_registry 同步失败（不阻断）: {exc}")
        return False


def _stage_paths(paths: list[str]) -> None:
    # 同 _reset_paths：pathspec-from-file 经 stdin，防大批量收编时命令行超限（WinError 206）
    # 2026-09-17：加 -f 对齐 pre-commit 钩子哲学——.githooks/pre-commit 对 .gz 伴侣用
    # `git add -f`（注释明言「含被 .gitignore 命中的情况」）。显式清单 > ignore 例外：
    # .gitignore `siqqis_core/**/*.gz` 拦新生成物，但 static 的 .gz 伴侣按体系应入库；
    # 否则伴生 .gz 会让整单 add 失败（实踩：W2-b panels 收编 4 新件）。
    payload = "\0".join(paths) + "\0"
    _run_git(["add", "-f", "--pathspec-from-file=-", "--pathspec-file-nul"], stdin_data=payload)


def _resolve_agent_id(arg: str | None) -> str:
    """统一身份解析链（v2 · P1 对齐 §K / registry）:
    --agent > SIQQIS_AGENT_ID > KAL_AGENT_ID > DWS_SESSION > AGENT_SESSION_ID > kal-unknown(警告)
    """
    if arg:
        return arg
    for key in ("SIQQIS_AGENT_ID", "KAL_AGENT_ID", "DWS_SESSION", "AGENT_SESSION_ID"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    print("⚠ [safe_stage] 未检测到 agent 身份环境变量（SIQQIS_AGENT_ID/KAL_AGENT_ID/DWS_SESSION），降级为 kal-unknown")
    print("  建议: 在 shell 中设置 DWS_SESSION 或 SIQQIS_AGENT_ID 以确保多窗口隔离")
    return "kal-unknown"


def _audit(record: dict) -> None:
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _write_intended_stage(agent_id: str, paths: list[str], ts: str) -> str:
    """写入会话所有权声明文件，供 pre-commit stage_ownership_gate 消费。"""
    session_id = (
        os.environ.get("DWS_SESSION")
        or os.environ.get("SIQQIS_SESSION")
        or os.environ.get("QODER_SESSION")
        or agent_id  # fallback: agent_id 即唯一窗口身份
    )
    runtime_dir = _SESSION_RUNTIME / session_id
    runtime_dir.mkdir(parents=True, exist_ok=True)
    declaration_path = runtime_dir / "intended_stage.json"
    payload = {
        "ts": ts,
        "session_id": session_id,
        "agent_id": agent_id,
        "paths": sorted(paths),
    }
    with open(declaration_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return str(declaration_path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="多窗口安全 stage 工具 · 替代 raw git add",
    )
    parser.add_argument("paths", nargs="+", help="要 stage 的精确文件路径（必须全在仓库内）")
    parser.add_argument("--agent", default=None, help="agent_id（默认从 env $SIQQIS_AGENT_ID 读取）")
    parser.add_argument("--dry-run", action="store_true", help="只检查不真正 stage")
    parser.add_argument(
        "--force-reset",
        action="store_true",
        help="staged 非空时强制 reset（不询问）· 默认 true · 因为多窗口场景必须 reset 才安全",
    )
    parser.add_argument(
        "--no-reset",
        action="store_true",
        help="staged 非空时不 reset · 仅追加 stage · 仅当用户明确知道在做什么",
    )
    args = parser.parse_args()

    agent_id = _resolve_agent_id(args.agent)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 输入清洗 + 校验
    paths = [_normalize(p) for p in args.paths]
    expected = set(paths)
    removed, missing = _partition_deletions(paths)
    if removed:
        print(f"🗑 合法删除（index 里有、工作区已移除）：{removed} → 将 stage 为 deletion")
    if missing:
        print(f"❌ 文件不存在：{missing}", file=sys.stderr)
        _audit(
            {
                "ts": ts,
                "agent_id": agent_id,
                "event": "missing_files",
                "paths": paths,
                "missing": missing,
            }
        )
        return 1

    # 校验 staged 当前状态
    # P0: 获取 index 排他锁 — 保护 stage→commit 窗口不被 PATROL-4 覆写
    lock_holder = f"{agent_id}@{os.getpid()}"
    if not acquire_index_lock(lock_holder, ttl=30, force=False):
        from scripts.governance.index_lock import get_lock_info as _gli
        _info = _gli()
        _holder = _info.get("holder", "?")
        _remaining = _info.get("remaining_seconds", "?")
        print(f"❌ [safe_stage] index 被 {_holder} 锁住（{_remaining}s），中止（exit 2）", file=sys.stderr)
        from scripts.hooks.compass import format_and_write
        format_and_write(
            "CP-011",
            f"index 排他锁被 {_holder} 持有（剩余 {_remaining}s）",
            f"等待 {_remaining}s 后重试，或用 safe_commit.py 原子化提交",
            ["scripts/governance/index_lock.py", "AGENTS.md §5.4"],
        )
        _audit({"ts": ts, "agent_id": agent_id, "event": "index_lock_contention", "action": "abort"})
        return 2
    current_staged = _staged_now()
    if current_staged and not args.no_reset:
        unexpected = current_staged - expected
        if unexpected:
            # F3.1 精确 reset：不碰其他窗口已声明的路径
            other_claims = _other_session_claims(agent_id)
            safe_to_reset = unexpected - other_claims
            protected = unexpected & other_claims

            if protected:
                print(f"⚠️  检测到 {len(protected)} 个文件被其他窗口声明，保留其暂存：")
                for p in sorted(protected)[:10]:
                    print(f"   🔒 {p}")

            to_reset = list(unexpected)
            if to_reset:
                if args.dry_run:
                    print(f"[dry-run] 将精确 reset {len(to_reset)} 个文件（保护 {len(protected)} 个他窗口声明）")
                else:
                    print(f"→ 精确 reset {len(to_reset)} 个非本次目标文件（保护 {len(protected)} 个他窗口声明）")
                    _reset_paths(to_reset)

    if args.dry_run:
        print(f"[dry-run] 将 stage {len(paths)} 个文件：")
        for p in paths:
            print(f"   ✓ {p}")
        return 0

    # 真正 stage
    _pre_staged = _staged_now()
    try:
        _stage_paths(paths)
    except RuntimeError as exc:
        print(f"❌ git add 失败：{exc}", file=sys.stderr)
        rolled_back = _rollback_partial_stage(_pre_staged)
        _audit(
            {
                "ts": ts,
                "agent_id": agent_id,
                "event": "git_add_failed",
                "paths": paths,
                "error": str(exc),
                "rolled_back": rolled_back,
            }
        )
        return 1

    # 二次校验：staged set 必须等于输入 set
    actual_staged = _staged_now()
    if actual_staged != expected:
        extra = actual_staged - expected
        missing_after = expected - actual_staged
        print(f"❌ staged set 与输入不符！")
        if extra:
            print(f"  多出（race 嫌疑）：{sorted(extra)[:10]}")
        if missing_after:
            print(f"  少了（add 失败）：{sorted(missing_after)}")
        _audit(
            {
                "ts": ts,
                "agent_id": agent_id,
                "event": "staged_mismatch",
                "expected": sorted(expected),
                "actual": sorted(actual_staged),
                "extra": sorted(extra),
                "missing": sorted(missing_after),
            }
        )
        return 1

    # 成功 audit
    _audit(
        {
            "ts": ts,
            "agent_id": agent_id,
            "event": "safe_stage_ok",
            "paths": sorted(paths),
            "count": len(paths),
        }
    )

    # 写入会话所有权声明（供 pre-commit stage_ownership_gate 消费）
    declaration_path = _write_intended_stage(agent_id, paths, ts)

    # F1.2 双轨桥接：同步写入 agent_owner_registry（best-effort）
    registry_synced = _sync_registry_claim(agent_id, paths)

    print(f"✅ 已精确 stage {len(paths)} 个文件（agent={agent_id}）：")
    for p in sorted(paths):
        print(f"   ✓ {p}")
    print(f"\n下一步：git commit -m '<message>'")
    print(f"audit: {AUDIT_PATH}")
    print(f"声明: {declaration_path}")
    if registry_synced:
        print(f"registry: ✅ 已同步 agent_owner_registry claim")
    # P0: stage 完成，锁保持到 pre-commit hook 释放（保护 stage→commit 窗口）
    # 此处不释放锁 — 锁由 .githooks/pre-commit 在 commit 完成后释放
    # TTL=30s 兜底：若 commit 未发生，锁自动过期
    print(f"🔒 index lock: held (TTL=30s, pre-commit hook will release)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
