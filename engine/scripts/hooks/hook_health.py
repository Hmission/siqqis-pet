#!/usr/bin/env python
"""hook 健康诊断 (P1-6, 2026-08-09).

一次性输出所有 PreToolUse hook 的当前状态: TTL 剩余 / 拦截计数 / 逃生口状态,
排查死锁不再需要逐个读 tracker 文件。

用法:
  python scripts/hooks/hook_health.py --diagnose
  python scripts/hooks/hook_health.py --diagnose --repo <外部仓>
  python scripts/hooks/hook_health.py --diagnose --json   # 机器可读

检查项:
  1. gate-guard (CP-002): 最新 session anchor 年龄 vs 阈值(3600s),
     今日 gate_deny 计数, 逃生口状态 (env + .skip 文件)
  2. scope-filename-guard (CP-011): starmap nodes.jsonl 数据状态,
     各 session 的 starmap_scope.json 定界状态
  3. tool-sequence-combined (CP-004): tracker kg_used/budget/violation_count
  4. 逃生文件列表 (.qoder/hooks/.skip-*)
  5. settings.json PreToolUse hook 链配置摘要
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

DEFAULT_REPO = (
    os.environ.get("SIQQIS_REPO_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
GATE_ANCHOR_MAX_AGE = 3600  # 与 gate-guard.py ANCHOR_MAX_AGE 保持一致
SCOPE_TTL = 3600            # 与 scope-filename-guard.py TRACKER_TTL 一致
SEQ_TTL = 1800              # 与 tool-sequence-combined.py TRACKER_TTL 一致

GATE_DENY_KINDS = {"gate_deny", "gate_soft_warn"}


def _today_str() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def _anchor_status(repo: Path) -> dict:
    """gate-guard: 扫描所有 session 的 anchor, 返回最年轻的年龄."""
    srd = repo / "data" / "session_runtime"
    best_age = None
    best_sid = None
    anchors = []
    if srd.is_dir():
        for sid in sorted(os.listdir(srd)):
            p = srd / sid / "session_anchor.json"
            if p.is_file():
                try:
                    age = time.time() - p.stat().st_mtime
                except OSError:
                    continue
                anchors.append({"sid": sid, "age_s": int(age)})
                if best_age is None or age < best_age:
                    best_age, best_sid = age, sid
    return {
        "anchors": anchors[:10],  # 最多展示 10 个
        "freshest": {"sid": best_sid, "age_s": int(best_age) if best_age is not None else None},
        "ttl_s": GATE_ANCHOR_MAX_AGE,
        "ok": best_age is not None and best_age < GATE_ANCHOR_MAX_AGE,
    }


def _gate_deny_count(repo: Path) -> dict:
    """gate-guard: 今日 gate_deny / gate_soft_warn 计数 (logs/session_mind_events.jsonl)."""
    log = repo / "logs" / "session_mind_events.jsonl"
    counts: dict[str, int] = {"gate_deny": 0, "gate_soft_warn": 0, "today": 0}
    if log.is_file():
        today = _today_str()
        try:
            with open(log, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    kind = rec.get("kind", "")
                    if kind in GATE_DENY_KINDS:
                        counts[kind] = counts.get(kind, 0) + 1
                        if str(rec.get("ts", "")).startswith(today):
                            counts["today"] += 1
        except OSError:
            pass
    return counts


def _scope_status(repo: Path) -> dict:
    """scope-filename-guard: 星图数据状态 + 各 session 定界状态."""
    nodes = repo / "data" / "starmap" / "nodes.jsonl"
    if not nodes.exists():
        node_state = "missing (auto-allow)"
    else:
        size = nodes.stat().st_size
        if size == 0:
            node_state = f"empty ({size}B, auto-allow)"
        else:
            ok_lines = 0
            try:
                with open(nodes, "r", encoding="utf-8", errors="replace") as f:
                    for _ in range(5):
                        line = f.readline()
                        if not line:
                            break
                        if line.strip():
                            try:
                                json.loads(line)
                                ok_lines += 1
                            except (json.JSONDecodeError, ValueError):
                                pass
            except OSError:
                ok_lines = -1
            node_state = (
                f"has data ({size}B, sample-ok={ok_lines}/5)"
                if ok_lines > 0
                else f"corrupt ({size}B, auto-allow)"
            )
    scopes = []
    srd = repo / "data" / "session_runtime"
    if srd.is_dir():
        for sid in sorted(os.listdir(srd)):
            p = srd / sid / "starmap_scope.json"
            if p.is_file():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    age = time.time() - data.get("updated_at", 0)
                    scopes.append({
                        "sid": sid,
                        "bounded": bool(data.get("starmap_scope_bounded")),
                        "age_s": int(age),
                        "fresh": age < SCOPE_TTL,
                    })
                except (json.JSONDecodeError, OSError):
                    scopes.append({"sid": sid, "bounded": None, "age_s": None, "fresh": False})
    return {"nodes_state": node_state, "scopes": scopes[:10], "ttl_s": SCOPE_TTL}


def _seq_status(repo: Path) -> dict:
    """tool-sequence-combined: 最新 tracker 状态."""
    srd = repo / "data" / "session_runtime"
    best: tuple[Path, float] | None = None
    if srd.is_dir():
        for sid in os.listdir(srd):
            p = srd / sid / "tool_sequence_tracker.json"
            if p.is_file():
                try:
                    mt = p.stat().st_mtime
                except OSError:
                    continue
                if best is None or mt > best[1]:
                    best = (p, mt)
    if best is None:
        return {"tracker": None}
    try:
        data = json.loads(best[0].read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"tracker": {"sid": best[0].parent.name, "corrupt": True}}
    return {
        "tracker": {
            "sid": best[0].parent.name,
            "kg_used": bool(data.get("kg_used")),
            "kg_budget": int(data.get("kg_budget", 0)),
            "violation_count": int(data.get("violation_count", 0)),
            "age_s": int(time.time() - data.get("last_update", 0)),
            "fresh": time.time() - data.get("last_update", 0) < SEQ_TTL,
        },
        "ttl_s": SEQ_TTL,
    }


def _escape_files(repo: Path) -> list[str]:
    hooks_dir = repo / ".qoder" / "hooks"
    if not hooks_dir.is_dir():
        return []
    return sorted(p.name for p in hooks_dir.glob(".skip-*"))


def _hook_chain(repo: Path) -> dict:
    """settings.json 中 PreToolUse hook 链 (只读, 不修改)."""
    settings = Path(os.environ.get("WORKBUDDY_SETTINGS", ""))
    candidates = [
        settings,
        Path.home() / ".workbuddy" / "settings.json",
    ]
    cfg = {}
    for p in candidates:
        if p and p.is_file():
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
                break
            except (json.JSONDecodeError, OSError):
                continue
    chain = []
    for block in (cfg.get("hooks") or {}).get("PreToolUse", []):
        matcher = block.get("matcher", ".*")
        for h in block.get("hooks", []):
            cmd = h.get("command", "")
            chain.append({"matcher": matcher, "command": cmd})
    return {"chain": chain, "note": "settings.json 只读展示; 禁用态见 _disabled_note 字段"}


def diagnose(repo: Path) -> dict:
    return {
        "repo": str(repo.resolve()),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "gate_guard": {
            **_anchor_status(repo),
            **{"deny_counts": _gate_deny_count(repo)},
            "escape_env": "SIQQIS_SKIP_GATE_GUARD",
            "escape_file": ".skip-gate-guard",
        },
        "scope_filenames": {**_scope_status(repo), "escape_env": "SIQQIS_SKIP_STARMAP_SCOPE"},
        "tool_sequence": {**_seq_status(repo), "escape_env": "SIQQIS_TOOL_SEQUENCE_DISABLE"},
        "escape_files": _escape_files(repo),
        "hook_chain": _hook_chain(repo),
    }


def render_human(d: dict) -> str:
    L = []
    L.append(f"== hook 健康诊断 @ {d['repo']} ({d['generated_at']}) ==")

    # gate-guard
    g = d["gate_guard"]
    fr = g["freshest"]
    if fr["age_s"] is None:
        L.append(f"[gate-guard] anchor: 无任何 session anchor → TTL 过期模式生效")
    else:
        mark = "OK" if g["ok"] else "EXPIRED"
        L.append(
            f"[gate-guard] anchor: freshest={fr['sid'][:12]} age={fr['age_s']}s "
            f"ttl={g['ttl_s']}s → {mark}"
        )
    L.append(
        f"[gate-guard] deny_counts: gate_deny={g['deny_counts']['gate_deny']} "
        f"soft_warn={g['deny_counts']['gate_soft_warn']} (today {g['deny_counts']['today']})"
    )
    L.append(
        f"[gate-guard] escape: env {g['escape_env']}=1 | file .qoder/hooks/{g['escape_file']}"
    )

    # scope-filenames
    s = d["scope_filenames"]
    L.append(f"[scope-filename] nodes.jsonl: {s['nodes_state']}")
    for sc in s["scopes"][:5]:
        if sc["bounded"] is None:
            L.append(f"[scope-filename]   {sc['sid'][:12]}: corrupt scope file")
        elif sc["bounded"] and sc["fresh"]:
            L.append(f"[scope-filename]   {sc['sid'][:12]}: bounded (fresh)")
        else:
            L.append(f"[scope-filename]   {sc['sid'][:12]}: NOT bounded (age {sc['age_s']}s)")
    L.append(f"[scope-filename] escape: env {s['escape_env']}=1")

    # tool-sequence
    t = d["tool_sequence"]
    tr = t.get("tracker")
    if tr is None:
        L.append("[tool-sequence] tracker: 不存在 (首次调用 KG 或 Read 后生成)")
    elif tr.get("corrupt"):
        L.append("[tool-sequence] tracker: 文件损坏, 需人工检查")
    else:
        mark = "OK" if (tr["kg_used"] and tr["kg_budget"] > 0) else "BLOCKED"
        L.append(
            f"[tool-sequence] tracker sid={tr['sid'][:12]} kg_used={tr['kg_used']} "
            f"budget={tr['kg_budget']} violation={tr['violation_count']} "
            f"age={tr['age_s']}s ttl={t['ttl_s']}s → {mark}"
        )
    L.append(f"[tool-sequence] escape: env {t['escape_env']}=1")

    # escape files
    ef = d["escape_files"]
    L.append(f"[escape-files] {ef if ef else '无 (.skip-* 全部不存在, 逃生口关闭)'}")

    # hook chain
    L.append("[hook-chain] PreToolUse:")
    for h in d["hook_chain"]["chain"]:
        L.append(f"  {h['matcher']:<14} {h['command']}")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE hook 健康诊断 (P1-6)")
    ap.add_argument("--diagnose", action="store_true", help="输出诊断")
    ap.add_argument("--repo", default=DEFAULT_REPO, help="目标仓库根 (默认 SIQQIS_REPO_ROOT 或母仓)")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()
    if not args.diagnose:
        ap.print_help()
        return 0
    d = diagnose(Path(args.repo))
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(render_human(d))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(f"[hook_health] 诊断异常: {e}", file=sys.stderr)
        sys.exit(1)
