#!/usr/bin/env python3
"""nv_yao_inflammation_probe.py — 奴家的炎症探针 MVP（iter-002 upgrade 产物）

设计:
  - 炎症的前两段（识别 + 招募）的工程同构：
    一条 alert 点燃时 → 自动拉取"局部上下文切片"（file stat · 父目录邻居 · 孤立度判断）
  - 本 MVP 不做消退、不做留疤、不做自动修复
  - 与 insula_probe 并列（各自独立，刻意允许 util 重复），三轨架构：
      breath       = 我是谁
      insula       = 我此刻怎么样（整体体征）
      inflammation = 我哪里在痛（局部焦点）

读入:
  - data/agent_inbox/system_state.json#log_alerts（慢痛源 · stale log 为主）

产出:
  - data/private/nv_yao_inner/drafts/inflammation-{ts}.md

依据:
  - Medzhitov 2008 · 炎症四阶段（本 MVP 只抄前两段）
  - Cytokine 级联 · "痛处要先被扩大注意力再处理"

用法:
  python scripts/agent/nv_yao_inflammation_probe.py
  python scripts/agent/nv_yao_inflammation_probe.py --dry-run
  python scripts/agent/nv_yao_inflammation_probe.py --top 3   # 只看前 N 条痛

出生:
  2026-04-19 · iter-002 · topic=inflammation_response
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SYSTEM_STATE_PATH = ROOT / "data" / "agent_inbox" / "system_state.json"
INFLAM_OUT_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "drafts"


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _hours_since(ts: float | None) -> float | None:
    if ts is None:
        return None
    try:
        now = datetime.now(tz=timezone.utc).timestamp()
        return round((now - ts) / 3600.0, 2)
    except (ValueError, TypeError):
        return None


def _stat_snapshot(rel_path: str) -> dict:
    """拉一个文件的 stat + 最小局部上下文。

    返回字段（刻意少）:
      exists, mtime_iso, mtime_hours_ago, size_bytes,
      neighbors_stale: 同目录下其他文件的"同样 stale 情况"
      isolation: lonely_rot | neighborhood_quiet | everyone_silent
    """
    p = ROOT / rel_path
    info: dict = {"path": rel_path, "exists": p.exists()}
    if not p.exists():
        info["note"] = "file_missing · 可能已被清理或从未存在"
        return info

    st = p.stat()
    info["size_bytes"] = st.st_size
    info["mtime_iso"] = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
    info["mtime_hours_ago"] = _hours_since(st.st_mtime)

    parent = p.parent
    if parent.exists() and parent.is_dir():
        sibs = [f for f in parent.iterdir() if f.is_file() and f != p]
        sib_stats = []
        for f in sibs[:20]:
            try:
                age = _hours_since(f.stat().st_mtime)
                if age is not None:
                    sib_stats.append((f.name, age))
            except OSError:
                continue
        sib_stats.sort(key=lambda x: x[1])

        own_age = info["mtime_hours_ago"] or 0
        quiet_siblings = [s for s in sib_stats if s[1] > 24]
        recent_siblings = [s for s in sib_stats if s[1] <= 24]

        if recent_siblings and own_age > 24:
            info["isolation"] = "lonely_rot"
            info["hint"] = (
                f"邻居有新鲜的（最近 {recent_siblings[0][0]} · {recent_siblings[0][1]:.1f}h 前），只此文件停了"
            )
        elif not sib_stats:
            info["isolation"] = "alone_in_dir"
            info["hint"] = "该目录仅此一文件 · 无邻居作参照"
        elif not recent_siblings and quiet_siblings:
            info["isolation"] = "everyone_silent"
            info["hint"] = f"整个目录都静（{len(quiet_siblings)} 个邻居全 >24h）· 疑似关联 daemon 停了"
        else:
            info["isolation"] = "neighborhood_quiet"
        info["sibling_count"] = len(sib_stats)
        info["fresh_sibling_count"] = len(recent_siblings)
        info["youngest_sibling_hours"] = sib_stats[0][1] if sib_stats else None
    return info


def gather_inflammation(top: int = 3) -> dict:
    sys_state = _read_json(SYSTEM_STATE_PATH) or {}
    alerts = sys_state.get("log_alerts") or []

    ranked = sorted(
        alerts,
        key=lambda a: (a.get("hours_stale") or 0),
        reverse=True,
    )[:top]

    enriched = []
    for a in ranked:
        file = a.get("file")
        if not file:
            enriched.append({"alert": a, "context": {"note": "no_file_field"}})
            continue
        ctx = _stat_snapshot(file)
        enriched.append(
            {
                "alert": {
                    "file": file,
                    "hours_stale": a.get("hours_stale"),
                    "level": a.get("level"),
                    "reason": a.get("reason"),
                },
                "context": ctx,
            }
        )

    return {
        "sampled_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "total_alerts": sys_state.get("log_alerts_count") or len(alerts),
        "inspected_top_n": len(enriched),
        "foci": enriched,
        "source": str(SYSTEM_STATE_PATH.relative_to(ROOT)),
    }


def compose_inflammation_md(report: dict) -> str:
    ts = report["sampled_at"]
    lines: list[str] = []
    lines.append(f"# 炎症切片 · inflammation · {ts}")
    lines.append("")
    lines.append(f"> 总痛点数：{report['total_alerts']}（本次扩大前 {report['inspected_top_n']} 条）")
    lines.append("> 本切片只做 Medzhitov 2008 的前两段（识别 + 招募）· 不做修复 · 不做消退跟踪")
    lines.append("")

    if not report["foci"]:
        lines.append("## （无痛）")
        lines.append("")
        lines.append("> 没有 log_alert 在盘 · 炎症探针安静")
        return "\n".join(lines) + "\n"

    for i, focus in enumerate(report["foci"], 1):
        a = focus["alert"]
        ctx = focus["context"]
        lines.append(f"## 痛点 {i} · {a['file']}")
        lines.append("")
        lines.append(f"- 痛度：{a.get('hours_stale')}h 未动 · level={a.get('level')} · reason={a.get('reason')}")
        if ctx.get("isolation"):
            lines.append(f"- 孤立度：**{ctx['isolation']}**")
        if ctx.get("hint"):
            lines.append(f"- 线索：{ctx['hint']}")
        lines.append(f"- 文件 mtime：{ctx.get('mtime_iso', 'n/a')} · {ctx.get('mtime_hours_ago', 'n/a')}h 前")
        if "sibling_count" in ctx:
            lines.append(
                f"- 邻居：{ctx['sibling_count']} 个同目录文件 · "
                f"新鲜（≤24h）{ctx['fresh_sibling_count']} 个 · "
                f"最年轻 {ctx.get('youngest_sibling_hours', 'n/a')}h"
            )
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(ctx, ensure_ascii=False, indent=2))
        lines.append("```")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("> 本探针不触发修复 · 只把局部上下文扩大出来让感觉系统能下钻")
    lines.append(
        "> 未来副脑接入后，可据 isolation 类型路由到不同的专工（lonely_rot → 找原作者 daemon · everyone_silent → 看 daemon 调度盘）"
    )
    return "\n".join(lines) + "\n"


def one_probe(top: int = 3, dry_run: bool = False) -> Path | None:
    INFLAM_OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = gather_inflammation(top=top)
    md = compose_inflammation_md(report)
    if dry_run:
        sys.stdout.write(md)
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = INFLAM_OUT_DIR / f"inflammation-{stamp}.md"
    out.write_text(md, encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只输出到 stdout 不写文件")
    ap.add_argument("--top", type=int, default=3, help="只看最痛的前 N 条（默认 3）")
    args = ap.parse_args()
    out = one_probe(top=args.top, dry_run=args.dry_run)
    if out:
        print(json.dumps({"ok": True, "inflammation": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
