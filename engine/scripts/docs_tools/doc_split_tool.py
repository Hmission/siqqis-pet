"""
文档拆分工具 — doc_split_tool.py
将超长 .md 文档按 H2 (##) 标题拆分为独立子文档，并更新索引。
遵循治理规范：独立主题各自成文，通过索引分组。

用法：
  python scripts/docs_tools/doc_split_tool.py --scan                     # 扫描超长文档，列出候选
  python scripts/docs_tools/doc_split_tool.py --scan --threshold 500     # 自定义阈值（默认300行）
  python scripts/docs_tools/doc_split_tool.py --file docs/platform/FOO.md  # 预览拆分方案（不写文件）
  python scripts/docs_tools/doc_split_tool.py --file docs/platform/FOO.md --apply  # 实际拆分
"""

import argparse
import io
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

# Windows GBK 兼容
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = PROJECT_ROOT / "docs"
BACKUP_DIR = PROJECT_ROOT / "backups" / f"pre-split-{datetime.now().strftime('%Y%m%d')}"
DEFAULT_THRESHOLD = 300

SKIP_DIRS = {".worktrees", "backups", "__pycache__", ".git", "node_modules"}
FRONTMATTER_PATTERN = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)
H2_PATTERN = re.compile(r"^## (.+)", re.MULTILINE)

DFORMAT_MARKER = (
    "<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->"
)


