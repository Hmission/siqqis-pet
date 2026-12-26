#!/usr/bin/env python3
"""eng-sharingan · 对外吸收线 v0.1 · 不闭门造车铁律的落地

SSOT: docs/platform/SHARINGAN_ENGINE_SSOT.md
Schema: data/sharingan/sharingan.schema.json

子命令：
  queue   · 从 data/sharingan/patterns/patterns.jsonl 拣成熟 pattern 生成搜索任务清单
            写 data/sharingan/external_refs/absorb_queue.json（每项含 topic + suggested_queries）
  add     · 主体/大王用 WebSearch/WebFetch 拿到结果后 CLI 回填一条 external_ref
            写 data/sharingan/external_refs/external_refs.jsonl
  list    · 查现有 external_refs
  archive-expired · 蜕皮清淤（P0-1 · SIQQIS_CYBER_MOLT_PLAN_20260921）：过期 refs 移入
            _quarantine/ + manifest，主文件只留活 refs（显式人工命令 · 幂等 · 可 dry-run）

用法：
  python scripts/agent/sharingan_absorb.py queue --min-evidence 2
  python scripts/agent/sharingan_absorb.py add --topic "VIGIL v2 EmoBank" \\
      --url "https://arxiv.org/abs/2512.07094" --source-type paper \\
      --summary "VIGIL v2 引入持久化 EmoBank..."
  python scripts/agent/sharingan_absorb.py list --topic "VIGIL"

设计：
  · 本脚本不直调 web · 保持纯本地可运行 · 可被上层 orchestrator（WebSearch+本脚本）串起来
  · 每条 external_ref 需要 source_type + url + summary 三件套
  · TTL 30 天 · 过期不自动删（guardian/tick 永不触发清淤）；显式 archive-expired 归档至
    _quarantine/（lineage 证据全保留，可找回）；TTL 判定委派 sharingan_curator.expired_refs 单一权威
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
PAT_JSONL = ROOT / "data" / "sharingan" / "patterns" / "patterns.jsonl"
REFS_DIR = ROOT / "data" / "sharingan" / "external_refs"
REFS_JSONL = REFS_DIR / "external_refs.jsonl"
QUEUE_JSON = REFS_DIR / "absorb_queue.json"

SOURCE_TYPES = {"paper", "github", "blog", "docs", "stackoverflow", "mcp", "other"}


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mk_ref_id(url: str) -> str:
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    return f"ref_{h}"


def _load_patterns() -> List[Dict[str, Any]]:
    if not PAT_JSONL.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in PAT_JSONL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def _load_refs() -> List[Dict[str, Any]]:
    if not REFS_JSONL.exists():
        return []
    out: List[Dict[str, Any]] = []
    for line in REFS_JSONL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


# ─── queue ──────────────────────────────────────────────────────────────


def _suggest_queries(topic: str) -> List[str]:
    t = topic.strip()
    return [
        t,
        f"{t} arxiv",
        f"{t} github",
        f"{t} best practice 2026",
    ]


def cmd_queue(args) -> int:
    patterns = _load_patterns()
    if not patterns:
        print("WARN: 无 patterns · 先跑 sharingan_learn.py")
        return 1
    mature = [p for p in patterns if p["evidence_count"] >= args.min_evidence and not p.get("promoted_to")]
    refs = {r["topic"] for r in _load_refs()}
    tasks: List[Dict[str, Any]] = []
    for p in mature[: args.top]:
        if p["topic"] in refs:
            continue  # 已有外部锚，跳过
        tasks.append(
            {
                "pattern_id": p["pattern_id"],
                "topic": p["topic"],
                "evidence_count": p["evidence_count"],
                "suggested_queries": _suggest_queries(p["topic"]),
            }
        )
    REFS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"generated_at": _utc_now(), "tasks": tasks}
    QUEUE_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        shown = QUEUE_JSON.relative_to(ROOT)
    except ValueError:
        shown = QUEUE_JSON
    print(f"OK queue {len(tasks)} tasks → {shown}")
    for t in tasks:
        print(f"  · [{t['evidence_count']}] {t['topic']}")
    return 0


# ─── add ────────────────────────────────────────────────────────────────


def cmd_add(args) -> int:
    if args.source_type not in SOURCE_TYPES:
        print(f"ERROR: --source-type 必须是 {SOURCE_TYPES}", file=sys.stderr)
        return 2
    if not args.summary or len(args.summary) > 400:
        print("ERROR: --summary 必填 · 长度 ≤400 字", file=sys.stderr)
        return 2

    ref = {
        "ref_id": _mk_ref_id(args.url),
        "topic": args.topic,
        "url": args.url,
        "source_type": args.source_type,
        "fetched_at": _utc_now(),
        "summary": args.summary,
        "ttl_days": args.ttl_days,
    }

    # 去重：同 ref_id 覆盖（以后改 append-with-version 也行）
    existing = _load_refs()
    existing = [r for r in existing if r.get("ref_id") != ref["ref_id"]]
    existing.append(ref)

    REFS_DIR.mkdir(parents=True, exist_ok=True)
    with REFS_JSONL.open("w", encoding="utf-8") as f:
        for r in existing:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"OK added ref_id={ref['ref_id']} · 总 refs={len(existing)}")
    return 0


# ─── list ───────────────────────────────────────────────────────────────


def cmd_list(args) -> int:
    refs = _load_refs()
    if args.topic:
        refs = [r for r in refs if args.topic.lower() in (r.get("topic") or "").lower()]
    for r in refs:
        print(f"[{r.get('source_type','?'):>6}] {r.get('ref_id','?')}  {r.get('topic','?')}")
        print(f"    {r.get('url','')}")
        print(f"    {r.get('summary','')[:200]}")
    print(f"— total {len(refs)}")
    return 0


def cmd_archive_expired(args) -> int:
    """P0-1 蜕皮清淤：过期 external_refs → _quarantine/ + manifest。

    设计（SIQQIS_CYBER_MOLT_PLAN_20260921 · 课一「删链路比加开关彻底」的排泄侧）：
      · 判定委派 sharingan_curator.expired_refs（读方单一权威，铁律③三角色分离，
        本文件为写方——curator 保持周报只读，写动作集中在此）；
      · 显式人工命令：guardian/tick 不自动触发；归档≠删除，lineage 证据全保留；
      · 幂等：无过期项时 rc=0 不动盘；--dry-run 只报数；主文件 tmp+replace 原子重写。
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from sharingan_curator import expired_refs as _expired_refs
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: 无法加载 curator TTL 权威，拒绝归档 ({type(e).__name__}: {e})", file=sys.stderr)
        return 2

    refs = _load_refs()
    now_dt = _dt.datetime.now(_dt.timezone.utc)
    expired = _expired_refs(refs, now=now_dt)
    expired_ids = {str(r.get("ref_id") or "") for r in expired}
    to_archive = [r for r in refs if str(r.get("ref_id") or "") in expired_ids]
    kept = [r for r in refs if str(r.get("ref_id") or "") not in expired_ids]

    if not to_archive:
        print(f"OK archive-expired: nothing to archive · total {len(refs)} refs (幂等)")
        return 0

    if args.dry_run:
        print(f"DRY-RUN archive-expired: would archive {len(to_archive)}/{len(refs)} · keep {len(kept)}")
        for r in to_archive[:10]:
            print(f"  [exp] {r.get('ref_id', '?')}  {(r.get('topic') or '')[:60]}")
        if len(to_archive) > 10:
            print(f"  ... and {len(to_archive) - 10} more")
        return 0

    q_dir = REFS_DIR / "_quarantine"
    q_dir.mkdir(parents=True, exist_ok=True)
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    q_file = q_dir / f"external_refs_expired_{stamp}.jsonl"
    q_file.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in to_archive) + "\n",
        encoding="utf-8",
    )

    manifest_path = q_dir / "manifest.json"
    manifest: Dict[str, Any] = {"schema": "siqqis_core.sharingan.refs_quarantine.v1", "archives": []}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8") or "{}")
        except Exception:
            manifest = {"schema": "siqqis_core.sharingan.refs_quarantine.v1", "archives": []}
    manifest.setdefault("archives", []).append(
        {
            "archived_at": _utc_now(),
            "count": len(to_archive),
            "ref_ids": sorted(expired_ids),
            "file": q_file.name,
            "kept_after": len(kept),
            "trigger": str(getattr(args, "trigger", "") or "manual"),
        }
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 主文件原子重写（tmp + replace，防半截写）
    tmp = REFS_JSONL.with_name(REFS_JSONL.name + ".tmp")
    tmp.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in kept) + ("\n" if kept else ""),
        encoding="utf-8",
    )
    tmp.replace(REFS_JSONL)

    print(f"OK archive-expired: archived {len(to_archive)} -> {q_file} · kept {len(kept)} in main")
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="eng-sharingan · 对外吸收线")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_q = sub.add_parser("queue", help="生成外部搜索任务清单")
    p_q.add_argument("--min-evidence", type=int, default=2)
    p_q.add_argument("--top", type=int, default=10)
    p_q.set_defaults(func=cmd_queue)

    p_a = sub.add_parser("add", help="回填一条外部引用")
    p_a.add_argument("--topic", required=True)
    p_a.add_argument("--url", required=True)
    p_a.add_argument("--source-type", required=True, choices=sorted(SOURCE_TYPES))
    p_a.add_argument("--summary", required=True)
    p_a.add_argument("--ttl-days", type=int, default=30)
    p_a.set_defaults(func=cmd_add)

    p_l = sub.add_parser("list", help="查 external_refs")
    p_l.add_argument("--topic", default="")
    p_l.set_defaults(func=cmd_list)

    p_ar = sub.add_parser("archive-expired", help="蜕皮清淤：过期 refs 归档至 _quarantine（显式·幂等）")
    p_ar.add_argument("--dry-run", action="store_true")
    p_ar.add_argument("--trigger", default="manual", help="留痕触发来源（如 molt_p0_1）")
    p_ar.set_defaults(func=cmd_archive_expired)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
