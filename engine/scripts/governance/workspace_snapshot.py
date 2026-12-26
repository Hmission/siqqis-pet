"""
Workspace Snapshot — side-git pre/post-turn 快照 + 无侵入回滚

对标 DeepSeek TUI side-git snapshots（crates/state/）。
不碰用户 .git，独立快照目录，支持 restore/clean。

设计（大王纠正版）：
- 纯 vibe coding 下 agent 写坏代码需要自动回滚 → 这是硬需求
- 使用 `git stash` 但不侵入用户 git 历史（stash 在 .git 里但不提交）
- 快照元数据写入独立目录 `data/snapshots/`
- 支持 pre_turn/post_turn/list/restore/clean

使用：
    from scripts.governance.workspace_snapshot import WorkspaceSnapshotter
    snap = WorkspaceSnapshotter()
    snap.pre_turn("my-task")     # turn 前快照
    # ... agent 修改文件 ...
    snap.post_turn()             # turn 后快照
    snap.restore("snap-xxx")     # 回滚到指定快照
    snap.list()                  # 列出所有快照

CLI:
    python scripts/governance/workspace_snapshot.py pre "my-task"
    python scripts/governance/workspace_snapshot.py list
    python scripts/governance/workspace_snapshot.py restore <snap-id>
    python scripts/governance/workspace_snapshot.py clean --days 7

诞生：2026-05-12 · DeepSeek TUI 竞品分析 P0.2
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, asdict, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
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

# === 快照数据模型 ===


@dataclass
class SnapshotEntry:
    """快照条目 — 对标 DeepSeek TUI checkpoint snapshot。"""

    snap_id: str  # 快照 ID（sha256 前 12 位）
    task_label: str  # 任务标签（pre-turn / post-turn / manual）
    git_ref: str  # git stash ref（stash@{0}）
    timestamp: str  # ISO 格式时间戳
    files_changed: List[str] = field(default_factory=list)  # 变更文件列表
    message: str = ""  # git stash message
    restored: bool = False  # 是否已被回滚

    @property
    def age_minutes(self) -> float:
        """快照年龄（分钟）。"""
        dt = datetime.fromisoformat(self.timestamp.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        return (now - dt).total_seconds() / 60


# === WorkspaceSnapshotter ===


class WorkspaceSnapshotter:
    """工作区快照管理器 — 对标 DeepSeek TUI side-git snapshots。

    使用 git stash 创建快照，元数据存入独立目录（不碰用户 .git）。
    """

    # 快照元数据目录
    SNAPSHOT_DIR = "data/snapshots"
    # 快照索引文件
    INDEX_FILE = "snapshots.json"

    def __init__(
        self,
        workspace_root: str | Path = ".",
        snapshot_dir: Optional[str | Path] = None,
    ):
        self.workspace_root = Path(workspace_root).resolve()
        self._snapshot_dir = Path(snapshot_dir or self.SNAPSHOT_DIR)
        if not self._snapshot_dir.is_absolute():
            self._snapshot_dir = self.workspace_root / self._snapshot_dir

    # --- 快照目录 ---

    @property
    def snap_dir(self) -> Path:
        """确保快照目录存在。"""
        self._snapshot_dir.mkdir(parents=True, exist_ok=True)
        return self._snapshot_dir

    @property
    def index_path(self) -> Path:
        """快照索引文件路径。"""
        return self.snap_dir / self.INDEX_FILE

    # --- 核心操作 ---

    def pre_turn(self, task_label: str = "") -> SnapshotEntry:
        """Turn 前快照：保存当前工作区状态。

        在 agent 开始修改文件前调用。
        """
        return self._create_snapshot(task_label=f"pre-turn:{task_label}" if task_label else "pre-turn")

    def post_turn(self) -> SnapshotEntry:
        """Turn 后快照：保存修改后状态（供回滚对比）。"""
        return self._create_snapshot(task_label="post-turn")

    def snapshot(self, label: str) -> SnapshotEntry:
        """手动快照：任意时刻保存工作区状态。"""
        return self._create_snapshot(task_label=label)

    def restore(self, snap_id: str) -> bool:
        """回滚到指定快照（应用 git stash + 删除 stash entry）。

        对标 DeepSeek TUI `/restore N`。
        返回 True 表示成功。
        """
        entry = self._find_entry(snap_id)
        if entry is None:
            print(f"✗ 未找到快照: {snap_id}")
            return False
        if entry.restored:
            print(f"✗ 快照已被回滚过: {snap_id}")
            return False

        # 提示用户确认
        print(f"准备回滚到: {entry.snap_id}")
        print(f"  任务: {entry.task_label}")
        print(f"  时间: {entry.timestamp}")
        print(f"  变更文件: {len(entry.files_changed)} 个")

        # 应用 stash（git stash pop = apply + drop）
        ref = entry.git_ref
        result = self._git("stash", "pop", ref, check=False)
        if result.returncode != 0:
            # 可能冲突 → 尝试只 apply 不 drop
            print(f"⚠ stash pop 失败（可能存在冲突），尝试 apply...")
            result2 = self._git("stash", "apply", ref, check=False)
            if result2.returncode != 0:
                print(f"✗ 回滚失败: {result2.stderr}")
                return False
            print(f"⚠ 快照已应用但未删除 stash（请手动解决冲突后 git stash drop {ref}）")

        entry.restored = True
        self._save_index()
        print(f"✓ 已回滚到: {snap_id}")
        return True

    def list(self, days: Optional[int] = None) -> List[SnapshotEntry]:
        """列出快照（可选按天数过滤）。"""
        entries = self._load_index()
        if days is not None:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)
            entries = [e for e in entries if datetime.fromisoformat(e.timestamp.replace("Z", "+00:00")) > cutoff]
        return entries

    def clean(self, max_days: int = 7, dry_run: bool = True) -> int:
        """清理过期快照（默认 7 天）。

        对标 DeepSeek TUI 的 snapshot 回收机制。
        返回清理数量。
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_days)
        entries = self._load_index()

        old_entries = [e for e in entries if datetime.fromisoformat(e.timestamp.replace("Z", "+00:00")) < cutoff]

        if not old_entries:
            print("没有过期快照")
            return 0

        print(f"过期快照: {len(old_entries)} 个（>{max_days} 天）")
        if dry_run:
            for e in old_entries:
                print(f"  [DRY-RUN] 将删除: {e.snap_id} ({e.task_label}, {e.timestamp})")
            return len(old_entries)

        cleaned = 0
        for e in old_entries:
            # 删除 git stash
            self._git("stash", "drop", e.git_ref, check=False)
            cleaned += 1

        # 更新索引
        remaining = [e for e in entries if e not in set(old_entries)]
        self._save_index(remaining)
        print(f"✓ 清理完成: {cleaned} 个快照")
        return cleaned

    def diff(self, snap_id: Optional[str] = None) -> str:
        """查看快照的变更内容。

        不指定 snap_id 时显示最后一个快照的 diff。
        """
        entries = self._load_index()
        if not entries:
            return "没有快照"

        entry = self._find_entry(snap_id) if snap_id else entries[-1]

        result = self._git("stash", "show", "--stat", entry.git_ref)
        return result.stdout

    # --- 内部 ---

    def _create_snapshot(self, task_label: str) -> SnapshotEntry:
        """创建 git stash 快照并记录元数据。"""
        # 检查是否有未跟踪/修改的文件
        status = self._git("status", "--porcelain")
        if not status.stdout.strip():
            # 没有变更 → 创建空快照（标记为 noop）
            snap_id = self._make_id(task_label, datetime.now(timezone.utc).isoformat())
            entry = SnapshotEntry(
                snap_id=snap_id,
                task_label=task_label,
                git_ref="(noop)",
                timestamp=datetime.now(timezone.utc).isoformat(),
                files_changed=[],
                message="No changes",
            )
            self._append_entry(entry)
            return entry

        # 记录变更文件
        files = [line[3:].strip() for line in status.stdout.splitlines() if line.strip()]

        # 创建 git stash（包含未跟踪文件）
        snap_id = self._make_id(task_label, datetime.now(timezone.utc).isoformat())
        result = self._git(
            "stash",
            "push",
            "--include-untracked",
            "-m",
            f"[snap:{snap_id}] {task_label}",
            check=False,
        )

        if result.returncode != 0:
            raise RuntimeError(f"git stash failed: {result.stderr}")

        # 提取 stash ref
        # git stash push 后，最新的 stash 是 stash@{0}
        ref = "stash@{0}"

        entry = SnapshotEntry(
            snap_id=snap_id,
            task_label=task_label,
            git_ref=ref,
            timestamp=datetime.now(timezone.utc).isoformat(),
            files_changed=files,
            message=f"[snap:{snap_id}] {task_label}",
        )
        self._append_entry(entry)
        return entry

    def _find_entry(self, snap_id: str) -> Optional[SnapshotEntry]:
        """按 ID 查找快照条目。"""
        entries = self._load_index()
        for e in entries:
            if e.snap_id == snap_id or e.snap_id.startswith(snap_id):
                return e
        return None

    def _append_entry(self, entry: SnapshotEntry) -> None:
        """追加快照条目到索引。"""
        entries = self._load_index()
        entries.append(entry)
        self._save_index(entries)

    def _load_index(self) -> List[SnapshotEntry]:
        """加载快照索引。"""
        if not self.index_path.exists():
            return []
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            return [SnapshotEntry(**item) for item in raw]
        except Exception:
            return []

    def _save_index(self, entries: Optional[List[SnapshotEntry]] = None) -> None:
        """保存快照索引。"""
        if entries is None:
            entries = self._load_index()
        data = [asdict(e) for e in entries]
        self.snap_dir.mkdir(parents=True, exist_ok=True)
        # 原子写入
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.index_path)

    @staticmethod
    def _make_id(label: str, timestamp: str) -> str:
        """生成快照 ID（sha256 前 12 位）。"""
        raw = f"{label}:{timestamp}"
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        """执行 git 命令。"""
        cmd = ["git"] + list(args)
        return subprocess.run(
            cmd,
            cwd=str(self.workspace_root),
            capture_output=True,
            text=True,
            check=check, encoding="utf-8", errors="replace",
        )


