#!/usr/bin/env python
#GT host_session_anchor | SessionStart 身份登记: 宿主 session_id -> cwd -> host 落台账 | ADR-0399
#   SSOT: docs/platform/IDE_HOST_UNIFICATION_SSOT.md
#   铁律: 纯观察者恒 exit 0 / 宿主身份由适配层声明, 守卫不猜
#   入口: SessionStart -> 出口: data/session_runtime/host_session_ledger.jsonl / _window_map/
#   测试: tests/hooks/
"""SessionStart 身份登记钩子（W8 · Qoder CN 宿主接管）。

宿主在会话启动时把 hook payload 里的 session_id 与 cwd 落到台账，供
scripts/governance/mind_anchor.py --auto 反查「本窗宿主会话 id」。

为什么需要：Qoder CN（Claude-Code 血统 SDK）不给 Bash 导出本窗会话 id，
DWS_SESSION 由 shell profile 继承而来、非本窗派生 → hook 侧桶（payload
session_id）与 gate 侧桶（DWS_SESSION）双轨。本器只做身份登记，不做任何
bootstrap 置标（§0 三步纪律仍由 mind_anchor/gate 把关）。

纪律：纯观察者，恒 exit 0（登记失败绝不断宿主会话）。
"""

import json
import os
import sys
import time
from pathlib import Path

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LEDGER = BASE_DIR / "data" / "session_runtime" / "host_session_ledger.jsonl"

try:
    import sys as _sys
    if str(BASE_DIR) not in _sys.path:
        _sys.path.insert(0, str(BASE_DIR))
    from scripts.agent.host_window import bucket_id_for_window
except Exception:
    def bucket_id_for_window(window_sid: str) -> str:
        head = (window_sid or "").split("-")[0]
        return head[:8] if len(head) >= 8 else (window_sid or "")[:8]

__siqqis_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis-ide-host-takeover",
    "description": "SessionStart 身份登记：宿主 payload session_id ↔ cwd 落台账，供 mind_anchor --auto 反查本窗会话身份",
    "capabilities": [{
        "id": "host_session_anchor",
        "file": ".qoder/hooks/host_session_anchor.py",
        "kind": "ide_host_takeover",
        "type": "hook",
        "tier": "core",
        "description": "宿主会话身份单点登记（纯观察者，恒 exit 0）",
        "health_probe": {"method": "file_exists", "target": ".qoder/hooks/host_session_anchor.py"},
        "sop_ref": "docs/platform/QODER_CN_HOST_TAKEOVER_PLAYBOOK.md",
        # 2026-11-24：upstream/downstream 挪进能力条目内（扫描器按 cap 读），否则边被丢 → 星图孤儿。
        "upstream": ["宿主 hook payload", "config/ide_hosts.json"],
        "downstream": ["data/session_runtime/host_session_ledger.jsonl", "scripts/governance/mind_anchor.py"],
    }],
    "relates": ["docs/platform/QODER_CN_HOST_TAKEOVER_PLAYBOOK.md", "docs/platform/IDE_HOST_UNIFICATION_SSOT.md"],
}

_ID_KEYS = ("session_id", "sessionId", "conversation_id", "conversationId")


def _extract(payload: dict, keys: tuple) -> str:
    for k in keys:
        v = payload.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    for field in ("tool_input", "toolInput", "input", "context", "meta"):
        nested = payload.get(field)
        if isinstance(nested, dict):
            for k in keys:
                v = nested.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    return ""


def main() -> int:
    raw = ""
    try:
        raw = sys.stdin.read()
    except Exception:
        return 0
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0

    sid = _extract(payload, _ID_KEYS)
    if not sid:
        return 0
    cwd = _extract(payload, ("cwd", "working_directory", "workingDirectory")) or os.getcwd()
    # 宿主身份（2026-12-09 P0-B）：由适配层声明（DSH runner 注入 SIQQIS_HOST=dsh），
    # 守卫不猜宿主。此前该字段恒缺 → model_router.resolve_runtime_host 恒 None
    # → data/model_usage_unified.jsonl 全量 host_missing=true（宿主主脑 token 账本全盲）。
    host = str(os.environ.get("SIQQIS_HOST", "") or "").strip().lower()[:16]
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "epoch": time.time(),
        "host_session_id": sid[:128],
        "bucket_id": bucket_id_for_window(sid),
        "cwd": str(cwd)[:300],
        "host": host,
        "event": str(payload.get("hook_event_name") or payload.get("eventName") or "SessionStart")[:40],
        "source": str(payload.get("source") or "")[:40],
        # 身份双轨取证位：Qoder CN 不给 Bash 导出本窗 uuid，DWS_SESSION 由 profile 继承。
        # 多条记录共享同一 env_dws 而 host_session_id 不同 = 跨窗共桶（mind_anchor 据此出声）。
        "env_dws": os.environ.get("DWS_SESSION", "")[:64],
    }
    try:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    # ADR-0399 闸一：窗口身份桥。键=本钩子的父进程 pid（宿主 worker），
    # agent_router 在 Bash 内沿父进程链上溯匹配 → 共桶下也能识别"本窗是谁"。
    try:
        wm = LEDGER.parent / "_window_map"
        wm.mkdir(parents=True, exist_ok=True)
        rec_w = {"host_session_id": sid[:128], "bucket_id": bucket_id_for_window(sid),
                 "cwd": str(cwd)[:300], "ts": rec["ts"], "epoch": rec["epoch"],
                 "hook_ppid": os.getppid()}
        (wm / f"{os.getppid()}.json").write_text(json.dumps(rec_w, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)
