"""W9-B 批次 B 补缺器：为"单向"能力条目补上缺失的另一侧，值由**真实 import 图**派生。

判据（不凭空编）：
  upstream  = 该能力所在文件引用的**本仓模块**对应文件（它读了谁）
  downstream = 本仓中 import 了该能力模块/文件的**文件**（谁读了它）
每侧最多取 3 条，去重排序；两侧都空的能力不动（保留给人工定性）。

安全：逐文件 py_compile 后才落盘；只插入一行尾部键，不改动其他内容；--dry 默认只打印提案。
用法：python scripts/governance/fill_capability_connectivity.py [--apply]
"""
from __future__ import annotations

import argparse
import ast
import json
import py_compile
import re
import sys
import tempfile
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
SKIP_PARTS = {".git", "__pycache__", "node_modules", "site-packages", "tmp", "_archive",
              "session_runtime", "ast_trim", ".cursor", "data", "output", "logs"}
MAX_REF = 3


def _module_to_path(name: str, repo_files: dict[str, str]) -> str | None:
    """把 import 的模块名映射回本仓文件路径（只认本仓）。"""
    if not name:
        return None
    return repo_files.get(name) or repo_files.get(name.split(".")[0])


def _collect_repo_files():
    """module 名 → 仓库相对路径（含包形态 __init__.py）。"""
    mapping: dict[str, str] = {}
    for p in ROOT.rglob("*.py"):
        if any(s in p.parts for s in SKIP_PARTS):
            continue
        rel = p.relative_to(ROOT).as_posix()
        if p.name == "__init__.py":
            mod = rel[: -len("/__init__.py")].replace("/", ".")
        else:
            mod = rel[: -len(".py")].replace("/", ".")
        mapping[mod] = rel
        # 也登记顶层名（部分仓库内模块靠 sys.path hack 可按顶层名 import）
        mapping.setdefault(mod.split(".")[0], rel)
    return mapping


def _imports_of(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
    except SyntaxError:
        return set()
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and not n.level and n.module:
            out.add(n.module)
    return out


def _find_capabilities():
    """[(file, cap_id, cap_dict_node, manifest_node)]"""
    found = []
    for p in ROOT.rglob("*.py"):
        if any(s in p.parts for s in SKIP_PARTS):
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8-sig", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                    getattr(t, "id", None) == "__siqqis_core_manifest__" for t in node.targets):
                try:
                    val = ast.literal_eval(node.value)
                except Exception:
                    continue
                for cap in (val.get("capabilities") or []):
                    if isinstance(cap, dict) and cap.get("id"):
                        # 2026-09-15 实测修正：清单 JSON 里有部分条目没有显式 `file` 键
                        # （扫描器会按模块路径自行推导）——补缺器必须同样回落到本文件路径，
                        # 否则那 13 条会被静默跳过（首版只提案 4/17 就是这个原因）。
                        if not cap.get("file"):
                            cap["file"] = p.relative_to(ROOT).as_posix()
                        found.append((p, cap, node))
    return found


def _insert_key_before_dict_end(text: str, cap_id: str, key_line: str) -> tuple[str, bool]:
    """在指定能力字典的收尾 `}` 前插入一行。返回 (新文本, 是否插入)。"""
    i = text.find(f'"{cap_id}"')
    if i < 0:
        return text, False
    # 从 cap_id 往后找第一个缩进 <= cap_id 行缩进的 `}` 行
    id_line_start = text.rfind("\n", 0, i) + 1
    id_indent = len(text[id_line_start:i]) - len(text[id_line_start:i].lstrip())
    j = i
    while True:
        j = text.find("\n", j + 1)
        if j < 0:
            return text, False
        line_end = text.find("\n", j + 1)
        line = text[(j + 1):(line_end if line_end > 0 else len(text))]
        stripped = line.strip()
        line_indent = len(line) - len(line.lstrip())
        if stripped.startswith("}") and line_indent <= id_indent:
            insert_at = j + 1
            return text[:insert_at] + key_line + "\n" + text[insert_at:], True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    repo_files = _collect_repo_files()
    caps = _find_capabilities()

    # 反向索引：谁 import 了本仓某模块 → 文件清单
    importers: dict[str, set[str]] = {}
    for p in ROOT.rglob("*.py"):
        if any(s in p.parts for s in SKIP_PARTS):
            continue
        rel = p.relative_to(ROOT).as_posix()
        for mod in _imports_of(p):
            target = _module_to_path(mod, repo_files)
            if target and target != rel:
                importers.setdefault(target, set()).add(rel)

    proposals = []
    for path, cap, _node in caps:
        up, down = cap.get("upstream") or [], cap.get("downstream") or []
        if up and down:
            continue
        rel = cap["file"]
        f = ROOT / rel
        if not f.exists():
            continue
        missing = "upstream" if not up else "downstream"
        if missing == "upstream":
            vals = sorted({_module_to_path(m, repo_files) for m in _imports_of(f)} - {None})[:MAX_REF]
        else:
            vals = sorted(importers.get(rel, set()))[:MAX_REF]
        proposals.append({"file": rel, "id": cap["id"], "missing": missing, "values": vals})

    print(f"单向能力 {len(proposals)} 条；其中可证据补全 {sum(1 for p in proposals if p['values'])} 条")
    for p in proposals:
        flag = "" if p["values"] else "  ⚠️无证据，跳过"
        print(f"  [{p['missing']:10}] {p['id']:38} ← {p['values']}{flag}")

    if not args.apply:
        print("\n（dry-run，未落盘；--apply 才写入）")
        return 0

    done, skipped = 0, 0
    for p in proposals:
        if not p["values"]:
            skipped += 1
            continue
        f = ROOT / p["file"]
        text = open(f, encoding="utf-8-sig", errors="replace", newline="").read()
        vals_src = ", ".join(json.dumps(v, ensure_ascii=False) for v in p["values"])
        key_line = f'            "{p["missing"]}": [{vals_src}],'
        new, ok = _insert_key_before_dict_end(text, p["id"], key_line)
        if not ok:
            skipped += 1
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8",
                                         newline="") as tf:
            tf.write(new)
            tmp = tf.name
        try:
            py_compile.compile(tmp, doraise=True)
        except Exception as e:  # noqa: BLE001
            Path(tmp).unlink(missing_ok=True)
            print(f"  [SKIP] {p['file']}: py_compile {e}")
            skipped += 1
            continue
        Path(tmp).unlink(missing_ok=True)
        with open(f, "w", encoding="utf-8", newline="") as fh:
            fh.write(new)
        done += 1
    print(f"\n[APPLY] 已补 {done} 条；跳过 {skipped} 条（无证据或校验失败）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())