"""零依赖最小 PDF 生成器（纯 ASCII 文本页，CR-MEIYU-20 · 家长成长档案用）。

设计约束
--------
- **不引入** reportlab / fpdf 等外部依赖
- 输出严格 PDF 1.4，一页或多页文本
- 仅支持 Helvetica 字体 → 仅支持 ASCII 字符（包含数字、字母、空格、常用符号）
  中文文本应在上层转换为"学段 label + 数值 + 日期"等 ASCII 表达，避免乱码

使用
----
>>> from utils.simple_pdf import build_text_pdf
>>> blob = build_text_pdf("Growth Profile", [
...     ("Overview", ["Records: 5", "Rubric avg: 72"]),
...     ("Dimensions", ["Composition: 70", "Aesthetic: 68"]),
... ])
>>> assert blob.startswith(b"%PDF-1.4")
"""

from __future__ import annotations

import re
from typing import Iterable, List, Sequence, Tuple

_PDF_ASCII_RE = re.compile(r"[^\x20-\x7e]+")


def _pdf_escape(s: str) -> str:
    r"""转义 PDF 字符串字面量（`(`、`)`、`\` 需转义）。非 ASCII 字符替换为 `?`。"""
    s = _PDF_ASCII_RE.sub("?", s or "")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_content_stream(
    title: str,
    sections: Sequence[Tuple[str, Sequence[str]]],
    *,
    page_width: int = 612,
    page_height: int = 792,
    margin: int = 50,
) -> bytes:
    """组装 PDF 页面内容流（文本绘制指令）。

    布局：title 18pt，section heading 14pt，body line 11pt，行距 16pt。
    """
    lines: List[str] = []
    y = page_height - margin - 20
    lines.append(f"BT /F1 18 Tf {margin} {y} Td ({_pdf_escape(title)}) Tj ET")
    y -= 28

    for heading, body in sections:
        if y < margin + 60:
            break  # 单页 MVP，超页面高度截断
        lines.append(f"BT /F1 14 Tf {margin} {y} Td ({_pdf_escape(heading)}) Tj ET")
        y -= 20
        for b in body:
            if y < margin + 20:
                break
            lines.append(f"BT /F1 11 Tf {margin + 10} {y} Td ({_pdf_escape(b)}) Tj ET")
            y -= 16
        y -= 6
    return "\n".join(lines).encode("ascii")


def build_text_pdf(
    title: str,
    sections: Sequence[Tuple[str, Sequence[str]]],
) -> bytes:
    """输出一份单页 PDF 1.4 字节串，含标题 + 若干 (heading, body_lines) 段落。"""
    content_stream = _build_content_stream(title, sections)
    length = len(content_stream)

    parts: List[bytes] = []
    offsets: List[int] = []

    def emit(obj: bytes) -> None:
        offsets.append(sum(len(p) for p in parts))
        parts.append(obj)

    parts.append(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")

    emit(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    emit(b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n")
    emit(
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
    )
    emit(
        f"4 0 obj\n<< /Length {length} >>\nstream\n".encode("ascii")
        + content_stream
        + b"\nendstream\nendobj\n"
    )
    emit(b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    xref_offset = sum(len(p) for p in parts)
    xref = ["xref", "0 6", "0000000000 65535 f "]
    for off in offsets:
        xref.append(f"{off:010d} 00000 n ")
    parts.append(("\n".join(xref) + "\n").encode("ascii"))
    parts.append(
        f"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return b"".join(parts)
