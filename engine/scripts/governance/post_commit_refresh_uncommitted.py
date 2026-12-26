"""post_commit_refresh_uncommitted.py

Post-commit 事件驱动刷新 system_state.json 的未提交变更字段。

为什么需要（MR-05 地图-真实对齐）:
    governance_health_check daemon 按巡检周期（分钟级）刷新
    system_state.json 的 uncommitted_changes 字段。这对 git commit
    事件是**滞后**的 —— commit 完成后，硅炁仪表盘的"未提交=N"
    仍停在 commit 前的缓存值，直到下一个 daemon tick 才更新。

    本脚本在 .githooks/post-commit 触发时立即调用真实 git status
    （scripts/governance/uncommitted_changes_core.collect_uncommitted_changes_metrics），
    原子刷新 4 个字段，让地图跟上真实。

写入字段（字段级 merge，不覆盖其他治理/AI 字段）:
    - uncommitted_changes              : 真实 tracked 计数 (int)
    - git_commit_due                   : count >= commit_threshold (bool)
    - last_uncommitted_refresh_at      : ISO-8601 UTC ("Z" 后缀)
    - last_uncommitted_refresh_trigger : "post_commit_hook"

不做什么（最小原则）:
    - 不触碰 daemon 其他字段（governance_score, files_over_limit 等）
    - 不触碰 AI 字段（today_summary 等）
    - 不调 write_system_state（那会抹掉未传入的治理字段；这里只做字段级 merge）

失败处理:
    任何异常 → stderr 一行记录 + exit 0（不阻塞用户 commit 后续）

SSOT:
    - uncommitted 真实数: scripts.governance.uncommitted_changes_core
    - daemon 兜底路径:    scripts.governance.governance_health_check.check_uncommitted_changes
    - MR-05:              .cursor/rules/meta-rule-core.mdc §MR_05_MAP_TRUTH_ALIGN
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

STATE_FILE = ROOT / "data" / "agent_inbox" / "system_state.json"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_state() -> Dict[str, Any]:
    if not STATE_FILE.exists():
        return {}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _atomic_write_state(state: Dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".system_state.", suffix=".tmp", dir=str(STATE_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def refresh(trigger: str = "post_commit_hook") -> Dict[str, Any]:
    """执行一次刷新；返回本次写入的 4 字段字典（供测试 / CLI 使用）。

    成功路径会把字段写回 STATE_FILE；失败路径返回空 dict 并 stderr 记录。
    """
    try:
        from scripts.governance.uncommitted_changes_core import (
            collect_uncommitted_changes_metrics,
            load_uncommitted_policy_rules,
        )
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[post_commit_refresh] import failed: {exc}\n")
        return {}

    try:
        policy = load_uncommitted_policy_rules()
        metrics = collect_uncommitted_changes_metrics(policy, cwd=ROOT)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[post_commit_refresh] collect failed: {exc}\n")
        return {}

    if not metrics.get("ok"):
        sys.stderr.write(f"[post_commit_refresh] metrics not ok: {metrics.get('message', '?')}\n")
        return {}

    now = _utc_now_iso()
    payload = {
        "uncommitted_changes": int(metrics.get("count", 0)),
        "git_commit_due": bool(metrics.get("git_commit_due", False)),
        "last_uncommitted_refresh_at": now,
        "last_uncommitted_refresh_trigger": trigger,
    }

    existing = _read_state()
    existing.update(payload)
    existing["updated_at"] = now

    try:
        _atomic_write_state(existing)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[post_commit_refresh] write state failed: {exc}\n")
        return {}

    sys.stderr.write(
        f"[post_commit_refresh] uncommitted={payload['uncommitted_changes']} "
        f"commit_due={payload['git_commit_due']} "
        f"trigger={trigger} at={now}\n"
    )
    return payload


def _main() -> int:
    trigger = sys.argv[1] if len(sys.argv) > 1 else "post_commit_hook"
    refresh(trigger=trigger)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
