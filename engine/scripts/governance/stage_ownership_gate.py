#!/usr/bin/env python3
"""stage_ownership_gate.py — pre-commit 多窗口暂存区所有权门禁

由 .githooks/pre-commit 调用，在 commit 前校验暂存区文件是否都经 safe_stage.py 声明了所有权。

机制（v2 · 2026-06-09 女妖架构评审修正）：
1. 扫描 `data/session_runtime/*/intended_stage.json` 获取所有会话的预期暂存文件
2. 同时读取 `agent_owner_registry` 的活跃 claim（双轨桥接）
3. 过期的声明文件（>2h，对齐 agent_owner_registry DEFAULT_TTL）自动清理
4. `git diff --cached --name-only` 对比声明集合
5. 未声明的"孤儿文件" → 可能是跨窗口污染 → 阻断 commit
6. 逃生口: `SIQQIS_ALLOW_ORPHAN_STAGE=1` 或交互式确认

退出码：
  0  无孤儿文件；或所有孤儿已确认
  1  存在孤儿文件且被阻断
  2  无暂存文件（空提交场景）
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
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

ROOT = Path(__file__).resolve().parents[2]
_SESSION_RUNTIME = ROOT / "data" / "session_runtime"
_TTL_MINUTES = 120  # 声明文件有效期（对齐 agent_owner_registry DEFAULT_TTL_SECONDS=7200）

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _run_git(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_CREATE_NO_WINDOW,
    )


def _staged_files() -> set[str]:
    """返回当前暂存区所有文件（normalized paths）。"""
    result = _run_git(["diff", "--cached", "--name-only"])
    return {line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()}


def _load_declarations() -> dict[str, dict]:
    """加载所有有效（未过期）的会话声明。

    Returns:
        {normalized_path: declaration_payload, ...}
    """
    declarations: dict[str, dict] = {}
    now = dt.datetime.now(dt.timezone.utc)
    stale_dirs: list[Path] = []

    if not _SESSION_RUNTIME.exists():
        return declarations

    for session_dir in _SESSION_RUNTIME.iterdir():
        if not session_dir.is_dir():
            continue
        decl_file = session_dir / "intended_stage.json"
        if not decl_file.exists():
            continue

        try:
            with open(decl_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue  # 损坏的声明文件跳过

        # TTL 检查
        ts_str = payload.get("ts", "")
        try:
            decl_time = dt.datetime.strptime(ts_str[:19], "%Y-%m-%dT%H:%M:%S").replace(
                tzinfo=dt.timezone.utc
            )
        except (ValueError, IndexError):
            decl_time = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)

        if (now - decl_time).total_seconds() > _TTL_MINUTES * 60:
            stale_dirs.append(session_dir)
            continue

        for path in payload.get("paths", []):
            normalized = path.replace("\\", "/").strip()
            if normalized:
                # 如果多个窗口声明同一文件，保留最先声明的
                if normalized not in declarations:
                    declarations[normalized] = payload

    # 清理过期声明
    for stale_dir in stale_dirs:
        _purge_declaration(stale_dir)

    return declarations


def _purge_declaration(session_dir: Path) -> None:
    """删除过期的声明文件 + 空的 session 目录。"""
    decl = session_dir / "intended_stage.json"
    try:
        decl.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        # 如果目录只剩这个文件，删目录
        remaining = list(session_dir.iterdir())
        if not remaining:
            session_dir.rmdir()
    except OSError:
        pass


def _load_registry_claims() -> set[str]:
    """从 agent_owner_registry 读取所有活跃 claim 路径（双轨桥接）。

    Returns:
        所有被活跃 claim 的路径集合（normalized）。
    """
    try:
        sys.path.insert(0, str(ROOT))
        from scripts.governance import agent_owner_registry as _owner
    except Exception:
        return set()

    try:
        # 读取所有活跃 owner 的 claim
        owners_dir = _owner.OWNERS_DIR
        if not owners_dir.exists():
            return set()

        claimed: set[str] = set()
        now_ts = dt.datetime.now(dt.timezone.utc)

        for owner_file in owners_dir.glob("*.json"):
            try:
                with open(owner_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue

            # TTL 检查
            expires_str = data.get("expires_at", "")
            try:
                expires = dt.datetime.fromisoformat(expires_str.replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                continue

            if expires < now_ts:
                continue  # 过期的 claim 跳过

            for path in data.get("paths_i_own", []):
                normalized = path.replace("\\", "/").strip()
                if normalized:
                    claimed.add(normalized)

        return claimed
    except Exception:
        return set()


def _is_interactive() -> bool:
    """判断是否在交互式终端中（非 CI / 非 hook 静默模式）。"""
    return sys.stdin.isatty() and sys.stdout.isatty()


def main() -> int:
    # 逃生口
    if os.environ.get("SIQQIS_ALLOW_ORPHAN_STAGE", "").strip() == "1":
        print("[stage_ownership_gate] ⚠️ 跳过 · SIQQIS_ALLOW_ORPHAN_STAGE=1")
        try:
            from scripts.governance.escape_hatch_auditor import log_escape_hatch
            log_escape_hatch("SIQQIS_ALLOW_ORPHAN_STAGE", reason="ownership gate bypass", source="stage_ownership_gate:178")
        except Exception:
            pass
        return 0

    staged = _staged_files()

    # 空提交：无暂存文件
    if not staged:
        # 清理所有过期声明（空暂存区是最佳清理时机）
        _load_declarations()
        return 0

    declarations = _load_declarations()
    declared_paths = set(declarations.keys())

    # 双轨桥接：同时读取 agent_owner_registry 的活跃 claim
    registry_claims = _load_registry_claims()
    all_declared = declared_paths | registry_claims

    # 孤儿文件：已 stage 但无任何窗口声明（且不在 registry claim 中）
    orphans = staged - all_declared

    if not orphans:
        sources = []
        if declared_paths:
            sources.append(f"intended_stage {len(declared_paths)} 路径")
        if registry_claims:
            sources.append(f"registry_claim {len(registry_claims)} 路径")
        source_str = " + ".join(sources) if sources else "空集"
        print(f"[stage_ownership_gate] ✅ 暂存区 {len(staged)} 文件全部有窗口声明（{source_str}）")
        return 0

    # 存在孤儿文件
    session_list = set(
        d.get("agent_id", d.get("session_id", "unknown"))
        for d in declarations.values()
    )
    bridge_info = f"（intended_stage={len(declared_paths)}, registry_claim={len(registry_claims)}）"
    print(f"[stage_ownership_gate] ⚠️ 检测到 {len(orphans)} 个孤儿暂存文件（无窗口声明）{bridge_info}")
    for p in sorted(orphans):
        print(f"   ⚠  {p}")
    if session_list:
        print(f"[stage_ownership_gate] 当前活跃窗口: {', '.join(sorted(session_list))}")
    else:
        print("[stage_ownership_gate] 当前无活跃窗口声明（所有声明均已过期或不存在）")

    if not _is_interactive():
        print(
            "[stage_ownership_gate] ❌ 非交互模式 — 阻断提交。\n"
            "   修复: python scripts/governance/safe_stage.py <paths>\n"
            "   逃生: SIQQIS_ALLOW_ORPHAN_STAGE=1 git commit ..."
        )
        return 1

    # 交互式确认
    try:
        answer = input(
            "[stage_ownership_gate] 这些文件可能是跨窗口污染。仍要提交？[y/N] "
        ).strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = "n"

    if answer in ("y", "yes"):
        print("[stage_ownership_gate] ⚠️ 用户确认，允许提交（含孤儿文件）")
        return 0

    print("[stage_ownership_gate] ❌ 提交已阻断。请用 safe_stage.py 重新暂存。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
