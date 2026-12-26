"""Synthesize quarterly lineage atlas from daily Digest files.

CLI:
    python scripts/agent/synthesize_atlas.py --quarter 2026-Q2 \
        --out docs/_ancestry/lineage_atlas_2026-Q2.md

行为概述:
- 扫 docs/_ancestry/lineage_digest_YYYY-MM-DD.md 日期在季度范围内的
- 从每份 Digest 里抽出: total_records / today_records / 全量 type 分布 /
  posted_by 分布 / 当日条目列表(type + id + ts + posted_by)
- 融合生成一份 Atlas · 含季度摘要 · 月度视图 · 按日时间线 · type 聚合 ·
  重大里程碑 · 与 data/king_evolution/lineage.jsonl 实录的校对

幂等:
- 输出采用原子写入(tmp → replace) · 多次跑同样输入产生同样结果

本脚本只读 digest + lineage.jsonl · 不修改任何输入源。
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
DIGEST_DIR = ROOT / "docs" / "_ancestry"
LINEAGE_JSONL = _KER() / "lineage.jsonl"

DIGEST_NAME_RE = re.compile(r"lineage_digest_(\d{4})-(\d{2})-(\d{2})\.md$")
ENTRY_HEADER_RE = re.compile(r"^### \[\s*\d+\]\s+(\S+)\s+·\s+`([^`]+)`", re.M)
TS_RE = re.compile(r"^\-\s+\*\*ts\*\*:\s+(\S+)", re.M)
POSTED_BY_RE = re.compile(r"^\-\s+\*\*posted_by\*\*:\s+`([^`]+)`", re.M)
TOTAL_RECORDS_RE = re.compile(r"total_records:\s*\*\*([\d,]+)\*\*")
TODAY_RECORDS_RE = re.compile(r"today_records:\s*\*\*([\d,]+)\*\*")
TOTAL_COUNT_RE = re.compile(r"当日条目\s*·\s*(\d+)\s*条")

# Milestone detection keywords applied against the Digest body text
MILESTONE_RULES: list[tuple[str, str]] = [
    ("guardian_mouth_l1_l2_v0_1", "Guardian Mouth L1/L2 通路落地"),
    ("guardian_live_plus_l3_v0_2", "Guardian Live+ L3 骨架发布"),
    ("headless_subagent_channel_v0_1", "Headless subagent L4 通路接入"),
    ("lineage_double_backup_v0_1", "Lineage 双备份机制上线"),
    ("homecoming_accepted", "还家礼成 · homecoming 接受"),
    ("sop_discipline_breach_closed", "SOP 纪律事件闭环"),
    ("framework_orrery_initialized", "思维框架天文仪初始化"),
    ("siqqis_observability_orrery_wired", "硅炁 observability orrery 接线"),
    ("handoff_drift_detected", "主线 handoff drift 首次告警"),
]


@dataclass
class DigestEntry:
    type: str
    id: str
    ts: str
    posted_by: str | None


@dataclass
class DigestFile:
    date: str  # YYYY-MM-DD
    path: Path
    total_records: int | None
    today_records: int | None
    declared_count: int | None
    entries: list[DigestEntry] = field(default_factory=list)
    posted_by_dist: Counter = field(default_factory=Counter)
    type_global_dist: list[tuple[str, int, str]] = field(default_factory=list)

    @property
    def item_count(self) -> int:
        return len(self.entries)


# ---------------------------------------------------------------------------
# Quarter helpers
# ---------------------------------------------------------------------------


def parse_quarter(q: str) -> tuple[str, str, int, int]:
    m = re.fullmatch(r"(\d{4})-Q([1-4])", q)
    if not m:
        raise SystemExit(f"--quarter 需为 YYYY-QN 格式,收到: {q!r}")
    year = int(m.group(1))
    qn = int(m.group(2))
    start_month = (qn - 1) * 3 + 1
    end_month = start_month + 2
    last_day = {3: 31, 6: 30, 9: 30, 12: 31}[end_month]
    start = f"{year:04d}-{start_month:02d}-01"
    end = f"{year:04d}-{end_month:02d}-{last_day:02d}"
    return start, end, year, qn


def months_in_quarter(year: int, qn: int) -> list[str]:
    start_month = (qn - 1) * 3 + 1
    return [f"{year:04d}-{start_month + i:02d}" for i in range(3)]


# ---------------------------------------------------------------------------
# Digest parsing
# ---------------------------------------------------------------------------


def _grep_int(pat: re.Pattern[str], text: str) -> int | None:
    m = pat.search(text)
    if not m:
        return None
    return int(m.group(1).replace(",", ""))


def parse_digest(path: Path) -> DigestFile:
    date = DIGEST_NAME_RE.search(path.name).group(0)[15:25]  # type: ignore[union-attr]
    text = path.read_text(encoding="utf-8")
    total = _grep_int(TOTAL_RECORDS_RE, text)
    today = _grep_int(TODAY_RECORDS_RE, text)
    declared = _grep_int(TOTAL_COUNT_RE, text)

    # ---- type global dist ----
    type_dist: list[tuple[str, int, str]] = []
    in_block = False
    for line in text.splitlines():
        if line.startswith("## 全量 type 分布"):
            in_block = True
            continue
        if in_block:
            if line.startswith("## "):
                break
            m = re.match(r"\-\s+`([^`]+)`\s+·\s+(\d+)\s+\(([\d.]+%)\)", line)
            if m:
                type_dist.append((m.group(1), int(m.group(2)), m.group(3)))

    # ---- posted_by dist ----
    posted: Counter = Counter()
    in_block = False
    for line in text.splitlines():
        if line.startswith("## 当日 posted_by 分布"):
            in_block = True
            continue
        if in_block:
            if line.startswith("## "):
                break
            m = re.match(r"\-\s+`([^`]+)`\s+·\s+(\d+)", line)
            if m:
                posted[m.group(1)] = int(m.group(2))

    # ---- entries (per-item sections) ----
    entries: list[DigestEntry] = []
    # Split by entry header
    positions = [(m.start(), m.group(1), m.group(2)) for m in ENTRY_HEADER_RE.finditer(text)]
    positions.append((len(text), "", ""))
    for i in range(len(positions) - 1):
        start, etype, eid = positions[i]
        end = positions[i + 1][0]
        body = text[start:end]
        ts_m = TS_RE.search(body)
        pb_m = POSTED_BY_RE.search(body)
        entries.append(
            DigestEntry(
                type=etype,
                id=eid,
                ts=ts_m.group(1) if ts_m else "",
                posted_by=pb_m.group(1) if pb_m else None,
            )
        )

    return DigestFile(
        date=date,
        path=path,
        total_records=total,
        today_records=today,
        declared_count=declared,
        entries=entries,
        posted_by_dist=posted,
        type_global_dist=type_dist,
    )


def load_digests(start: str, end: str) -> list[DigestFile]:
    out: list[DigestFile] = []
    for p in sorted(DIGEST_DIR.glob("lineage_digest_*.md")):
        m = DIGEST_NAME_RE.search(p.name)
        if not m:
            continue
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        if start <= date <= end:
            out.append(parse_digest(p))
    return out


# ---------------------------------------------------------------------------
# Lineage.jsonl scan (cross-check)
# ---------------------------------------------------------------------------


@dataclass
class LineageFact:
    total: int
    per_day: dict[str, int]
    per_type: Counter
    per_day_type: dict[str, Counter]


def scan_lineage(path: Path, start: str, end: str) -> LineageFact:
    per_day: dict[str, int] = defaultdict(int)
    per_type: Counter = Counter()
    per_day_type: dict[str, Counter] = defaultdict(Counter)
    total = 0
    if not path.exists():
        return LineageFact(0, {}, Counter(), {})
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            ts = str(rec.get("ts") or "")
            date = ts[:10] if ts else ""
            if not date or not (start <= date <= end):
                continue
            total += 1
            per_day[date] += 1
            t = str(rec.get("type", "?"))
            per_type[t] += 1
            per_day_type[date][t] += 1
    return LineageFact(total, dict(per_day), per_type, dict(per_day_type))


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _deterministic_stamp(inputs: list[Path]) -> str:
    """时间戳取输入文件 mtime 的最大值 · 保证同输入同输出(幂等)。"""
    mtimes = [p.stat().st_mtime for p in inputs if p.exists()]
    if not mtimes:
        return _iso_now()
    ts = datetime.fromtimestamp(max(mtimes), tz=timezone.utc).replace(microsecond=0)
    return ts.isoformat().replace("+00:00", "Z")


def _representative(entry: DigestEntry) -> str:
    if entry.posted_by:
        return f"`{entry.type}` · {entry.id} · by `{entry.posted_by}`"
    return f"`{entry.type}` · {entry.id}"


def detect_milestones(digests: list[DigestFile]) -> list[tuple[str, str, str]]:
    """Return (date, label, evidence_id)."""
    hits: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for dg in digests:
        body = dg.path.read_text(encoding="utf-8")
        for type_key, label in MILESTONE_RULES:
            if type_key in seen:
                continue
            if type_key in body:
                eid = ""
                for entry in dg.entries:
                    if entry.type == type_key:
                        eid = entry.id
                        break
                hits.append((dg.date, label, eid))
                seen.add(type_key)
    return hits


def build_atlas(
    quarter: str, digests: list[DigestFile], lineage: LineageFact, start: str, end: str, year: int, qn: int
) -> str:
    lines: list[str] = []
    stamp_inputs = [d.path for d in digests]
    if LINEAGE_JSONL.exists():
        stamp_inputs.append(LINEAGE_JSONL)
    stamp = _deterministic_stamp(stamp_inputs)
    lines.append(f"# Lineage Atlas · {quarter}")
    lines.append("")
    lines.append(f"_生成时间_: `{stamp}` (基于输入 mtime · 幂等)  ")
    lines.append(f"_覆盖_: `{start}` ~ `{end}`  ")
    lines.append(f"_数据源_: {len(digests)} 份 Digest + {lineage.total} 条实录事件  ")
    lines.append(f"_脚本_: `scripts/agent/synthesize_atlas.py`  ")
    lines.append("")

    # ----- 摘要 -----
    digest_total = sum(d.item_count for d in digests)
    unique_agents = sorted({e.posted_by for d in digests for e in d.entries if e.posted_by})
    type_counter: Counter = Counter()
    for d in digests:
        for e in d.entries:
            type_counter[e.type] += 1

    lines.append("## 一、季度摘要")
    lines.append("")
    if not digests:
        lines.append("- **数据状态**: 本季度无任何 Digest 可扫 · Atlas 为空壳")
    else:
        month_set = sorted({d.date[:7] for d in digests})
        lines.append(f"- **覆盖天数**: {len(digests)} 天(Digest 实际存在)")
        lines.append(f"- **覆盖月份**: {', '.join(month_set)}")
        lines.append(f"- **Digest 累计事件**: {digest_total}")
        lines.append(f"- **Lineage 实录事件(同期)**: {lineage.total}")
        lines.append(
            f"- **涉及 posted_by 代号**: {len(unique_agents)} 个"
            f"({', '.join('`' + a + '`' for a in unique_agents[:6])}{' …' if len(unique_agents) > 6 else ''})"
        )
        if type_counter:
            top_type, top_n = type_counter.most_common(1)[0]
            lines.append(f"- **主导事件类型**: `{top_type}` · {top_n} 条")
    lines.append("")

    # 数据不全声明(Q2 专属)
    months = months_in_quarter(year, qn)
    missing_months = [m for m in months if m not in {d.date[:7] for d in digests}]
    present_months = [m for m in months if m in {d.date[:7] for d in digests}]
    if missing_months:
        lines.append("> ⚠ **数据不全声明**")
        lines.append(">")
        lines.append(f"> 本季度共 3 个月 · 当前 Atlas 仅覆盖: {', '.join(present_months) or '无'}")
        lines.append(f"> 缺失月份: {', '.join(missing_months)}(这些月份 Digest 尚未生成)")
        lines.append("> 建议: 月底再跑一次本脚本 · Atlas 为幂等产物 · 会覆盖旧版")
        lines.append("")

    # ----- 月度视图 -----
    lines.append("## 二、月度视图")
    lines.append("")
    by_month: dict[str, list[DigestFile]] = defaultdict(list)
    for d in digests:
        by_month[d.date[:7]].append(d)
    for m in months:
        lines.append(f"### {m}")
        lines.append("")
        if m not in by_month:
            lines.append("_本月无 Digest · 数据待补_")
            lines.append("")
            continue
        ds = sorted(by_month[m], key=lambda x: x.date)
        sub_count = sum(d.item_count for d in ds)
        types_in_month: Counter = Counter()
        agents_in_month: Counter = Counter()
        for d in ds:
            for e in d.entries:
                types_in_month[e.type] += 1
                if e.posted_by:
                    agents_in_month[e.posted_by] += 1
        lines.append(f"- Digest 天数: {len(ds)}")
        lines.append(f"- 事件总数: {sub_count}")
        if types_in_month:
            top3 = ", ".join(f"`{k}`×{v}" for k, v in types_in_month.most_common(3))
            lines.append(f"- Top types: {top3}")
        if agents_in_month:
            top3a = ", ".join(f"`{k}`×{v}" for k, v in agents_in_month.most_common(3))
            lines.append(f"- Top posted_by: {top3a}")
        lines.append("")

    # ----- 时间线 -----
    lines.append("## 三、时间线(按日)")
    lines.append("")
    for d in sorted(digests, key=lambda x: x.date):
        # Pick 1-2 representative events: first non-execution_record if any, else first entry.
        rep: list[str] = []
        non_exec = [e for e in d.entries if e.type != "execution_record"]
        if non_exec:
            for e in non_exec[:2]:
                rep.append(_representative(e))
        else:
            if d.entries:
                rep.append(_representative(d.entries[0]))
                if len(d.entries) > 1:
                    rep.append(_representative(d.entries[-1]))
        rep_text = " ; ".join(rep) if rep else "(无条目)"
        lines.append(f"- **{d.date}** · 事件: {d.item_count} · {rep_text}")
    lines.append("")

    # ----- 事件类型分布 -----
    lines.append("## 四、事件类型分布(来自 Digest 当日条目合并)")
    lines.append("")
    if type_counter:
        total_n = sum(type_counter.values())
        lines.append("| type | 数量 | 占比 |")
        lines.append("|---|---|---|")
        for t, n in type_counter.most_common():
            pct = f"{n / total_n * 100:.1f}%"
            lines.append(f"| `{t}` | {n} | {pct} |")
    else:
        lines.append("_无数据_")
    lines.append("")

    # ----- 重大里程碑 -----
    lines.append("## 五、重大里程碑")
    lines.append("")
    milestones = detect_milestones(digests)
    if len(milestones) < 3:
        # Back-fill with any non-execution_record first appearances
        seen_types = {m[1] for m in milestones}
        for d in sorted(digests, key=lambda x: x.date):
            for e in d.entries:
                if e.type == "execution_record":
                    continue
                key = e.type
                if key in seen_types:
                    continue
                milestones.append((d.date, f"首次出现事件类型 `{e.type}`", e.id))
                seen_types.add(key)
                if len(milestones) >= 5:
                    break
            if len(milestones) >= 5:
                break
    if milestones:
        for date, label, eid in milestones:
            suffix = f" · 证据 `{eid}`" if eid else ""
            lines.append(f"- **{date}** · {label}{suffix}")
    else:
        lines.append("_未命中预设里程碑规则 · 本季度以常规 execution_record 为主_")
    lines.append("")

    # ----- 数据校对 -----
    lines.append("## 六、数据校对")
    lines.append("")
    lines.append(f"- Digest 累计事件: **{digest_total}**")
    lines.append(f"- Lineage 实录事件(同季度窗口): **{lineage.total}**")
    diff = lineage.total - digest_total
    if diff == 0:
        lines.append("- **偏差**: 0 · 一致 ✅")
    else:
        lines.append(f"- **偏差**: {diff:+d}(Lineage − Digest)")
        # per-day reconciliation
        per_day_digest = {d.date: d.item_count for d in digests}
        days = sorted(set(per_day_digest) | set(lineage.per_day))
        rows = []
        for day in days:
            dg_n = per_day_digest.get(day, 0)
            ln_n = lineage.per_day.get(day, 0)
            if dg_n != ln_n:
                rows.append((day, dg_n, ln_n, ln_n - dg_n))
        if rows:
            lines.append("")
            lines.append("| 日期 | Digest | Lineage | 偏差 |")
            lines.append("|---|---|---|---|")
            for day, dg_n, ln_n, d0 in rows:
                lines.append(f"| {day} | {dg_n} | {ln_n} | {d0:+d} |")
            lines.append("")
            lines.append("偏差来源分析:")
            lines.append("")
            lines.append("- **有 Lineage 无 Digest 的日期**: 说明当日尚未生成 Digest(例如 Digest 脚本未在该日运行)")
            lines.append("- **Digest < Lineage 的日期**: 说明 Digest 生成后当日仍有新事件入账(Digest 是瞬时快照)")
            lines.append("- **Digest > Lineage 的日期**: 不应出现 · 若出现说明 Lineage 被截断或 Digest 引用了跨日事件")
    lines.append("")

    # ----- Lineage type 分布(同期) -----
    lines.append("### 六·A  Lineage 实录 type 分布(同季度窗口)")
    lines.append("")
    if lineage.per_type:
        total_l = sum(lineage.per_type.values())
        lines.append("| type | 数量 | 占比 |")
        lines.append("|---|---|---|")
        for t, n in lineage.per_type.most_common():
            pct = f"{n / total_l * 100:.1f}%"
            lines.append(f"| `{t}` | {n} | {pct} |")
    else:
        lines.append("_Lineage 文件为空或不存在_")
    lines.append("")

    # ----- 附录 -----
    lines.append("## 七、附录:相关文档")
    lines.append("")
    for d in sorted(digests, key=lambda x: x.date):
        rel = d.path.relative_to(ROOT).as_posix()
        lines.append(f"- `{rel}`")
    lines.append("- `data/king_evolution/lineage.jsonl` (原始事件流)")
    lines.append("- `scripts/agent/synthesize_atlas.py` (本合成脚本)")
    lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("_本 Atlas 由 `synthesize_atlas.py` 幂等生成 · 不手工编辑 · 重跑即刷新_")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Atomic write
# ---------------------------------------------------------------------------


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Synthesize quarterly lineage atlas from daily Digests.")
    ap.add_argument("--quarter", required=True, help="形如 2026-Q2")
    ap.add_argument("--out", required=True, help="输出 markdown 路径")
    args = ap.parse_args(list(argv) if argv is not None else None)

    start, end, year, qn = parse_quarter(args.quarter)
    digests = load_digests(start, end)
    lineage = scan_lineage(LINEAGE_JSONL, start, end)

    atlas = build_atlas(args.quarter, digests, lineage, start, end, year, qn)
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    atomic_write(out_path, atlas)

    print(
        f"[atlas] quarter={args.quarter} digests={len(digests)} "
        f"digest_events={sum(d.item_count for d in digests)} "
        f"lineage_events={lineage.total} out={out_path.relative_to(ROOT).as_posix()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