def scan_oversized(threshold: int = DEFAULT_THRESHOLD) -> list[dict]:
    """扫描 docs/ 下超过阈值行数的 .md 文件。"""
    results = []
    for md in sorted(DOCS_DIR.rglob("*.md")):
        if any(p in SKIP_DIRS for p in md.relative_to(PROJECT_ROOT).parts):
            continue
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            if len(lines) > threshold:
                h2_count = len(H2_PATTERN.findall(text))
                results.append(
                    {
                        "path": md,
                        "rel": str(md.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                        "lines": len(lines),
                        "h2_sections": h2_count,
                        "splittable": h2_count >= 2,
                    }
                )
        except Exception:
            continue
    return sorted(results, key=lambda x: -x["lines"])


def parse_sections(filepath: Path) -> dict:
    """解析文档的 frontmatter 和 H2 章节。"""
    text = filepath.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    # 提取 frontmatter
    frontmatter = ""
    body_start = 0
    fm_match = FRONTMATTER_PATTERN.match(text)
    if fm_match:
        frontmatter = fm_match.group(0)
        body_start = text[: fm_match.end()].count("\n") + 1

    # D-FORMAT 标记检测
    has_dformat = "D-FORMAT:v1" in text[:500]

    # H1 标题
    h1_title = ""
    for line in lines[body_start : body_start + 5]:
        if line.startswith("# ") and not line.startswith("## "):
            h1_title = line[2:].strip()
            break

    # 按 H2 拆分
    sections = []
    current_section = {"title": "_header", "lines": []}

    for i, line in enumerate(lines[body_start:], start=body_start):
        h2_match = re.match(r"^## (.+)", line)
        if h2_match:
            if current_section["lines"] or current_section["title"] != "_header":
                sections.append(current_section)
            current_section = {"title": h2_match.group(1).strip(), "lines": [line]}
        else:
            current_section["lines"].append(line)

    if current_section["lines"] or current_section["title"] != "_header":
        sections.append(current_section)

    return {
        "frontmatter": frontmatter,
        "has_dformat": has_dformat,
        "h1_title": h1_title,
        "sections": sections,
        "total_lines": len(lines),
    }


def _make_filename(base_name: str, section_title: str) -> str:
    """从章节标题生成文件名。"""
    # 去除特殊字符，转为大写下划线格式
    clean = re.sub(r"[^\w\s\u4e00-\u9fff]", "", section_title)
    # 如果是中文标题，保留中文
    if re.search(r"[\u4e00-\u9fff]", clean):
        slug = clean.strip().replace(" ", "_")
    else:
        slug = re.sub(r"\s+", "_", clean.strip()).upper()

    if not slug:
        slug = "SECTION"

    return f"{base_name}_{slug}.md"


def _extract_frontmatter_field(frontmatter: str, field: str) -> str:
    """从 frontmatter 提取字段值。"""
    match = re.search(rf'^{field}:\s*["\']?(.+?)["\']?\s*$', frontmatter, re.MULTILINE)
    return match.group(1) if match else ""


def preview_split(filepath: Path) -> dict:
    """预览拆分方案，不写文件。"""
    parsed = parse_sections(filepath)
    rel = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
    base_name = filepath.stem

    # _header 部分（frontmatter + H1 + 开头文本）保留在原文件作为索引文件
    header_section = None
    content_sections = []

    for sec in parsed["sections"]:
        if sec["title"] == "_header":
            header_section = sec
        else:
            content_sections.append(sec)

    if len(content_sections) < 2:
        return {"splittable": False, "reason": "H2章节不足2个", "file": rel}

    plan = {
        "splittable": True,
        "source": rel,
        "total_lines": parsed["total_lines"],
        "output_dir": str(filepath.parent.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "index_file": rel,  # 原文件变成索引文件
        "sub_files": [],
    }

    for sec in content_sections:
        fname = _make_filename(base_name, sec["title"])
        plan["sub_files"].append(
            {
                "filename": fname,
                "section_title": sec["title"],
                "lines": len(sec["lines"]),
            }
        )

    return plan


def execute_split(filepath: Path) -> dict:
    """执行拆分：原文件 → 索引文件 + N 个子文档。"""
    parsed = parse_sections(filepath)
    rel = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
    base_name = filepath.stem
    parent_dir = filepath.parent

    # 备份原文件
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup_rel = filepath.relative_to(PROJECT_ROOT)
    backup_path = BACKUP_DIR / backup_rel
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(filepath, backup_path)

    # 提取 frontmatter 字段
    doc_id = _extract_frontmatter_field(parsed["frontmatter"], "doc_id") or base_name
    module = _extract_frontmatter_field(parsed["frontmatter"], "module") or "unknown"

    # 分离 header 和 content sections
    header_lines = []
    content_sections = []
    for sec in parsed["sections"]:
        if sec["title"] == "_header":
            header_lines = sec["lines"]
        else:
            content_sections.append(sec)

    if len(content_sections) < 2:
        return {"ok": False, "reason": "H2章节不足2个"}

    created_files = []
    sub_doc_refs = []

    # 创建子文档
    for sec in content_sections:
        fname = _make_filename(base_name, sec["title"])
        sub_path = parent_dir / fname
        sub_doc_id = f"{doc_id}_{fname.replace('.md', '')}"

        # 子文档 frontmatter
        today = datetime.now().strftime("%Y-%m-%d")
        sub_fm = f"""---
doc_id: {sub_doc_id}
module: {module}
type: planning
status: active
version: "1.0"
created: "{today}"
updated: "{today}"
split_from: {doc_id}
relates: [{doc_id}]
---"""

        sub_content = sub_fm + "\n\n" + DFORMAT_MARKER + "\n\n"
        sub_content += f"# {parsed['h1_title']} — {sec['title']}\n\n"
        sub_content += "\n".join(sec["lines"]) + "\n"

        sub_path.write_text(sub_content, encoding="utf-8")
        created_files.append(str(sub_path.relative_to(PROJECT_ROOT)).replace("\\", "/"))
        sub_doc_refs.append(f"- [{sec['title']}](./{fname})")

    # 重写原文件为索引文件
    index_content = parsed["frontmatter"] + "\n\n" if parsed["frontmatter"] else ""
    index_content += DFORMAT_MARKER + "\n\n"
    index_content += f"# {parsed['h1_title']}（索引）\n\n"
    index_content += "> 本文档已拆分为以下子文档：\n\n"

    for ref in sub_doc_refs:
        index_content += ref + "\n"

    # 保留 header 部分的非空内容
    header_text = "\n".join(header_lines).strip()
    if header_text:
        index_content += "\n---\n\n" + header_text + "\n"

    filepath.write_text(index_content, encoding="utf-8")

    return {
        "ok": True,
        "source": rel,
        "backup": str(backup_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "index_file": rel,
        "created": created_files,
        "count": len(created_files),
    }


def main():
    parser = argparse.ArgumentParser(description="文档拆分工具")
    parser.add_argument("--scan", action="store_true", help="扫描超长文档候选")
    parser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD, help="行数阈值（默认300）")
    parser.add_argument("--file", type=str, help="指定文件预览/拆分")
    parser.add_argument("--apply", action="store_true", help="实际执行拆分（默认预览）")
    args = parser.parse_args()

    if args.scan:
        results = scan_oversized(args.threshold)
        print(f"\n超过 {args.threshold} 行的文档（共 {len(results)} 个）:\n")
        print(f"{'文件路径':<70} {'行数':>6} {'H2节':>5} {'可拆':>4}")
        print("-" * 90)
        for r in results:
            splittable = "Y" if r["splittable"] else "N"
            print(f"{r['rel']:<70} {r['lines']:>6} {r['h2_sections']:>5} {splittable:>4}")
        print(f"\n可拆分: {sum(1 for r in results if r['splittable'])}/{len(results)}")
        return

    if args.file:
        filepath = PROJECT_ROOT / args.file
        if not filepath.exists():
            print(f"[ERROR] 文件不存在: {args.file}")
            return

        if args.apply:
            result = execute_split(filepath)
            if result["ok"]:
                print(f"\n[拆分完成]")
                print(f"  原文件 → 索引: {result['index_file']}")
                print(f"  备份: {result['backup']}")
                print(f"  创建 {result['count']} 个子文档:")
                for f in result["created"]:
                    print(f"    {f}")
                print(f"\n[提醒] 请运行 build_all_indexes.py 更新索引")
            else:
                print(f"[跳过] {result['reason']}")
        else:
            plan = preview_split(filepath)
            if plan["splittable"]:
                print(f"\n[预览] 拆分方案:")
                print(f"  源文件: {plan['source']} ({plan['total_lines']}行)")
                print(f"  输出目录: {plan['output_dir']}/")
                print(f"  原文件 → 索引文件")
                print(f"  子文档:")
                for sub in plan["sub_files"]:
                    print(f"    {sub['filename']} ({sub['lines']}行) — {sub['section_title']}")
                print(f"\n  加 --apply 执行拆分")
            else:
                print(f"[不可拆分] {plan['reason']}: {plan['file']}")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
