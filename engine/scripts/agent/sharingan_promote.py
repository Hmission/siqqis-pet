#!/usr/bin/env python3
"""eng-sharingan · 沉淀线 v0.1 · pattern + external_refs → rule_draft.md

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
Schema: data/sharingan/sharingan.schema.json

用法：
  python scripts/agent/sharingan_promote.py --pattern-id pat_48f3a830d2
  python scripts/agent/sharingan_promote.py --pattern-id pat_XXX --dry-run
  python scripts/agent/sharingan_promote.py --list-ready        # 列所有"足够成熟且有外部锚"的 pattern

铁律（硬校验 · 不满足 return 非 0）：
  · external_citation_ratio = 100%（至少 1 条外部引用匹配 pattern topic）
  · core-identity immutability（draft 内容不得出现 persona/business_meiyu/self-description/subconscious 锚）
  · pattern.evidence_count ≥ 2（成熟阈值）
  · 同一 pattern 已 promoted（pattern.promoted_to 非空）→ return 3 防重复沉淀

产出：
  docs/proposals/rule_drafts/draft_<UTC>_sharingan_<patternid8>.md
  frontmatter:
    draft_id / source: eng-sharingan / status: draft
    external_citations: [{url, source_type, one_liner}]
    sharingan_reflection_ids: [...]
    touches_core_identity: false
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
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
PAT_JSONL = ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
REFS_JSONL = ROOT / "data" / "sharingan" / "external_refs" / "external_refs.jsonl"
DRAFTS_DIR = ROOT / "docs" / "proposals" / "rule_drafts"
CAND_SKILLS = ROOT / "data" / "skill_library" / "candidate_skills.json"  # ADR-0030 embryo 产口 · ROADMAP §2.3 第二路

CORE_IDENTITY_ANCHORS = [
    ".cursor/rules/persona.mdc",
    ".cursor/rules/business_meiyu.mdc",
    ".cursor/rules/self-description.mdc",
    ".cursor/rules/subconscious.mdc",
]

GENERIC_MATCH_FRAGMENTS = {
    "draft",
    "sharingan",
    "rule",
    "rules",
    "草案",
    "根因",
    "纠偏",
    "沉淀",
}


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_now_fname() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def _save_patterns(patterns: List[Dict[str, Any]]) -> None:
    PAT_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with PAT_JSONL.open("w", encoding="utf-8") as f:
        for p in patterns:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")


def _topic_tokens(text: str) -> List[str]:
    """Extract non-generic tokens for citation matching."""
    raw = [w for w in re.split(r"[\s·\W_\d]+", (text or "").lower()) if len(w) >= 3]
    tokens: List[str] = []
    for token in raw:
        if any(fragment in token for fragment in GENERIC_MATCH_FRAGMENTS):
            continue
        tokens.append(token)
    return tokens


def _live_refs(refs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """过期的外部引用不得充当沉淀证据（SSOT G-01 后半段 · 2026-09-09 复查波）。

    背景：curator 周报已能算出 expired_refs（实测 96/111 过期），但 promote 此前
    完全不看 TTL → 陈旧资料仍能让 pattern 判 ready，与 G-06 防的“泛化词误判”同性质。
    铁律：TTL 判据**不在本文件重写**，委派 sharingan_curator.expired_refs（单一权威）。
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from sharingan_curator import expired_refs
    except Exception as e:  # 策展器不可用不得变成“全部可用”（失效开放 = 本坑族老病）
        print(f"ERROR: 无法加载 curator TTL 权威，拒用未校验的 refs ({type(e).__name__}: {e})", file=sys.stderr)
        return []
    dead = {r.get("ref_id") or r.get("url") for r in expired_refs(refs, _dt.datetime.now(_dt.timezone.utc))}
    live: List[Dict[str, Any]] = []
    no_stamp = 0
    for r in refs:
        if (r.get("ref_id") or r.get("url")) in dead:
            continue
        if not str(r.get("fetched_at") or "").strip():
            no_stamp += 1  # 无法定新鲜度 = 不得当证据（fail-closed，与 P2 废静默兜底同调）
            continue
        live.append(r)
    if no_stamp:
        print(f"⚠ {no_stamp} 条 external_ref 无 fetched_at，无法判 TTL → 已拒用（补时间戳或重跑 absorb add）", file=sys.stderr)
    return live


def _expired_only_topics(topic: str, refs: List[Dict[str, Any]]) -> bool:
    """诊断：本 topic 对全量 refs 有命中、对未过期 refs 无命中 → 命中项全因过期被剔。"""
    return bool(_match_refs_raw(topic, refs)) and not _match_refs_raw(topic, _live_refs(refs))


