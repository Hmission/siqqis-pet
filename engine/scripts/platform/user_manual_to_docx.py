# -*- coding: utf-8 -*-
"""
将 OneTake 平台用户手册 Markdown 转为 Word 文档。

- 通用 md → docx 转换器，覆盖手册需要的元素：
  - ATX 标题 (#, ##, ###, ####)
  - 段落（含粗体 **…**、行内代码 `…`）
  - 无序列表（-, *）与有序列表（1.）
  - GFM 管道表格（|a|b|，含 `|:-:|` 等对齐分隔行）
  - 代码块（``` … ```）
  - 水平分割线（---）与 HTML 注释（忽略）
  - 引用块（>）
  - YAML frontmatter（跳过）

输入：docs/platform/SIQQIS_PLATFORM_USER_MANUAL.md
输出：docs/platform/OneTake_Platform_User_Manual.docx

运行：python scripts/platform/user_manual_to_docx.py
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^```.*$")
HR_RE = re.compile(r"^---+\s*$")
UL_RE = re.compile(r"^(\s*)[-*]\s+(.*)$")
OL_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
# 宽松版：兼容 GFM 对齐行，如 |---|:-:|:-:|:-:|（每格至少 1 个 `-`，两端可有 `:`）
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")


def is_md_table_separator_line(line: str) -> bool:
    """识别 Markdown 管道表分隔行（含 :--- / ---: / :-: / :---: 等）。"""
    s = line.strip()
    if not s.startswith("|") or s.count("|") < 2:
        return False
    parts = [p.strip() for p in s.split("|")]
    inner = [p for p in parts if p != ""]
    if len(inner) < 2:
        return False
    # 每格仅由可选冒号与至少一段连续减号组成（禁止出现字母等正文）
    cell_re = re.compile(r"^:?-+:?$")
    return all(cell_re.match(p) for p in inner)


HTML_COMMENT_BLOCK_RE = re.compile(r"<!--.*?-->", re.DOTALL)
QUOTE_RE = re.compile(r"^>\s?(.*)$")


def set_cell_border(cell):
    """给单元格加细边框。"""
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        b = OxmlElement(f"w:{edge}")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:color"), "808080")
        tc_borders.append(b)
    tc_pr.append(tc_borders)


def set_styles(doc: Document) -> None:
    """设置中文友好的正文与标题样式。"""
    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal.font.size = Pt(11)
    # 兼容 Word 中英文双设
    r_pr = normal.element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    r_fonts.set(qn("w:eastAsia"), "宋体")
    r_fonts.set(qn("w:ascii"), "Times New Roman")
    r_fonts.set(qn("w:hAnsi"), "Times New Roman")

    normal.paragraph_format.line_spacing = 1.25
    normal.paragraph_format.space_after = Pt(4)

    heading_fonts = {
        "Heading 1": ("黑体", Pt(20)),
        "Heading 2": ("黑体", Pt(16)),
        "Heading 3": ("黑体", Pt(14)),
        "Heading 4": ("黑体", Pt(12)),
    }
    for name, (font_name, size) in heading_fonts.items():
        if name in doc.styles:
            style = doc.styles[name]
            style.font.name = font_name
            style.font.size = size
            style.font.bold = True
            style.font.color.rgb = RGBColor(0x1F, 0x1F, 0x1F)
            r_pr = style.element.get_or_add_rPr()
            r_fonts = r_pr.find(qn("w:rFonts"))
            if r_fonts is None:
                r_fonts = OxmlElement("w:rFonts")
                r_pr.append(r_fonts)
            r_fonts.set(qn("w:eastAsia"), font_name)


INLINE_CODE_RE = re.compile(r"`([^`]+)`")
BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")


def add_rich_runs(paragraph, text: str) -> None:
    """简单实现 **粗体** 与 `行内代码` 渲染。其他标记按纯文本输出。"""
    tokens: list[tuple[str, str]] = []
    idx = 0
    pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
    for m in pattern.finditer(text):
        if m.start() > idx:
            tokens.append(("text", text[idx : m.start()]))
        token = m.group(0)
        if token.startswith("**") and token.endswith("**"):
            tokens.append(("bold", token[2:-2]))
        elif token.startswith("`") and token.endswith("`"):
            tokens.append(("code", token[1:-1]))
        idx = m.end()
    if idx < len(text):
        tokens.append(("text", text[idx:]))

    if not tokens:
        paragraph.add_run(text)
        return

    for kind, value in tokens:
        run = paragraph.add_run(value)
        if kind == "bold":
            run.bold = True
        elif kind == "code":
            run.font.name = "Consolas"
            r_pr = run._element.get_or_add_rPr()
            r_fonts = r_pr.find(qn("w:rFonts"))
            if r_fonts is None:
                r_fonts = OxmlElement("w:rFonts")
                r_pr.append(r_fonts)
            r_fonts.set(qn("w:ascii"), "Consolas")
            r_fonts.set(qn("w:hAnsi"), "Consolas")
            r_fonts.set(qn("w:eastAsia"), "Consolas")
            run.font.size = Pt(10)


def add_paragraph(doc: Document, text: str, *, indent: bool = True) -> None:
    if not text.strip():
        return
    p = doc.add_paragraph()
    if indent:
        p.paragraph_format.first_line_indent = Pt(22)
    add_rich_runs(p, text.strip())


def add_list_item(doc: Document, text: str, *, ordered: bool, level: int) -> None:
    style = "List Number" if ordered else "List Bullet"
    if style not in doc.styles:
        style = None
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    # 软退而求其次：统一用项目符号前缀，防止 Word 列表样式缺失时完全不可见
    if style is None:
        prefix = "• " if not ordered else ""
        p.add_run(prefix)
    p.paragraph_format.left_indent = Cm(0.74 + 0.5 * level)
    add_rich_runs(p, text)


def add_code_block(doc: Document, lines: list[str]) -> None:
    for line in lines:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.6)
        run = p.add_run(line if line else " ")
        run.font.name = "Consolas"
        r_pr = run._element.get_or_add_rPr()
        r_fonts = r_pr.find(qn("w:rFonts"))
        if r_fonts is None:
            r_fonts = OxmlElement("w:rFonts")
            r_pr.append(r_fonts)
        r_fonts.set(qn("w:ascii"), "Consolas")
        r_fonts.set(qn("w:hAnsi"), "Consolas")
        r_fonts.set(qn("w:eastAsia"), "Consolas")
        run.font.size = Pt(10)


def split_row(line: str) -> list[str]:
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    return [c.strip() for c in inner.split("|")]


def add_table(doc: Document, rows: list[list[str]]) -> None:
    if not rows:
        return
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=cols)
    table.style = "Table Grid" if "Table Grid" in [s.name for s in doc.styles] else None
    for ri, row in enumerate(rows):
        for ci in range(cols):
            cell = table.rows[ri].cells[ci]
            text = row[ci] if ci < len(row) else ""
            cell.text = ""
            p = cell.paragraphs[0]
            add_rich_runs(p, text)
            if ri == 0:
                for run in p.runs:
                    run.bold = True
            set_cell_border(cell)
    doc.add_paragraph()


def strip_frontmatter(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + 5 :]
    return text


def convert(md_text: str, doc: Document) -> None:
    md_text = strip_frontmatter(md_text)
    md_text = HTML_COMMENT_BLOCK_RE.sub("", md_text)

    lines = md_text.splitlines()
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if FENCE_RE.match(line):
            block: list[str] = []
            i += 1
            while i < n and not FENCE_RE.match(lines[i]):
                block.append(lines[i])
                i += 1
            i += 1
            add_code_block(doc, block)
            continue

        m_head = HEADING_RE.match(line)
        if m_head:
            level = len(m_head.group(1))
            title = m_head.group(2).strip()
            doc.add_heading(title, level=min(level, 4))
            i += 1
            continue

        if HR_RE.match(line):
            doc.add_paragraph()
            i += 1
            continue

        if TABLE_ROW_RE.match(line) and i + 1 < n and is_md_table_separator_line(lines[i + 1]):
            header = split_row(line)
            i += 2  # skip separator
            body_rows: list[list[str]] = []
            while i < n and TABLE_ROW_RE.match(lines[i]):
                body_rows.append(split_row(lines[i]))
                i += 1
            add_table(doc, [header] + body_rows)
            continue

        m_ul = UL_RE.match(line)
        m_ol = OL_RE.match(line)
        if m_ul or m_ol:
            while i < n:
                l = lines[i]
                m_ul = UL_RE.match(l)
                m_ol = OL_RE.match(l)
                if m_ul:
                    indent = len(m_ul.group(1)) // 2
                    add_list_item(doc, m_ul.group(2), ordered=False, level=indent)
                elif m_ol:
                    indent = len(m_ol.group(1)) // 2
                    add_list_item(doc, m_ol.group(3), ordered=True, level=indent)
                elif l.strip() == "":
                    i += 1
                    break
                else:
                    break
                i += 1
            continue

        m_q = QUOTE_RE.match(stripped)
        if m_q:
            quote_lines: list[str] = []
            while i < n:
                mq = QUOTE_RE.match(lines[i].strip())
                if mq:
                    quote_lines.append(mq.group(1))
                    i += 1
                elif lines[i].strip() == "":
                    i += 1
                    break
                else:
                    break
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            add_rich_runs(p, " ".join(quote_lines).strip())
            continue

        # 普通段落：收集连续行
        para_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or HEADING_RE.match(lines[i])
                or FENCE_RE.match(lines[i])
                or HR_RE.match(lines[i])
                or UL_RE.match(lines[i])
                or OL_RE.match(lines[i])
                or TABLE_ROW_RE.match(lines[i])
                or QUOTE_RE.match(nxt)
            ):
                break
            para_lines.append(nxt)
            i += 1
        add_paragraph(doc, " ".join(para_lines))


def add_cover(doc: Document) -> None:
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = t.add_run("OneTake 平台用户手册")
    run.bold = True
    run.font.size = Pt(28)

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sub.add_run("面向采购决策、机构管理员、合规审计与集成开发者")
    sr.font.size = Pt(14)

    sub2 = doc.add_paragraph()
    sub2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr2 = sub2.add_run("OneTake AI 原生内容中台 · Enterprise / Private Beta")
    sr2.font.size = Pt(12)

    doc.add_paragraph()
    meta = [
        ("手册版本", "1.4"),
        ("发布日期", "2026-04-23"),
        ("适用环境", "客户私有云 / 专属云 · 浏览器端 Chrome 120+ / Edge 120+ / Safari 17+"),
        ("撰写依据", "产品定位白皮书 v5.1 · 中台技术白皮书 v1.0 · SIQQIS_CORE 企业发行基线 v2.0（随部署发行说明）"),
    ]
    for k, v in meta:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r1 = p.add_run(f"{k}：")
        r1.bold = True
        p.add_run(v)

    doc.add_page_break()


def run(src: Path, dst: Path) -> None:
    md_text = src.read_text(encoding="utf-8")
    doc = Document()
    set_styles(doc)
    add_cover(doc)
    convert(md_text, doc)
    dst.parent.mkdir(parents=True, exist_ok=True)
    doc.save(dst)
    print(f"已生成：{dst}（{dst.stat().st_size} bytes）")


if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parents[2]
    src = repo_root / "docs" / "platform" / "SIQQIS_PLATFORM_USER_MANUAL.md"
    dst = repo_root / "docs" / "platform" / "OneTake_Platform_User_Manual.docx"
    run(src, dst)
