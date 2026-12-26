# -*- coding: utf-8 -*-
"""
可选后续1：为 docs/<module>/*.md 添加 机制引用 与 标题下摘要（若缺失）。
- 机制引用：在 frontmatter 第二个 --- 与 # 标题 之间插入 <!-- 文档管理：... -->
- 标题下摘要：紧接 # 标题 之下插入 **状态**：x | **版本**：x | **更新**：x（若该区域尚无 **状态**： 或 **版本**：）
"""

from pathlib import Path
import re

DOCS = Path(__file__).resolve().parent.parent / "docs"

MECHANISM = "<!-- 文档管理：机制见 docs/DOC_MANAGEMENT.md；Cursor 用法见 docs/CURSOR_DOC_USAGE.md。更新时：0) 新文档必须置于 docs/<module>/，禁止 docs 根；1) 更新 frontmatter 的 updated/version；2) 同步 type/status/relates 与文末「关联文档」（链接用相对路径）；3) 若取代/被取代则填 supersedes/superseded_by；4) 若影响实施顺序则改 docs/platform/IMPLEMENTATION_ORDER.md；5) 在 docs/INDEX.md 及 docs/<module>/README.md 中登记或更新本文档对应行。-->"


def get_fm(body: str, key: str) -> str:
    m = re.search(r"^\s*" + re.escape(key) + r"\s*:\s*(.+)$", body, re.MULTILINE)
    return m.group(1).strip().strip("\"'") if m else ""


def main():
    for f in DOCS.rglob("*.md"):
        if f.name == "README.md" or f.parent == DOCS:
            continue
        try:
            raw = f.read_text(encoding="utf-8")
        except Exception:
            continue
        if not raw.lstrip().startswith("---"):
            continue
        # 取 frontmatter 段（第一个 --- 到第二个 ---）
        fm_match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", raw, re.DOTALL)
        if not fm_match:
            continue
        fm, rest = fm_match.group(1), raw[fm_match.end() :]
        if "<!-- 文档管理：机制见" in raw:
            pass  # 已有机制，只处理摘要
        else:
            # 在 --- 与 # 标题 之间插入机制（rest 以 \n 或 \n\n 后接 #）
            m = re.match(r"^(\r?\n)+(\s*)(# [^\r\n]+)", rest)
            if m:
                rest = rest[: m.end(2)] + "\n" + MECHANISM + "\n\n" + rest[m.end(2) :]
        # 标题下摘要：找第一个 # 标题（非 ##）
        h1 = re.search(r"^# [^#\r\n][^\r\n]*", rest, re.MULTILINE)
        if h1:
            after = rest[h1.end() : h1.end() + 450]
            if "**状态**" not in after and "**版本**" not in after:
                st = get_fm(fm, "status") or "active"
                v = get_fm(fm, "version") or "1.0"
                u = get_fm(fm, "updated") or "待补"
                summary = "\n\n**状态**：" + st + " | **版本**：" + v + " | **更新**：" + u + "\n"
                rest = rest[: h1.end()] + summary + rest[h1.end() :]
        new_raw = raw[: fm_match.end()] + rest
        if new_raw != raw:
            f.write_text(new_raw, encoding="utf-8")
            print(f"Governance: {f.relative_to(DOCS.parent)}")


if __name__ == "__main__":
    main()
