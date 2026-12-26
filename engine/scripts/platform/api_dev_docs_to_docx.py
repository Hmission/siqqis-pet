# -*- coding: utf-8 -*-
"""
将「开发者接入」相关 Markdown 转为 Word（.docx），复用 user_manual_to_docx 的转换内核。

运行（仓库根）:
  python scripts/platform/api_dev_docs_to_docx.py

输出目录: docs/api/docx/
依赖: pip install python-docx
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

# 动态加载同目录下 user_manual_to_docx 的 convert / set_styles
_HERE = Path(__file__).resolve().parent
_UM = _HERE / "user_manual_to_docx.py"
_spec = importlib.util.spec_from_file_location("user_manual_to_docx", _UM)
assert _spec and _spec.loader
_um = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_um)  # type: ignore[assignment]

_STRIP_ANCHOR = re.compile(
    r"<a\s+id=[\"'][^\"']+[\"']\s*>\s*</a>\s*",
    re.IGNORECASE,
)


def _preprocess(md: str) -> str:
    return _STRIP_ANCHOR.sub("", md)


def _add_simple_cover(doc: Document, title: str, subtitle: str = "") -> None:
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = t.add_run(title)
    run.bold = True
    run.font.size = Pt(22)
    if subtitle:
        s = doc.add_paragraph()
        s.alignment = WD_ALIGN_PARAGRAPH.CENTER
        s.add_run(subtitle).font.size = Pt(12)
    doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("OneTake VACE · 开发者集成文档")
    from datetime import date

    d = doc.add_paragraph()
    d.alignment = WD_ALIGN_PARAGRAPH.CENTER
    d.add_run(str(date.today()))
    doc.add_page_break()


# (相对 repo 根的 md 路径, 输出 docx 文件名)
_MANIFEST: list[tuple[str, str, str]] = [
    ("docs/api/DEVELOPER_INTEGRATION_GUIDE.md", "OneTake_Developer_Integration_Guide.docx", "开发者接入指南"),
    ("docs/api/AUTH_API_CONTRACT.md", "AUTH_API_Contract.docx", "认证 API 契约"),
    ("docs/api/API_EVENTS_ENDPOINTS.md", "API_Events_Endpoints.docx", "事件监控与 Webhook API"),
    ("docs/api/API_EXAMPLES.md", "API_Examples_Index.docx", "API 可复制示例（索引）"),
    ("docs/api/examples/curl.md", "API_Examples_curl.docx", "示例：cURL"),
    ("docs/api/examples/python.md", "API_Examples_Python.docx", "示例：Python"),
    ("docs/api/examples/javascript.md", "API_Examples_JavaScript.docx", "示例：JavaScript / Node"),
    ("docs/api/contracts/README.md", "API_Contracts_README.docx", "静态契约产物说明"),
    ("docs/api/API_INDEX.md", "API_Index.docx", "API 文档索引（总表）"),
]


def run_one(
    root: Path,
    rel_md: str,
    out_name: str,
    cover_title: str,
) -> Path:
    src = root / rel_md
    if not src.is_file():
        raise FileNotFoundError(src)
    md = _preprocess(src.read_text(encoding="utf-8"))
    doc = Document()
    _um.set_styles(doc)  # type: ignore[attr-defined]
    _add_simple_cover(doc, cover_title, rel_md)
    _um.convert(md, doc)  # type: ignore[attr-defined]
    out_dir = root / "docs" / "api" / "docx"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / out_name
    doc.save(out)
    print(f"ok  {out.relative_to(root)}  ({out.stat().st_size} bytes)")
    return out


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    for rel, name, title in _MANIFEST:
        run_one(root, rel, name, title)
    print("done. 输出目录: docs/api/docx/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
