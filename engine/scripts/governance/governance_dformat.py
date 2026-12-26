"""D-FORMAT 可见性检测（治理脚本与 agent_router 程序化门禁共用）。"""

from __future__ import annotations

import re

_DFORMAT_VER_RE = re.compile(r"D-FORMAT:v\d+")


def text_has_dformat_version_marker(text: str, *, max_scan: int = 12000) -> bool:
    """判定文档是否带有 D-FORMAT 版本标记（v1/v2/v3…）。

    规则：
    - 前 500 字符内出现则通过（兼容短头与无 frontmatter 的说明文）；
    - 否则若存在 YAML frontmatter，在闭合 ``---`` 后的首段（含 HTML 注释）内检索；
    - 再否则在全文前缀 max_scan 内检索（覆盖超长 frontmatter、标记在正文前部的情况）。
    """
    if _DFORMAT_VER_RE.search(text[:500]):
        return True
    m = re.match(r"^---\s*\n.*?\n---\s*\n", text, re.DOTALL)
    if m:
        chunk = text[m.end() : m.end() + 1200]
        if _DFORMAT_VER_RE.search(chunk):
            return True
    return bool(_DFORMAT_VER_RE.search(text[:max_scan]))
