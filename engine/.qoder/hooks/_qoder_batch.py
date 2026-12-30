#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
#GT _qoder_batch | Qoder 同 matcher 多守卫合并单进程执行（进程链 N→1） | ADR-0399 / ADR-0384 E7
  SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md
  铁律: 宿主中立（守卫仍 CC 方言，本层只做调度）| fail-open（绝不拖死宿主）| exit 2 透传
  入口: .qoder/settings.json（Qoder hooks）→ 出口: 守卫 stdout/stderr/exit · data/runtime/qoder_batch_audit.jsonl
  测试: tests/hooks/test_qoder_batch.py

Qoder 批量钩子执行器 —— 同一 matcher 的多个守卫合并成一次进程。

为什么有这东西（2026-12-09 实测）：
  .qoder/settings.json 里 PreToolUse 有 24 条命令、PostToolUse 有 10 条。
  Qoder 桥接是严格串行 `for group / for hook / await runHook`，每条钩子都新起
  一条 shell→python 进程链。单个 python 启动约 46ms（实测），一次工具调用
  命中 7~10 条钩子，纯启动就 300~460ms，与治理逻辑无关。

  把同一 matcher 组的多条守卫收进一次调用，进程链 N→1。守卫脚本本体零改动
  （仍是 Claude 方言：stdin JSON → exit 0/2）。

用法（settings.json command）：
  python .qoder/hooks/_qoder_batch.py --budget 20 a-guard.py b-guard.py

契约：
  - 任一守卫 exit 2 → 立即中断并透传该守卫 stderr（硬阻断语义不变）
  - 非 SystemExit 异常 → fail-open（记审计，继续下一个），绝不把宿主拖死
  - --budget（秒，默认 20）：总预算，超出后剩余守卫跳过并记 note=budget
  - payload 原样重放给每个守卫（每个守卫都能独立读到完整 stdin）
  - 审计：data/runtime/qoder_batch_audit.jsonl（event/rc/ms/guard）
"""
from __future__ import annotations

import io
import json
import os
import runpy
import sys
import time
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
AUDIT = HOOKS_DIR.parents[1] / "data" / "runtime" / "qoder_batch_audit.jsonl"

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _read_payload() -> str:
    raw = sys.stdin.buffer.read()
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _audit(rec: dict) -> None:
    try:
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _payload_session_id(payload_text: str) -> str:
    """从 hook payload 取宿主会话 id（本窗唯一身份真源，ADR-0421）。"""
    try:
        data = json.loads(payload_text or "{}")
    except (json.JSONDecodeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    keys = ("session_id", "sessionId", "conversation_id", "conversationId")
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for nest in ("meta", "context"):
        blob = data.get(nest)
        if isinstance(blob, dict):
            for key in keys:
                value = blob.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return ""


def main(argv: list[str]) -> int:
    budget = 20.0
    guards: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "--budget" and i + 1 < len(argv):
            try:
                budget = float(argv[i + 1])
            except ValueError:
                pass
            i += 2
            continue
        guards.append(argv[i])
        i += 1

    if not guards:
        return 0

    payload = _read_payload()
    # ADR-0421 §3-2：桥接层注入窗口身份。runpy 同进程执行时守卫只能读环境变量，
    # 不注入即回退 DWS_SESSION（用户级共享 → 任一窗 gate 全桶免检）。
    sid = _payload_session_id(payload)
    if sid and not os.environ.get("SIQQIS_HOST_SESSION"):
        os.environ["SIQQIS_HOST_SESSION"] = sid
    started = time.monotonic()
    event = os.environ.get("CLAUDE_HOOK_EVENT_NAME", "unknown")

    for guard in guards:
        script = (HOOKS_DIR / guard).resolve()
        if not script.is_file():
            _audit({"event": event, "guard": guard, "rc": 0, "note": "missing"})
            continue
        if time.monotonic() - started > budget:
            _audit({"event": event, "guard": guard, "rc": 0, "note": "budget"})
            continue

        t0 = time.monotonic()
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(payload)
        try:
            runpy.run_path(str(script), run_name="__main__")
            rc = 0
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else (2 if exc.code else 0)
        except BaseException as exc:  # fail-open：守卫自身 bug 不拖死宿主
            rc = 0
            _audit({"event": event, "guard": guard, "rc": -1,
                    "error": f"{type(exc).__name__}: {exc}"[:200]})
        finally:
            sys.stdin = old_stdin

        _audit({"event": event, "guard": guard, "rc": rc,
                "ms": round((time.monotonic() - t0) * 1000)})
        if rc == 2:
            return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))