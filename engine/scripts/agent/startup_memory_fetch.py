"""新窗启动记忆注入 MVP · v2 iter-8

外部包装：调用 memory_bus.assemble_memory_package 后，把 9D 包渲染成
markdown 写入 data/agent_inbox/startup_memory.md，供新生 agent 开场"取一口水"。

使用场景：
    新窗开场 → `python scripts/agent/startup_memory_fetch.py --task-hint "<当前任务>"`
    → 文件落盘 + stdout 打印 → 新 agent 读此文件即可接上前世上下文。

绝不做：
    - 自动注入进 prompt（需要终端侧 hook）
    - 守护进程 / 增量同步（GAP-E）
    - LLM 层语义抽取（GAP-C）
    - D6 性能优化（GAP-B）
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from utils.env_bootstrap import bootstrap  # noqa: E402

bootstrap()

from scripts.agent.memory_bus import assemble_memory_package  # noqa: E402
from utils.storage_roots import get_data_root  # noqa: E402

try:  # ADR-0007.2 L1
    from siqqis_core import binds
except Exception:  # pragma: no cover

    def binds(**_kwargs):
        def _identity(fn):
            return fn

        return _identity


def _fmt_ts(ts: str | None) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ts


def _render_king_anchors(d7: Any) -> str:
    if not isinstance(d7, dict):
        return "_无数据_"
    anchors = d7.get("anchors") or d7.get("entries") or []
    if not anchors:
        return "_无 king_anchors 记录_"
    lines = []
    for a in anchors[-5:]:
        if not isinstance(a, dict):
            continue
        ts = _fmt_ts(a.get("ts") or a.get("timestamp"))
        cat = a.get("category", "general")
        content = (a.get("content") or a.get("text") or "").strip().replace("\n", " ")
        if len(content) > 240:
            content = content[:240] + "…"
        lines.append(f"- **[{cat}]** `{ts}` — {content}")
    return "\n".join(lines) if lines else "_结构识别失败_"


def _render_lineage(d8: Any) -> str:
    if not isinstance(d8, dict):
        return "_无数据_"
    recent = d8.get("recent") or d8.get("entries") or d8.get("lineage") or []
    decisions = d8.get("decisions") or d8.get("memory_graph_decisions") or []
    blocks: list[str] = []
    if recent:
        blocks.append(f"**lineage 最近 {min(len(recent), 3)} 条（共 {d8.get('count', len(recent))}）：**")
        for e in recent[:3]:
            if not isinstance(e, dict):
                continue
            ts = _fmt_ts(e.get("ts") or e.get("timestamp"))
            tid = e.get("trace_id", "?")
            phase = e.get("phase", "?")
            status = e.get("status", "?")
            agent = e.get("agent_id", "?")
            duration = e.get("duration")
            dur = f"{duration:.1f}s" if isinstance(duration, (int, float)) else "?"
            fc = e.get("files_changed", "?")
            summary = (e.get("summary") or e.get("note") or "").strip().replace("\n", " ")
            if summary and len(summary) > 160:
                summary = summary[:160] + "…"
            tail = f" — {summary}" if summary else ""
            blocks.append(f"- `{ts}` `{tid}` **{phase}/{status}** agent=`{agent}` files={fc} dur={dur}{tail}")
    if decisions:
        blocks.append("")
        blocks.append("**memory_graph Decision/Fix 投影：**")
        for d in decisions[:3]:
            if not isinstance(d, dict):
                continue
            kind = d.get("kind", "decision")
            summary = (d.get("summary") or d.get("title") or d.get("text") or "").strip()
            if len(summary) > 200:
                summary = summary[:200] + "…"
            blocks.append(f"- **{kind}** — {summary}")
    return "\n".join(blocks) if blocks else "_无数据_"


def _render_memory_hits(d6: Any) -> str:
    if not isinstance(d6, dict):
        return "_无数据_"
    matches = d6.get("matches") or d6.get("hits") or []
    source = d6.get("source") or "unknown"
    status = d6.get("status")
    if status == "skipped":
        return "_skipped · 未传 --task-hint_"
    if not matches:
        return f"_无命中 · source={source} · status={status or 'cold_start'}_"
    header = f"**source={source}** · 命中 {len(matches)} 条（top 3）："
    lines = [header]
    for h in matches[:3]:
        if isinstance(h, dict):
            session = h.get("session") or h.get("session_id") or h.get("id") or "?"
            mtime = _fmt_ts(h.get("mtime"))
            intent = (h.get("intent") or "").strip().replace("\n", " ")
            summary = (h.get("summary") or h.get("snippet") or "").strip().replace("\n", " ")
            if len(intent) > 100:
                intent = intent[:100] + "…"
            if len(summary) > 160:
                summary = summary[:160] + "…"
            lines.append(f"- `{session}` `{mtime}` **{intent}** — {summary}")
        elif isinstance(h, str):
            s = h.strip().replace("\n", " ")
            if len(s) > 260:
                s = s[:260] + "…"
            lines.append(f"- {s}")
    return "\n".join(lines)


def _render_scars(d4: Any) -> str:
    if not isinstance(d4, dict):
        return ""
    scars = d4.get("scars") or d4.get("pitfalls") or []
    if not scars:
        return ""
    lines = []
    for s in scars[:3]:
        if not isinstance(s, dict):
            continue
        tag = s.get("tag") or s.get("id", "?")
        note = (s.get("note") or s.get("summary") or "").strip().replace("\n", " ")
        if len(note) > 200:
            note = note[:200] + "…"
        lines.append(f"- **{tag}** — {note}")
    return "\n".join(lines)


def _render_continuity(dcont: Any) -> str:
    if not isinstance(dcont, dict):
        return ""
    contract = dcont.get("contract") or dcont.get("continuity") or dcont
    if not contract or not isinstance(contract, dict):
        return ""
    text = json.dumps(contract, ensure_ascii=False, indent=2)
    if len(text) > 800:
        text = text[:800] + "…"
    return f"```json\n{text}\n```"


def render_markdown(pkg: dict, *, task_hint: str, trace_id: str, agent_id: str) -> str:
    stats = pkg.get("_stats", {}) or {}
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    header = [
        f"# startup_memory · 新窗启动一口水 · {now}",
        "",
        f"> agent_id: `{agent_id}`  ·  trace_id: `{trace_id}`  ·  task_hint: `{task_hint or '(empty)'}`",
        f"> total_tokens: {stats.get('total_tokens', '?')}  ·  latency_ms: {stats.get('latency_ms', '?')}  ·  empty_dims: {stats.get('empty_dimensions', '?')}",
        "",
    ]

    sections = [
        ("## D7 · King Anchors (最近 5)", _render_king_anchors(pkg.get("D7_king_anchors"))),
        ("## D8 · Lineage (最近 3) + memory_graph 投影", _render_lineage(pkg.get("D8_evolution"))),
        ("## D6 · Memory Graph Hits (top 3)", _render_memory_hits(pkg.get("D6_knowledge"))),
    ]

    scars = _render_scars(pkg.get("D4_scars"))
    if scars:
        sections.append(("## D4 · Scars (最近 3)", scars))

    cont = _render_continuity(pkg.get("D_CONT_continuity"))
    if cont:
        sections.append(("## D_CONT · Continuity Contract", cont))

    body: list[str] = []
    for title, content in sections:
        body.append(title)
        body.append("")
        body.append(content)
        body.append("")

    footer = [
        "---",
        "",
        "_生成器: `scripts/agent/startup_memory_fetch.py` (v2 iter-8 MVP)_",
        "_只读投影，不替代 memory_bus.assemble_memory_package_",
    ]

    return "\n".join(header + body + footer) + "\n"


@binds(agent="nv-yao", pipeline="startup_memory_fetch", kg_node="startup_memory")
def main() -> int:
    parser = argparse.ArgumentParser(
        description="新窗启动记忆注入 MVP · 把 9D memory_package 渲染成人可读 markdown",
    )
    parser.add_argument("--task-hint", default="", help="当前任务描述（D6 激活的硬门槛）")
    parser.add_argument("--agent-id", default="nv_yao", help="目标 agent_id（默认 nv_yao）")
    parser.add_argument("--prior-trace-id", default=None, help="上一 agent 的 trace_id（D5 prior_work）")
    parser.add_argument(
        "--env", choices=["console", "cursor"], default="console", help="console=完整 9D（含 D6/D7/D8）· cursor=精简包"
    )
    parser.add_argument("--context-pack", action="store_true", help="显式启用 GraphRAG context_pack 证据包维度")
    parser.add_argument(
        "--out", default=None, help="输出文件路径（默认 $SIQQIS_STORAGE_ROOT/data/agent_inbox/startup_memory.md）"
    )
    parser.add_argument("--no-stdout", action="store_true", help="不打印 markdown 到 stdout（只落盘）")
    parser.add_argument("--json-only", action="store_true", help="只打印原始 pkg JSON · 跳过渲染")
    args = parser.parse_args()

    trace_id = f"startup-{uuid.uuid4().hex[:12]}"

    pkg = assemble_memory_package(
        agent_id=args.agent_id,
        trace_id=trace_id,
        env=args.env,
        task_hint=args.task_hint,
        prior_trace_id=args.prior_trace_id,
        include_context_pack=args.context_pack,
        sync_to_qoder=True,
    )

    if args.json_only:
        print(json.dumps(pkg, ensure_ascii=False, indent=2))
        return 0

    if args.env != "console":
        print(f"[warn] env={args.env} · D6/D7/D8 不会装填 · 建议用 --env console", file=sys.stderr)

    md = render_markdown(pkg, task_hint=args.task_hint, trace_id=trace_id, agent_id=args.agent_id)

    if args.out:
        out_path = Path(args.out)
    else:
        out_path = get_data_root() / "agent_inbox" / "startup_memory.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")

    if not args.no_stdout:
        sys.stdout.write(md)
        sys.stdout.flush()

    print(f"\n[ok] written: {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
