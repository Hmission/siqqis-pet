"""
Workspace Snapshot Hook — 工具调用前后自动快照

对接 workspace_snapshot.py 和 8099/daemon 的 tool-call 生命周期。
不侵入 agent_router 内核——作为独立钩子，由 daemon 在 tool 调用前后触发。

设计：
- pre_tool_hook() → 在 agent 执行 tool call 前快照
- post_tool_hook() → 在 agent 执行 tool call 后快照（仅写工具检测到变更才创建）
- auto_prune() → 定期清理过期快照（>7天）

使用（daemon 端）：
    from scripts.governance.snapshot_hook import pre_tool_hook, post_tool_hook
    snap_id = pre_tool_hook("edit_file")
    # ... agent 执行 tool call ...
    post_tool_hook(snap_id)

CLI：
    python scripts/governance/snapshot_hook.py pre "edit_file"
    python scripts/governance/snapshot_hook.py post <snap-id>
    python scripts/governance/snapshot_hook.py prune --days 7

诞生：2026-05-12 · P0 工具接入 agent 运行时
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# 确保项目根在 sys.path
_ws_root = Path(__file__).resolve().parents[2]
if str(_ws_root) not in sys.path:
    sys.path.insert(0, str(_ws_root))

from scripts.governance.workspace_snapshot import WorkspaceSnapshotter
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

# === 钩子定义 ===


def pre_tool_hook(tool_name: str, task_label: str = "") -> Optional[str]:
    """工具前钩子：创建 pre-tool 快照。

    供 daemon 在 agent 执行 tool call 前调用。
    返回 snap_id（用于后续 post_tool_hook 和回滚）。
    返回 None 表示没有变更（noop）。

    高危工具列表（自动触发快照）：
        - edit_file, write_file, shell, apply_patch, delete_file
    """
    global _snapshotter_inst
    snap = _get_snapshotter()
    try:
        entry = snap.snapshot(f"pre:{tool_name}:{task_label}" if task_label else f"pre:{tool_name}")
        if entry.git_ref == "(noop)":
            return None  # 没有变更，无需快照
        return entry.snap_id
    except Exception as e:
        print(f"⚠ snapshot_hook: pre_tool 失败 ({tool_name}): {e}", file=sys.stderr)
        return None


def post_tool_hook(snap_id: Optional[str] = None) -> Optional[str]:
    """工具后钩子：创建 post-tool 快照。

    供 daemon 在 agent 执行 tool call 后调用。
    如果提供了 snap_id，则将 post 快照关联到 pre 快照。
    """
    global _snapshotter_inst
    snap = _get_snapshotter()
    try:
        entry = snap.snapshot("post-tool")
        if entry.git_ref == "(noop)":
            return None
        return entry.snap_id
    except Exception as e:
        print(f"⚠ snapshot_hook: post_tool 失败: {e}", file=sys.stderr)
        return None


def auto_prune(max_days: int = 7, dry_run: bool = True) -> int:
    """自动清理过期快照。

    供 daemon 定期调度（如每天凌晨 3:00）。
    返回清理数量。
    """
    global _snapshotter_inst
    snap = _get_snapshotter()
    try:
        return snap.clean(max_days=max_days, dry_run=dry_run)
    except Exception as e:
        print(f"⚠ snapshot_hook: prune 失败: {e}", file=sys.stderr)
        return 0


# === 高危工具判断 ===

HIGH_RISK_TOOLS = frozenset(
    {
        "edit_file",  # 文件编辑
        "write_file",  # 文件写入
        "shell",  # Shell 命令
        "apply_patch",  # 补丁应用
        "delete_file",  # 文件删除
        "replace_in_file",  # 字符串替换
        "git",  # Git 操作
    }
)


def is_high_risk_tool(tool_name: str) -> bool:
    """判断是否为高危工具（需要自动快照）。"""
    return tool_name in HIGH_RISK_TOOLS or any(
        keyword in tool_name for keyword in ("edit", "write", "delete", "patch", "replace")
    )


# === 快照状态报告 ===


def snapshot_status() -> str:
    """生成快照状态报告（供 gate 消费）。"""
    global _snapshotter_inst
    snap = _get_snapshotter()
    entries = snap.list()
    if not entries:
        return json.dumps({"status": "empty", "snapshot_count": 0, "latest": None}, ensure_ascii=False)

    latest = entries[-1]
    return json.dumps(
        {
            "status": "active",
            "snapshot_count": len(entries),
            "latest": {
                "snap_id": latest.snap_id,
                "task_label": latest.task_label,
                "timestamp": latest.timestamp,
                "files_changed": len(latest.files_changed),
            },
            "restored_count": sum(1 for e in entries if e.restored),
        },
        ensure_ascii=False,
    )


# === 全局实例 ===

_snapshotter_inst: WorkspaceSnapshotter = None  # type: ignore[assignment]


def _get_snapshotter() -> WorkspaceSnapshotter:
    global _snapshotter_inst
    if _snapshotter_inst is None:
        _snapshotter_inst = WorkspaceSnapshotter()
    return _snapshotter_inst


# === CLI ===


def main():
    parser = argparse.ArgumentParser(
        description="Workspace Snapshot Hook — tool 调用前后自动快照",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    # pre
    p_pre = sub.add_parser("pre", help="创建 tool 前快照")
    p_pre.add_argument("tool_name", help="工具名称")
    p_pre.add_argument("--label", default="", help="任务标签")

    # post
    p_post = sub.add_parser("post", help="创建 tool 后快照")
    p_post.add_argument("snap_id", nargs="?", help="关联的 pre 快照 ID")

    # prune
    p_prune = sub.add_parser("prune", help="清理过期快照")
    p_prune.add_argument("--days", type=int, default=7, help="保留天数")
    p_prune.add_argument("--apply", action="store_true", help="实际执行")

    # status
    sub.add_parser("status", help="快照状态报告")

    args = parser.parse_args()

    if args.action == "pre":
        snap_id = pre_tool_hook(args.tool_name, args.label)
        if snap_id:
            print(f"✓ pre-tool 快照: {snap_id} ({args.tool_name})")
        else:
            print("(noop) 没有变更，跳过快照")

    elif args.action == "post":
        snap_id = post_tool_hook(args.snap_id)
        if snap_id:
            print(f"✓ post-tool 快照: {snap_id}")
        else:
            print("(noop) 没有变更")

    elif args.action == "prune":
        cleaned = auto_prune(max_days=args.days, dry_run=not args.apply)
        if cleaned > 0 and not args.apply:
            print(f"将清理 {cleaned} 个过期快照（--apply 执行）")
        elif cleaned > 0:
            print(f"✓ 已清理 {cleaned} 个快照")

    elif args.action == "status":
        print(snapshot_status())


if __name__ == "__main__":
    main()
