"""session_mind 审计事件流。

为 Phase 2.3「下钻命中率探针」提供最小、程序化、零 LLM 成本的事件 jsonl。
事件源:
- write_snapshot: kind="write"（trigger=patrol/manual/route/return/...）
- gate-guard 首 turn 播报: kind="first_turn_prompt"（epoch 去重）
- 下钻 Skill 查询: kind="query"（what=north_star/focus/todos/...）

R1: 不造第二中枢；事件只做可观测，不反哺事实源。
R4: 程序化 append，无 LLM / embedding。
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVENTS_LOG = ROOT / "logs" / "session_mind_events.jsonl"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def log_event(kind: str, payload: Optional[Dict[str, Any]] = None) -> bool:
    """追加一条事件到 logs/session_mind_events.jsonl。

    并发语义：用 file_mutex 保护 append，防止多线程/多进程丢行。
    返回 True/False 而非抛异常；任何 IO 错误都静默吞掉（审计流不得阻塞主链）。
    """
    rec: Dict[str, Any] = {
        "ts": _now_iso(),
        "kind": str(kind or "unknown"),
        "pid": os.getpid(),
    }
    if payload:
        try:
            for k, v in payload.items():
                rec[str(k)] = v
        except Exception:
            pass
    try:
        EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            from utils.file_mutex import file_mutex, FileMutexTimeout

            lock_path = EVENTS_LOG.with_suffix(EVENTS_LOG.suffix + ".lock")
            try:
                with file_mutex(lock_path, timeout=2.0, poll_interval=0.01):
                    with EVENTS_LOG.open("a", encoding="utf-8") as f:
                        f.write(line)
                return True
            except FileMutexTimeout:
                # 降级：锁超时也要写，宁可偶发竞争也不丢事件
                with EVENTS_LOG.open("a", encoding="utf-8") as f:
                    f.write(line)
                return True
        except Exception:
            # utils.file_mutex 不可用时退到裸 append
            with EVENTS_LOG.open("a", encoding="utf-8") as f:
                f.write(line)
            return True
    except OSError:
        return False


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="session_mind 审计事件写入器（调试用）")
    ap.add_argument("--kind", required=True)
    ap.add_argument("--json", default="{}", help="附加字段 JSON 字符串")
    args = ap.parse_args()
    try:
        payload = json.loads(args.json)
    except Exception:
        payload = {}
    ok = log_event(args.kind, payload if isinstance(payload, dict) else {})
    print(json.dumps({"ok": ok, "path": str(EVENTS_LOG)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
