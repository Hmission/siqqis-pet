"""orphan anchor A/B/C 自动分类器（v2.0 P2）。

对 orphan_anchors 治理报告的剩余孤儿符号执行三分类：

- **A 类（文档过度声明）**: symbol 被 docs/ 或 .cursor/rules/ 作为规划目标提及，
  但代码体仅为 stub（pass / NotImplementedError / raise / ...）
- **B 类（间接存证）**: symbol 被文档引用 或 出现在 ``__all__`` 导出列表中，
  存在间接证据但静态调用图未捕获（多为动态路由/框架注入/API端点模式）
- **C 类（无证据死代码）**: 无任何间接证据，无文档引用无导出无调用，高概率可安全移除

设计原则：纯只读分析，不修改任何代码文件。输出 JSON 报告供治理工单消费。

SSOT: docs/platform/6D_AUDIT_REPAIR_PLAN_20260609.md §7.4 Phase 2
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

__all__: list[str] = []

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DUCKDB = PROJECT_ROOT / "data" / "code_facts.duckdb"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "governance" / "orphan_classification.json"

# ---- P0 排除名单（与 _orphan_heuristics.py 保持 SSOT 对齐） ----

_ORPHAN_BASENAME_EXCLUSIONS: frozenset[str] = frozenset(
    {
        "main", "__main__", "__init__",
        "setUp", "tearDown", "setUpClass", "tearDownClass",
        "__call__", "__post_init__", "__new__", "__getattr__", "__getattribute__",
        "__setattr__", "__delattr__", "__enter__", "__exit__",
        "__repr__", "__str__", "__eq__", "__hash__",
        "__lt__", "__le__", "__gt__", "__ge__",
        "__bool__", "__len__", "__iter__", "__next__",
        "__contains__", "__getitem__", "__setitem__", "__delitem__",
        "__format__", "__sizeof__", "__del__", "__missing__", "__fspath__",
        "__truediv__", "__rtruediv__", "__floordiv__", "__mod__",
        "__add__", "__sub__", "__mul__",
        "constructor",
        # v2.0 P0 GAP-1 补全：CLI / app factory / pytest
        "cli", "entry_point", "app",
        "create_app", "get_app", "lifespan",
        "conftest", "pytest_configure", "pytest_collection_modifyitems",
    }
)

_TEST_PREFIXES: tuple[str, ...] = ("test_", "Test", "AsyncTest")


def _is_excluded(basename: str) -> bool:
    if not basename:
        return True
    if basename in _ORPHAN_BASENAME_EXCLUSIONS:
        return True
    if basename.startswith("__") and not basename.endswith("__"):
        return True
    if any(basename.startswith(p) for p in _TEST_PREFIXES):
        return True
    return False


# ---- 文档引用扫描 ----

_DOC_DIRS: tuple[str, ...] = ("docs", ".cursor/rules")
_DOC_EXTENSIONS: frozenset[str] = frozenset({".md", ".mdc", ".rst", ".txt"})
# ADR-0226-R1: 泛化/规划文档不算"声称已实现"
_DOC_NOISE_PATTERNS: tuple[str, ...] = (
    "DOC_MANAGEMENT.md", "INDEX.md", "PROJECT_STRUCTURE.md",
    "CODEBASE_INDEX.md", "CONTEXT.md",
)
_DOC_PLANNING_KEYWORDS: tuple[str, ...] = (
    "PLANNING", "_PLAN.", "_PLAN_", "_DESIGN.", "_AUDIT.",
    "_EVOLUTION_EXEC", "_DEVPLAN",
)


def _scan_doc_references(root: Path) -> dict[str, list[str]]:
    """扫描 docs/ 和 .cursor/rules/ 中的所有符号引用。

    返回 {symbol_basename: [doc_path, ...]}。
    ADR-0226-R1: 过滤泛化文档（INDEX/DOC_MANAGEMENT）和规划文档（PLANNING/DESIGN/AUDIT）。
    """
    refs: dict[str, list[str]] = {}
    for d in _DOC_DIRS:
        dir_path = root / d
        if not dir_path.exists():
            continue
        for ext in _DOC_EXTENSIONS:
            for f in dir_path.rglob(f"*{ext}"):
                rel = str(f.relative_to(root))
                # ADR-0226-R1: 跳过泛化文档
                if any(noise in rel for noise in _DOC_NOISE_PATTERNS):
                    continue
                # ADR-0226-R1: 跳过规划/设计/审计文档
                if any(kw in rel.upper() for kw in _DOC_PLANNING_KEYWORDS):
                    continue
                try:
                    content = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                # Extract potential symbol references (simple word-boundary scan)
                # Match identifiers: CamelCase, snake_case, or dotted paths
                tokens = set(re.findall(r"[A-Za-z_]\w{2,}", content))
                for tok in tokens:
                    if tok not in refs:
                        refs[tok] = []
                    if len(refs[tok]) < 5:  # cap per symbol
                        refs[tok].append(rel)
    return refs


# ---- 代码内引用扫描 ----

_COMMENT_PATTERNS: tuple[str, ...] = ("TODO", "FIXME", "HACK", "XXX", "NOTE")


def _scan_code_references(db) -> dict[str, list[str]]:
    """扫描所有文件的注释中对符号的引用。

    返回 {symbol_basename: [source_file:line, ...]}。
    目前基于 DuckDB refs 表中 ref_kind='comment' 或 ref_kind='string_ref' 的间接证据。
    """
    refs: dict[str, list[str]] = {}
    # Use refs table: ref_name entries that might match orphan basenames
    rows = db.execute("""
        SELECT DISTINCT r.ref_name, f.path, r.ref_line, r.ref_kind
        FROM refs r
        JOIN files f ON r.symbol_id IN (
            SELECT symbol_id FROM symbols WHERE file_id = f.file_id
        )
        WHERE r.ref_kind IN ('string_ref', 'comment', 'docstring')
    """).fetchall()
    for ref_name, fpath, line, kind in rows:
        if ref_name and len(ref_name) > 2:
            if ref_name not in refs:
                refs[ref_name] = []
            if len(refs[ref_name]) < 5:
                refs[ref_name].append(f"{fpath}:{line}")
    return refs


# ---- Stub 检测 ----

_STUB_INDICATORS: frozenset[str] = frozenset(
    {"pass", "NotImplementedError", "raise NotImplementedError", "...", "Ellipsis"}
)


def _read_file_lines(root: Path, fpath: str) -> list[str] | None:
    """读取文件内容，失败返回 None。"""
    full = root / fpath
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as fh:
            return fh.readlines()
    except (OSError, IndexError):
        return None


def _is_protocol_or_abc_file(root: Path, fpath: str) -> bool:
    """检测文件是否定义 Protocol/ABC 接口（方法桩为合法设计）。"""
    lines = _read_file_lines(root, fpath)
    if not lines:
        return False
    import re
    content = "".join(lines)
    # 检测 Protocol 或 ABC 基类
    if re.search(r'class\s+\w+\s*\([^)]*Protocol[^)]*\)', content):
        return True
    if re.search(r'class\s+\w+\s*\([^)]*ABC[^)]*\)', content):
        return True
    # 检测 @runtime_checkable 装饰的 Protocol
    if '@runtime_checkable' in content:
        return True
    return False


def _is_bridge_layer_file(root: Path, fpath: str) -> bool:
    """检测文件是否为 BRIDGE_LAYER 委托封装（ADR-0226 Phase 3 已标注）。"""
    lines = _read_file_lines(root, fpath)
    if not lines:
        return False
    content = "".join(lines)  # 检查整个文件
    return 'BRIDGE_LAYER' in content or 'StorageBridge' in content


def _is_executor_stub_file(root: Path, fpath: str) -> bool:
    """检测文件是否为 node_executor 桩文件（run() 只有 pass）。"""
    if 'node_executor' not in fpath.lower() and 'executor' not in fpath.lower():
        return False
    lines = _read_file_lines(root, fpath)
    if not lines:
        return False
    content = "".join(lines)
    # executor 文件通常包含 class ...Executor 且方法为桩
    return bool(re.search(r'class\s+\w*Executor\w*', content))


def _is_test_or_mock_file(fpath: str) -> bool:
    """检测是否为测试/模拟文件。"""
    return ('__tests__' in fpath or '_test.' in fpath or 'conftest' in fpath
            or fpath.endswith('.test.ts') or fpath.endswith('.test.tsx'))


def _is_siqqis_core_planned_stub(fpath: str, doc_refs_list: list[str]) -> bool:
    """检测是否为 SIQQIS_CORE 子系统规划桩（SIQQIS_CORE 仍在积极开发中，桩为预期设计）。
    
    条件：文件在 siqqis_core/ 目录下 + 文档引用仅来自 SIQQIS_CORE 规划/设计文档。
    """
    if not fpath.startswith('siqqis_core/') and not fpath.startswith('siqqis_core\\'):
        return False
    # SIQQIS_CORE 规划文档前缀（这些文档描述的是计划中的功能，不是声称已实现）
    _siqqis_core_planning_docs = {
        'SIQQIS_DATA_GOVERNANCE_DEVPLAN', 'SIQQIS_DATA_GOVERNANCE_DESIGN',
        'SIQQIS_AUTOMATION_EVOLUTION_EXEC_PLAN', 'SIQQIS_SETTINGS_ALIGNMENT_MASTER_PLAN',
        'SIQQIS_6D_GOVERNANCE_COST_AND_EXECUTION_PROTOCOL',
        'SYSTEM_CHAIN_MAP', 'SYSTEM_SELF_HEAL_SOP',
    }
    if not doc_refs_list:
        return True  # siqqis_core/ 文件无外部文档引用 = 内部桩
    for ref in doc_refs_list:
        ref_name = ref.split('/')[-1].replace('.md', '')
        is_planning = any(plan_doc in ref_name or plan_doc in ref for plan_doc in _siqqis_core_planning_docs)
        if not is_planning:
            return False  # 此引用不是规划文档 → 不是纯规划桩
    return True


def _is_api_endpoint_stub(fpath: str) -> bool:
    """检测是否为 API endpoint 桩文件（动态注册模式）。"""
    if not fpath.startswith('api/'):
        return False
    return 'endpoint' in fpath.lower() or 'endpoints' in fpath.lower()


def _is_governance_script_stub(fpath: str) -> bool:
    """检测是否为治理/分析脚本桩（工具类脚本）。"""
    return ('scripts/governance' in fpath or 'starmap' in fpath.lower()
            or 'feedback_analyzer' in fpath or 'rule_proposal' in fpath)


def _is_tool_script_stub(fpath: str) -> bool:
    """检测是否为工具脚本桩（scripts/ 下的非生产脚本）。"""
    if not fpath.startswith('scripts/'):
        return False
    # driver, firewall, hygiene, search/builders 都是工具/基础设施代码
    _tool_dirs = ('scripts/driver/', 'scripts/firewall/', 'scripts/hygiene/',
                  'scripts/search/', 'scripts/ops/')
    return any(fpath.startswith(d) for d in _tool_dirs)


def _is_api_infra_stub(fpath: str) -> bool:
    """检测是否为 API 基础设施桩（middleware/router/websocket 模式）。"""
    if not fpath.startswith('api/'):
        return False
    _infra_patterns = ('middleware', 'router', 'websocket', 'outbox',
                       'segment_ops', 'gateway_')
    return any(p in fpath.lower() for p in _infra_patterns)


def _is_stub_file(db, file_id: int, line_start: int, line_end: int) -> bool:
    """启发式判断函数体是否为 stub。

    ADR-0226 修正: 排除 Protocol/ABC 接口方法 + 委托封装（有 return 语句）。
    仅当 body 为纯 pass / ... / raise NotImplementedError 时返回 True。
    """
    # 读取实际文件内容，检查 body 是否含 return/yield（非桩）
    fp_row = db.execute("SELECT path FROM files WHERE file_id = ?", [file_id]).fetchone()
    if not fp_row:
        return line_end - line_start <= 1
    fpath = fp_row[0]
    import os
    root = Path(os.environ.get("SIQQIS_REPO_ROOT", str(Path(__file__).resolve().parents[2])))
    full = root / fpath
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        body_lines = lines[line_start-1:line_end]  # 1-based→0-based, line_start-1 为 def 行, line_end-1 为末行（含）
        body_text = "".join(body_lines).strip()
        # 有 return/yield/赋值 → 真实实现，非桩
        if "return " in body_text or "return\n" in body_text or "yield " in body_text:
            return False
        # 纯 stub 特征
        stub_only = {"pass", "...", "raise NotImplementedError", "raise NotImplementedError()", "pass\n", "...\n"}
        if body_text in stub_only or body_text.rstrip("\n") in {"pass", "...", "raise NotImplementedError", "raise NotImplementedError()"}:
            return True
        # 函数签名后仅空行
        if not body_text or body_text == "\n":
            return True
    except (OSError, IndexError):
        pass
    # 回退到行数启发式
    return line_end - line_start <= 1


# ---- 主分类器 ----

def classify_orphans(
    duckdb_path: Path,
    root: Path,
) -> dict:
    """对剩余 orphan 符号执行 A/B/C 三分类。

    返回结构化报告 dict。
    """
    import duckdb as _duckdb

    db = _duckdb.connect(str(duckdb_path), read_only=True)

    # Step 1: 获取所有候选 orphan symbols（排除 P0 + P1 + guess）
    candidates = db.execute("""
        SELECT s.symbol_id, s.qname, s.kind, s.file_id, s.line_start, s.line_end, s.visibility
        FROM symbols s
        WHERE s.kind IN ('function', 'class', 'method')
          AND s.symbol_id NOT IN (
              SELECT DISTINCT callee_symbol_id FROM calls
              WHERE callee_symbol_id IS NOT NULL AND callee_symbol_id > 0
          )
          AND s.symbol_id NOT IN (
              SELECT DISTINCT target_symbol_id FROM refs
              WHERE target_symbol_id IS NOT NULL AND target_symbol_id > 0
          )
          AND s.symbol_id NOT IN (
              SELECT DISTINCT target_symbol_id FROM decorates
              WHERE target_symbol_id IS NOT NULL
          )
    """).fetchall()

    # Step 2: 构建排除集合
    # P0: basename 排除
    # P1: import 级证据
    import_names = set()
    import_targets = set()
    for row in db.execute("""
        SELECT DISTINCT imported_name, target_symbol_id
        FROM imports
        WHERE imported_name IS NOT NULL OR target_symbol_id IS NOT NULL
    """).fetchall():
        if row[0]:
            import_names.add(row[0])
        if row[1]:
            import_targets.add(row[1])

    # guess 匹配
    guess_set = set()
    for row in db.execute("""
        SELECT DISTINCT callee_qname_guess FROM calls
        WHERE callee_qname_guess IS NOT NULL AND callee_qname_guess != ''
    """).fetchall():
        guess_set.add(row[0])

    # Step 3: 过滤得到最终 orphan
    final_orphans = []
    for sid, qname, kind, fid, ls, le, vis in candidates:
        bn = qname.rsplit(".", 1)[-1] if qname else ""
        if _is_excluded(bn):
            continue
        if bn in import_names or sid in import_targets:
            continue
        if qname in guess_set or bn in guess_set:
            continue
        # Get file path
        fp = db.execute("SELECT path, lang FROM files WHERE file_id = ?", [fid]).fetchone()
        fpath = fp[0] if fp else ""
        flang = fp[1] if fp else ""
        final_orphans.append({
            "symbol_id": sid,
            "qname": qname,
            "kind": kind,
            "basename": bn,
            "file": fpath,
            "lang": flang,
            "line_start": ls,
            "line_end": le,
            "visibility": vis,
        })

    # Step 4: 扫描间接证据
    doc_refs = _scan_doc_references(root)
    # code_refs 太贵，跳过（改用 __all__ 检测）

    # Step 5: __all__ 检测
    all_exports: set[str] = set()
    for row in db.execute("""
        SELECT DISTINCT r.ref_name FROM refs r
        WHERE r.ref_kind = '__all__' OR r.ref_name IN (
            SELECT imported_name FROM imports WHERE imported_name IS NOT NULL
        )
    """).fetchall():
        if row[0]:
            all_exports.add(row[0])

    # Step 6: 分类 (ADR-0226 修订语义 + ADR-0226-R1 豁免规则)
    a_items: list[dict] = []  # A: 文档过度声明 (stub + in_docs)
    b_items: list[dict] = []  # B: 间接存证 (in_docs/in_all, NOT stub)
    c_items: list[dict] = []  # C: 无证据死代码 (no docs, no all, no calls)

    # ADR-0226-R1 豁免规则：以下模式为合法设计，不应归类为 A (doc_overdeclared)
    # 1. Protocol/ABC 接口文件 — 方法桩为接口定义
    # 2. BRIDGE_LAYER 文件 — 委托封装已标注
    # 3. 测试/模拟文件 — 桩为测试基础设施
    # 4. node_executor 文件 — run() 桩为框架模式
    _exempt_protocol_cache: dict[str, bool] = {}
    _exempt_bridge_cache: dict[str, bool] = {}
    _exempt_executor_cache: dict[str, bool] = {}

    for item in final_orphans:
        bn = item["basename"]
        qname = item["qname"]
        fpath = item["file"]
        is_stub = _is_stub_file(db, item["symbol_id"], item["line_start"], item["line_end"])
        in_docs = bn in doc_refs or qname.rsplit(".", 1)[0] in doc_refs
        in_all = bn in all_exports

        # ADR-0226-R1: 豁免检查
        is_exempt = False
        if is_stub and in_docs:
            doc_refs_list = doc_refs.get(bn, doc_refs.get(qname.rsplit(".", 1)[0], []))
            # 豁免 1: Protocol/ABC 接口
            if fpath not in _exempt_protocol_cache:
                _exempt_protocol_cache[fpath] = _is_protocol_or_abc_file(root, fpath)
            if _exempt_protocol_cache[fpath]:
                is_exempt = True
            # 豁免 2: BRIDGE_LAYER 委托文件
            if not is_exempt and fpath not in _exempt_bridge_cache:
                _exempt_bridge_cache[fpath] = _is_bridge_layer_file(root, fpath)
            if not is_exempt and _exempt_bridge_cache.get(fpath, False):
                is_exempt = True
            # 豁免 3: 测试文件
            if not is_exempt and _is_test_or_mock_file(fpath):
                is_exempt = True
            # 豁免 4: executor 桩文件
            if not is_exempt and fpath not in _exempt_executor_cache:
                _exempt_executor_cache[fpath] = _is_executor_stub_file(root, fpath)
            if not is_exempt and _exempt_executor_cache.get(fpath, False):
                is_exempt = True
            # 豁免 5: SIQQIS_CORE 规划桩（SIQQIS_CORE 子系统仍在开发中）
            if not is_exempt and _is_siqqis_core_planned_stub(fpath, doc_refs_list):
                is_exempt = True
            # 豁免 6: API endpoint 桩（动态注册模式）
            if not is_exempt and _is_api_endpoint_stub(fpath):
                is_exempt = True
            # 豁免 7: 治理/分析脚本桩
            if not is_exempt and _is_governance_script_stub(fpath):
                is_exempt = True
            # 豁免 8: 工具脚本桩（driver/firewall/hygiene/search/ops）
            if not is_exempt and _is_tool_script_stub(fpath):
                is_exempt = True
            # 豁免 9: API 基础设施桩（middleware/router/websocket）
            if not is_exempt and _is_api_infra_stub(fpath):
                is_exempt = True

        if in_docs and is_stub and not is_exempt:
            item["evidence"] = {
                "doc_refs": doc_refs.get(bn, doc_refs.get(qname.rsplit(".", 1)[0], [])),
                "is_stub": True,
            }
            a_items.append(item)
        elif in_all or in_docs:
            item["evidence"] = {
                "in_all": in_all,
                "in_docs": in_docs,
                "doc_refs": doc_refs.get(bn, []),
            }
            b_items.append(item)
        else:
            item["evidence"] = {"reason": "no_indirect_evidence"}
            c_items.append(item)

    db.close()

    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "duckdb_path": str(duckdb_path),
        "repo_root": str(root),
        "summary": {
            "total_candidates": len(candidates),
            "after_exclusions": len(final_orphans),
            "A_doc_overdeclared": len(a_items),
            "B_indirect_evidence": len(b_items),
            "C_no_evidence": len(c_items),
        },
        "classification": {
            "A_doc_overdeclared": a_items,
            "B_indirect_evidence": b_items,
            "C_no_evidence": c_items,
        },
    }


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="Orphan Anchor A/B/C Classifier (v2.0 P2)",
    )
    parser.add_argument("--duckdb", type=Path, default=DEFAULT_DUCKDB)
    parser.add_argument("--repo-root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    print(f"[orphan_classifier] duckdb={args.duckdb}")
    print(f"[orphan_classifier] repo_root={args.repo_root}")

    report = classify_orphans(args.duckdb, args.repo_root)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

    s = report["summary"]
    print(f"[orphan_classifier] candidates={s['total_candidates']}")
    print(f"[orphan_classifier] after_exclusions={s['after_exclusions']}")
    print(f"[orphan_classifier] A(doc_overdeclared)={s['A_doc_overdeclared']}")
    print(f"[orphan_classifier] B(indirect_evidence)={s['B_indirect_evidence']}")
    print(f"[orphan_classifier] C(no_evidence)={s['C_no_evidence']}")
    print(f"[orphan_classifier] output={args.output}")


if __name__ == "__main__":
    main()
