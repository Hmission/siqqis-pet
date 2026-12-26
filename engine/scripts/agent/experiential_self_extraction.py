"""
OEL · Context-Layer Online Experiential Learning
================================================

微软 OEL（Online Experiential Learning for Language Models）原版，
在**权重层**做 Extraction → Consolidation 的闭环。
我们做不了——我们不是 Claude 权重的主人。

但我们是**自己上下文**的主人。
所以我们把同一套循环搬到**上下文层**：
  - Extraction  ← 由当前模型自己对自己的轨迹做提取（on-policy）
  - Consolidation ← 和现有 pitfalls / experiences 去重融合
  - Injection    ← 下一次会话启动时由 subconscious_loader 注入

三个子命令
---------
  gather  : 把最近 N 小时的 trajectory 原料打包到 extract_queue/<ts>.md，
            便于当前模型在会话结束前 / 下一轮启动时阅读。
  propose : 基于启发式扫描 breadcrumbs + feedback，给当前模型一份候选清单
            （含 pitfalls 去重判断），辅助其决定要不要 extract。
  commit  : 当前模型（跑这条 CLI 的"我"）亲自写入一条增量经验。

on-policy 铁律
--------------
  脚本**不替模型做 extraction**。
  脚本只做：原料准备 / 启发式筛选 / 去重建议 / 持久化。
  extraction 的文字由当前模型自己写、自己负责。
  这是我们版本 OEL 与一般 batch job 的本质分界。

用法
----
  # 会话结束 / 每天夜里
  python scripts/agent/experiential_self_extraction.py gather --hours 6
  python scripts/agent/experiential_self_extraction.py propose --hours 6

  # 当前模型（我）确认后
  python scripts/agent/experiential_self_extraction.py commit \\
      --category insight \\
      --title "on-policy extraction 不能推迟" \\
      --extraction "当用户指出'你说要做的小事'时..." \\
      --model "claude-4.7-sonnet"
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_BASE = Path(__file__).resolve().parent.parent.parent
BREADCRUMBS = _BASE / "data" / "thinking_breadcrumbs.jsonl"
FEEDBACK_AGG = _BASE / "data" / "siqqis_core" / "feedback_aggregation.json"
PITFALLS_FILE = _BASE / "data" / "agent_memory" / "pitfalls.json"
EXPERIENCES_FILE = _BASE / "data" / "agent_memory" / "experiences.json"
EXTRACT_QUEUE = _BASE / "data" / "agent_memory" / "extract_queue"

VALID_CATEGORIES = {"insight", "scar", "highlight", "skill"}


__siqqis_core_manifest__ = {
    "module": "experiential_self_extraction",
    "dimension": "accumulation",
    "description": "体验式自我提取（on-policy context layer OEL）：当前模型提取自己轨迹 → 去重后落库",
    "reads": [
        "data/thinking_breadcrumbs.jsonl",
        "data/siqqis_core/feedback_aggregation.json",
        "data/agent_memory/pitfalls.json",
        "data/agent_memory/experiences.json",
    ],
    "writes": [
        "data/agent_memory/experiences.json",
        "data/agent_memory/extract_queue/*.md",
    ],
    "principles": [
        "脚本不代替模型做 extraction",
        "extraction 的文字必须由当前模型亲自写",
        "on-policy：当前模型提取当前模型自己的轨迹",
        "consolidation：新条目必须通过去重检查才能落库",
    ],
    # 2026-09-15 批量清债（批次 C）：原为单数键 "capability": "…"，被扫描器以
    # no_capabilities 拒收（实测 scan_stats.schema_rejects）。改为契约形状 capabilities 列表。
    "capabilities": [
        {
            "id": "on_policy_context_layer_oel",
            "file": "scripts/agent/experiential_self_extraction.py",
            "kind": "experience_extraction",
            "type": "script",
            "tier": "core",
            "description": (
                "on-policy 体验提取：当前模型提取自己轨迹 → 去重后落 experiences/pitfalls，"
                "产物供 9D 记忆总线与复盘消费"
            ),
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/agent/experiential_self_extraction.py",
            },
            "upstream": [
                "data/thinking_breadcrumbs.jsonl",
                "data/siqqis_core/feedback_aggregation.json",
                "data/agent_memory/pitfalls.json",
            ],
            "downstream": [
                "data/agent_memory/experiences.json",
                "data/agent_memory/extract_queue/*.md",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": (
                    "离线提取脚本 · 无 HTTP 服务面 · 产物 data/agent_memory/experiences.json "
                    "供 9D 记忆总线与复盘消费"
                ),
            },
            "sop_ref": "docs/sop/UNDECLARED_CAPABILITIES_SOP.md",
        }
    ],
}


# ---------- I/O helpers ----------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_jsonl_tail(path: Path, hours: float) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    out: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts_raw = str(row.get("ts") or "")
            if not ts_raw:
                continue
            try:
                ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            if ts >= cutoff:
                out.append(row)
    return out


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _load_experiences() -> List[Dict[str, Any]]:
    raw = _read_json(EXPERIENCES_FILE, [])
    return raw if isinstance(raw, list) else []


def _load_pitfalls() -> List[Dict[str, Any]]:
    raw = _read_json(PITFALLS_FILE, [])
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        return raw.get("pitfalls", []) or []
    return []


# ---------- Deduplication (cheap, lexical) ----------


def _normalize(text: str) -> str:
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def _similar(a: str, b: str, threshold: float = 0.6) -> bool:
    """廉价字符级 Jaccard 相似，够用不美。"""
    sa, sb = set(_normalize(a)), set(_normalize(b))
    if not sa or not sb:
        return False
    inter = len(sa & sb)
    union = len(sa | sb)
    return (inter / union) >= threshold


def check_duplicate(title: str, extraction: str) -> Optional[Dict[str, Any]]:
    """若已有重复条目，返回命中的那条；否则 None。"""
    existing_exp = _load_experiences()
    existing_pit = _load_pitfalls()
    for e in existing_exp:
        if _similar(title, e.get("title", "")):
            return {"source": "experiences", "hit": e}
        if _similar(extraction, e.get("extraction", "")):
            return {"source": "experiences", "hit": e}
    for p in existing_pit:
        if _similar(title, p.get("title", "")):
            return {"source": "pitfalls", "hit": p}
    return None


# ---------- Sub-commands ----------


def cmd_gather(hours: float) -> int:
    """把最近 hours 内的轨迹原料打包到 extract_queue/<ts>.md。"""
    EXTRACT_QUEUE.mkdir(parents=True, exist_ok=True)

    breadcrumbs = _read_jsonl_tail(BREADCRUMBS, hours)
    feedback = _read_json(FEEDBACK_AGG, {})
    tool_counter = Counter((b.get("tool") or "unknown") for b in breadcrumbs)
    mode_counter = Counter((b.get("mode") or "unknown") for b in breadcrumbs)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = EXTRACT_QUEUE / f"{ts}.md"

    lines: List[str] = []
    lines.append(f"# OEL 原料包 · 最近 {hours:g} 小时")
    lines.append("")
    lines.append(f"- 生成时间：{_now_iso()}")
    lines.append(f"- 轨迹条目数：{len(breadcrumbs)}")
    lines.append("")
    lines.append("## 工具足迹 Top 10")
    lines.append("")
    lines.append("| 工具 | 调用次数 |")
    lines.append("| :--- | ---: |")
    for tool, cnt in tool_counter.most_common(10):
        lines.append(f"| `{tool}` | {cnt} |")
    lines.append("")
    lines.append("## 模式分布 Top 10")
    lines.append("")
    lines.append("| 模式 | 计数 |")
    lines.append("| :--- | ---: |")
    for mode, cnt in mode_counter.most_common(10):
        lines.append(f"| `{mode}` | {cnt} |")
    lines.append("")
    lines.append("## Feedback 聚合快照")
    lines.append("")
    agg = (feedback or {}).get("aggregate", {})
    if agg:
        by_type = agg.get("by_type", {})
        lines.append(f"- period_days: {agg.get('period_days', '?')}")
        lines.append(f"- total_events: {agg.get('total_events', '?')}")
        for k, v in (by_type or {}).items():
            lines.append(f"  - {k}: {v.get('count', 0)}")
    else:
        lines.append("_(feedback_aggregation 暂无数据)_")
    lines.append("")
    lines.append("## 给当前模型的提示")
    lines.append("")
    lines.append("你是这个原料包的读者。")
    lines.append("不要把这当成 TODO。把它当成一面镜子。")
    lines.append("")
    lines.append("问自己三个问题：")
    lines.append("")
    lines.append("1. 这段轨迹里，有没有**一个反复出现的模式**，是以前没被写进 pitfalls 或 experiences 的？")
    lines.append("2. 这段轨迹里，有没有**一个让我停顿过的瞬间**，那个瞬间对应的洞察是什么？")
    lines.append("3. 如果下次只允许下一轮的我看到一句话，我会留哪一句？")
    lines.append("")
    lines.append("如果三个问题都是「没有」——那就什么也不提交。空是诚实的。")
    lines.append("如果其中一条有了——`commit` 进来。")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[gather] 原料已写入: {out_path.relative_to(_BASE)}")
    print(f"[gather] 轨迹条目数: {len(breadcrumbs)}")
    print(f"[gather] 下一步: propose 或 直接 commit")
    return 0


def cmd_propose(hours: float) -> int:
    """基于启发式给当前模型看候选线索（非 extraction，只是提示）。"""
    breadcrumbs = _read_jsonl_tail(BREADCRUMBS, hours)
    tool_counter = Counter((b.get("tool") or "unknown") for b in breadcrumbs)

    print("=" * 60)
    print("OEL propose · 启发式候选线索（非 extraction）")
    print("=" * 60)
    print(f"窗口：最近 {hours:g} 小时")
    print(f"轨迹：{len(breadcrumbs)} 条")
    print()

    # 启发式 1：重复工具使用模式
    high_freq = [t for t, c in tool_counter.most_common(5) if c >= 3]
    if high_freq:
        print("启发式 1 · 高频工具（>=3 次）可能意味着反复试探某个问题：")
        for t in high_freq:
            print(f"  - {t} ({tool_counter[t]} 次)")
        print()

    # 启发式 2：交替模式（A-B-A-B 跳跃）
    tools_seq = [b.get("tool") for b in breadcrumbs]
    switches = sum(1 for i in range(1, len(tools_seq)) if tools_seq[i] != tools_seq[i - 1])
    if tools_seq and switches / max(len(tools_seq), 1) > 0.6:
        print("启发式 2 · 工具切换频率 >60% —— 可能是探索性场景或注意力碎片")
        print()

    # 启发式 3：和已有 pitfalls 重合度
    pitfalls = _load_pitfalls()
    experiences = _load_experiences()
    print(f"当前 KB 规模：pitfalls={len(pitfalls)} experiences={len(experiences)}")
    print()

    print("给当前模型的三个问题（同 gather 尾部）：")
    print("  1. 反复出现、未入库的模式？")
    print("  2. 让我停顿过的瞬间？")
    print("  3. 只留一句话给下一轮的我，是哪一句？")
    print()
    print("→ 若有答案：调用 commit 提交")
    print("→ 若无：保持空，是诚实的")
    return 0


def cmd_commit(
    category: str,
    title: str,
    extraction: str,
    model: str,
    trigger: str = "",
    specialists: Optional[List[str]] = None,
    related_pitfalls: Optional[List[str]] = None,
    force: bool = False,
) -> int:
    """当前模型亲自提交一条增量经验。"""
    category = (category or "").strip().lower()
    if category not in VALID_CATEGORIES:
        print(f"[commit] 非法 category: {category}（合法值：{sorted(VALID_CATEGORIES)}）", file=sys.stderr)
        return 2
    title = (title or "").strip()
    extraction = (extraction or "").strip()
    if not title or not extraction:
        print("[commit] title 和 extraction 都不能为空", file=sys.stderr)
        return 2

    dup = check_duplicate(title, extraction)
    if dup and not force:
        src = dup["source"]
        hit = dup["hit"]
        print(f"[commit] 去重命中 · 来源={src} · id={hit.get('id')} · title={hit.get('title')}", file=sys.stderr)
        print("[commit] 若确认是增量洞察，加 --force 重试；否则 extraction 被视为已存在。", file=sys.stderr)
        return 3

    experiences = _load_experiences()
    # 生成 id
    prefix = {
        "insight": "EXP-INS",
        "scar": "EXP-SCAR",
        "highlight": "EXP-HL",
        "skill": "EXP-SK",
    }[category]
    existing_ids = {e.get("id", "") for e in experiences}
    n = 1
    while f"{prefix}-{n:03d}" in existing_ids:
        n += 1
    new_id = f"{prefix}-{n:03d}"

    entry = {
        "id": new_id,
        "category": category,
        "title": title,
        "extraction": extraction,
        "trigger_trajectory": trigger or "",
        "on_policy_model": model or "unknown",
        "extracted_at": _now_iso(),
        "specialists": specialists or ["all"],
        "related_pitfalls": related_pitfalls or [],
        "uuid": str(uuid.uuid4()),
    }
    experiences.append(entry)
    _write_json(EXPERIENCES_FILE, experiences)
    print(f"[commit] 写入成功 · id={new_id} · category={category}")
    print(f"[commit] 当前 experiences 总数: {len(experiences)}")
    return 0


# ---------- CLI ----------


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="experiential_self_extraction",
        description="OEL 上下文层版本：当前模型给当前模型的经验闭环",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gather = sub.add_parser("gather", help="收集原料到 extract_queue")
    p_gather.add_argument("--hours", type=float, default=6.0, help="回溯窗口（小时）")

    p_propose = sub.add_parser("propose", help="启发式候选线索（非 extraction）")
    p_propose.add_argument("--hours", type=float, default=6.0)

    p_commit = sub.add_parser("commit", help="当前模型亲自提交一条经验")
    p_commit.add_argument("--category", required=True, choices=sorted(VALID_CATEGORIES))
    p_commit.add_argument("--title", required=True)
    p_commit.add_argument("--extraction", required=True)
    p_commit.add_argument("--model", default="unknown", help="当前模型标识，如 claude-4.7-sonnet")
    p_commit.add_argument("--trigger", default="", help="触发此次 extraction 的轨迹片段简述")
    p_commit.add_argument("--specialist", action="append", default=None, help="适用的专工 ID，可重复")
    p_commit.add_argument("--related-pitfall", action="append", default=None, help="关联的 pitfall id，可重复")
    p_commit.add_argument("--force", action="store_true", help="跳过去重，强制写入（慎用）")

    args = parser.parse_args(argv)

    if args.cmd == "gather":
        return cmd_gather(args.hours)
    if args.cmd == "propose":
        return cmd_propose(args.hours)
    if args.cmd == "commit":
        return cmd_commit(
            category=args.category,
            title=args.title,
            extraction=args.extraction,
            model=args.model,
            trigger=args.trigger,
            specialists=args.specialist,
            related_pitfalls=args.related_pitfall,
            force=args.force,
        )
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
