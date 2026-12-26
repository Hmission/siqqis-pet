"""Render docs/operations/TUANJIE_SECONDARY_DEV_PLATFORM_USER_MANUAL.md to Word (.docx).

Shares rendering logic pattern with render_poetry_museum_vr_manual_docx.py:
# / ## / ### headings, lists, pipe tables, fenced ``` blocks → monospace.
"""

from __future__ import annotations

from pathlib import Path
import re

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]
SOURCE_MD = ROOT / "docs" / "operations" / "TUANJIE_SECONDARY_DEV_PLATFORM_USER_MANUAL.md"
OUTPUT_DOCX = ROOT / "out" / "二次开发平台操作手册_团结引擎_V1.1.docx"


def set_default_style(doc: Document) -> None:
    style = doc.styles["Normal"]
    style.font.name = "宋体"
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    style.font.size = Pt(10.5)


def add_paragraph(doc: Document, text: str) -> None:
    stripped = text.strip()
    if not stripped:
        return

    if stripped.startswith("- [ ] "):
        para = doc.add_paragraph(stripped[6:].strip(), style="List Bullet")
    elif stripped.startswith("- "):
        para = doc.add_paragraph(stripped[2:].strip(), style="List Bullet")
    elif re.match(r"^\d+\.\s+", stripped):
        para = doc.add_paragraph(stripped, style="List Number")
    else:
        para = doc.add_paragraph(stripped)
        if len(stripped) > 25:
            para.paragraph_format.first_line_indent = Pt(21)
    para.paragraph_format.space_after = Pt(6)


def _add_code_block(doc: Document, lines: list[str]) -> None:
    for raw in lines:
        line = raw.rstrip("\n\r")
        para = doc.add_paragraph()
        run = para.add_run(line)
        run.font.name = "Consolas"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "Consolas")
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x20, 0x20, 0x20)
        para.paragraph_format.left_indent = Pt(12)
        para.paragraph_format.space_after = Pt(2)
        para.paragraph_format.first_line_indent = Pt(0)
    doc.add_paragraph("")


def _is_table_delimiter_row(line: str) -> bool:
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|")):
        return False
    core = stripped.strip("|").replace(" ", "")
    return bool(core) and all(ch == "-" or ch == ":" or ch == "|" for ch in core)


def _is_table_row(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and stripped.endswith("|")


def _parse_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _add_markdown_table(doc: Document, rows: list[str]) -> None:
    if len(rows) < 2:
        return
    header = _parse_table_row(rows[0])
    data_rows = [_parse_table_row(row) for row in rows[2:]]
    col_count = len(header)
    table = doc.add_table(rows=1, cols=col_count)
    table.style = "Light Grid Accent 1"
    for idx, text in enumerate(header):
        table.rows[0].cells[idx].text = text
    for data in data_rows:
        row_cells = table.add_row().cells
        for idx in range(col_count):
            row_cells[idx].text = data[idx] if idx < len(data) else ""
    doc.add_paragraph("")


def render_markdown_to_docx(source: Path, output: Path) -> dict[str, int]:
    lines = source.read_text(encoding="utf-8").splitlines()
    doc = Document()
    set_default_style(doc)

    idx = 0
    while idx < len(lines):
        raw = lines[idx]
        line = raw.rstrip()
        if not line.strip():
            idx += 1
            continue

        if line.strip().startswith("```"):
            idx += 1
            block: list[str] = []
            while idx < len(lines):
                cur = lines[idx]
                if cur.strip() == "```":
                    idx += 1
                    break
                block.append(cur.rstrip("\n\r"))
                idx += 1
            _add_code_block(doc, block)
            continue

        if _is_table_row(line):
            table_lines: list[str] = []
            while idx < len(lines) and _is_table_row(lines[idx].rstrip()):
                table_lines.append(lines[idx].rstrip())
                idx += 1
            if len(table_lines) >= 2 and _is_table_delimiter_row(table_lines[1]):
                _add_markdown_table(doc, table_lines)
                continue
            for pending_line in table_lines:
                add_paragraph(doc, pending_line)
            continue

        if line.startswith("# "):
            doc.add_heading(line[2:].strip(), level=0)
            idx += 1
            continue
        if line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=1)
            idx += 1
            continue
        if line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=2)
            idx += 1
            continue
        add_paragraph(doc, line)
        idx += 1

    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output)

    check = Document(output)
    heading_count = sum(1 for p in check.paragraphs if p.style.name.startswith("Heading"))
    paragraph_count = len([p for p in check.paragraphs if p.text.strip()])
    table_count = len(check.tables)
    char_count = sum(len(p.text) for p in check.paragraphs)
    return {
        "heading_count": heading_count,
        "paragraph_count": paragraph_count,
        "table_count": table_count,
        "char_count": char_count,
    }


def main() -> None:
    stats = render_markdown_to_docx(SOURCE_MD, OUTPUT_DOCX)
    print(f"docx_output={OUTPUT_DOCX}")
    print(
        "stats "
        f"headings={stats['heading_count']} "
        f"paragraphs={stats['paragraph_count']} "
        f"tables={stats['table_count']} "
        f"chars={stats['char_count']}"
    )


if __name__ == "__main__":
    main()
