"""子进程编码面批改器（W9-A，2026-09-15）— 给 capture_output 调用补 UTF-8 读取参数。

病根（R6）：全仓 209 处 `subprocess.*(capture_output=True, ...)` 未指定 encoding，
Windows 下 Python 用 GBK 解码子进程输出；子进程一旦吐非 GBK 字节，
`subprocess._readerthread` 直接抛 `UnicodeDecodeError: 'gbk' ... 0x80` ——
**读线程崩溃 = 输出丢失/截断**，上层诊断读到残缺证据且无人知道（daemon stdout 已实炸 181 次）。

修形（按可执行形态批改，不按词）：
  - `capture_output=True` 且无 `text`/`encoding` → 补 `text=True, encoding="utf-8", errors="replace"`
  - 已有 `text=True` 但无 `encoding`           → 补 `encoding="utf-8", errors="replace"`
  - 已有 `encoding=`                            → 不动
用括号配对定位整段调用，逐文件 AST 语法校验（py_compile）后才落盘；任一失败即跳过该文件并记录。

只写它该写的（纯 kwargs 插入），不重构、不换行、不碰 tmp/_archive。
用法：
  python scripts/governance/fix_subprocess_encoding.py            # dry-run（默认）
  python scripts/governance/fix_subprocess_encoding.py --apply    # 落盘
  python scripts/governance/fix_subprocess_encoding.py --json     # 机器可读
"""
from __future__ import annotations

import argparse
import json
import py_compile
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {".git", "__pycache__", "node_modules", "site-packages", "tmp", "_archive",
              "session_runtime", "ast_trim", ".cursor", "data",
              # W34 补：宿主运行产物容器（better-harness 每跑一次生成时间戳 run 目录·被
              # .gitignore 忽略——“生产面”指代码面，运行产物同 tmp/ 类豁免；防打地鼠）
              "better-harness-runs"}
_CALL = re.compile(r"subprocess\.(run|Popen|check_output)\(")
_INSERTED = 'text=True, encoding="utf-8", errors="replace"'


def _find_calls(text: str):
    """返回 [(start, end, seg)]，seg 含完整括号调用（含右括号）。"""
    out = []
    for m in _CALL.finditer(text):
        i = text.find("(", m.start())
        depth, j = 0, i
        while j < len(text):
            c = text[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth == 0:
            out.append((i, j + 1, text[i:j + 1]))
    return out


def scan_text(text: str):
    """返回本文件里需要批改的调用（标注缺失形态）。

    豁免（实测得来）：显式 `text=False` = 字节模式，不经过解码 → 不会触发
    GBK 读线程崩溃，**不算缺陷**（.qoder/hooks/_guard_runner.py 那一处就是这种）。
    """
    todo = []
    for start, end, seg in _find_calls(text):
        if "capture_output" not in seg:
            continue
        if "encoding=" in seg:
            continue
        compact = seg.replace(" ", "")
        if "text=False" in compact:
            continue
        if "text=True" in compact or "universal_newlines=True" in compact:
            todo.append((start, end, "needs_encoding_only"))
        else:
            todo.append((start, end, "needs_text_and_encoding"))
    return todo


def fix_text(text: str):
    """按 todo 逆序插入（保持偏移稳定）。返回 (新文本, 批改数)。"""
    todo = scan_text(text)
    new = text
    for start, end, kind in reversed(todo):
        seg = new[start:end]
        if 'capture_output=True' not in seg:
            continue
        if kind == "needs_text_and_encoding":
            seg2 = seg.replace("capture_output=True", f'capture_output=True, {_INSERTED}', 1)
        else:
            # 已有 text=True / universal_newlines=True（或它们被换成 compact 前已确认）→ 只补 encoding
            if "universal_newlines=True" in seg.replace(" ", "") and "text=True" not in seg.replace(" ", ""):
                continue
            seg2 = seg.replace("text=True", 'text=True, encoding="utf-8", errors="replace"', 1)
        new = new[:start] + seg2 + new[end:]
    return new, len(todo)


def iter_files():
    for p in ROOT.rglob("*.py"):
        if any(s in p.parts for s in SKIP_PARTS):
            continue
        yield p


def main() -> int:
    ap = argparse.ArgumentParser(description="子进程编码面批改器（W9-A）")
    ap.add_argument("--apply", action="store_true", help="落盘（默认仅 dry-run）")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args()

    report = {"scanned": 0, "files_touched": [], "total_sites": 0, "skipped": []}
    for f in iter_files():
        report["scanned"] += 1
        try:
            # newline=""：不把 CRLF 统一成 LF —— 否则回写时整文件换行翻脸，diff 无法审。
            with open(f, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                text = fh.read()
        except OSError:
            continue
        todo = scan_text(text)
        if not todo:
            continue
        new, n = fix_text(text)
        if n == 0:
            continue
        rel = str(f.relative_to(ROOT))
        if args.apply:
            # 语法校验后落盘：任一失败 → 跳过该文件（宁可少改，不可改坏）
            with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False,
                                             encoding="utf-8", newline="") as tf:
                tf.write(new)
                tmp_name = tf.name
            try:
                py_compile.compile(tmp_name, doraise=True)
            except Exception as e:  # noqa: BLE001
                report["skipped"].append({"file": rel, "reason": f"py_compile: {e}"})
                Path(tmp_name).unlink(missing_ok=True)
                continue
            Path(tmp_name).unlink(missing_ok=True)
            with open(f, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
        report["files_touched"].append({"file": rel, "sites": n})
        report["total_sites"] += n

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"[{mode}] 扫描 {report['scanned']} 文件；命中 {len(report['files_touched'])} 文件 / "
          f"{report['total_sites']} 处需要补 encoding")
    for x in report["files_touched"][:25]:
        print(f"   {x['sites']:3}  {x['file']}")
    if len(report["files_touched"]) > 25:
        print(f"   …… 另 {len(report['files_touched']) - 25} 文件")
    for s in report["skipped"]:
        print(f"   [SKIP] {s['file']}: {s['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())