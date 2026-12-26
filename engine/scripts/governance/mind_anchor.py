#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""§0 心智三步锚点落盘器（W8 · 无记忆检索工具宿主的解锁正解）。

背景：.qoder/hooks/mind-bootstrap-guard.py 原唯一解锁动作是「调用记忆检索类工具」
（search_memory / UpdateMemory）。Qoder CN 等宿主工具集里不存在该动作（运行时零命中），
新窗一旦缺锚点便被 CP-010 硬阻断，只能人工 guard_refresh 兜底。

本器把解锁语义从「碰一个工具」升级为「把三步答案真落盘」：五要素缺一即拒（exit 2），
齐了才写 mind_bootstrap_state.json。纪律更强、且在所有宿主可用。

用法（宿主会话内，一条命令）：
  python scripts/governance/mind_anchor.py \\
    --task "做什么" --baseline "基准" --method "方法论" \\
    --scan "星图/KG/6D/专工/9D → 用哪些" --vision "管中窥豹?更大上下文?边界" \\
    [--session <宿主会话id> | --auto]

会话身份解析序：--session > --auto（读 host_session_ledger.jsonl 本窗条目）> env DWS_SESSION。
"""
from __future__ import annotations

import argparse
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

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data" / "session_runtime" / "host_session_ledger.jsonl"

FIELDS = ("task", "baseline", "method", "scan", "vision")

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "chain": "siqqis_core-mind-bootstrap",
    "description": "§0 三步锚点落盘器：五要素齐才写 mind_bootstrap_state，替代无记忆工具宿主的不可达解锁动作",
    "capabilities": [{
        "id": "mind_anchor",
        "file": "scripts/governance/mind_anchor.py",
        "kind": "mind_bootstrap",
        "type": "script",
        "tier": "core",
        "description": "§0 三步锚点 CLI（拒绝型：缺项 exit 2）· 跨宿主通用解锁口",
        "health_probe": {"method": "file_exists", "target": "scripts/governance/mind_anchor.py"},
        "sop_ref": "docs/platform/QODER_CN_HOST_TAKEOVER_PLAYBOOK.md",
        # 2026-11-24：upstream/downstream 必须写在**能力条目内**（扫描器按 cap 读，
        # 94 个清单文件里 79 个如此）。原先写在顶层 → 边被丢 → 星图里本能力成孤儿。
        "upstream": ["AGENTS.md §0", "config/siqqis_core_mind_bootstrap.md", "data/session_runtime/host_session_ledger.jsonl"],
        "downstream": ["data/session_runtime/<sid>/mind_bootstrap_state.json", ".qoder/hooks/mind-bootstrap-guard.py"],
    }],
    "relates": ["docs/platform/QODER_CN_HOST_TAKEOVER_PLAYBOOK.md", "config/siqqis_core_mind_bootstrap.md"],
}


def _state_path(sid: str) -> Path:
    return ROOT / "data" / "session_runtime" / sid / "mind_bootstrap_state.json"


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _ledger_entries() -> list[dict]:
    if not LEDGER.is_file():
        return []
    out = []
    for line in LEDGER.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if isinstance(rec, dict) and rec.get("host_session_id"):
            out.append(rec)
    return out


def resolve_session(explicit: str | None, auto: bool, cwd: str, window_s: float) -> tuple[str, str]:
    """返回 (session_id, 解析来源)。--auto 优先取本 cwd 最新条目，回退全局最新。"""
    if explicit:
        return explicit.strip(), "cli --session"
    entries = _ledger_entries()
    if auto and entries:
        fresh = [e for e in entries if time.time() - float(e.get("epoch", 0)) <= window_s]
        pool = fresh or entries
        here = [e for e in pool if str(e.get("cwd", "")).replace("\\", "/").rstrip("/")
                == cwd.replace("\\", "/").rstrip("/")]
        pick = (here or pool)[-1]
        return str(pick["host_session_id"]), "host_session_ledger"
    env_sid = os.environ.get("DWS_SESSION", "").strip()
    if env_sid:
        return env_sid, "env:DWS_SESSION"
    return "", "unresolved"


SHARING_LOG = ROOT / "logs" / "host_session_sharing.jsonl"


def _sharing_log_disabled() -> bool:
    return os.environ.get("MIND_ANCHOR_NO_SHARING_LOG", "").strip() == "1"


def _already_logged_today(this_sid: str, sibling_ids: list[str]) -> bool:
    """同一 (本窗, 兄弟集合, 当日) 只留一条——防每次锚点都追加造成的噪声账。"""
    if not SHARING_LOG.is_file():
        return False
    today = time.strftime("%Y-%m-%d", time.gmtime())  # 日志 ts 用 UTC，去重必须同源
    key = (this_sid, tuple(sorted(sibling_ids)))
    try:
        for line in SHARING_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip() or today not in line:
                continue
            rec = json.loads(line)
            if rec.get("this_window") == key[0] and \
                    tuple(sorted(s.get("host_session_id", "") for s in rec.get("siblings") or [])) == key[1]:
                return True
    except Exception:
        return False
    return False


def detect_shared_bucket(resolved_sid: str) -> list[dict]:
    """共桶取证：账本里 env_dws 与本窗相同、但 host_session_id 不同的窗口 = 身份双轨实据。

    Qoder CN 的 DWS_SESSION 由 shell profile 继承而非本窗派生，因此同机多窗会落进同一个
    session_runtime 桶（gate/route/return 互相看得见）。这里只**出声留痕**，不改判身份——
    定案权在 host_payload_probe（手册 §4 W8c）。静默共存才是真正的风险。
    """
    dws = os.environ.get("DWS_SESSION", "").strip()
    if not dws:
        return []
    others = {}
    for rec in _ledger_entries():
        hs = str(rec.get("host_session_id") or "")
        if not hs or hs == resolved_sid:
            continue
        if str(rec.get("env_dws") or "").strip() == dws:
            prev = others.get(hs)
            if prev is None or float(rec.get("epoch", 0)) > float(prev.get("epoch", 0)):
                others[hs] = rec
    out = [{"host_session_id": hs, "cwd": rec.get("cwd", ""), "ts": rec.get("ts", "")}
           for hs, rec in others.items()]
    if out and not _sharing_log_disabled() and not _already_logged_today(resolved_sid, [s["host_session_id"] for s in out]):
        try:
            SHARING_LOG.parent.mkdir(parents=True, exist_ok=True)
            import datetime as _d
            with SHARING_LOG.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "ts": _d.datetime.now(_d.timezone.utc).isoformat().replace("+00:00", "Z"),
                    "this_window": resolved_sid,
                    "shared_dws_bucket": dws,
                    "siblings": out,
                }, ensure_ascii=False) + "\n")
        except Exception:
            pass  # 留痕自身不得变成阻断源
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="§0 心智三步锚点落盘器（缺项即拒）")
    for key, label in zip(FIELDS, ("做什么", "基准", "方法论", "能力扫描→用哪些", "视野校验/边界")):
        ap.add_argument(f"--{key.replace('_', '-')}", dest=key, default="", help=label)
    ap.add_argument("--session", help="宿主会话 id（hook payload session_id）")
    ap.add_argument("--auto", action="store_true", help="从 host_session_ledger 反查本窗会话 id")
    ap.add_argument("--cwd", default=os.getcwd(), help=argparse.SUPPRESS)
    ap.add_argument("--window", type=float, default=1800.0, help="--auto 取账窗口（秒），默认 30min")
    args = ap.parse_args(argv)

    missing = [k for k in FIELDS if not getattr(args, k, "").strip()]
    if missing:
        print("❌ §0 锚点不完整 — 缺 " + " / ".join(missing), file=sys.stderr)
        print("   五要素：--task 做什么 --baseline 基准 --method 方法论 --scan 能力扫描 --vision 视野校验", file=sys.stderr)
        print("   详见 AGENTS.md §0 与 config/siqqis_core_mind_bootstrap.md", file=sys.stderr)
        return 2

    sid, origin = resolve_session(args.session, args.auto, args.cwd, args.window)
    if not sid:
        print("❌ 无法解析会话 id：请用 --session <宿主 payload session_id>，或在被阻断那次调用的指南针里读取 sid",
              file=sys.stderr)
        print("   （SessionStart 钩子 host_session_anchor.py 未接线时 --auto 无账可查）", file=sys.stderr)
        return 2

    anchor = {k: getattr(args, k).strip() for k in FIELDS}
    payload = {
        "bootstrapped": True,
        "ts": time.time(),
        "source": "mind_anchor",
        "session_id": sid,
        "identity_origin": origin,
        "anchor": anchor,
    }
    _atomic_write(_state_path(sid), payload)
    dws = os.environ.get("DWS_SESSION", "").strip()
    alias_note = ""
    if dws and dws != sid:
        twin = dict(payload)
        twin["session_id"] = dws
        twin["alias_of"] = sid
        _atomic_write(_state_path(dws), twin)
        alias_note = f" + DWS 别名桶 {dws}"

    print(f"✅ §0 锚点已落盘 session={sid}（身份来源={origin}{alias_note}）")
    print(f"   🧭 心智锚点：{anchor['task']} | 基准={anchor['baseline']} | 方法论={anchor['method']}")
    print(f"   🔭 能力扫描：{anchor['scan']}")
    print(f"   🦅 视野校验：{anchor['vision']}")
    siblings = detect_shared_bucket(sid)
    if siblings:
        print(f"   ⚠️ 共桶告警：DWS_SESSION={os.environ.get('DWS_SESSION', '').strip()} 同时被 "
              f"{len(siblings)} 个宿主窗口使用（{', '.join(s['host_session_id'][:8] for s in siblings)}）"
              f"→ 本窗禁随手 return/route 覆写他窗链态；留痕 {SHARING_LOG.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
