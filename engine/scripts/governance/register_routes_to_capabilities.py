"""W9-E 路由收编器（2026-09-15）— 把线上未声明路由归到**已有能力**的 related_routes。

原则（防臃肿）：**不新增能力条目**；只把"定义该路由的文件"所对应的能力补一条 `related_routes`。
证据链：线上 openapi 路由 → 在仓内定位精确定义文件 → 该文件是否已在能力面（manifest 的 file）
  - 在 → 写进那个能力的 `related_routes`（去重、幂等）；
  - 不在 → **不写**，登记为"文件级无能力归属"（需另议，不许造条目）。

W34 修复（写入锚 AST 化）：旧版按文本"id 字面 + 同级 } 行"探测块范围，两个死穴——
  ① 单引号 repr 风格（'id': 'x'）双引号查找必 miss → 目标被 SKIP；
  ② 嵌套 health_probe 的 `},` 缩进与 cap 同级（12==12）被误判为块尾 → related_routes
     落进 health_probe 内部（W33 实踩，四分支均落错层）。
  现改为 ast 定位 cap dict 节点：单/双引号、任意缩进、任意嵌套都不会错层；
  写入层级 = cap 条目直接子键（与 health_probe 平级）；写盘前 py_compile + AST 回读验证
  双重门控；读写保持原文件行尾（CRLF/LF）与 BOM——写入零面积污染。

安全：逐文件 py_compile 门控 + 回读验证；--dry 默认。
用法：python scripts/governance/register_routes_to_capabilities.py [--apply]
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

ROOT = Path(__file__).resolve().parents[2]
SKIP = {".git", "__pycache__", "node_modules", "tmp", "data", "_archive", "site-packages",
        "session_runtime", "ast_trim", ".cursor", "output", "logs"}


def _live_undeclared() -> list[str]:
    sys.path.insert(0, str(ROOT))
    from scripts.governance import check_routes_subset_of_capabilities as chk
    declared = chk._declared_endpoints()
    live = None
    for u in chk.DEFAULT_URLS:
        live = chk._live_routes(u)
        if live:
            break
    if live is None:
        raise RuntimeError("线上 openapi 不可达，收编器拒绝在无真源时行动")
    return [r for r in live if not chk._is_declared(r, declared)]


def _capability_files() -> dict[str, str]:
    """capability file → capability id（以 manifest 为准）。"""
    man = json.loads((ROOT / "config" / "capability_manifest.json").read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for dv in (man.get("dimensions") or {}).values():
        caps = (dv.get("capabilities") or dv.get("items") or []) if isinstance(dv, dict) else (dv or [])
        for c in caps:
            if isinstance(c, dict) and c.get("file"):
                out.setdefault(c["file"], c.get("id") or "")
    return out


def _char_col(line: str, byte_col: int) -> int:
    """ast 的 col_offset/end_col_offset 是 UTF-8 字节偏移 → 换算为字符列（0基）。

    含中文的行（如 app.py 的 'adapters（jimeng 等）'）字节列≠字符列，直接切片必错位。
    """
    return len(line.encode("utf-8")[:byte_col].decode("utf-8", errors="ignore"))


def _find_cap(text: str, cap_id: str) -> tuple | None:
    """AST 定位 __siqqis_core_manifest__ 里 id==cap_id 的 cap dict。

    返回 (cap_dict_node, related_routes_list_node | None)；找不到返回 None。
    比文本探测稳：单/双引号、任意缩进、嵌套 dict（health_probe）都不会错层。
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "__siqqis_core_manifest__" for t in node.targets):
            continue
        val = node.value
        if not isinstance(val, ast.Dict):
            continue
        for k, v in zip(val.keys, val.values):
            if not (isinstance(k, ast.Constant) and k.value == "capabilities" and isinstance(v, ast.List)):
                continue
            for elt in v.elts:
                if not isinstance(elt, ast.Dict):
                    continue
                ids = [dv.value for dk, dv in zip(elt.keys, elt.values)
                       if isinstance(dk, ast.Constant) and dk.value == "id" and isinstance(dv, ast.Constant)]
                if cap_id not in ids:
                    continue
                rr = None
                for dk, dv in zip(elt.keys, elt.values):
                    if isinstance(dk, ast.Constant) and dk.value == "related_routes":
                        rr = dv if isinstance(dv, ast.List) else None
                return elt, rr
    return None


