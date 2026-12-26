#!/usr/bin/env python3
"""Cursor 交互通道健康体检：一键看通道是否接近挂死阈值。

范围（全部只读，零外网、零 LLM，秒级返回）：
- workspaceStorage（`%APPDATA%/Cursor/User/workspaceStorage/<id>/`）大小
- `agent-transcripts/` 文件数 + 体积 + tier 分布
- `data/memory_graph/` 节点/边行数（只看 stat，不读内容）
- `data/transcripts_index/archive.jsonl` / `health.json` 摘要
- Cursor 主进程 / MCP 相关进程 RSS
- 阈值告警与建议动作（compress-warm / purge-cold / guard / kill-mcp）

用法：
  python scripts/diag/channel_health.py
  python scripts/diag/channel_health.py --json      # 只输出 JSON
  python scripts/diag/channel_health.py --strict    # 有任何告警时返回非 0
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from scripts.diag.cursor_freeze_probe import (  # noqa: E402
    _find_workspace_storage_size,
    _wmic_processes,
)

DEFAULT_TRANSCRIPTS_ROOT = (
    Path(os.environ.get("APPDATA", "")) / "Cursor" / "projects" / "d-cursor-OneTakeMVP" / "agent-transcripts"
    if os.environ.get("APPDATA")
    else None
)


def _count_jsonl_rows(p: Path, cap: int = 200_000) -> int:
    """行数统计：只扫字节不解析。cap 保险防止极端大文件卡住。"""
    if not p.exists():
        return 0
    try:
        n = 0
        with open(p, "rb") as f:
            for _ in f:
                n += 1
                if n >= cap:
                    return cap
        return n
    except OSError:
        return 0


def _stat_tree(root: Path) -> dict:
    if not root or not root.exists():
        return {"exists": False, "files": 0, "bytes": 0}
    files = 0
    total = 0
    try:
        for p in root.rglob("*.jsonl"):
            try:
                s = p.stat()
                files += 1
                total += s.st_size
            except OSError:
                continue
    except OSError:
        pass
    return {
        "exists": True,
        "files": files,
        "bytes": total,
        "mb": round(total / 1024 / 1024, 2),
        "path": str(root),
    }


def _read_json(p: Path) -> Any:
    try:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return None


def _memory_graph_summary() -> dict:
    try:
        from scripts.agent.memory_graph_paths import EDGES_PATH, INDEX_DIR, NODES_PATH
    except Exception:
        return {"available": False}
    nodes_rows = _count_jsonl_rows(NODES_PATH)
    edges_rows = _count_jsonl_rows(EDGES_PATH)
    nodes_mb = round(NODES_PATH.stat().st_size / 1024 / 1024, 2) if NODES_PATH.exists() else 0.0
    edges_mb = round(EDGES_PATH.stat().st_size / 1024 / 1024, 2) if EDGES_PATH.exists() else 0.0
    index_dirs = []
    if INDEX_DIR.is_dir():
        try:
            for sub in INDEX_DIR.iterdir():
                if sub.is_dir():
                    n = sum(1 for _ in sub.iterdir())
                    index_dirs.append({"name": sub.name, "files": n})
        except OSError:
            pass
    return {
        "available": True,
        "nodes_rows": nodes_rows,
        "nodes_mb": nodes_mb,
        "edges_rows": edges_rows,
        "edges_mb": edges_mb,
        "indexes": index_dirs,
    }


def _cursor_user_data_summary() -> dict:
    """读 data/cursor_user_data_index/ 下 archive.jsonl + health.json 的摘要。"""
    idx_dir = ROOT / "data" / "cursor_user_data_index"
    archive_path = idx_dir / "archive.jsonl"
    health_path = idx_dir / "health.json"
    out: dict[str, Any] = {"available": archive_path.is_file() or health_path.is_file()}
    out["archive_rows"] = _count_jsonl_rows(archive_path)
    h = _read_json(health_path)
    if isinstance(h, dict):
        out["last_action"] = h.get("last_action")
        out["cursor_running"] = h.get("cursor_running")
        out["cursor_process_count"] = h.get("cursor_process_count")
        out["saved_mb"] = h.get("saved_mb")
        out["by_tier"] = h.get("by_tier")
    return out


def _transcripts_index_summary() -> dict:
    try:
        from scripts.agent.memory_graph_paths import ARCHIVE_INDEX_PATH, HEALTH_PATH
    except Exception:
        return {"available": False}
    archive_rows = _count_jsonl_rows(ARCHIVE_INDEX_PATH)
    health = _read_json(HEALTH_PATH)
    out: dict[str, Any] = {
        "available": True,
        "archive_jsonl_rows": archive_rows,
        "archive_path": str(ARCHIVE_INDEX_PATH),
    }
    if isinstance(health, dict):
        out["health_ts"] = health.get("ts")
        out["health_action"] = health.get("action")
        snap = health.get("snapshot") or {}
        if snap:
            out["snapshot"] = {
                "files": snap.get("files"),
                "total_mb": snap.get("total_mb"),
                "tier_counts": snap.get("tier_counts"),
                "archive_entries": snap.get("archive_entries"),
                "graph_sessions": snap.get("graph_sessions"),
                "archived_and_in_graph": snap.get("archived_and_in_graph"),
            }
    return out


def _transcripts_tree_snapshot() -> dict:
    """直接扫当前 transcripts 目录，得到实时 tier 计数。优先读 health.json 避免长时 IO。"""
    try:
        from scripts.agent.memory_graph_paths import default_transcripts_root
        from scripts.agent.transcript_archive import (
            _collect_health_snapshot,
        )

        tr = default_transcripts_root()
        return _collect_health_snapshot(transcripts_root=tr, hot_days=3, warm_max_days=30)
    except Exception as e:
        return {"error": str(e)[:200]}


def _eval_verdict(summary: dict, args: argparse.Namespace) -> dict:
    """基于阈值给出 verdict + actions。"""
    alerts: list[str] = []
    actions: list[str] = []

    ws = (summary.get("workspace_storage") or {}).get("mb") or 0
    if ws >= args.threshold_ws_mb:
        alerts.append(f"workspaceStorage {ws}MB ≥ {args.threshold_ws_mb}MB")
        actions.append(
            "重启 Cursor 并在设置里 'Clear workspace state' 可能缓解；"
            "确认 .vscode/settings.json 的 search.exclude 包含大目录。"
        )

    procs = summary.get("processes") or []
    for p in procs:
        if not isinstance(p, dict):
            continue
        rss_mb = round((p.get("rss_bytes") or 0) / 1024 / 1024, 1)
        if p.get("tag") == "cursor_main" and rss_mb >= args.threshold_rss_mb:
            alerts.append(f"cursor_main RSS {rss_mb}MB ≥ {args.threshold_rss_mb}MB (pid={p.get('pid')})")
            actions.append("保存工作后重启该 Cursor 窗口；若频繁触发考虑关闭扩展或拆分多窗口。")
        if p.get("tag") == "mcp_related" and rss_mb >= args.threshold_mcp_rss_mb:
            alerts.append(f"mcp RSS {rss_mb}MB ≥ {args.threshold_mcp_rss_mb}MB (pid={p.get('pid')})")
            actions.append(f"尝试 taskkill /F /PID {p.get('pid')} 然后让 Cursor 重启该 MCP server。")

    tree = summary.get("transcripts_tree") or {}
    tier = tree.get("tier_counts") or {}
    total_mb = tree.get("total_mb") or 0
    if total_mb >= args.threshold_tr_mb:
        alerts.append(f"transcripts {total_mb}MB ≥ {args.threshold_tr_mb}MB")
        actions.append("运行：python scripts/agent/transcript_archive.py --compress-warm --include-cold")
    cold = tier.get("cold") or 0
    if cold > 0:
        ag = tree.get("archive_entries") or 0
        gs = tree.get("graph_sessions") or 0
        if ag >= cold and gs >= cold:
            actions.append("cold 已归档且已蒸馏，可执行：python scripts/agent/transcript_archive.py --purge-cold")

    idx = summary.get("transcripts_index") or {}
    snap = idx.get("snapshot") or {}
    if snap and not alerts:
        ok_ratio = snap.get("archived_and_in_graph") or 0
        want = snap.get("archive_entries") or 0
        if want and ok_ratio < want:
            alerts.append(f"archive_entries={want} 但 archived_and_in_graph={ok_ratio}，可能需要重跑蒸馏")
            actions.append("python scripts/agent/transcript_distiller.py --rules-only")

    mg = summary.get("memory_graph") or {}
    if not mg.get("available") or (mg.get("nodes_rows") or 0) == 0:
        alerts.append("memory_graph 缺失或空")
        actions.append("python scripts/agent/transcript_distiller.py --rules-only")

    level = "ok"
    if alerts:
        level = "warn"
        if any("RSS" in a or "workspaceStorage" in a for a in alerts):
            level = "critical"

    return {"level": level, "alerts": alerts, "actions": actions}


def _render_text(summary: dict, verdict: dict) -> str:
    lines: list[str] = []
    lines.append("=" * 64)
    lines.append(f"Cursor 通道健康体检  ts={summary.get('ts')}")
    lines.append("=" * 64)
    ws = summary.get("workspace_storage") or {}
    lines.append(f"[workspaceStorage]  {ws.get('mb', '?')}MB  path={ws.get('path', '?')}")

    tree = summary.get("transcripts_tree") or {}
    if "error" in tree:
        lines.append(f"[transcripts]       error: {tree['error']}")
    else:
        tc = tree.get("tier_counts") or {}
        lines.append(
            f"[transcripts]       files={tree.get('files')}  mb={tree.get('total_mb')}  "
            f"hot={tc.get('hot', 0)} warm={tc.get('warm', 0)} cold={tc.get('cold', 0)}  "
            f"archived={tree.get('archive_entries', 0)}  in_graph={tree.get('graph_sessions', 0)}"
        )

    mg = summary.get("memory_graph") or {}
    if mg.get("available"):
        lines.append(
            f"[memory_graph]      nodes={mg.get('nodes_rows')}  edges={mg.get('edges_rows')}  "
            f"nodes_mb={mg.get('nodes_mb')}  edges_mb={mg.get('edges_mb')}"
        )
    else:
        lines.append("[memory_graph]      <not available>")

    cud = summary.get("cursor_user_data") or {}
    if cud.get("available"):
        tiers = cud.get("by_tier") or {}
        tier_s = ", ".join(f"{k}:{v.get('count', 0)}" for k, v in tiers.items()) if isinstance(tiers, dict) else "-"
        lines.append(
            f"[cursor_user_data]  archived={cud.get('archive_rows', 0)}  "
            f"saved={cud.get('saved_mb', 0)}MB  "
            f"cursor_procs={cud.get('cursor_process_count', '?')}  [{tier_s}]"
        )
    else:
        lines.append("[cursor_user_data]  <no archive yet; run cursor_user_data_archive.py plan>")

    procs = summary.get("processes") or []
    if procs:
        lines.append("[processes]")
        for p in procs[:20]:
            if not isinstance(p, dict):
                continue
            rss_mb = round((p.get("rss_bytes") or 0) / 1024 / 1024, 1)
            lines.append(
                f"  {p.get('tag', '?'):<14} pid={p.get('pid', '?'):<8} " f"rss={rss_mb:>7}MB  {p.get('name', '?')}"
            )

    lines.append("-" * 64)
    lines.append(f"verdict: {verdict['level'].upper()}")
    for a in verdict["alerts"]:
        lines.append(f"  [ALERT] {a}")
    for a in verdict["actions"]:
        lines.append(f"  [DO]    {a}")
    if not verdict["alerts"]:
        lines.append("  ✓ 通道健康，无阈值告警。")
    return "\n".join(lines)


def _write_inbox_alert(summary: dict, verdict: dict, *, min_level: str) -> Path | None:
    """只在 verdict 达到 min_level（warn|critical）时写一份 JSON 到 agent_inbox。

    去重：用内容指纹，同一指纹 24h 内只写一次（由 daemon/scheduler 侧观察）。
    """
    level = verdict.get("level", "ok")
    order = {"ok": 0, "warn": 1, "critical": 2}
    if order.get(level, 0) < order.get(min_level, 1):
        return None

    inbox_root = ROOT / "data" / "agent_inbox"
    inbox_root.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    import hashlib

    payload = {
        "kind": "channel_health_alert",
        "ts": summary.get("ts"),
        "level": level,
        "alerts": verdict.get("alerts", []),
        "actions": verdict.get("actions", []),
        "summary_head": {
            "workspace_storage_mb": (summary.get("workspace_storage") or {}).get("mb"),
            "transcripts_mb": (summary.get("transcripts_tree") or {}).get("total_mb"),
            "tier_counts": (summary.get("transcripts_tree") or {}).get("tier_counts"),
            "memory_graph_nodes": (summary.get("memory_graph") or {}).get("nodes_rows"),
        },
    }
    fp = hashlib.sha256(
        json.dumps({"alerts": verdict.get("alerts", []), "level": level}, sort_keys=True).encode()
    ).hexdigest()[:12]
    out_path = inbox_root / f"{ts}_channel_{level}_{fp}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def main() -> int:
    ap = argparse.ArgumentParser(description="Cursor 交互通道健康体检（只读，秒级）")
    ap.add_argument("--workspace-root", type=Path, default=ROOT)
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--strict", action="store_true", help="有告警返回非零退出码")
    ap.add_argument("--threshold-ws-mb", type=float, default=800.0)
    ap.add_argument("--threshold-rss-mb", type=float, default=3500.0)
    ap.add_argument("--threshold-mcp-rss-mb", type=float, default=1500.0)
    ap.add_argument("--threshold-tr-mb", type=float, default=150.0)
    ap.add_argument(
        "--notify-inbox",
        choices=["off", "warn", "critical"],
        default="off",
        help="verdict ≥ 该级别时，写一份 JSON 到 data/agent_inbox/，供外部 daemon 取用",
    )
    ap.add_argument(
        "--loop",
        type=int,
        default=0,
        help="秒数：每隔该秒数循环一次（0=单次）。用于本地守护模式。",
    )
    ap.add_argument(
        "--max-loops",
        type=int,
        default=0,
        help="loop 模式下最大循环次数（0=不限，仅按 --loop 间隔永久运行直到被杀）",
    )
    args = ap.parse_args()

    def _once() -> tuple[dict, dict, int]:
        summary_ = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "workspace_root": str(args.workspace_root.resolve()),
            "workspace_storage": _find_workspace_storage_size(args.workspace_root),
            "transcripts_tree": _transcripts_tree_snapshot(),
            "transcripts_index": _transcripts_index_summary(),
            "cursor_user_data": _cursor_user_data_summary(),
            "memory_graph": _memory_graph_summary(),
            "processes": _wmic_processes(),
        }
        verdict_ = _eval_verdict(summary_, args)
        rc_ = 2 if (args.strict and verdict_["alerts"]) else 0
        if args.notify_inbox != "off":
            wrote = _write_inbox_alert(summary_, verdict_, min_level=args.notify_inbox)
            if wrote:
                verdict_["inbox_alert_written"] = str(wrote)
        return summary_, verdict_, rc_

    if args.loop <= 0:
        summary, verdict, rc = _once()
        if args.json:
            print(json.dumps({"summary": summary, "verdict": verdict}, ensure_ascii=False, indent=2))
        else:
            print(_render_text(summary, verdict))
            if verdict.get("inbox_alert_written"):
                print(f"  [inbox] {verdict['inbox_alert_written']}")
        return rc

    import time

    i = 0
    last_rc = 0
    while True:
        i += 1
        summary, verdict, rc = _once()
        last_rc = rc
        brief = {
            "i": i,
            "ts": summary["ts"],
            "level": verdict["level"],
            "alerts": verdict["alerts"],
            "ws_mb": (summary.get("workspace_storage") or {}).get("mb"),
            "tr_mb": (summary.get("transcripts_tree") or {}).get("total_mb"),
        }
        if verdict.get("inbox_alert_written"):
            brief["inbox_alert_written"] = verdict["inbox_alert_written"]
        print(json.dumps(brief, ensure_ascii=False), flush=True)
        if args.max_loops and i >= args.max_loops:
            break
        time.sleep(max(5, args.loop))
    return last_rc


if __name__ == "__main__":
    raise SystemExit(main())
