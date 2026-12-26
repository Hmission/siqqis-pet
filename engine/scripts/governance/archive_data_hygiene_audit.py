#!/usr/bin/env python3
"""史料工坊 R+ 阶段 · 数据脏度普查（只读）

扫描 `data/archive/workspace/projects_index.json`，输出五类脏度证据：

1. smoke_reviewer · `actor_id` 匹配 `^reviewer-[a-z0-9]{6}$` 的 review_events / annotations
2. stub_provenance · `engine=local_text_extract` 但 `ocr_status` 自称 layout provider
3. mock_path · `source_relpath`/`relative_path` 含 `smoke` / `mock` / `paddle_v3_smoke`
4. burst_updated_at · 多页 `updated_at` 完全相同（脚本批量回填征兆）
5. duplicate_structure · 不同 page_id 但 `page_objects.layout_blocks/objects/tables` 数量元组完全一致

输出:
  reports/archive_data_hygiene_audit_<ts>.json  · 完整审计快照
  reports/archive_data_hygiene_audit_<ts>.md    · 大王可读摘要

支持 `--check-self` 自检（内联 fixture 跑通五条规则，不读真盘）。

无 LLM。只读。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import io
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = ROOT / "data" / "archive" / "workspace" / "projects_index.json"
DEFAULT_OUT_DIR = ROOT / "reports"

SMOKE_REVIEWER_RX = re.compile(r"^reviewer-[a-z0-9]{6}$")
MOCK_TOKEN_RX = re.compile(r"(?:^|[/_\.])(smoke|mock|paddle_v3_smoke)(?:[/_\.]|$)", re.IGNORECASE)
LAYOUT_PROVIDER_HINTS = ("layout_provider", "paddle_ppstructure", "ppstructure")


def _utcnow_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts_compact() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _coerce_pages(blob: Any) -> List[Dict[str, Any]]:
    if isinstance(blob, dict):
        pages = blob.get("pages")
    else:
        pages = None
    if not isinstance(pages, list):
        return []
    return [p for p in pages if isinstance(p, dict)]


def _structure_signature(page: Dict[str, Any]) -> Tuple[int, int, int]:
    po = page.get("page_objects") or {}
    if not isinstance(po, dict):
        return (0, 0, 0)
    blocks = len(po.get("layout_blocks") or [])
    objects = len(po.get("objects") or [])
    tables = len(po.get("tables") or [])
    return (blocks, objects, tables)


def _collect_smoke_reviewers(page: Dict[str, Any]) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    for kind in ("review_events", "annotations", "page_annotations", "review_trail"):
        events = page.get(kind)
        if not isinstance(events, list):
            continue
        for idx, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue
            actor = ev.get("actor_id") or ev.get("reviewer_id") or ev.get("user_id") or ""
            if isinstance(actor, str) and SMOKE_REVIEWER_RX.match(actor):
                findings.append(
                    {
                        "actor_id": actor,
                        "kind": kind,
                        "index": idx,
                        "event_at": ev.get("at") or ev.get("ts") or ev.get("timestamp"),
                        "event_type": ev.get("type") or ev.get("event") or ev.get("verdict"),
                    }
                )
    return findings


def _is_stub_provenance(provenance: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(provenance, dict):
        return None
    engine = (provenance.get("engine") or "").lower()
    ocr_status = (provenance.get("ocr_status") or "").lower()
    if engine == "local_text_extract" and any(h in ocr_status for h in LAYOUT_PROVIDER_HINTS):
        return {"engine": engine, "ocr_status": ocr_status}
    return None


def _mock_token_match(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str) or not value:
        return None
    m = MOCK_TOKEN_RX.search(value)
    return m.group(1).lower() if m else None


def audit_pages(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    smoke_reviewer_pages: List[Dict[str, Any]] = []
    stub_provenance_pages: List[Dict[str, Any]] = []
    mock_path_pages: List[Dict[str, Any]] = []
    updated_at_groups: Dict[str, List[str]] = defaultdict(list)
    structure_groups: Dict[Tuple[int, int, int], List[str]] = defaultdict(list)

    actor_freq: Counter = Counter()

    for p in pages:
        page_id = p.get("page_id") or p.get("id")
        if not isinstance(page_id, str):
            continue

        smoke_findings = _collect_smoke_reviewers(p)
        if smoke_findings:
            for f in smoke_findings:
                actor_freq[f["actor_id"]] += 1
            smoke_reviewer_pages.append(
                {
                    "page_id": page_id,
                    "events": smoke_findings,
                    "distinct_actors": sorted({f["actor_id"] for f in smoke_findings}),
                }
            )

        stub = _is_stub_provenance(p.get("provenance"))
        if stub:
            stub_provenance_pages.append({"page_id": page_id, **stub})

        for field in ("source_relpath", "relative_path"):
            tok = _mock_token_match(p.get(field))
            if tok:
                mock_path_pages.append({"page_id": page_id, "field": field, "value": p.get(field), "token": tok})
                break

        updated_at = p.get("updated_at")
        if isinstance(updated_at, str) and updated_at:
            updated_at_groups[updated_at].append(page_id)

        sig = _structure_signature(p)
        if sig != (0, 0, 0):
            structure_groups[sig].append(page_id)

    burst = [
        {"updated_at": ts, "page_ids": sorted(ids), "page_count": len(ids)}
        for ts, ids in updated_at_groups.items()
        if len(ids) >= 3
    ]
    burst.sort(key=lambda x: x["page_count"], reverse=True)

    duplicates = [
        {
            "signature": {"layout_blocks": sig[0], "objects": sig[1], "tables": sig[2]},
            "page_ids": sorted(ids),
            "page_count": len(ids),
        }
        for sig, ids in structure_groups.items()
        if len(ids) >= 2
    ]
    duplicates.sort(key=lambda x: x["page_count"], reverse=True)

    return {
        "smoke_reviewer": {
            "page_count": len(smoke_reviewer_pages),
            "distinct_actor_count": len(actor_freq),
            "top_actors": actor_freq.most_common(10),
            "pages": smoke_reviewer_pages,
        },
        "stub_provenance": {
            "page_count": len(stub_provenance_pages),
            "pages": stub_provenance_pages,
        },
        "mock_path": {
            "page_count": len(mock_path_pages),
            "pages": mock_path_pages,
        },
        "burst_updated_at": {
            "group_count": len(burst),
            "groups": burst,
        },
        "duplicate_structure": {
            "group_count": len(duplicates),
            "groups": duplicates,
        },
    }


def summarize_markdown(audit: Dict[str, Any], total_pages: int) -> str:
    sm = audit["smoke_reviewer"]
    sp = audit["stub_provenance"]
    mp = audit["mock_path"]
    bu = audit["burst_updated_at"]
    ds = audit["duplicate_structure"]

    lines: List[str] = []
    lines.append("# 史料工坊 · 数据脏度普查（只读）")
    lines.append("")
    lines.append(f"- 生成时间：{_utcnow_iso()}")
    lines.append(f"- 扫描页数：{total_pages}")
    lines.append("")
    lines.append("## 五维脏度概览")
    lines.append("")
    lines.append("| 维度 | 命中页数/组数 | 备注 |")
    lines.append("| :-- | --: | :-- |")
    lines.append(f"| smoke_reviewer | {sm['page_count']} | distinct_actors={sm['distinct_actor_count']} |")
    lines.append(
        f"| stub_provenance | {sp['page_count']} | engine=local_text_extract & ocr_status 声称 layout provider |"
    )
    lines.append(f"| mock_path | {mp['page_count']} | source_relpath/relative_path 含 smoke/mock/paddle_v3_smoke |")
    lines.append(f"| burst_updated_at | {bu['group_count']} 组 | 同秒批量写入 ≥3 页 |")
    lines.append(f"| duplicate_structure | {ds['group_count']} 组 | layout_blocks/objects/tables 完全一致 |")
    lines.append("")

    if sm["top_actors"]:
        lines.append("## smoke_reviewer Top 10")
        lines.append("")
        for actor, freq in sm["top_actors"]:
            lines.append(f"- `{actor}` · {freq} 次")
        lines.append("")

    if bu["groups"]:
        lines.append("## burst_updated_at 组（前 5）")
        lines.append("")
        for g in bu["groups"][:5]:
            lines.append(
                f"- `{g['updated_at']}` · {g['page_count']} 页 · {', '.join(g['page_ids'][:8])}{' ...' if len(g['page_ids'])>8 else ''}"
            )
        lines.append("")

    if ds["groups"]:
        lines.append("## duplicate_structure 组（前 5）")
        lines.append("")
        for g in ds["groups"][:5]:
            sig = g["signature"]
            lines.append(
                f"- blocks={sig['layout_blocks']} objects={sig['objects']} tables={sig['tables']} · {g['page_count']} 页 · {', '.join(g['page_ids'][:6])}{' ...' if len(g['page_ids'])>6 else ''}"
            )
        lines.append("")

    if mp["pages"]:
        lines.append("## mock_path 命中（前 10）")
        lines.append("")
        for hit in mp["pages"][:10]:
            lines.append(f"- `{hit['page_id']}` · {hit['field']}=`{hit['value']}` · token={hit['token']}")
        lines.append("")

    if sp["pages"]:
        lines.append("## stub_provenance 命中（前 10）")
        lines.append("")
        for hit in sp["pages"][:10]:
            lines.append(f"- `{hit['page_id']}` · engine={hit['engine']} · ocr_status={hit['ocr_status']}")
        lines.append("")

    lines.append("## 解读")
    lines.append("")
    lines.append("- 任一维度命中 ≥ 1 → 数据存在脏度证据；建议先走 R+ S2 dry-run 清理再做 B 面渲染验证。")
    lines.append("- duplicate_structure 多组高重复 → 模板复制嫌疑，应配合 source_relpath 唯一性核对。")
    lines.append("- burst_updated_at + stub_provenance 同时命中 → 批量脚本回填假 provider 输出，需走 S3 同源重跑。")
    lines.append("")
    return "\n".join(lines)


def _self_check_fixture() -> List[Dict[str, Any]]:
    return [
        {
            "page_id": "arc-pg-good-001",
            "updated_at": "2026-04-20T08:00:00Z",
            "source_relpath": "batches/real/source/p1.png",
            "provenance": {"engine": "paddle_ppstructure_v3", "ocr_status": "layout_provider_extracted"},
            "page_objects": {"layout_blocks": [1, 2], "objects": [1, 2, 3], "tables": []},
            "review_events": [{"actor_id": "user-real", "type": "approve"}],
        },
        {
            "page_id": "arc-pg-burst-001",
            "updated_at": "2026-05-05T04:08:41Z",
            "source_relpath": "batches/real/source/p2.png",
            "provenance": {"engine": "local_text_extract", "ocr_status": "layout_provider_extracted"},
            "page_objects": {"layout_blocks": [1, 2, 3, 4], "objects": list(range(37)), "tables": [1]},
            "review_events": [
                {"actor_id": "reviewer-abc123", "type": "approve"},
                {"actor_id": "reviewer-xyz789", "type": "annotate"},
            ],
        },
        {
            "page_id": "arc-pg-burst-002",
            "updated_at": "2026-05-05T04:08:41Z",
            "source_relpath": "batches/real/source/contents_table_p5_paddle_v3_smoke.png",
            "provenance": {"engine": "local_text_extract", "ocr_status": "layout_provider_extracted"},
            "page_objects": {"layout_blocks": [1, 2, 3, 4], "objects": list(range(37)), "tables": [1]},
            "review_events": [{"actor_id": "reviewer-qr4fm9", "type": "annotate"}],
        },
        {
            "page_id": "arc-pg-burst-003",
            "updated_at": "2026-05-05T04:08:41Z",
            "source_relpath": "batches/real/source/p3_smoke.png",
            "provenance": {"engine": "local_text_extract", "ocr_status": "text_extracted"},
            "page_objects": {"layout_blocks": [1, 2, 3, 4], "objects": list(range(37)), "tables": [1]},
            "review_events": [],
        },
    ]


def _self_check() -> Tuple[bool, List[str]]:
    pages = _self_check_fixture()
    audit = audit_pages(pages)
    errors: List[str] = []
    if audit["smoke_reviewer"]["page_count"] != 2:
        errors.append(f"smoke_reviewer page_count expected 2 got {audit['smoke_reviewer']['page_count']}")
    if audit["smoke_reviewer"]["distinct_actor_count"] != 3:
        errors.append(
            f"smoke_reviewer distinct_actor_count expected 3 got {audit['smoke_reviewer']['distinct_actor_count']}"
        )
    if audit["stub_provenance"]["page_count"] != 2:
        errors.append(f"stub_provenance page_count expected 2 got {audit['stub_provenance']['page_count']}")
    if audit["mock_path"]["page_count"] != 2:
        errors.append(f"mock_path page_count expected 2 got {audit['mock_path']['page_count']}")
    if audit["burst_updated_at"]["group_count"] != 1:
        errors.append(f"burst_updated_at group_count expected 1 got {audit['burst_updated_at']['group_count']}")
    if not audit["burst_updated_at"]["groups"] or audit["burst_updated_at"]["groups"][0]["page_count"] != 3:
        errors.append("burst_updated_at first group should have 3 pages")
    if audit["duplicate_structure"]["group_count"] != 1:
        errors.append(f"duplicate_structure group_count expected 1 got {audit['duplicate_structure']['group_count']}")
    return (not errors, errors)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="projects_index.json 路径")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="报告输出目录")
    parser.add_argument("--check-self", action="store_true", help="自检 fixture 跑通五条规则")
    parser.add_argument("--json-only", action="store_true", help="只写 JSON，不写 Markdown 摘要")
    parser.add_argument("--print-summary", action="store_true", help="把 Markdown 摘要打到 stdout")
    args = parser.parse_args(argv)

    if args.check_self:
        ok, errs = _self_check()
        if ok:
            print(json.dumps({"check_self": "ok", "ts": _utcnow_iso()}, ensure_ascii=False))
            return 0
        print(json.dumps({"check_self": "fail", "errors": errs}, ensure_ascii=False), file=sys.stderr)
        return 2

    if not args.index.is_file():
        print(f"index not found: {args.index}", file=sys.stderr)
        return 2

    blob = json.loads(args.index.read_text(encoding="utf-8"))
    pages = _coerce_pages(blob)
    audit = audit_pages(pages)

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = _ts_compact()
    json_path = out_dir / f"archive_data_hygiene_audit_{ts}.json"
    payload = {
        "_type": "archive_data_hygiene_audit",
        "generated_at": _utcnow_iso(),
        "source": str(args.index),
        "total_pages": len(pages),
        "results": audit,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_path: Optional[Path] = None
    if not args.json_only:
        md_path = out_dir / f"archive_data_hygiene_audit_{ts}.md"
        md_path.write_text(summarize_markdown(audit, len(pages)), encoding="utf-8")

    if args.print_summary and md_path is not None:
        sys.stdout.write(md_path.read_text(encoding="utf-8"))
        sys.stdout.write("\n")

    print(
        json.dumps(
            {
                "ok": True,
                "json": str(json_path),
                "markdown": str(md_path) if md_path else None,
                "total_pages": len(pages),
                "summary": {
                    "smoke_reviewer_pages": audit["smoke_reviewer"]["page_count"],
                    "stub_provenance_pages": audit["stub_provenance"]["page_count"],
                    "mock_path_pages": audit["mock_path"]["page_count"],
                    "burst_updated_at_groups": audit["burst_updated_at"]["group_count"],
                    "duplicate_structure_groups": audit["duplicate_structure"]["group_count"],
                },
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
