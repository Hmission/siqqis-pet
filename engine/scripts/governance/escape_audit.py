"""逃生口审计（只加留痕，守卫阻断行为与退出码零变化）。

背景：hook 逃生口原为静默放行无留痕——
  · `gate-guard.py` env `SIQQIS_SKIP_GATE_GUARD=1`
  · `mind-bootstrap-guard.py` env `SIQQIS_SKIP_MIND_BOOTSTRAP=1`
  · `_guard_runner.py` `.qoder/hooks/.skip-<stem>`（用户级）
  · `gate-guard.py` env `SIQQIS_ALLOW_RAW_GIT_ADD`
本模块只解决「留痕」，不删逃生口、不改阻断逻辑。

★ 核心契约：**绝不抛异常**。审计若抛异常会把守卫拖死 ⇒ 全仓写面死锁。
失败时响亮报 stderr 并返回 False，调用方行为不受影响。

契约测试：scripts/governance/self_tests/test_escape_audit.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_AUDIT = Path(__file__).resolve().parents[2] / "data" / "_governance" / "escape_audit.jsonl"


def record_escape(guard=None, channel=None, tool=None, paths=None,
                  session=None, agent=None, audit_path=None) -> bool:
    """追加一行逃生留痕。成功 True；失败 False 且响亮报 stderr。**绝不抛异常**。"""
    try:
        path = Path(audit_path) if audit_path is not None else DEFAULT_AUDIT
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "guard": guard,
            "channel": channel,
            "tool": tool,
            "paths": list(paths) if paths else [],
            "session": session,
            "agent": agent,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except BaseException as exc:  # noqa: BLE001 - 审计绝不能拖死守卫
        try:
            print(
                f"[escape_audit] 逃生已触发但审计写入失败（不阻断）：{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
        except BaseException:
            pass
        return False