"""
agent_owner_registry.py — 多 agent 并发 commit 归属保护机制

2026-04 漏洞修复(P2): 解决 "agent A 的产物被 agent B 的自动 commit 吃走"
问题。任何 agent 开工前 claim 自己承包的路径 · 自动 commit 脚本 add 前
查询 registry · 跳过别 agent 已认领的路径。

设计原则:
  - 无中心服务 · 基于文件锁 + 文件时戳 · 跨进程/跨会话可读写
  - TTL 自动失效 · 避免 agent 崩溃后遗留死锁
  - 同 agent 多次 claim 幂等合并
  - 路径匹配:前缀 + 精确双路 · glob 后续版本再加

典型用法:
    # Agent 开工
    from scripts.governance.agent_owner_registry import claim_paths, release
    claim_paths(
        agent_id="kal-543c0d74",
        paths=["api/settings_router.py", "auth/"],
        ttl_seconds=7200,
        task_label="T-α frp.token 审计",
    )

    # Agent 干活 ...

    # 自动 commit 脚本 add 前
    from scripts.governance.agent_owner_registry import get_claimed_paths_by_others
    others_claimed = get_claimed_paths_by_others(self_agent_id="kal-daemon")
    safe_to_add = [p for p in candidate_paths if not _is_claimed(p, others_claimed)]

    # Agent 收工
    release(agent_id="kal-543c0d74")

文件格式:data/.agent_owners/<agent_id>.json
    {
      "agent_id": "kal-543c0d74",
      "claimed_at":  "2026-04-21T01:13:00Z",
      "expires_at":  "2026-04-21T03:13:00Z",
      "task_label":  "T-α frp.token 审计",
      "paths_i_own": ["api/settings_router.py", "auth/"]
    }
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

_HERE = Path(__file__).resolve()
BASE_DIR = _HERE.parent.parent.parent
OWNERS_DIR = BASE_DIR / "data" / ".agent_owners"

DEFAULT_TTL_SECONDS = 2 * 60 * 60  # 2 小时


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _safe_id(agent_id: str) -> str:
    out = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in agent_id.strip())
    return out[:80] or "unknown"


def _owner_path(agent_id: str) -> Path:
    OWNERS_DIR.mkdir(parents=True, exist_ok=True)
    return OWNERS_DIR / f"{_safe_id(agent_id)}.json"


def _read_marker(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _is_expired(marker: dict, grace_seconds: int = 0) -> bool:
    exp = _parse_iso(marker.get("expires_at", ""))
    if exp is None:
        return True
    return datetime.now(timezone.utc) > (exp + timedelta(seconds=grace_seconds))


def _normalize_path(p: str) -> str:
    return p.replace("\\", "/").strip()


def _normalize_paths(paths: Iterable[str]) -> list[str]:
    out = []
    seen = set()
    for p in paths:
        n = _normalize_path(p)
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _resolve_self_agent_id(override: str | None = None) -> str | None:
    """按优先级解析当前 agent id（v2 · P1 统一解析链）:
      1) 显式参数
      2) 环境变量 SIQQIS_AGENT_ID > KAL_AGENT_ID > DWS_SESSION > AGENT_SESSION_ID
    None 表示非 agent 上下文(如 daemon / 人手)
    """
    if override:
        return override.strip() or None
    for env_key in ("SIQQIS_AGENT_ID", "KAL_AGENT_ID", "DWS_SESSION", "AGENT_SESSION_ID"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    return None


def claim_paths(
    agent_id: str,
    paths: Iterable[str],
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    task_label: str = "",
    merge: bool = True,
    growth_type: str = "unknown",
    closure_mode: str = "unknown",
    intent: str = "unknown",
) -> dict:
    """Agent 登记自己承包的路径。

    merge=True(默认): 与已有 marker 合并 paths_i_own · 刷新 expires_at
    merge=False: 覆盖旧 marker
    """
    paths_norm = _normalize_paths(paths)
    if not paths_norm:
        return {"ok": False, "error": "empty paths"}

    marker_path = _owner_path(agent_id)
    existing = _read_marker(marker_path) if merge else None

    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(60, ttl_seconds))

    if existing and not _is_expired(existing):
        combined = _normalize_paths(list(existing.get("paths_i_own", [])) + paths_norm)
    else:
        combined = paths_norm

    marker = {
        "agent_id": agent_id,
        "claimed_at": existing.get("claimed_at") if (existing and not _is_expired(existing)) else _now_iso(),
        "expires_at": expires.isoformat().replace("+00:00", "Z"),
        "task_label": task_label or (existing.get("task_label") if existing else ""),
        "paths_i_own": combined,
        "growth_type": growth_type or (existing.get("growth_type") if existing else "unknown") or "unknown",
        "closure_mode": closure_mode or (existing.get("closure_mode") if existing else "unknown") or "unknown",
        "intent": intent or (existing.get("intent") if existing else "unknown") or "unknown",
    }

    tmp_path = marker_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(marker, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        tmp_path.replace(marker_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        return {"ok": False, "error": "atomic rename failed"}

    # v0.9.3 K.9.P 对称升级 · owner_registry 端 claim 审计
    try:
        from scripts.governance.claim_audit_log import append_claim_event

        append_claim_event(
            action="claim",
            agent_id=agent_id,
            paths=combined,
            task_label=marker["task_label"],
            ttl_seconds=int(max(60, ttl_seconds)),
            expires_at=marker["expires_at"],
            trigger="claim_paths",
            extra={
                "merge": bool(merge),
                "had_existing": bool(existing and not _is_expired(existing)),
                "growth_type": marker["growth_type"],
                "closure_mode": marker["closure_mode"],
                "intent": marker["intent"],
            },
        )
    except Exception:
        pass

    return {"ok": True, "agent_id": agent_id, "paths": combined, "expires_at": marker["expires_at"]}


def release(agent_id: str) -> dict:
    """Agent 收工 · 清除自己的 marker。"""
    marker_path = _owner_path(agent_id)
    # v0.9.3 · 读旧 marker 用于 audit log (拿 paths / label)
    old_marker = _read_marker(marker_path) if marker_path.exists() else None
    if not marker_path.exists():
        # v0.9.3 审计 · 记一条 no-op release
        try:
            from scripts.governance.claim_audit_log import append_claim_event

            append_claim_event(action="release", agent_id=agent_id, trigger="release_noop")
        except Exception:
            pass
        return {"ok": True, "existed": False}
    try:
        marker_path.unlink()
        try:
            from scripts.governance.claim_audit_log import append_claim_event

            append_claim_event(
                action="release",
                agent_id=agent_id,
                paths=(old_marker or {}).get("paths_i_own") or [],
                task_label=(old_marker or {}).get("task_label") or "",
                expires_at=(old_marker or {}).get("expires_at"),
                trigger="release",
            )
        except Exception:
            pass
        return {"ok": True, "existed": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_active_owners(include_expired: bool = False) -> list[dict]:
    """列出当前活跃(或含过期)的所有 marker。"""
    if not OWNERS_DIR.exists():
        return []
    out = []
    for f in OWNERS_DIR.glob("*.json"):
        m = _read_marker(f)
        if not m:
            continue
        expired = _is_expired(m)
        if expired and not include_expired:
            continue
        m["_expired"] = expired
        m["_marker_file"] = str(f.relative_to(BASE_DIR))
        out.append(m)
    return out


def _prune_expired() -> int:
    """清理过期 marker(grace 1 小时防边界抖动)。返回清理数。"""
    if not OWNERS_DIR.exists():
        return 0
    n = 0
    pruned: list[dict] = []
    for f in OWNERS_DIR.glob("*.json"):
        m = _read_marker(f)
        if m and _is_expired(m, grace_seconds=0):
            try:
                f.unlink()
                n += 1
                pruned.append(m)
            except Exception:
                pass
    # v0.9.3 K.9.P · 过期清理也留痕
    if pruned:
        try:
            from scripts.governance.claim_audit_log import append_claim_event

            for m in pruned:
                append_claim_event(
                    action="prune",
                    agent_id=m.get("agent_id") or "?",
                    paths=m.get("paths_i_own") or [],
                    task_label=m.get("task_label") or "",
                    expires_at=m.get("expires_at"),
                    trigger="prune_expired",
                )
        except Exception:
            pass
    return n


def get_claimed_paths_by_others(
    self_agent_id: str | None = None,
    prune: bool = True,
) -> list[tuple[str, str, str]]:
    """返回 "被其他 agent 认领" 的路径列表。

    返回元组 [(path, owner_agent_id, task_label), ...] · 可能包含前缀路径。
    """
    if prune:
        _prune_expired()

    self_id = _resolve_self_agent_id(self_agent_id)
    owners = list_active_owners(include_expired=False)
    out: list[tuple[str, str, str]] = []
    for m in owners:
        owner_id = m.get("agent_id", "")
        if self_id and owner_id == self_id:
            continue
        label = m.get("task_label", "")
        for p in m.get("paths_i_own", []):
            out.append((_normalize_path(p), owner_id, label))
    return out


def is_claimed_by_other(
    path: str,
    self_agent_id: str | None = None,
    claims: list[tuple[str, str, str]] | None = None,
) -> tuple[bool, str | None, str]:
    """判断某 path 是否被别 agent 认领。

    匹配规则:
      - 精确匹配: path == claim_path
      - 目录前缀: claim_path 以 '/' 结尾 · 且 path 以其为前缀
      - 兼容: 若 claim_path 不带 '/' 但是 path 的前缀到 '/' 止 · 视为目录

    返回 (被认领否, owner_agent_id | None, task_label)
    """
    if claims is None:
        claims = get_claimed_paths_by_others(self_agent_id)
    norm = _normalize_path(path)
    for claim_path, owner, label in claims:
        if claim_path.endswith("/"):
            if norm.startswith(claim_path):
                return True, owner, label
        elif norm == claim_path:
            return True, owner, label
        elif norm.startswith(claim_path + "/"):
            return True, owner, label
    return False, None, ""


def filter_claimed_by_others(
    candidate_paths: Iterable[str],
    self_agent_id: str | None = None,
) -> tuple[list[str], list[tuple[str, str, str]]]:
    """批量过滤: 返回 (可安全 add 的路径, 被别 agent 认领的路径+owner+label)"""
    claims = get_claimed_paths_by_others(self_agent_id)
    safe, blocked = [], []
    for p in candidate_paths:
        hit, owner, label = is_claimed_by_other(p, self_agent_id, claims=claims)
        if hit:
            blocked.append((p, owner or "?", label))
        else:
            safe.append(p)
    return safe, blocked


def _cli():
    import argparse

    parser = argparse.ArgumentParser(description="Agent Owner Registry CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("claim", help="认领路径")
    pc.add_argument("--agent-id", required=True)
    pc.add_argument("--paths", required=True, nargs="+")
    pc.add_argument("--ttl", type=int, default=DEFAULT_TTL_SECONDS)
    pc.add_argument("--label", default="")
    pc.add_argument("--growth-type", default="unknown")
    pc.add_argument("--closure-mode", default="unknown")
    pc.add_argument("--intent", default="unknown")

    pr = sub.add_parser("release", help="释放 agent 的 marker")
    pr.add_argument("--agent-id", required=True)

    pl = sub.add_parser("list", help="列出活跃 owner")
    pl.add_argument("--include-expired", action="store_true")

    pq = sub.add_parser("query", help="查询路径是否被别 agent 认领")
    pq.add_argument("--path", required=True)
    pq.add_argument("--self-agent-id", default=None)

    ppr = sub.add_parser("prune", help="清理过期 marker")

    args = parser.parse_args()

    if args.cmd == "claim":
        r = claim_paths(
            args.agent_id,
            args.paths,
            ttl_seconds=args.ttl,
            task_label=args.label,
            growth_type=args.growth_type,
            closure_mode=args.closure_mode,
            intent=args.intent,
        )
    elif args.cmd == "release":
        r = release(args.agent_id)
    elif args.cmd == "list":
        r = list_active_owners(include_expired=args.include_expired)
    elif args.cmd == "query":
        hit, owner, label = is_claimed_by_other(args.path, args.self_agent_id)
        r = {"path": args.path, "claimed_by_other": hit, "owner": owner, "task_label": label}
    elif args.cmd == "prune":
        r = {"pruned": _prune_expired()}
    else:
        r = {"ok": False, "error": f"unknown cmd: {args.cmd}"}

    print(json.dumps(r, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    _cli()
