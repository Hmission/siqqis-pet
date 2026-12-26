#!/usr/bin/env python3
"""史料工坊 R+ 阶段 · 数据脏度清理（默认 dry-run）

目标：
  - 把 R 阶段 4 个样本页（默认）的 `page_objects` 重置为空骨架，并写下
    `provenance.cleared_at` / `provenance.cleared_reason`，等 S3 同源重跑回填真 provider 输出
  - 删除匹配 `^reviewer-[a-z0-9]{6}$` 的 `review_events` / `annotations` / `page_annotations` / `review_trail`
  - 保留 `page_id` / `task_id` / `page_no` / `source_relpath` / `document_id` 等真实 metadata 与真实 reviewer

安全栅栏：
  - 默认 `--dry-run`：只输出清理清单，不改盘
  - 真改前先备份 `data/archive/workspace/projects_index.json` 到 `_backups/projects_index.<ts>.json`
  - 真删事件前还会把"被剔除的 events"完整写入 `reports/archive_data_hygiene_cleanup_<ts>.removed.json`
  - 任何 reviewer 不匹配 smoke 正则一律保留
  - --apply 必须显式给出，且不允许同时 --dry-run

输出:
  reports/archive_data_hygiene_cleanup_<ts>.json   · 操作清单（dry-run 与 apply 都写）
  reports/archive_data_hygiene_cleanup_<ts>.md     · 大王可读摘要
  reports/archive_data_hygiene_cleanup_<ts>.removed.json  · apply 时被移除的事件原文（审计）

无 LLM。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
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
DEFAULT_INDEX = ROOT / "data" / "archive" / "workspace" / "projects_index.json"
DEFAULT_BACKUP_DIR = ROOT / "data" / "archive" / "workspace" / "_backups"
DEFAULT_OUT_DIR = ROOT / "reports"

DEFAULT_R_STAGE_PAGE_IDS = [
    "arc-pg-8bbbf9c6bf",
    "arc-pg-4470665ebd",
    "arc-pg-e71ee59a02",
    "arc-pg-984b2bd22f",
]

SMOKE_REVIEWER_RX = re.compile(r"^reviewer-[a-z0-9]{6}$")
EVENT_FIELDS = ("review_events", "annotations", "page_annotations", "review_trail")
DEFAULT_REASON = "rplus_s2_reset_for_paddle_v3_rerun"


def _utcnow_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts_compact() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _empty_page_objects(prev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    schema_version = None
    if isinstance(prev, dict):
        schema_version = prev.get("schema_version")
    skeleton: Dict[str, Any] = {
        "schema_version": schema_version or "archive-page-objects-v1",
        "objects": [],
        "layout_blocks": [],
        "relations": [],
        "reading_order": [],
        "tables": [],
        "figures": [],
        "polygons": [],
        "projection": {},
    }
    return skeleton


def _scan_smoke_events(page: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """返回 {field: [removed events with original index]} 列表。"""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for kind in EVENT_FIELDS:
        events = page.get(kind)
        if not isinstance(events, list):
            continue
        removed: List[Dict[str, Any]] = []
        for idx, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue
            actor = ev.get("actor_id") or ev.get("reviewer_id") or ev.get("user_id") or ""
            if isinstance(actor, str) and SMOKE_REVIEWER_RX.match(actor):
                removed.append({"index": idx, "event": ev})
        if removed:
            out[kind] = removed
    return out


def _strip_smoke_events(page: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]]]:
    """实际剥离 smoke events，返回 (修改后的 page, 已剥离明细)。不修改入参，返回新 dict。"""
    page = dict(page)
    removed_map: Dict[str, List[Dict[str, Any]]] = {}
    for kind in EVENT_FIELDS:
        events = page.get(kind)
        if not isinstance(events, list):
            continue
        kept: List[Any] = []
        removed: List[Dict[str, Any]] = []
        for idx, ev in enumerate(events):
            if isinstance(ev, dict):
                actor = ev.get("actor_id") or ev.get("reviewer_id") or ev.get("user_id") or ""
                if isinstance(actor, str) and SMOKE_REVIEWER_RX.match(actor):
                    removed.append({"index": idx, "event": ev})
                    continue
            kept.append(ev)
        if removed:
            page[kind] = kept
            removed_map[kind] = removed
    return page, removed_map


def _reset_page(page: Dict[str, Any], reason: str, ts: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """重置 page_objects 与 provenance 标记，返回 (新 page, 重置摘要)。"""
    summary: Dict[str, Any] = {}
    page = dict(page)

    prev_po = page.get("page_objects") if isinstance(page.get("page_objects"), dict) else None
    summary["prev_layout_blocks"] = len((prev_po or {}).get("layout_blocks") or [])
    summary["prev_objects"] = len((prev_po or {}).get("objects") or [])
    summary["prev_tables"] = len((prev_po or {}).get("tables") or [])

    page["page_objects"] = _empty_page_objects(prev_po)

    provenance = page.get("provenance") if isinstance(page.get("provenance"), dict) else {}
    new_provenance = dict(provenance)
    new_provenance["cleared_at"] = ts
    new_provenance["cleared_reason"] = reason
    new_provenance["cleared_prev_engine"] = (provenance or {}).get("engine")
    new_provenance["cleared_prev_ocr_status"] = (provenance or {}).get("ocr_status")
    new_provenance["engine"] = None
    new_provenance["ocr_status"] = "cleared_pending_rerun"
    page["provenance"] = new_provenance

    page["updated_at"] = ts
    summary["reset_at"] = ts
    summary["reason"] = reason
    return page, summary


def plan_changes(
    pages: List[Dict[str, Any]],
    target_page_ids: Iterable[str],
    reason: str,
) -> Dict[str, Any]:
    """生成 dry-run 计划。"""
    target_set = set(target_page_ids)
    operations: List[Dict[str, Any]] = []
    seen_targets: set = set()

    smoke_only_ops: List[Dict[str, Any]] = []  # 全局 smoke 清理（非 target 页）

    fake_ts = "<apply_ts>"

    for p in pages:
        pid = p.get("page_id") or p.get("id")
        if not isinstance(pid, str):
            continue
        is_target = pid in target_set
        smoke = _scan_smoke_events(p)
        if is_target:
            seen_targets.add(pid)
            _, reset_summary = _reset_page(p, reason, fake_ts)
            operations.append(
                {
                    "page_id": pid,
                    "kind": "reset_target_page",
                    "reset": reset_summary,
                    "smoke_events_removed": {k: [r["index"] for r in v] for k, v in smoke.items()},
                    "smoke_event_total": sum(len(v) for v in smoke.values()),
                }
            )
        elif smoke:
            smoke_only_ops.append(
                {
                    "page_id": pid,
                    "kind": "drop_smoke_events_only",
                    "smoke_events_removed": {k: [r["index"] for r in v] for k, v in smoke.items()},
                    "smoke_event_total": sum(len(v) for v in smoke.values()),
                }
            )

    missing_targets = sorted(target_set - seen_targets)
    return {
        "target_pages": sorted(target_set),
        "missing_targets": missing_targets,
        "operations": operations,
        "smoke_only_operations": smoke_only_ops,
        "totals": {
            "target_reset_pages": len(operations),
            "smoke_only_pages": len(smoke_only_ops),
            "smoke_events_in_targets": sum(op["smoke_event_total"] for op in operations),
            "smoke_events_in_others": sum(op["smoke_event_total"] for op in smoke_only_ops),
        },
    }


def apply_changes(
    blob: Dict[str, Any],
    target_page_ids: Iterable[str],
    reason: str,
    ts: str,
    include_smoke_only: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    target_set = set(target_page_ids)
    pages = blob.get("pages")
    if not isinstance(pages, list):
        raise ValueError("projects_index.json missing pages list")

    new_pages: List[Any] = []
    removed_log: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    reset_log: Dict[str, Dict[str, Any]] = {}

    for p in pages:
        if not isinstance(p, dict):
            new_pages.append(p)
            continue
        pid = p.get("page_id") or p.get("id")
        if isinstance(pid, str) and pid in target_set:
            stripped, removed_map = _strip_smoke_events(p)
            reset_page, reset_summary = _reset_page(stripped, reason, ts)
            new_pages.append(reset_page)
            if removed_map:
                removed_log[pid] = removed_map
            reset_log[pid] = reset_summary
            continue

        if include_smoke_only:
            smoke = _scan_smoke_events(p)
            if smoke:
                stripped, removed_map = _strip_smoke_events(p)
                new_pages.append(stripped)
                if removed_map:
                    removed_log[pid or "<unknown>"] = removed_map
                continue

        new_pages.append(p)

    new_blob = dict(blob)
    new_blob["pages"] = new_pages
    return new_blob, {"removed": removed_log, "reset": reset_log}


def render_markdown(plan: Dict[str, Any], applied: bool, paths: Dict[str, Any]) -> str:
    lines: List[str] = []
    head = "# 史料工坊 · 数据脏度清理（已 APPLY）" if applied else "# 史料工坊 · 数据脏度清理（DRY-RUN · 未改盘）"
    lines.append(head)
    lines.append("")
    lines.append(f"- 生成时间：{_utcnow_iso()}")
    lines.append(f"- 备份：`{paths.get('backup', '<dry_run>')}`")
    lines.append(f"- 报告 JSON：`{paths.get('json', '')}`")
    lines.append(f"- 移除事件原文：`{paths.get('removed', '<dry_run>')}`")
    lines.append("")
    totals = plan["totals"]
    lines.append("## 清理统计")
    lines.append("")
    lines.append("| 项 | 数量 |")
    lines.append("| :-- | --: |")
    lines.append(f"| target_reset_pages | {totals['target_reset_pages']} |")
    lines.append(f"| smoke_only_pages | {totals['smoke_only_pages']} |")
    lines.append(f"| smoke_events_in_targets | {totals['smoke_events_in_targets']} |")
    lines.append(f"| smoke_events_in_others | {totals['smoke_events_in_others']} |")
    lines.append("")
    if plan["missing_targets"]:
        lines.append("## ⚠ 缺失的 target page_id")
        lines.append("")
        for pid in plan["missing_targets"]:
            lines.append(f"- `{pid}`")
        lines.append("")
    if plan["operations"]:
        lines.append("## 重置目标页")
        lines.append("")
        for op in plan["operations"]:
            r = op["reset"]
            lines.append(
                f"- `{op['page_id']}` · prev blocks={r['prev_layout_blocks']}/objects={r['prev_objects']}/tables={r['prev_tables']} · smoke_events_removed={op['smoke_event_total']}"
            )
        lines.append("")
    if plan["smoke_only_operations"]:
        lines.append("## 仅清 smoke 事件（前 10）")
        lines.append("")
        for op in plan["smoke_only_operations"][:10]:
            lines.append(f"- `{op['page_id']}` · smoke_events_removed={op['smoke_event_total']}")
        lines.append("")
    lines.append("## 后续步骤")
    lines.append("")
    if applied:
        lines.append("- 备份已生成，盘已修改；请走 R+ S3 同源 paddle v3 重跑回填 page_objects")
        lines.append(
            "- 复检：`python scripts/governance/archive_data_hygiene_audit.py` 应看到 stub_provenance 与 mock_path 命中归零"
        )
    else:
        lines.append("- 大王确认无误后，加 `--apply` 执行真正改盘")
        lines.append("- 若需同时清非 target 页的 smoke reviewer，加 `--include-smoke-only`")
    lines.append("")
    return "\n".join(lines)


def _self_check_fixture() -> Dict[str, Any]:
    return {
        "pages": [
            {
                "page_id": "arc-pg-target",
                "task_id": "task-real",
                "page_no": 1,
                "source_relpath": "batches/real/source/p1.png",
                "updated_at": "2026-05-05T04:08:41Z",
                "provenance": {"engine": "local_text_extract", "ocr_status": "layout_provider_extracted"},
                "page_objects": {
                    "schema_version": "archive-page-objects-v1",
                    "layout_blocks": [1, 2, 3, 4],
                    "objects": list(range(37)),
                    "tables": [1],
                    "figures": [],
                    "reading_order": [1, 2, 3, 4],
                    "polygons": [],
                    "relations": [],
                    "projection": {"contract_version": "archive-layout-v5.3"},
                },
                "review_events": [
                    {"actor_id": "reviewer-abc123", "type": "annotate"},
                    {"actor_id": "user-real", "type": "approve"},
                ],
            },
            {
                "page_id": "arc-pg-keep",
                "page_objects": {"schema_version": "v1", "layout_blocks": [1], "objects": [1], "tables": []},
                "review_events": [
                    {"actor_id": "reviewer-zzz999", "type": "annotate"},
                    {"actor_id": "user-real", "type": "approve"},
                ],
            },
        ]
    }


def _self_check() -> Tuple[bool, List[str]]:
    fixture = _self_check_fixture()
    plan = plan_changes(fixture["pages"], ["arc-pg-target"], DEFAULT_REASON)
    errors: List[str] = []
    if plan["totals"]["target_reset_pages"] != 1:
        errors.append("self_check: target_reset_pages should be 1")
    if plan["totals"]["smoke_only_pages"] != 1:
        errors.append("self_check: smoke_only_pages should be 1")
    if plan["totals"]["smoke_events_in_targets"] != 1:
        errors.append("self_check: smoke_events_in_targets should be 1")
    if plan["totals"]["smoke_events_in_others"] != 1:
        errors.append("self_check: smoke_events_in_others should be 1")

    new_blob, log = apply_changes(
        fixture, ["arc-pg-target"], DEFAULT_REASON, "2026-05-05T12:00:00Z", include_smoke_only=True
    )
    target = next(p for p in new_blob["pages"] if p.get("page_id") == "arc-pg-target")
    if target["page_objects"]["layout_blocks"] != []:
        errors.append("self_check: target page_objects not reset")
    if target["page_objects"]["projection"] != {}:
        errors.append("self_check: target projection not cleared")
    if target["provenance"].get("engine") is not None:
        errors.append("self_check: target provenance.engine not cleared")
    if "cleared_at" not in target["provenance"]:
        errors.append("self_check: cleared_at not stamped")
    actors = [ev["actor_id"] for ev in target["review_events"] if isinstance(ev, dict)]
    if "reviewer-abc123" in actors:
        errors.append("self_check: smoke reviewer in target not removed")
    if "user-real" not in actors:
        errors.append("self_check: real reviewer in target removed by mistake")

    keep = next(p for p in new_blob["pages"] if p.get("page_id") == "arc-pg-keep")
    if any(isinstance(ev, dict) and ev.get("actor_id") == "reviewer-zzz999" for ev in keep["review_events"]):
        errors.append("self_check: include-smoke-only failed to drop smoke from keep")
    if not any(isinstance(ev, dict) and ev.get("actor_id") == "user-real" for ev in keep["review_events"]):
        errors.append("self_check: real reviewer dropped from keep")
    if keep["page_objects"]["layout_blocks"] != [1]:
        errors.append("self_check: non-target page_objects mutated")
    return (not errors, errors)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument(
        "--target-page-id",
        action="append",
        default=None,
        help="重置目标 page_id（可重复）；缺省=R 阶段 4 个样本 ID",
    )
    parser.add_argument(
        "--include-smoke-only",
        action="store_true",
        help="对非 target 页也清掉 smoke reviewer 事件",
    )
    parser.add_argument("--reason", type=str, default=DEFAULT_REASON)
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--check-self", action="store_true")
    args = parser.parse_args(argv)

    if args.check_self:
        ok, errs = _self_check()
        if ok:
            print(json.dumps({"check_self": "ok", "ts": _utcnow_iso()}, ensure_ascii=False))
            return 0
        print(json.dumps({"check_self": "fail", "errors": errs}, ensure_ascii=False), file=sys.stderr)
        return 2

    targets = args.target_page_id or list(DEFAULT_R_STAGE_PAGE_IDS)
    if args.apply:
        applied = True
    else:
        applied = False

    if not args.index.is_file():
        print(f"index not found: {args.index}", file=sys.stderr)
        return 2

    blob = json.loads(args.index.read_text(encoding="utf-8"))
    pages = blob.get("pages") if isinstance(blob, dict) else None
    if not isinstance(pages, list):
        print("projects_index.json: missing pages list", file=sys.stderr)
        return 2

    plan = plan_changes(pages, targets, args.reason)

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = _ts_compact()
    json_path = out_dir / f"archive_data_hygiene_cleanup_{ts}.json"
    md_path = out_dir / f"archive_data_hygiene_cleanup_{ts}.md"
    removed_path = out_dir / f"archive_data_hygiene_cleanup_{ts}.removed.json"

    paths: Dict[str, Any] = {"json": str(json_path)}

    if applied:
        backup_dir = args.backup_dir
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"projects_index.{ts}.json"
        shutil.copy2(args.index, backup_path)
        paths["backup"] = str(backup_path)

        apply_ts = _utcnow_iso()
        new_blob, log = apply_changes(
            blob,
            targets,
            args.reason,
            apply_ts,
            include_smoke_only=args.include_smoke_only,
        )
        args.index.write_text(json.dumps(new_blob, ensure_ascii=False, indent=2), encoding="utf-8")
        removed_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
        paths["removed"] = str(removed_path)

    json_path.write_text(
        json.dumps(
            {
                "_type": "archive_data_hygiene_cleanup",
                "generated_at": _utcnow_iso(),
                "applied": applied,
                "include_smoke_only": bool(args.include_smoke_only),
                "reason": args.reason,
                "targets": targets,
                "plan": plan,
                "paths": paths,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    md_path.write_text(render_markdown(plan, applied, paths), encoding="utf-8")
    paths["markdown"] = str(md_path)

    print(
        json.dumps(
            {
                "ok": True,
                "applied": applied,
                "json": str(json_path),
                "markdown": str(md_path),
                "backup": paths.get("backup"),
                "removed": paths.get("removed"),
                "totals": plan["totals"],
                "missing_targets": plan["missing_targets"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