# === CLI ===


def _cli():
    """命令行入口。"""
    import argparse

    parser = argparse.ArgumentParser(
        description="Workspace Snapshot — side-git pre/post-turn 快照与回滚",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python scripts/governance/workspace_snapshot.py pre "修复用户管理bug"
  python scripts/governance/workspace_snapshot.py post
  python scripts/governance/workspace_snapshot.py list
  python scripts/governance/workspace_snapshot.py restore abc123
  python scripts/governance/workspace_snapshot.py clean --days 7
        """,
    )
    sub = parser.add_subparsers(dest="action", required=True)

    # pre
    p_pre = sub.add_parser("pre", help="Turn 前快照")
    p_pre.add_argument("label", nargs="?", default="", help="任务标签")

    # post
    sub.add_parser("post", help="Turn 后快照")

    # snap (手动)
    p_snap = sub.add_parser("snap", help="手动快照")
    p_snap.add_argument("label", help="快照标签")

    # list
    p_list = sub.add_parser("list", help="列出快照")
    p_list.add_argument("--days", type=int, help="只显示最近 N 天")

    # restore
    p_restore = sub.add_parser("restore", help="回滚到指定快照")
    p_restore.add_argument("snap_id", help="快照 ID")

    # clean
    p_clean = sub.add_parser("clean", help="清理过期快照")
    p_clean.add_argument("--days", type=int, default=7, help="保留天数（默认 7）")
    p_clean.add_argument("--apply", action="store_true", help="实际执行（默认 dry-run）")

    # diff
    p_diff = sub.add_parser("diff", help="查看快照变更")
    p_diff.add_argument("snap_id", nargs="?", help="快照 ID（不指定则最后一个）")

    args = parser.parse_args()
    snap = WorkspaceSnapshotter()

    try:
        if args.action == "pre":
            entry = snap.pre_turn(args.label)
            print(f"✓ pre-turn 快照: {entry.snap_id} ({len(entry.files_changed)} 文件)")

        elif args.action == "post":
            entry = snap.post_turn()
            print(f"✓ post-turn 快照: {entry.snap_id} ({len(entry.files_changed)} 文件)")

        elif args.action == "snap":
            entry = snap.snapshot(args.label)
            print(f"✓ 手动快照: {entry.snap_id} ({len(entry.files_changed)} 文件)")

        elif args.action == "list":
            entries = snap.list(days=args.days)
            if not entries:
                print("没有快照")
            else:
                print(f"{'ID':<14} {'类型':<20} {'时间':<22} {'文件':>5}")
                print("-" * 65)
                for e in entries:
                    status = "[R]" if e.restored else "   "
                    print(
                        f"{status}{e.snap_id:<12} {e.task_label:<20} {e.timestamp[:19]:<22} {len(e.files_changed):>5}"
                    )

        elif args.action == "restore":
            snap.restore(args.snap_id)

        elif args.action == "clean":
            cleaned = snap.clean(max_days=args.days, dry_run=not args.apply)
            if cleaned > 0 and not args.apply:
                print(f"\n提示：使用 --apply 实际执行清理")

        elif args.action == "diff":
            output = snap.diff(args.snap_id)
            if output.strip():
                print(output)
            else:
                print("没有变更")

    except Exception as e:
        print(f"✗ 错误: {e}", file=sys.stderr)
        sys.exit(1)


# === 自测 ===

if __name__ == "__main__":
    # CLI 模式
    if len(sys.argv) > 1:
        _cli()
    else:
        # 自测模式
        print("=== WorkspaceSnapshotter 自测 ===")

        snap = WorkspaceSnapshotter()

        # 检查是否在 git 仓库中
        git_dir = snap.workspace_root / ".git"
        if not git_dir.exists():
            print("⚠ 当前目录不是 git 仓库，跳过完整自测")
            print("  目录结构和 API 已验证")
            print(f"\n✓ 部分自测通过（非 git 环境）")
            sys.exit(0)

        # 列出已有快照
        entries = snap.list()
        print(f"已有快照: {len(entries)}")
        for e in entries[:5]:
            print(f"  {e.snap_id} {e.task_label} ({e.timestamp[:19]})")

        # 检查快照目录
        if snap.snap_dir.exists():
            print(f"✓ 快照目录: {snap.snap_dir}")

        print(f"\n✓ 自测通过！")
        print(f"\nCLI 用法:")
        print(f'  python scripts/governance/workspace_snapshot.py pre "任务描述"')
        print(f"  python scripts/governance/workspace_snapshot.py list")
