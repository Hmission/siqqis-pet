#!/usr/bin/env python3
"""史料工坊 R+ 阶段 · 鲁迅本地原书新源导入（30 页 manifest 回填）

行为：
  1. 校验本地路径可读 + 列出可选 PDF
  2. POST /api/archive/projects 创建研究项目「鲁迅著译编年全集 R 阶段验证」
  3. POST /api/archive/batches/upload 上传一卷 PDF（默认 start_mode=later 不立即排 OCR）
  4. 等 ingest 完成 → 列出 batch 的 pages（按 page_no 排序）
  5. 取前 N 页（默认 30）写入 manifest `samples[]`，并把 manifest `local_sample_roots[].status`
     从 `pending_discovery` 改 `active_with_real_pages`
  6. 默认 `--dry-run`：只列 PDF 与 manifest 写入预览；`--apply` 才真上传与改盘

输出:
  reports/archive_data_hygiene_intake_<ts>.json
  reports/archive_data_hygiene_intake_<ts>.md
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests  # type: ignore

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASE = "http://127.0.0.1:8001"
DEFAULT_LOCAL_ROOT = Path(
    "C:/Users/<USER>/Desktop/鲁迅著译编年全集 含创作、翻译、书信 和日记/鲁迅著译编年全集 含创作、翻译、书信 和日记"
)
DEFAULT_MANIFEST = ROOT / "config" / "archive_murong_sample_manifest.json"
DEFAULT_OUT_DIR = ROOT / "reports"
DEFAULT_PROJECT_NAME = "鲁迅著译编年全集 R 阶段验证"
DEFAULT_BATCH_NAME = "鲁迅著译编年全集 第 1 卷 R 阶段验证"

PAGE_CLASS_HINTS = ["cover", "toc", "title_page", "body", "vertical_text", "image_text_mixed"]


def _utcnow_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts_compact() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def list_pdfs(root: Path) -> List[Path]:
    if not root.is_dir():
        return []
    return sorted([p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"])


def slice_pdf_first_n(src: Path, dst: Path, n: int) -> int:
    """用 pypdfium2 把 src PDF 前 n 页拷到 dst；返回真实页数。"""
    import pypdfium2 as pdfium

    src_doc = pdfium.PdfDocument(str(src))
    try:
        total = len(src_doc)
        take = max(1, min(n, total))
        new_doc = pdfium.PdfDocument.new()
        try:
            new_doc.import_pages(src_doc, list(range(take)))
            dst.parent.mkdir(parents=True, exist_ok=True)
            new_doc.save(str(dst))
        finally:
            new_doc.close()
        return take
    finally:
        src_doc.close()


def pick_volume(pdfs: List[Path], hint: str = "第1卷") -> Optional[Path]:
    """优先选择含 hint 的 PDF；找不到则返回第一个。"""
    if not pdfs:
        return None
    for p in pdfs:
        if hint in p.name:
            return p
    return pdfs[0]


def ensure_project(base: str, name: str) -> Dict[str, Any]:
    r = requests.get(f"{base}/api/archive/projects/", timeout=30)
    if r.status_code == 200:
        for proj in r.json().get("projects") or []:
            if str(proj.get("name") or "").strip() == name:
                return {"reused": True, **proj}
    create = requests.post(f"{base}/api/archive/projects", json={"name": name, "tags": ["rplus", "luxun"]}, timeout=30)
    create.raise_for_status()
    return {"reused": False, **(create.json().get("project") or {})}


def upload_pdf(
    base: str,
    pdf_path: Path,
    batch_name: str,
    project_id: str,
    start_mode: str,
    *,
    external_llm_opt_in: bool = False,
    archive_vlm_config_id: str = "",
) -> Dict[str, Any]:
    with pdf_path.open("rb") as f:
        files = {"files": (pdf_path.name, f, "application/pdf")}
        data: Dict[str, str] = {
            "batch_name": batch_name,
            "material_type": "printed_zh",
            "project_id": project_id,
            "start_mode": start_mode,
            "external_llm_opt_in": "true" if external_llm_opt_in else "false",
        }
        if archive_vlm_config_id:
            data["archive_vlm_config_id"] = archive_vlm_config_id
        r = requests.post(f"{base}/api/archive/batches/upload", data=data, files=files, timeout=300)
    if r.status_code >= 400:
        return {"http_code": r.status_code, "error": r.text[:1000]}
    return {"http_code": r.status_code, **r.json()}


def list_batch_pages(base: str, batch_id: str) -> List[Dict[str, Any]]:
    """从 desk_snapshot/projects_index 列出 batch 的 pages。"""
    idx_path = ROOT / "data" / "archive" / "workspace" / "projects_index.json"
    blob = json.loads(idx_path.read_text(encoding="utf-8"))
    documents = {str(d.get("document_id") or ""): d for d in (blob.get("documents") or []) if isinstance(d, dict)}
    target_doc_ids = [did for did, d in documents.items() if str(d.get("batch_id") or "") == batch_id]
    pages = [
        p
        for p in (blob.get("pages") or [])
        if isinstance(p, dict) and str(p.get("document_id") or "") in target_doc_ids
    ]
    pages.sort(key=lambda p: int(p.get("page_no") or 0))
    return pages


def page_class_for(idx: int, total: int) -> str:
    if idx == 0:
        return "cover"
    if idx in {1, 2}:
        return "title_page"
    if idx <= 5:
        return "toc"
    if idx <= max(6, total - 3):
        return "body"
    return "body"


def build_manifest_samples(
    pages: List[Dict[str, Any]],
    *,
    limit: int,
    project_id: str,
    batch_id: str,
    pdf_name: str,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, p in enumerate(pages[:limit]):
        page_no = int(p.get("page_no") or (idx + 1))
        page_id = str(p.get("page_id") or "")
        if not page_id:
            continue
        pc = page_class_for(idx, min(limit, len(pages)))
        out.append(
            {
                "sample_id": f"luxun-vol1-p{page_no:03d}",
                "page_class": pc,
                "page": {
                    "page_id": page_id,
                    "page_no": page_no,
                    "document_id": p.get("document_id"),
                    "batch_id": batch_id,
                    "project_id": project_id,
                    "source_relpath": p.get("source_relpath"),
                    "original_filename": pdf_name,
                    "material_class": "historical_book",
                },
            }
        )
    return out


def update_manifest(manifest_path: Path, samples: List[Dict[str, Any]], *, dry_run: bool) -> Dict[str, Any]:
    blob = json.loads(manifest_path.read_text(encoding="utf-8"))
    prev_count = len(blob.get("samples") or [])
    new_blob = dict(blob)
    new_blob["samples"] = samples
    new_blob["updated_at"] = _utcnow_iso()
    roots = list(new_blob.get("local_sample_roots") or [])
    for r in roots:
        if isinstance(r, dict) and r.get("id") == "luxun_chronological_complete_desktop":
            r["status"] = "active_with_real_pages"
            r["note"] = f"R+ 阶段已导入 {len(samples)} 页真实 page_id（{_utcnow_iso()}）"
    new_blob["local_sample_roots"] = roots
    if not dry_run:
        manifest_path.write_text(json.dumps(new_blob, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"prev_sample_count": prev_count, "new_sample_count": len(samples)}


def render_markdown(payload: Dict[str, Any]) -> str:
    lines: List[str] = []
    head = (
        "# 史料工坊 · 鲁迅本地原书新源导入（已 APPLY）"
        if payload["applied"]
        else "# 史料工坊 · 鲁迅本地原书新源导入（DRY-RUN）"
    )
    lines.append(head)
    lines.append("")
    lines.append(f"- 生成时间：{_utcnow_iso()}")
    lines.append(f"- 本地 root：`{payload['local_root']}`")
    lines.append(f"- 选中 PDF：`{payload.get('selected_pdf')}`")
    lines.append(f"- 项目名：`{payload['project_name']}`")
    if payload.get("project_id"):
        lines.append(f"- 项目 ID：`{payload['project_id']}` (reused={payload.get('project_reused')})")
    if payload.get("batch_id"):
        lines.append(f"- 批次 ID：`{payload['batch_id']}`")
    lines.append("")
    lines.append(f"- PDF 候选数量：{len(payload['pdfs_seen'])}")
    if payload.get("pages_found") is not None:
        lines.append(f"- ingest 后 batch pages 数：{payload['pages_found']}")
    if payload.get("manifest_update"):
        m = payload["manifest_update"]
        lines.append(f"- manifest sample_count：{m.get('prev_sample_count')} → {m.get('new_sample_count')}")
    lines.append("")
    samples = payload.get("samples") or []
    if samples:
        lines.append("## manifest.samples（前 10）")
        lines.append("")
        for s in samples[:10]:
            page = s.get("page") or {}
            lines.append(
                f"- `{s['sample_id']}` · page_id=`{page.get('page_id')}` · page_no={page.get('page_no')} · class={s.get('page_class')}"
            )
        lines.append("")
    if payload.get("applied"):
        lines.append("## 后续步骤")
        lines.append("")
        lines.append(
            "- `python scripts/testing/archive_murong_batch_acceptance.py --manifest config/archive_murong_sample_manifest.json --allow-pending`"
        )
        lines.append("- 大王在 UI 点 batch.start，让 daemon 跑 OCR；OCR 跑完后再做 S5 fresh capture")
    else:
        lines.append("## 后续步骤")
        lines.append("")
        lines.append("- 加 `--apply` 真上传与改盘；可加 `--start-mode now` 立刻排 OCR job")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=str, default=DEFAULT_BASE)
    parser.add_argument("--local-root", type=Path, default=DEFAULT_LOCAL_ROOT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--volume-hint", type=str, default="第1卷")
    parser.add_argument("--project-name", type=str, default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--batch-name", type=str, default=DEFAULT_BATCH_NAME)
    parser.add_argument("--pages", type=int, default=30)
    parser.add_argument("--start-mode", type=str, choices=["now", "later"], default="later")
    parser.add_argument(
        "--external-llm-opt-in", action="store_true", help="允许远端 VLM 调用（ADR-0042 必需显式 opt-in）"
    )
    parser.add_argument("--archive-vlm-config-id", type=str, default="")
    parser.add_argument(
        "--slice-first-n", type=int, default=0, help="先把 PDF 前 N 页切成新 PDF 再上传（避免远端被 506 页淹没）"
    )
    parser.add_argument("--slice-out-dir", type=Path, default=ROOT / "reports" / "rplus_pdf_slices")
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--ingest-wait-s", type=float, default=20.0)
    args = parser.parse_args(argv)

    pdfs = list_pdfs(args.local_root)
    selected = pick_volume(pdfs, hint=args.volume_hint)

    payload: Dict[str, Any] = {
        "_type": "archive_data_hygiene_intake",
        "generated_at": _utcnow_iso(),
        "applied": False,
        "local_root": str(args.local_root),
        "pdfs_seen": [str(p) for p in pdfs[:30]],
        "selected_pdf": str(selected) if selected else None,
        "project_name": args.project_name,
        "batch_name": args.batch_name,
        "start_mode": args.start_mode,
    }

    if not selected:
        print(
            json.dumps(
                {"ok": False, "error": "no_pdf_under_local_root", "local_root": str(args.local_root)},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2

    if args.apply:
        upload_target = selected
        if args.slice_first_n and args.slice_first_n > 0:
            sliced = args.slice_out_dir / f"luxun-vol1-first{args.slice_first_n}-{_ts_compact()}.pdf"
            took = slice_pdf_first_n(selected, sliced, args.slice_first_n)
            payload["slice"] = {"src": str(selected), "dst": str(sliced), "pages": took}
            upload_target = sliced

        proj = ensure_project(args.base, args.project_name)
        payload["project_id"] = proj.get("project_id")
        payload["project_reused"] = proj.get("reused")
        upload = upload_pdf(
            args.base,
            upload_target,
            args.batch_name,
            str(proj.get("project_id") or ""),
            args.start_mode,
            external_llm_opt_in=args.external_llm_opt_in,
            archive_vlm_config_id=args.archive_vlm_config_id,
        )
        payload["upload"] = upload
        if upload.get("http_code", 0) >= 400:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            ts = _ts_compact()
            (args.out_dir / f"archive_data_hygiene_intake_{ts}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                json.dumps(
                    {"ok": False, "stage": "upload", "code": upload["http_code"], "error": upload.get("error")},
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 3
        batch_id = str(upload.get("batch_id") or "")
        payload["batch_id"] = batch_id

        time.sleep(args.ingest_wait_s)
        pages = list_batch_pages(args.base, batch_id)
        payload["pages_found"] = len(pages)
        if len(pages) < args.pages:
            payload["pages_warning"] = f"batch 仅 {len(pages)} 页，少于目标 {args.pages}；后续 manifest 仅取已落库页数"
        samples = build_manifest_samples(
            pages,
            limit=args.pages,
            project_id=str(proj.get("project_id") or ""),
            batch_id=batch_id,
            pdf_name=selected.name,
        )
        payload["samples"] = samples
        payload["manifest_update"] = update_manifest(args.manifest, samples, dry_run=False)
        payload["applied"] = True

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = _ts_compact()
    json_path = out_dir / f"archive_data_hygiene_intake_{ts}.json"
    md_path = out_dir / f"archive_data_hygiene_intake_{ts}.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(payload), encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "applied": payload["applied"],
                "json": str(json_path),
                "markdown": str(md_path),
                "selected_pdf": payload["selected_pdf"],
                "pdfs_seen_count": len(pdfs),
                "batch_id": payload.get("batch_id"),
                "pages_found": payload.get("pages_found"),
                "samples_count": len(payload.get("samples") or []),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
