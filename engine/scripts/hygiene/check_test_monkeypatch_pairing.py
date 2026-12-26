"""EXP-GOV-006 守护：扫测试文件，识别只 monkeypatch BASE_DIR 未 monkeypatch DATA_ROOT 的潜在半模拟。

设计意图
--------
数据根可能指向 NAS（utils.storage_roots.get_data_root）或本地热根，与 BASE_DIR 解耦。
tmp_path 隔离的测试若只改 BASE_DIR，会让函数仍访问真实 NAS/磁盘，测试被污染。

ADR-0380 W1：`daemon.DATA_ROOT` 已退役为 `KING_DIR` / `DATA_DIR`。本守卫的判据是
**变量名字面量**，一旦名字消失就会「把只 patch BASE_DIR 的测试判成缺失」+「因目标
模块无该属性而整体豁免」两头同时失真 —— 故判据改为别名表，并由
tests/test_smoke_governance.py 的 TestRootAliasGuard 断言它与 daemon/__init__.py 同步。

使用
----
  python scripts/hygiene/check_test_monkeypatch_pairing.py            # dry run，报潜在缺口
  python scripts/hygiene/check_test_monkeypatch_pairing.py --strict   # 有缺口则 exit 1

扫描范围
--------
- tests/ 下所有 *.py
- 逐 module 级别：同一 module 在同一测试函数里 patch 了 BASE_DIR 但没 patch 任何数据根别名

误报豁免
--------
- 如果目标 module 本身没有数据根别名属性，不报（需运行时验证）
- 通过文件头注释 `# GOV-006-EXEMPT: <原因>` 整体豁免该文件
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import sys
from dataclasses import dataclass, field
from typing import List, Set

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TESTS_DIR = ROOT / "tests"


@dataclass
class _FuncPatchState:
    func_name: str
    base_dir_mods: Set[str] = field(default_factory=set)
    data_root_mods: Set[str] = field(default_factory=set)

    def missing(self) -> Set[str]:
        return self.base_dir_mods - self.data_root_mods


def _extract_monkeypatch_mod_and_attr(call: ast.Call) -> tuple[str | None, str | None]:
    """匹配 monkeypatch.setattr(<mod>, "<ATTR>", ...)。"""
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr != "setattr":
        return None, None
    val = func.value
    if not isinstance(val, ast.Name) or val.id != "monkeypatch":
        return None, None
    if len(call.args) < 2:
        return None, None
    mod_node, attr_node = call.args[0], call.args[1]
    if not (isinstance(attr_node, ast.Constant) and isinstance(attr_node.value, str)):
        return None, None
    # mod_node 可能是 Name（ghc）或 Attribute（a.b）
    if isinstance(mod_node, ast.Name):
        mod = mod_node.id
    elif isinstance(mod_node, ast.Attribute):
        parts = []
        cur = mod_node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        parts.reverse()
        mod = ".".join(parts)
    else:
        return None, None
    return mod, attr_node.value



# 数据根绑定别名表 —— 必须与 daemon/__init__.py 导出的根名保持同步（TestRootAliasGuard 把关）
DATA_ROOT_ALIASES = ("DATA_ROOT", "_DATA_ROOT", "DATA_DIR", "_DATA_DIR", "KING_DIR", "_KING_DIR")
def scan_file(path: pathlib.Path) -> List[tuple[str, str, Set[str]]]:
    """返回 [(test_func_name, file_rel, missing_mods), ...]。"""
    text = path.read_text(encoding="utf-8", errors="replace")
    if "# GOV-006-EXEMPT" in text.splitlines()[:5] if text else False:
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    results = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test_"):
            continue
        st = _FuncPatchState(func_name=node.name)
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                mod, attr = _extract_monkeypatch_mod_and_attr(child)
                if mod is None:
                    continue
                if attr == "BASE_DIR":
                    st.base_dir_mods.add(mod)
                elif attr in DATA_ROOT_ALIASES:
                    st.data_root_mods.add(mod)
        missing = st.missing()
        if missing:
            results.append((node.name, str(path.relative_to(ROOT)).replace("\\", "/"), missing))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true", help="发现缺口则 exit 1")
    args = parser.parse_args()

    all_issues: List[tuple[str, str, Set[str]]] = []
    for py in TESTS_DIR.rglob("*.py"):
        if py.name.startswith("_"):
            continue
        all_issues.extend(scan_file(py))

    if not all_issues:
        print("[OK] 未发现 BASE_DIR/数据根 配对缺口（EXP-GOV-006）")
        return 0

    print(f"[WARN] 发现 {len(all_issues)} 处 BASE_DIR monkeypatch 未配对数据根（见 DATA_ROOT_ALIASES）：")
    for func, rel, mods in all_issues:
        print(f"  {rel}::{func}  mods_missing_data_root={sorted(mods)}")
    print()
    print('修复建议：在 monkeypatch.setattr(<mod>, "BASE_DIR", X) 后紧跟')
    print('          monkeypatch.setattr(<mod>, "DATA_DIR", X / "data")')
    print("          （daemon 包的热根请 patch KING_DIR；历史名 DATA_ROOT/_DATA_ROOT 同认）")
    print("注：若目标模块运行时无任何数据根别名属性（不读业务数据根），可忽略或加 # GOV-006-EXEMPT 豁免。")
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