def _routes_value(q: str, indent: str, items: list[str]) -> str:
    """生成 related_routes 值文本：单元素单行；多元素标准块（元素 +4、收梢回键缩进）。"""
    if len(items) == 1:
        return f"[{q}{items[0]}{q}]"
    el = " " * (len(indent) + 4)
    body = ",\n".join(f"{el}{q}{r}{q}" for r in items)
    return f"[\n{body},\n{indent}]"


def _insert_or_extend(text: str, cap_id: str, routes: list[str]) -> tuple[str, str]:
    """把 routes 写进 __siqqis_core_manifest__ 里 id==cap_id 的 cap dict 的 related_routes。

    层级契约：related_routes 必须是 cap 条目的**直接子键**（与 health_probe 平级），
    不得落进任何嵌套结构。动作 ∈ {extended, inserted, exists, not_found}
    """
    found = _find_cap(text, cap_id)
    if found is None:
        return text, "not_found"
    cap, rr = found

    existing: list[str] = []
    if isinstance(rr, ast.List):
        existing = [e.value for e in rr.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    todo = [r for r in routes if r not in existing]
    if not todo:
        return text, "exists"
    items = existing + todo

    lines = text.split("\n")
    fk = cap.keys[0]
    fk_line = lines[fk.lineno - 1]
    fk_col = _char_col(fk_line, fk.col_offset)
    q = "'" if fk_line[fk_col:fk_col + 1] == "'" else '"'
    indent = " " * fk_col
    key = f"{q}related_routes{q}"
    value = _routes_value(q, indent, items)

    if isinstance(rr, ast.List):
        # 已有 related_routes → 整段替换为新格式（统一形态 + 天然幂等去重）
        start = sum(len(l) + 1 for l in lines[:rr.lineno - 1]) + _char_col(lines[rr.lineno - 1], rr.col_offset)
        end = sum(len(l) + 1 for l in lines[:rr.end_lineno - 1]) + _char_col(lines[rr.end_lineno - 1], rr.end_col_offset)
        return text[:start] + value + text[end:], "extended"

    # 无键 → 在 cap dict 闭合 `}` 前插入；两形态：`}` 独占行 / 与末键同行（repr 压缩尾）
    end_idx = cap.end_lineno - 1
    end_line = lines[end_idx]
    close_col = _char_col(end_line, cap.end_col_offset) - 1  # `}` 的字符列
    line_start = sum(len(l) + 1 for l in lines[:end_idx])
    close_pos = line_start + close_col
    k = len(text[:close_pos].rstrip()) - 1  # 上一非空白字符位置
    need_comma = k >= 0 and text[k] != ","
    if end_line.lstrip().startswith("}"):
        # 形态 A：`}` 独占行（标准缩进）→ 补逗号（如需）后整行插入新键
        if need_comma:
            text = text[:k + 1] + "," + text[k + 1:]
            line_start += 1
        return text[:line_start] + f"{indent}{key}: {value},\n" + text[line_start:], "inserted"
    # 形态 B：`}` 与末键同行（repr 压缩尾）→ 在 `}` 前插入 ,\n{indent}key: value
    new_part = ("," if need_comma else "") + "\n" + f"{indent}{key}: {value}"
    return text[:close_pos] + new_part + text[close_pos:], "inserted"


def _verify_related(text: str, cap_id: str, routes: list[str]) -> bool:
    """回读验证：related_routes 必须在 cap 条目层（AST 直接子键）且含全部 routes。"""
    found = _find_cap(text, cap_id)
    if found is None:
        return False
    _cap, rr = found
    if not isinstance(rr, ast.List):
        return False
    vals = {e.value for e in rr.elts if isinstance(e, ast.Constant)}
    return all(r in vals for r in routes)


def _read_preserving(p: Path) -> tuple[str, bool, bool]:
    """读并保真：返回 (text 归一为 \\n, has_bom, pure_crlf)。

    行尾归一必须主持：decode 不转换 \\r\\n，若不归一，插入的 \\n 会与原生 \\r\\n
    混排，写回 replace 时还会把 \\r\\n 洗成 \\r\\r\\n（W34 单测实踩）。
    纯 CRLF 才记 crlf（各行均匀）；混行尾按 LF 处理（无法重建原分布，不装）。
    """
    raw = p.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    n_lf = raw.count(b"\n")
    n_crlf = raw.count(b"\r\n")
    crlf = n_lf > 0 and n_lf == n_crlf
    text = raw.decode("utf-8-sig" if bom else "utf-8", errors="replace")
    if crlf:
        text = text.replace("\r\n", "\n")
    return text, bom, crlf


def _write_preserving(p: Path, text: str, bom: bool, crlf: bool) -> None:
    """写回原行尾与 BOM——旧版 newline="" 写 LF 会把整文件行尾洗掉。"""
    if crlf:
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    p.write_bytes(data)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    undeclared = _live_undeclared()
    cap_files = _capability_files()

    files_text: dict[str, str] = {}
    files_meta: dict[str, tuple[bool, bool]] = {}
    for p in ROOT.rglob("*.py"):
        if any(s in p.parts for s in SKIP):
            continue
        try:
            t, bom, crlf = _read_preserving(p)
        except OSError:
            continue
        rel = p.relative_to(ROOT).as_posix()
        files_text[rel] = t
        files_meta[rel] = (bom, crlf)

    plan: dict[str, dict] = {}
    unowned = []
    for r in undeclared:
        pat = re.sub(r"\{[^}]+\}", "", r).rstrip("/")
        owners = [rel for rel, t in files_text.items() if f'"{pat}"' in t or f"'{pat}'" in t]
        cap_owner = next((o for o in owners if o in cap_files), None)
        if not cap_owner:
            unowned.append(r)
            continue
        plan.setdefault(cap_owner, {"cap_id": cap_files[cap_owner], "routes": []})["routes"].append(r)

    total_routes = sum(len(v["routes"]) for v in plan.values())
    print(f"未声明 {len(undeclared)} 条 → 可归入已有能力 {total_routes} 条（跨 {len(plan)} 个能力文件）；"
          f"无能力归属 {len(unowned)} 条（登记不写）")
    if not args.apply:
        for f, v in list(plan.items())[:12]:
            print(f"  {v['cap_id']:38} ← {f}（{len(v['routes'])} 条）")
        return 0

    done, skipped = 0, 0
    for f, v in plan.items():
        text = files_text[f]
        routes = sorted(v["routes"])
        text, act = _insert_or_extend(text, v["cap_id"], routes)
        if act == "not_found":
            print(f"  [SKIP] {f}: 能力 id {v['cap_id']} 未在该文件定位到（AST 无此 cap）")
            skipped += 1
            continue
        if act == "exists":
            print(f"  [EXISTS] {f}: {len(routes)} 条已在册（幂等）")
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8", newline="") as tf:
            tf.write(text)
            tmp = tf.name
        try:
            py_compile.compile(tmp, doraise=True)
        except Exception as e:  # noqa: BLE001
            Path(tmp).unlink(missing_ok=True)
            print(f"  [SKIP] {f}: py_compile {e}")
            skipped += 1
            continue
        Path(tmp).unlink(missing_ok=True)
        if not _verify_related(text, v["cap_id"], routes):
            print(f"  [SKIP] {f}: 回读验证失败（related_routes 未落在 cap 条目层）——已拒写")
            skipped += 1
            continue
        bom, crlf = files_meta[f]
        _write_preserving(ROOT / f, text, bom, crlf)
        done += 1
        print(f"  [WROTE] {f}: {act} {len(routes)} 条")
    print(f"\n[APPLY] 收编文件 {done}；跳过 {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())