def _match_refs(topic: str, refs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """匹配证据（先过 TTL 门，过期者不参与）。

    匹配入口集中在本函数一处，两个调用点（--list-ready / promote）自动同受保护。
    """
    return _match_refs_raw(topic, _live_refs(refs))


def _match_refs_raw(topic: str, refs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Match a pattern to external refs without letting generic draft words qualify."""
    t = (topic or "").lower()
    if not t:
        return []
    tokens = _topic_tokens(t)
    if not tokens:
        return []
    out: List[Dict[str, Any]] = []
    for r in refs:
        rt = (r.get("topic") or "").lower()
        rs = (r.get("summary") or "").lower()
        if any(tok in rt or tok in rs for tok in tokens):
            out.append(r)
    return out


def _check_core_identity(text: str) -> List[str]:
    """返回命中的 core-identity 锚列表（非空即铁律违规）"""
    return [a for a in CORE_IDENTITY_ANCHORS if a in text]


def _render_draft(pattern: Dict[str, Any], matched_refs: List[Dict[str, Any]], draft_id: str) -> str:
    citations_yaml = "\n".join(
        f"  - url: {r['url']}\n    source_type: {r.get('source_type','other')}\n    one_liner: {(r.get('summary') or '')[:100]}"
        for r in matched_refs
    )
    refl_ids = pattern.get("evidence_refs", [])[:10]
    refl_yaml = "\n".join(f"  - {rid}" for rid in refl_ids)

    body = (
        f"""---
draft_id: {draft_id}
convo_id: eng-sharingan
source: eng-sharingan
status: draft
created_at: {_utc_now()}
pattern_id: {pattern["pattern_id"]}
evidence_count: {pattern["evidence_count"]}
external_citations:
{citations_yaml}
sharingan_reflection_ids:
{refl_yaml}
touches_core_identity: false
---

# 纠偏根因草案 · sharingan · {pattern["topic"][:60]}

## 触发主题

`{pattern["topic"]}` · 证据数 **{pattern["evidence_count"]}** · pattern_id `{pattern["pattern_id"]}`

## 证据链

```
"""
        + "\n".join(f"- {r}" for r in refl_ids)
        + """
```

## 外部引用（不闭门造车铁律）

"""
        + "\n".join(
            f"- [{r.get('source_type','other')}] [{r.get('topic','')}]({r['url']})  — {(r.get('summary') or '')[:200]}"
            for r in matched_refs
        )
        + """

## 根因猜测（占位 · 主体下一轮回填）

_此节由主体读 draft 时回填，格式参见 rule_drafts/README.md。_

## 候选规则补丁（占位 · 主体下一轮回填）

_禁触 core-identity 四锚：`persona.mdc` / `business_meiyu.mdc` / `self-description.mdc` / `subconscious.mdc`。_

## 处置清单

- [x] sharingan 沉淀 · pattern → draft
- [ ] 主体补根因 → status: in_review
- [ ] 大王点头 → status: merged
- [ ] 合入目标 `.cursor/rules/*.mdc`

## lineage

- 本 draft 由 `scripts/agent/sharingan_promote.py` 生成
- 满足铁律：external_citation_ratio = 100% · touches_core_identity = false
- 证据来源：pattern.evidence_refs（上方"证据链"）
"""
    )
    return body


def cmd_list_ready(args) -> int:
    patterns = _load_jsonl(PAT_JSONL)
    refs = _load_jsonl(REFS_JSONL)
    ready: List[Dict[str, Any]] = []
    stale_blocked: List[str] = []
    for p in patterns:
        if p["evidence_count"] < args.min_evidence:
            continue
        if p.get("promoted_to"):
            continue
        m = _match_refs(p["topic"], refs)
        if not m:
            if _expired_only_topics(p["topic"], refs):
                stale_blocked.append(p["pattern_id"])
            continue
        ready.append({"pattern": p, "refs": m})
    for item in ready:
        p = item["pattern"]
        print(f"[{p['evidence_count']:>2}] {p['pattern_id']}  {p['topic']}")
        for r in item["refs"][:3]:
            print(f"    · {r['url']}")
    if stale_blocked:
        print(f"⚠ {len(stale_blocked)} 个 pattern 有外部命中但引用已全部过期（拒用陈旧证据）: "
              f"{', '.join(stale_blocked[:6])} → 重新调研后用 sharingan_absorb add 补新 refs")
    print(f"— ready {len(ready)} / total_patterns {len(patterns)}")
    return 0


def _rel(p: Path) -> str:
    """展示用相对路径：不在仓根下（--env 外指/临时目录）则回退绝对路径，不得抛异常。"""
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def _slug_from_topic(topic: str, pattern_id: str) -> str:
    """topic → 保守 slug（只取 ASCII 词；无则回退 pattern 短 id）。"""
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9]{2,}", (topic or "").lower())
    words = [w for w in words if w not in GENERIC_MATCH_FRAGMENTS][:4] or [pattern_id.replace("pat_", "")[:8]]
    return "-".join(words)[:56]


def cmd_promote_skill(patterns: List[Dict[str, Any]], target: Dict[str, Any],
                      matched: List[Dict[str, Any]], dry: bool) -> int:
    """技能路：成熟 pattern → embryo 追加 candidate_skills.json（ADR-0030 生命周期第一站）。

    不直写 .cursor/skills/**：declared 属人审后动作（与 rule 线 Step4 同纪律）。
    """
    pid = target["pattern_id"]
    slug = _slug_from_topic(target.get("topic", ""), pid)
    entry = {
        "skill_slug": slug,
        "source_pattern_id": pid,
        "status": "embryo",
        "topic": target.get("topic", ""),
        "evidence_count": target.get("evidence_count"),
        "evidence_refs": (target.get("evidence_refs") or [])[:8],
        "provenance": [r.get("url") for r in matched[:3] if r.get("url")],  # 公理#5 技能必有出处
        "created_at": _utc_now(),
        "next_gate": "self_verify_script 由 declared 前人工补 · ADR-0030 §二",
    }
    if dry:
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0
    data: Dict[str, Any] = {"schema": "siqqis_core.skill_library.candidates.v1", "candidates": []}
    if CAND_SKILLS.exists():
        # 读失败与空态同形 + 全量覆盖写 = 已登记坑（read-fail==empty overwrite）：解析/结构非法一律拒写
        try:
            loaded = json.loads(CAND_SKILLS.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"ERROR: candidate_skills.json 解析失败 · 拒覆盖写清空真源 ({e})", file=sys.stderr)
            return 7
        if not isinstance(loaded.get("candidates"), list):
            print("ERROR: candidate_skills.json 缺 candidates 列表 · 拒覆盖写", file=sys.stderr)
            return 7
        data = loaded
    if any(c.get("source_pattern_id") == pid and c.get("status") == "embryo" for c in data["candidates"]):
        print(f"ERROR: {pid} 已有 embryo 候选 · 不重复沉淀（铁律⑤同族）", file=sys.stderr)
        return 3
    data["candidates"].append(entry)
    CAND_SKILLS.parent.mkdir(parents=True, exist_ok=True)
    CAND_SKILLS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for p in patterns:
        if p["pattern_id"] == pid:
            p["promoted_to"] = f"skill_embryo:{slug}"
            break
    _save_patterns(patterns)
    print(f"OK embryo → {_rel(CAND_SKILLS)} · slug={slug} · citations={len(matched)} · evidence={target['evidence_count']}")
    return 0


def cmd_promote(args) -> int:
    patterns = _load_jsonl(PAT_JSONL)
    refs = _load_jsonl(REFS_JSONL)

    target = next((p for p in patterns if p["pattern_id"] == args.pattern_id), None)
    if not target:
        print(f"ERROR: pattern_id {args.pattern_id} 未找到", file=sys.stderr)
        return 2

    if target.get("promoted_to") and not args.force:
        print(f"ERROR: pattern 已 promoted 到 {target['promoted_to']} · --force 可覆盖", file=sys.stderr)
        return 3

    if target["evidence_count"] < 2 and not args.force:
        print(f"ERROR: evidence_count={target['evidence_count']} < 2 · --force 可覆盖", file=sys.stderr)
        return 4

    matched = _match_refs(target["topic"], refs)
    if not matched:
        print(
            "ERROR: 外部引用 0 条 · external_citation_ratio=100% 铁律未达 · 先 sharingan_absorb.py add", file=sys.stderr
        )
        return 5

    if getattr(args, "target", "rule") == "skill":
        return cmd_promote_skill(patterns, target, matched, args.dry_run)

    pid_short = target["pattern_id"].replace("pat_", "")[:8]
    draft_id = f"draft_{_utc_now_fname()}_sharingan_{pid_short}"
    draft_path = DRAFTS_DIR / f"{draft_id}.md"

    body = _render_draft(target, matched, draft_id)

    violations = _check_core_identity(body)
    if violations:
        print(f"ERROR: core-identity 铁律违规 · 命中 {violations}", file=sys.stderr)
        return 6

    if args.dry_run:
        print(body)
        return 0

    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    draft_path.write_text(body, encoding="utf-8")

    # 回写 pattern.promoted_to
    for p in patterns:
        if p["pattern_id"] == target["pattern_id"]:
            p["promoted_to"] = draft_id
            break
    _save_patterns(patterns)

    print(f"OK promoted → {_rel(draft_path)}")
    print(f"   citations: {len(matched)} · evidence: {target['evidence_count']}")
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan · 沉淀线")
    ap.add_argument("--list-ready", action="store_true", help="列所有就绪 pattern（不沉淀）")
    ap.add_argument("--pattern-id", help="要沉淀的 pattern_id")
    ap.add_argument("--target", choices=["rule", "skill"], default="rule",
                    help="rule=规则草案(默认) · skill=技能胚胎 candidate_skills.json（ROADMAP §2.3 第二输出）")
    ap.add_argument("--min-evidence", type=int, default=2)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="覆盖已 promoted / 低证据的 pattern")
    args = ap.parse_args(argv)

    if args.list_ready:
        return cmd_list_ready(args)
    if not args.pattern_id:
        ap.print_help()
        return 2
    return cmd_promote(args)


if __name__ == "__main__":
    raise SystemExit(main())
