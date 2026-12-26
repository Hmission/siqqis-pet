# -*- coding: utf-8 -*-
"""巡逻台账测量（ADR-0380 W2 · W5a 单一真源 · 只读 · 零副作用）。

为什么要有这个文件
──────────────────
`DECLARATION_IMPL_RUNTIME_AUDIT_20260909.md` 的病灶 P1 是「声明与实现分裂」，而本审计过程
自己又长出了两个新分身（§10A.6）：

  · **同号异义**：`PATROL-26` 在文档里是 CAD-FL 告警自治器，在代码里被教育中台巡检占用；
    `PATROL-18` 被「模块知识图谱 SOP 刷新」与「认知蒸馏草案生成」两个函数同时自称、
    daemon 里排了两次。按编号开刀 = 闭眼手术。
  · **双向漏登**：daemon 实排 28 个巡逻函数，登记文档只有 15 个小节。

这两个都必须**可机械复算**。本模块刻意不 hardcode 任何结论：它只做一件事 ——
从源码真身量出「谁在排、谁自称几号、注册表分配了几号、文档登记了谁」，再报差异。

为什么必须走 AST 而不是 grep
────────────────────────────
`grep PATROL-N` 会把**注释里提到**的编号也算成在岗。W2 撤巡逻后，排班表里留下了
「原错开的 PATROL-22 已移交 onetake-mvp」这类说明性注释 —— 正则于是把 22 重新算成在岗，
凭空造出一条假在岗。这是本审计点名的同一个病：**把"说到"当成"做到"**。
所以排班面一律 AST 取真实调用点，编号一律取函数 docstring 首行的自报口径。

W5a 起（编号单一真源）
──────────────────────
编号的**分配**真源是 `scripts/governance/patrol_registry.py`；docstring 首行的自称退为
"声称"，本模块负责把「声称 / 注册表 / 文档 / 排班 / 函数定义」五方对账并报出差异：

  · `number_clash`        注册表内同号重复分配（真源自身撞车）
  · `claim_clash`         代码里同号异义（除注册表显式登记的 owner+impl 关系外）
  · `unregistered_in_registry` / `unregistered_definitions`
                          在排或已定义的 `_patrol_*` 没有编号
  · `active_not_scheduled` 注册表说 active、daemon 却不排（登记不跑）
  · `inactive_but_scheduled` 已移交/退役/按需的号又被排班（状态撒谎）
  · `registry_claim_mismatch` 函数自称的号 ≠ 注册表分配的号
  · `doc_sync_pending`    文档是投影面：生成块过期/缺小节/幽灵小节都显式登记，
                          不把"文档还没同步"伪装成"代码没编号"

文档同步不阻塞运行时真值：`docs/platform/PATROL_TASKS_REF.md` 由文档窗口持有，
本模块只读、只报 `doc_sync_pending`，绝不代改。

用法
───
    python scripts/governance/patrol_ledger.py            # 人读摘要
    python scripts/governance/patrol_ledger.py --json     # 机读（守卫/文档投影共用）
    python scripts/governance/patrol_ledger.py --sync-doc # 文档窗口释放后重刷投影块
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    # 以脚本方式直跑时（python scripts/governance/patrol_ledger.py）根目录不在 sys.path，
    # `scripts.governance.patrol_registry` 会 ImportError —— 判据不可用比判据红了更危险。
    sys.path.insert(0, str(REPO))
DAEMON = REPO / "king_agent_daemon.py"
CHECKS = REPO / "daemon" / "patrol_impl" / "_checks.py"
DOC = REPO / "docs" / "platform" / "PATROL_TASKS_REF.md"

# 巡逻函数散落在多个落点：`_checks.py` 是主集合；调度-审校长跑与 NSSM 端口探活
# 各在自己的模块里。只量 `_checks.py` 会把后两条误记成"未自报编号的孤儿"——那是
# 尺子的问题，不是函数的问题。这里显式列出自称来源；排班真源仍只有 daemon。
DECLARATION_SOURCES = (
    CHECKS,
    REPO / "daemon" / "dispatch_review_longrun.py",
    REPO / "daemon" / "health.py",
)

# 函数定义面：daemon 包 + 根 daemon。注册表里的 owner/impl 必须真的存在，
# 否则就是"账上有、代码无"的假编号。
DEFINITION_ROOTS = (REPO / "daemon", DAEMON)


def _registry():
    """编号分配真源（W5a）：`scripts/governance/patrol_registry.py`。"""
    from scripts.governance import patrol_registry

    return patrol_registry


def _read(p: Path) -> str:
    return io.open(p, encoding="utf-8", errors="replace").read()


def scheduled_calls(daemon_src: str | None = None) -> set[str]:
    """daemon 主循环里**真正被调用**的 `_patrol_*` 函数名（AST 调用点，不看注释）。"""
    src = _read(DAEMON) if daemon_src is None else daemon_src
    tree = ast.parse(src)
    return {
        n.func.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id.startswith("_patrol_")
    }


def _declared_in_source(src: str, out: dict[str, int]) -> None:
    tree = ast.parse(src)
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("_patrol_"):
            continue
        doc = ast.get_docstring(node) or ""
        first = doc.strip().split("\n", 1)[0] if doc.strip() else ""
        m = re.match(r"PATROL-(\d+)\b", first.strip())
        if m:
            out[node.name] = int(m.group(1))


def declared_numbers(checks_src: str | None = None) -> dict[str, int]:
    """巡逻函数的自报编号 —— 只认 docstring **首行开头**的 `PATROL-N`。

    只取首行开头，是为了不把 docstring 里对别条巡逻的交叉引用（「错开 PATROL-22」）
    误当成自称。这条口径本身就是本审计的教训：一个字符串出现在哪里，决定它是不是声明。

    `checks_src` 只给单源（测试/负对照用）；缺省时扫 `DECLARATION_SOURCES` 全部落点。
    """
    out: dict[str, int] = {}
    if checks_src is not None:
        _declared_in_source(checks_src, out)
        return out
    for path in DECLARATION_SOURCES:
        if path.exists():
            _declared_in_source(_read(path), out)
    return out


def patrol_definitions() -> tuple[set[str], list[str]]:
    """daemon 包内定义的全部 `_patrol_*` 函数名 + AST 解析失败清单。

    为什么要扫定义面：只查"排班有号"会漏掉另一种假账 —— 注册表里写了
    `_patrol_foo`，代码里根本没这个函数。两边都量，编号才不是纸面编号。
    """
    names: set[str] = set()
    errors: list[str] = []
    paths: list[Path] = []
    for root in DEFINITION_ROOTS:
        if root.is_file():
            paths.append(root)
        else:
            paths.extend(sorted(root.rglob("*.py")))
    for path in paths:
        try:
            tree = ast.parse(_read(path))
        except SyntaxError as exc:
            errors.append(f"{path.relative_to(REPO).as_posix()}: {exc}")
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("_patrol_"):
                names.add(node.name)
    return names, errors


def doc_sections(doc_text: str | None = None) -> set[int]:
    """登记文档里有小节的编号（`### PATROL-N:`）。子条目/正文提及不算登记。"""
    src = _read(DOC) if doc_text is None else doc_text
    return {int(x) for x in re.findall(r"^### PATROL-(\d+):", src, re.M)}


def _claim_clash(decl: dict[str, int], reg_numbers: dict[str, int]) -> dict[str, list[str]]:
    """代码自称层面的同号异义。

    判据不是文件名后缀，而是注册表的显式登记：同一编号的多个自称者若全部落在
    同一个登记项（owner + impl）下，是同一件事的两层；否则就是撞车。
    """
    by_num: dict[int, list[str]] = defaultdict(list)
    for fn, num in decl.items():
        by_num[num].append(fn)
    clash: dict[int, list[str]] = {}
    for num, fns in by_num.items():
        claimants = sorted(fns)
        if len(claimants) <= 1:
            continue
        registered_owners = {reg_numbers.get(fn) for fn in claimants}
        if registered_owners == {num}:
            continue
        clash[num] = claimants
    return {str(k): v for k, v in sorted(clash.items())}


def _registry_number_clash(entries) -> dict[str, list[str]]:
    """注册表内同号重复分配（真源自身撞车）。"""
    by_num: dict[int, list[str]] = defaultdict(list)
    for e in entries:
        by_num[e.number].append(e.title)
    return {
        str(num): sorted(titles)
        for num, titles in sorted(by_num.items())
        if len(titles) > 1
    }


def divergence(daemon_src: str | None = None, checks_src: str | None = None,
               doc_text: str | None = None) -> dict:
    """量出全部差异。全部是**事实**，不含判断，供守卫与文档投影共用。

    参数只为测试/负对照注入；生产调用一律走真源文件。
    """
    called = scheduled_calls(daemon_src)
    decl = declared_numbers(checks_src)
    docs = doc_sections(doc_text)
    defined, definition_errors = patrol_definitions()
    reg = _registry()

    reg_numbers = reg.function_numbers()
    entries = reg.by_number()
    active = reg.active_numbers()
    active_owned = {e.owner for e in reg.active_entries() if e.owner}

    # 编号 -> 排班覆盖（只认注册表；自称不再决定"在岗"）
    scheduled_numbers = {reg_numbers[c] for c in called if c in reg_numbers}
    impl_functions = {impl for e in reg.ENTRIES for impl in e.impl}

    claims_deferred = []
    missing_claims = []
    for fn, number in sorted(reg_numbers.items()):
        if fn in decl:
            continue
        entry = entries[number]
        if entry.claim_deferred_file:
            claims_deferred.append({
                "function": fn,
                "number": number,
                "target": entry.claim_deferred_file,
                "reason": entry.claim_deferred_reason,
            })
        else:
            missing_claims.append(fn)

    doc_unknown = sorted(docs - set(entries))
    non_active_doc = sorted(
        n for n in docs
        if n in entries and entries[n].status != reg.ACTIVE
    )

    d = {
        # ── 兼容字段（旧 smoke/守卫仍读这些名字）──
        "scheduled_total": len(called),
        "declared_total": len(decl),
        "doc_total": len(docs),
        # 在岗 active 编号，但文档没有小节 → 投影债（不阻塞运行）
        "unregistered_in_doc": sorted(active - docs),
        # 文档有小节，但当前没有任何排班函数覆盖 → 可能是移交记录/按需工具
        "documented_not_scheduled": sorted(docs - scheduled_numbers),
        # 在排却没有编号（W5a 起以注册表为准）→ 编号体系外的孤儿
        "scheduled_without_number": sorted(called - set(reg_numbers)),
        # 有编号却没人排班（impl 由 owner 持锁调用，不算孤儿）
        "numbered_but_not_scheduled": sorted(
            fn for fn in reg_numbers
            if fn not in called and fn not in impl_functions
        ),
        # 注册表内同号重复分配
        "number_clash": _registry_number_clash(reg.ENTRIES),
        # ── 注册表侧（W5a 真源）──
        "registry_total": len(entries),
        "registry_active_total": len(active),
        "registry_summary": reg.summary(),
        "registry_violations": reg.violations(),
        "claim_clash": _claim_clash(decl, reg_numbers),
        "registry_claim_mismatch": [
            f"{fn}: doc=PATROL-{decl[fn]} registry=PATROL-{reg_numbers[fn]}"
            for fn in sorted(set(decl) & set(reg_numbers))
            if decl[fn] != reg_numbers[fn]
        ],
        "registry_claim_missing": missing_claims,
        "claims_deferred": claims_deferred,
        "unknown_claimants": sorted(fn for fn in decl if fn not in reg_numbers),
        "unregistered_in_registry": sorted(called - set(reg_numbers)),
        "unregistered_definitions": sorted(defined - set(reg_numbers)),
        "missing_definitions": sorted(set(reg_numbers) - defined),
        "inactive_but_scheduled": sorted(
            fn for fn in called
            if fn in reg_numbers
            and entries[reg_numbers[fn]].status != reg.ACTIVE
        ),
        "active_not_scheduled": sorted(active_owned - called),
        "definition_scan_errors": definition_errors,
        # ── 文档侧（投影面）──
        "doc_sections_unknown": doc_unknown,
        "doc_sections_non_active": non_active_doc,
    }

    projection = _doc_projection(d, _read(DOC) if doc_text is None else doc_text)
    d["doc_projection"] = projection
    d["doc_sync_pending"] = _doc_sync_pending(d, projection)
    return d


MD_BEGIN = "<!-- patrol-ledger:begin 由 scripts/governance/patrol_ledger.py --sync-doc 生成，勿手改 -->"
MD_END = "<!-- patrol-ledger:end -->"


def _normalize(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").strip().split("\n"))


def _extract_block(doc_text: str) -> str | None:
    """取出成对标记之间的投影块；标记缺失/错序返回 None（不猜、不补）。"""
    i, j = doc_text.find(MD_BEGIN), doc_text.find(MD_END)
    if i < 0 or j < 0 or j < i:
        return None
    return doc_text[i:j + len(MD_END)]


def _doc_projection(d: dict, doc_text: str) -> dict:
    current = _extract_block(doc_text)
    expected = render_block(d)
    return {
        "markers_present": current is not None,
        "in_sync": current is not None and _normalize(current) == _normalize(expected),
        "block_line_count": len(expected.splitlines()),
    }


def _doc_sync_pending(d: dict, projection: dict) -> dict | None:
    """文档是投影面：不同步不等于代码错，但必须显式登记目标文件与原因。

    `sections_missing` 只作为信息附上，不作为 pending 理由：投影块已带完整注册表
    表，文档窗口重刷一次即可覆盖全部 active 编号；遗留小节是历史展示债，不再要求
    逐条手抄。真正要求为 0 的是"幽灵小节"（文档写了注册表里没有的编号）。
    """
    reasons: list[str] = []
    if not projection["markers_present"]:
        reasons.append("projection_markers_missing")
    elif not projection["in_sync"]:
        reasons.append("projection_block_stale")
    if d["doc_sections_unknown"]:
        reasons.append(f"doc_sections_not_in_registry:{len(d['doc_sections_unknown'])}")
    if not reasons:
        return None
    try:
        target = DOC.relative_to(REPO).as_posix()
    except ValueError:
        target = str(DOC)
    return {
        "target": target,
        "reason": "; ".join(reasons),
        "reasons": reasons,
        "sections_missing": d["unregistered_in_doc"],
        "sections_unknown": d["doc_sections_unknown"],
        "action": "python scripts/governance/patrol_ledger.py --sync-doc",
    }


def render_block(d: dict) -> str:
    """把测量结果投影成登记文档里的覆盖度块。

    为什么投影而不是手写：本波已两次实测到"手抄的编号列表与真值差一条"
    （先写成 grep 版 4,5,…,30,31，AST 版实为 …,12,…,31）。凡数字进了文档而不带
    生成方式，它就是一份待腐的账。本块可一条命令重刷。

    块里带完整 active 表：文档窗口重刷后不必再手抄 20 个小节，编号/名称/执行者
    全部来自代码注册表，投影面与真源不会再各说各话。
    """
    reg = _registry()
    lst = d["unregistered_in_doc"]
    rows = [
        f"| PATROL-{e.number} | {e.status} | "
        f"{('`' + e.owner + '`') if e.owner else '-'} | "
        f"{e.period_cycles if e.period_cycles is not None else '-'} | {e.title} |"
        for e in sorted(reg.ENTRIES, key=lambda x: x.number)
    ]
    lines = [
        MD_BEGIN,
        "",
        f"> **本表覆盖度（由工具现算 · 注册表 active {d['registry_active_total']} / "
        f"实排 {d['scheduled_total']} / 本文档小节 {d['doc_total']}）**",
        ">",
        "> 编号的唯一分配真源是 `scripts/governance/patrol_registry.py`；本表是它的投影，"
        "不是分配表。未登记/撞车由测试直接判红，不靠本块文字提醒。",
        ">",
        f"> · **注册表 active 但本文档无小节**（{len(lst)} 条）："
        f"`{', '.join('PATROL-' + str(n) for n in lst) or '无'}`",
        f"> · **本文档登记但当前不排班**（{len(d['documented_not_scheduled'])} 条）："
        f"`{', '.join('PATROL-' + str(n) for n in d['documented_not_scheduled']) or '无'}`"
        " —— 含已移交/按需记录，**不等于错**，但要能解释",
        f"> · **本文档出现注册表外编号**（{len(d['doc_sections_unknown'])} 条）："
        f"`{', '.join('PATROL-' + str(n) for n in d['doc_sections_unknown']) or '无'}`"
        " —— 幽灵账，必须为 0",
        f"> · **注册表内同号重复**：`{json.dumps(d['number_clash'], ensure_ascii=False) if d['number_clash'] else '无'}`",
        f"> · **代码自称同号异义**：`{json.dumps(d['claim_clash'], ensure_ascii=False) if d['claim_clash'] else '无'}`",
        ">",
        "| 编号 | 状态 | 排班入口 | 周期(cycles) | 名称 |",
        "|---|---|---|---|---|",
        *rows,
        "",
        "> 重刷：`python scripts/governance/patrol_ledger.py --sync-doc`；"
        "口径与理由写在该文件头部 docstring（为何走 AST 而不走 grep）。",
        "",
        MD_END,
    ]
    return "\n".join(lines)


def sync_doc(block: str, write: bool = True) -> int:
    """在成对标记之间替换投影块；标记不存在则报错而**不静默追加**（静默追加会造双份）。"""
    raw = io.open(DOC, encoding="utf-8", newline="").read()
    nl = "\r\n" if "\r\n" in raw else "\n"
    t = raw.replace("\r\n", "\n")
    i, j = t.find(MD_BEGIN), t.find(MD_END)
    if i < 0 or j < 0 or j < i:
        raise RuntimeError(
            "PATROL_TASKS_REF.md 里找不到成对的 patrol-ledger 标记 —— 拒绝静默追加。\n"
            f"  begin@{i} end@{j}；请先确认文档没被手工删改坏标记。")
    new = t[:i] + block + t[j + len(MD_END):]
    if write and new != t:
        io.open(DOC, "w", encoding="utf-8", newline="").write(new.replace("\n", nl))
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="巡逻台账测量（只读）")
    ap.add_argument("--json", action="store_true", help="输出机读 JSON")
    ap.add_argument("--markdown", action="store_true", help="输出登记文档用的投影块")
    ap.add_argument("--sync-doc", action="store_true",
                    help="把投影块写回 PATROL_TASKS_REF.md 的成对标记之间（幂等）")
    a = ap.parse_args(argv)
    d = divergence()
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    if a.markdown or a.sync_doc:
        block = render_block(d)
        if a.sync_doc:
            n = sync_doc(block)
            print(f"{'已更新' if n else '无变化（幂等）'} {DOC.name} 标记块 x{n}")
        else:
            print(block)
        return 0
    print(f"daemon 实排 {d['scheduled_total']} 个巡逻函数 | "
          f"代码自报 {d['declared_total']} | 注册表 {d['registry_total']} "
          f"(active {d['registry_active_total']}) | 文档小节 {d['doc_total']}")
    for key, label in [
        ("unregistered_in_doc", "注册表 active 但文档无小节"),
        ("documented_not_scheduled", "文档登记但当前不排班"),
        ("scheduled_without_number", "在排但注册表无号"),
        ("numbered_but_not_scheduled", "有号却无人排班"),
        ("unregistered_in_registry", "在排但注册表未登记"),
        ("unregistered_definitions", "已定义但注册表未登记"),
        ("missing_definitions", "注册表登记但代码无此函数"),
        ("inactive_but_scheduled", "非 active 却仍在排班"),
        ("active_not_scheduled", "注册表 active 却不在排班"),
        ("unknown_claimants", "自称编号但注册表无此函数"),
        ("registry_claim_missing", "注册表有号但函数未自称"),
    ]:
        v = d[key]
        print(f"  {label}: {len(v)} 条" + (f"  {v}" if v else ""))
    print(f"  注册表内同号重复: {d['number_clash'] or '无'}")
    print(f"  代码自称同号异义: {d['claim_clash'] or '无'}")
    if d["registry_claim_mismatch"]:
        print(f"  自称≠登记（{len(d['registry_claim_mismatch'])} 条）: {d['registry_claim_mismatch']}")
    if d["claims_deferred"]:
        print(f"  他窗待补自称（{len(d['claims_deferred'])} 条）: "
              f"{[x['function'] for x in d['claims_deferred']]}")
    for item in d["registry_violations"]:
        print(f"  注册表违规: {item}")
    for item in d["definition_scan_errors"]:
        print(f"  定义面解析失败: {item}")
    if d["doc_sync_pending"]:
        p = d["doc_sync_pending"]
        print(f"  文档待同步: {p['target']} ({p['reason']})")
    else:
        print("  文档投影: 已同步")
    return 0


if __name__ == "__main__":
    sys.exit(main())