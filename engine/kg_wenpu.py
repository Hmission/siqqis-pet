# -*- coding: utf-8 -*-
"""kg_wenpu.py · 问谱薄壳 CLI（SIQQIS_CORE 母仓）

2026-09-05 ADR-0375 修复：原单行薄壳以相对路径 `scripts/search` 注入 sys.path，
wenpu_core 内部 `from scripts.search.…` 依赖项目根 → 非仓根 cwd 下 lite 引擎静默加载失败、find 恒 miss。
现改为绝对路径双注入 + 绝对导入双模（同 facade bootstrap 修复惯例）。

用法: python kg_wenpu.py <command> [关键词]
命令 = Wenpu 公开方法全量派发（find / who_calls / impact / blast / ask / hotspots / stats ...）
"""
import os
import sys

_PROJ = os.path.dirname(os.path.abspath(__file__))
for _p in (_PROJ, os.path.join(_PROJ, "scripts", "search")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from scripts.search.kg_wenpu.wenpu_core import Wenpu  # noqa: E402


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: python kg_wenpu.py <command> [keyword]", file=sys.stderr)
        print("commands: find / who_calls / impact / blast / ask / hotspots / stats / ...", file=sys.stderr)
        sys.exit(2)
    w = Wenpu()
    cmd = args[0]
    fn = getattr(w, cmd, None)
    if not callable(fn):
        print(f"unknown command: {cmd}", file=sys.stderr)
        sys.exit(2)
    keyword = " ".join(args[1:])
    try:
        result = fn(keyword) if keyword else fn()
    except TypeError:
        print(f"usage: python kg_wenpu.py {cmd} <keyword>", file=sys.stderr)
        sys.exit(2)
    if result is not None:
        print(result)


if __name__ == "__main__":
    main()