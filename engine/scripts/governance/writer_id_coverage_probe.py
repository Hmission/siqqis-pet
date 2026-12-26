"""Writer-ID 覆盖探针 —— 把 L14-01 元教训固化为代码级治理。

**第十一班 §16.1 立项**。源于第九班 meta-lesson L14-01：
> "subprocess 边界显式设 env ≠ 同进程 import 显式 —— 任何 `os.getenv('X', default)`
>  读取点都要问：X 是谁负责 set 的？是我本函数里 set，还是依赖父进程？父进程依赖 = 跨进程契约 = 必须显式"

**探针关注三种漂移**：

1. **孤儿读取点（reader_without_setdefault）** —— 有 py 文件读 SIQQIS_WRITER_ID，
   但该文件本身不 setdefault，且不在已知"被主进程 setdefault 守护"的豁免列表中 → warn

2. **同进程赋值缺 finally 恢复（inprocess_assign_without_restore）** —— 函数内
   `os.environ["SIQQIS_WRITER_ID"] = X` 但没有配对的 pop / 赋回原值 →
   会污染父进程后续所有同进程调用 → warn（L14-01 配套防御：即便设了也要清）

3. **writer_id 字面量拼写漂移（writer_id_literal_drift）** —— 扫所有
   `"SIQQIS_WRITER_ID" = X` 的赋值字面量，统计其命名规范：
   - 应当是小写 + 下划线 snake_case（如 `daemon_patrol_chain_health`）
   - 不应是临时字符串（如 `"test"`, `"foo"`）
   - 报告命名分布供审计

**非目标**：
- 不阻断 CI（只 warn，不 fail）
- 不检测 subprocess env 字典是否命中 key（字符串启发式难完美，留人工审计）
- 不强制所有读取点都 setdefault（daemon 子模块由 root setdefault 守护）

**集成**：纳入 `governance_health_check.full` 模式（frequency 低，开销 <0.2s）。

见 SESSION_TECH_DEBT_LEDGER §16.1 与 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 v1.7。
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Any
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

WRITER_ID_KEY = "SIQQIS_WRITER_ID"

# 扫描范围（相对 PROJECT_ROOT）
SCAN_DIRS = ["api", "daemon", "king_console", "king_agent_daemon.py", "scripts", "services", "database"]

# 豁免：这些文件就算只读不 setdefault，也是安全的（它们作为 daemon 子模块，
# 被 king_agent_daemon.py 或子进程入口的显式 SIQQIS_WRITER_ID 守护）。
# 豁免必须**明确记录豁免理由**（可审计）—— 不允许隐式豁免。
READER_EXEMPTION_REASONS: dict[str, str] = {
    # 治理脚本是 subprocess 入口，caller 都已显式传 env（第七班覆盖全）
    "scripts/governance/governance_health_check.py": "subprocess-entry: callers always pass SIQQIS_WRITER_ID explicitly (第七班 full writer_id coverage)",
    # 盲区探针也是 subprocess 入口 + 审计 readonly
    "scripts/governance/blind_spot_probe.py": "audit-readonly: reads env to tag audit events, doesn't drive logic",
    # daemon 子模块：read 仅用于 save→override→finally-restore 的防御周期；
    # 进程根 setdefault 由 king_agent_daemon.py 守护（见 KNOWN_ROOT_SETDEFAULTS）
    "daemon/governance.py": "daemon-submodule: guarded by king_agent_daemon_main setdefault; "
    "reader is part of save/restore finally pattern (_prev_wid), not a consumer of env as source-of-truth",
}

# 已知 root setdefault 点（长期运行进程的"进程根"入口）
KNOWN_ROOT_SETDEFAULTS = {
    "king_agent_daemon.py": "king_agent_daemon_main",
}

# 排除路径（不扫这些）
EXCLUDE_PARTS = (
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "_tmp_",
    "_archive",
    "agent-transcripts",
    "mcps",
)

# 第十三班战二（§18.2）：豁免 hot-reload —— config/governance_exemptions.yaml
# 每次探针入口调用都重新读 yaml，改豁免不用改 py 代码。
GOVERNANCE_EXEMPTION_YAML = PROJECT_ROOT / "config" / "governance_exemptions.yaml"


def _load_exemptions_from_yaml(yaml_key: str, fallback: dict[str, str]) -> dict[str, str]:
    """读 yaml 豁免表并与 fallback 合并（yaml 覆盖 fallback）。

    读失败的各种场景都兜底回 fallback（保持 pre-yaml 时代兼容）：
    - PyYAML 未安装
    - yaml 文件不存在
    - yaml 解析失败 / 结构异常
    - key 对应的表不是 dict / 值为空字符串（无审计字符串）

    **hot-reload 语义**：每次调用重新读，不做 lru_cache —— 值班人编辑
    yaml 后无需重启 daemon / 重新 import。读 + 解析耗时典型 ~1ms。
    """
    try:
        import yaml  # noqa: F401 - lazy import
    except ImportError:
        return dict(fallback)
    if not GOVERNANCE_EXEMPTION_YAML.exists():
        return dict(fallback)
    try:
        data = yaml.safe_load(GOVERNANCE_EXEMPTION_YAML.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 — 探针不能被配置文件问题阻塞
        return dict(fallback)
    table = data.get(yaml_key)
    if not isinstance(table, dict):
        return dict(fallback)
    clean: dict[str, str] = {}
    for k, v in table.items():
        if not isinstance(k, str) or not isinstance(v, str):
            continue
        v_stripped = v.strip()
        if not v_stripped:
            continue  # 空值 = 隐性豁免，拒绝
        clean[k] = v_stripped
    merged = dict(fallback)
    merged.update(clean)
    return merged


def _iter_py_files() -> list[Path]:
    out: list[Path] = []
    for entry in SCAN_DIRS:
        p = PROJECT_ROOT / entry
        if p.is_file() and p.suffix == ".py":
            out.append(p)
            continue
        if not p.is_dir():
            continue
        for f in p.rglob("*.py"):
            if any(part.startswith(EXCLUDE_PARTS) for part in f.parts):
                continue
            out.append(f)
    return out


def _rel(p: Path) -> str:
    """跨平台统一用 POSIX 风格相对路径（Windows 下 Path.relative_to 默认用 backslash）。"""
    try:
        r = p.relative_to(PROJECT_ROOT)
        return r.as_posix()
    except ValueError:
        return str(p).replace("\\", "/")


def _is_os_environ_access(node: ast.AST, attr: str) -> bool:
    """检查节点是否是 `os.environ.<attr>`。"""
    return (
        isinstance(node, ast.Attribute)
        and node.attr == attr
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "environ"
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id in ("os", "_os", "_os_audit", "_os_gov")
    )


def _is_os_getenv(node: ast.AST) -> bool:
    """检查节点是否是 `os.getenv`。"""
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "getenv"
        and isinstance(node.value, ast.Name)
        and node.value.id in ("os", "_os", "_os_audit", "_os_gov")
    )


def _first_str_arg(call: ast.Call) -> str | None:
    if not call.args:
        return None
    a = call.args[0]
    if isinstance(a, ast.Constant) and isinstance(a.value, str):
        return a.value
    return None


def _subscript_key(node: ast.Subscript) -> str | None:
    """提取 ``foo[...]`` 的静态字符串 key。

    兼容 py3.8（slice 外包 ``ast.Index``）与 py3.9+（slice 直接是值节点）。
    踩过的坑 / 修复的 bug（第十一班 §16.2 L15-04）：

    ``getattr(node.slice, "value", node.slice)`` 看似向后兼容，实际在 py3.9+
    把 ``ast.Constant`` 当成 ``ast.Index`` 处理，取到的是 **字面量值**（str）
    而非节点 —— 随后 ``isinstance(..., ast.Constant)`` 恒假 → 漏识别所有
    ``os.environ["X"] = Y`` 赋值点。显式走分支判断才是正确做法。
    """
    sl: ast.AST = node.slice
    if isinstance(sl, ast.Index):  # py3.8 legacy wrapper
        sl = sl.value  # type: ignore[attr-defined]
    if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
        return sl.value
    return None


def _build_parent_map(tree: ast.AST) -> dict[int, ast.AST]:
    """单次 walk 构造 ``{id(child): parent}`` 映射。

    第十三班战一 · O(n²) → O(n) 优化。
    调用点都改成 ``_enclosing(parent_map, node, T)`` 向上查找，避免重复
    ``ast.walk(subtree)``；实测 p50 从 441ms 降到 ~XXms（见 §18.1）。
    """
    pm: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            pm[id(child)] = parent
    return pm


def _enclosing(
    parent_map: dict[int, ast.AST],
    node: ast.AST,
    types: type | tuple[type, ...],
) -> ast.AST | None:
    """沿 parent_map 上溯找最内层 types 类型祖先；找不到返回 None。"""
    cur = parent_map.get(id(node))
    while cur is not None:
        if isinstance(cur, types):
            return cur
        cur = parent_map.get(id(cur))
    return None


def _find_enclosing_function(
    tree: ast.AST,
    target: ast.AST,
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """**Deprecated (kept for backwards compat)**。

    第十三班战一前的 O(F × N) 暴力实现；新代码请走 ``_build_parent_map``
    + ``_enclosing``。保留此函数是为了给外部调用（若将来有）一个不破坏
    签名的过渡 —— 内部实现已切成 parent-map 版，零行为差异。
    """
    parent_map = _build_parent_map(tree)
    result = _enclosing(parent_map, target, (ast.FunctionDef, ast.AsyncFunctionDef))
    return result  # type: ignore[return-value]


def _assign_inside_try_body(
    parent_map: dict[int, ast.AST],
    assign_node: ast.Assign,
) -> ast.Try | None:
    """若 assign 在某 ast.Try 的 **body** 直接或嵌套子树内（不在 handlers/finalbody/orelse），
    返回最内层那个 Try；否则 None。

    用于 strict 模式：`override 必须在 try.body 子树内`—— 否则 override 与
    try 之间可能有未保护的语句（或 override 本身紧跟 return 后 finally 无机
    会跑）。
    """
    cur = parent_map.get(id(assign_node))
    child = assign_node
    while cur is not None:
        if isinstance(cur, ast.Try):
            # 判断 child 落在 cur.body 列表里的某个子树
            for body_stmt in cur.body:
                if child is body_stmt or any(n is child for n in ast.walk(body_stmt)):
                    return cur
            return None  # 落在 handlers/finalbody/orelse → 不算
        child = cur
        cur = parent_map.get(id(cur))
    return None


def _detect_assigns_without_restore(
    tree: ast.AST,
    assigns: list[dict[str, Any]],
    assign_nodes: list[ast.Assign],
    parent_map: dict[int, ast.AST] | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """**AST-based** restore 检测（第十二班战三 · 替换原 regex heuristic）。

    对每一个 ``os.environ["SIQQIS_WRITER_ID"] = X`` 赋值节点：

    1. 若在模块顶层（无 enclosing function）→ 永久污染父进程 env，**always warn**
    2. 否则扫该函数内**晚于 override lineno** 的：
       - ``os.environ.pop("SIQQIS_WRITER_ID", ...)`` 调用，或
       - ``os.environ["SIQQIS_WRITER_ID"] = X`` 赋值（restore）
       任一命中 → 视为已配对恢复（ok）。
       若都无 → warn（env 会在函数返回后污染父进程）。

    **精度提升**（战三升级点）：
    - 过去：regex 看"函数体内是否含 `_prev_wid` 字样" —— 任何人改变量名
      （如 ``saved_wid`` / ``_pre_env_val``）即告失效。
    - 现在：AST 直接查 **控制流里的恢复语句**，与变量名无关。pattern
      ``save prev; override; try: ... finally: restore`` 与
      ``try: save+override; ... finally: restore`` 两种写法都被识别。

    **已知局限**（下一班可继续精化）：
    - 若 restore 在分支里但分支永远走不到（如 `if False: pop`）—— 本启发式
      仍视为 ok。检测无效分支需数据流分析，超出本探针范围。
    - 若函数中途 `raise` 且没有包在 try/finally 里，override 依然泄漏 ——
      行序启发式看不出。需增一道"override 必须在 try.body 内"的严格模式，
      留作 ``strict=True`` 开关。
    """
    warns: list[dict[str, Any]] = []
    pm = parent_map if parent_map is not None else _build_parent_map(tree)
    for a, an in zip(assigns, assign_nodes):
        if not a.get("in_function"):
            warns.append(
                {
                    **a,
                    "reason": "module-level assign (mutates global env permanently)",
                    "detector": "ast-v2",
                }
            )
            continue

        func = _enclosing(pm, an, (ast.FunctionDef, ast.AsyncFunctionDef))
        if func is None:
            continue

        restore_linenos: list[int] = []
        for sub in ast.walk(func):
            if sub is an:
                continue
            if sub.__class__.__name__ == "Call" and isinstance(sub, ast.Call):
                if _is_os_environ_access(sub.func, "pop") and _first_str_arg(sub) == WRITER_ID_KEY:
                    if getattr(sub, "lineno", 0) > an.lineno:
                        restore_linenos.append(sub.lineno)
                    continue
            if isinstance(sub, ast.Assign):
                for target in sub.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Attribute)
                        and target.value.attr == "environ"
                        and isinstance(target.value.value, ast.Name)
                        and target.value.value.id in ("os", "_os", "_os_audit", "_os_gov")
                        and _subscript_key(target) == WRITER_ID_KEY
                        and getattr(sub, "lineno", 0) > an.lineno
                    ):
                        restore_linenos.append(sub.lineno)
                        break

        if not restore_linenos:
            warns.append(
                {
                    **a,
                    "reason": "no os.environ.pop/re-assign for SIQQIS_WRITER_ID "
                    "found later in function — env mutation leaks on return",
                    "detector": "ast-v2",
                    "function": func.name,
                }
            )
            continue

        # strict 模式附加：override 必须在 ast.Try.body 子树里，否则提示
        if strict:
            try_node = _assign_inside_try_body(pm, an)
            if try_node is None:
                warns.append(
                    {
                        **a,
                        "severity": "info",
                        "reason": "strict: override not inside any try.body — "
                        "works today but fragile if code between override "
                        "and restore can raise",
                        "detector": "ast-v2-strict",
                        "function": func.name,
                    }
                )
    return warns


def _analyze_file(path: Path, strict: bool = False) -> dict[str, Any]:
    """返回单个 py 文件的 writer_id 覆盖情况。"""
    try:
        src = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    if WRITER_ID_KEY not in src:
        return {}
    try:
        tree = ast.parse(src, str(path))
    except SyntaxError:
        return {"parse_error": True, "path": _rel(path)}

    readers: list[dict[str, Any]] = []
    setdefaults: list[dict[str, Any]] = []
    assigns: list[dict[str, Any]] = []
    assign_nodes: list[ast.Assign] = []  # 供 AST-based restore 检测（战三升级）
    subprocess_env_writes: list[dict[str, Any]] = []

    # 第十三班战一：O(F × N) → O(N) · 单次 parent map 给 restore 检测 & 函数归属共用
    parent_map = _build_parent_map(tree)

    def _func_of(node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        return _enclosing(  # type: ignore[return-value]
            parent_map,
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef),
        )

    for node in ast.walk(tree):
        # (a) 读取点：os.getenv("SIQQIS_WRITER_ID", ...) / os.environ.get("SIQQIS_WRITER_ID", ...)
        if isinstance(node, ast.Call):
            func = node.func
            key = _first_str_arg(node)
            if key == WRITER_ID_KEY:
                if _is_os_getenv(func) or _is_os_environ_access(func, "get"):
                    readers.append(
                        {
                            "line": node.lineno,
                            "col": node.col_offset,
                            "call": "getenv" if _is_os_getenv(func) else "environ.get",
                        }
                    )
                elif _is_os_environ_access(func, "setdefault"):
                    setdefaults.append({"line": node.lineno, "col": node.col_offset})
                elif _is_os_environ_access(func, "pop"):
                    # pop 表示**清理**赋值，配对 inprocess_assign
                    # 记录供后续 restore 检测
                    pass

        # (b) 赋值点：os.environ["SIQQIS_WRITER_ID"] = X
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Attribute)
                    and target.value.attr == "environ"
                    and isinstance(target.value.value, ast.Name)
                    and target.value.value.id in ("os", "_os", "_os_audit", "_os_gov")
                ):
                    key = _subscript_key(target)
                    if key == WRITER_ID_KEY:
                        func = _func_of(node)
                        # 值类型区分 override（字符串字面量）vs restore（Name / 其他）
                        # L15-05 精化：restore 本身也是 assign 但不是治理对象
                        is_override = isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                        assigns.append(
                            {
                                "line": node.lineno,
                                "in_function": func.name if func else None,
                                "kind": "override" if is_override else "restore",
                            }
                        )
                        if is_override:
                            assign_nodes.append(node)

                # subprocess env 字典：{**os.environ, "SIQQIS_WRITER_ID": "xxx"}
                # 这种通常是赋值给 _env / _run_env 变量再传 subprocess.run(env=...)

        # (c) subprocess env 字典：形如 {**os.environ, "SIQQIS_WRITER_ID": "xxx"} 或单独 assign
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if (
                    isinstance(k, ast.Constant)
                    and k.value == WRITER_ID_KEY
                    and isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                ):
                    subprocess_env_writes.append(
                        {
                            "line": node.lineno,
                            "value": v.value,
                        }
                    )

        # 还有一种：_env["SIQQIS_WRITER_ID"] = spec["writer_id"]
        # 这里 _env 是预先构造的 dict，赋值时不是 os.environ
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id in ("_env", "_run_env", "_gov_env", "_kg_env")
                ):
                    key = _subscript_key(target)
                    if key == WRITER_ID_KEY:
                        value_hint = None
                        if isinstance(node.value, ast.Constant):
                            value_hint = node.value.value
                        elif isinstance(node.value, ast.Subscript):
                            value_hint = "<from_spec>"
                        subprocess_env_writes.append(
                            {
                                "line": node.lineno,
                                "value": value_hint,
                                "via": "env_dict",
                            }
                        )

    override_meta = [a for a in assigns if a.get("kind") == "override"]
    assigns_without_restore: list[dict[str, Any]] = _detect_assigns_without_restore(
        tree,
        override_meta,
        assign_nodes,
        parent_map=parent_map,
        strict=strict,
    )

    return {
        "path": _rel(path),
        "readers": readers,
        "setdefaults": setdefaults,
        "assigns": assigns,
        "assigns_without_restore": assigns_without_restore,
        "subprocess_env_writes": subprocess_env_writes,
    }


def _literal_naming_check(value: str | None) -> str | None:
    """返回 None 表示 OK，字符串表示漂移原因。"""
    if value is None or value == "<from_spec>":
        return None
    if not isinstance(value, str):
        return None
    # 合理：snake_case 小写字母 / 数字 / 下划线 / 连字符，至少 5 字符
    if not re.match(r"^[a-z][a-z0-9_-]{4,}$", value):
        return f"bad naming: {value!r} (expect snake_case length>=5)"
    # 临时/测试字符串 blacklist
    blacklist = {"test", "foo", "bar", "tmp", "xxx", "debug", "todo"}
    if value.lower() in blacklist or value.lower().startswith(("tmp_", "test_")):
        return f"placeholder value: {value!r}"
    return None


def writer_id_coverage(strict: bool = False) -> dict[str, Any]:
    """核心探测函数：扫全项目 + 返回 JSON 可序列化报告。

    :param strict: True 开启严格模式，附加 "override 必须在 try.body 子树里"
        的建议（severity="info"，不改 status）。默认 False 维持 full
        模式常态 pass。
    """
    files_report: list[dict[str, Any]] = []
    total_readers = 0
    total_setdefaults = 0
    total_assigns = 0
    total_subprocess_writes = 0

    orphan_readers: list[dict[str, Any]] = []
    inprocess_assign_without_restore: list[dict[str, Any]] = []
    literal_drift: list[dict[str, Any]] = []
    root_setdefault_entries: list[dict[str, Any]] = []
    strict_info: list[dict[str, Any]] = []  # 第十三班战三 · strict 模式 info 级建议

    # 第十三班战二：hot-reload 豁免 yaml（fallback py 默认）
    effective_exemptions = _load_exemptions_from_yaml(
        "writer_id_reader_exemption",
        READER_EXEMPTION_REASONS,
    )

    for f in _iter_py_files():
        r = _analyze_file(f, strict=strict)
        if not r:
            continue
        files_report.append(r)
        if r.get("parse_error"):
            continue

        file_rel = r["path"]
        readers = r.get("readers") or []
        setdefaults = r.get("setdefaults") or []
        assigns = r.get("assigns") or []
        sp_writes = r.get("subprocess_env_writes") or []
        no_restore = r.get("assigns_without_restore") or []

        total_readers += len(readers)
        total_setdefaults += len(setdefaults)
        total_assigns += len(assigns)
        total_subprocess_writes += len(sp_writes)

        # 孤儿读取点判断（豁免表来自 effective_exemptions = yaml ∪ py-fallback）
        if readers and not setdefaults:
            if file_rel not in effective_exemptions:
                orphan_readers.append(
                    {
                        "path": file_rel,
                        "reader_count": len(readers),
                        "reader_lines": [rd["line"] for rd in readers],
                        "hint": "add os.environ.setdefault('SIQQIS_WRITER_ID', ...) at module top, "
                        "or add entry to config/governance_exemptions.yaml:"
                        "writer_id_reader_exemption with justification",
                    }
                )

        # setdefault 登记
        for sd in setdefaults:
            root_setdefault_entries.append({"path": file_rel, "line": sd["line"]})

        # 赋值缺 finally restore（warn） / strict 模式下 try.body 外（info）
        for a in no_restore:
            if a.get("severity") == "info":
                strict_info.append({"path": file_rel, **a})
            else:
                inprocess_assign_without_restore.append({"path": file_rel, **a})

        # 字面量命名漂移
        for w in sp_writes:
            drift = _literal_naming_check(w.get("value"))
            if drift:
                literal_drift.append({"path": file_rel, "line": w["line"], "reason": drift})

    # 整体判定
    warn_count = len(orphan_readers) + len(inprocess_assign_without_restore) + len(literal_drift)
    status = "pass" if warn_count == 0 else "warn"

    return {
        "check": "writer_id_coverage",
        "status": status,
        "summary": {
            "files_scanned": len(files_report),
            "total_readers": total_readers,
            "total_setdefaults": total_setdefaults,
            "total_inprocess_assigns": total_assigns,
            "total_subprocess_writes": total_subprocess_writes,
            "orphan_readers_count": len(orphan_readers),
            "inprocess_assign_without_restore_count": len(inprocess_assign_without_restore),
            "literal_drift_count": len(literal_drift),
            "warn_total": warn_count,
            "strict_info_count": len(strict_info),
            "strict_mode": bool(strict),
        },
        "orphan_readers": orphan_readers,
        "inprocess_assign_without_restore": inprocess_assign_without_restore,
        "literal_drift": literal_drift,
        "strict_info": strict_info,
        "root_setdefaults": root_setdefault_entries,
        "reader_exemptions_registered": list(effective_exemptions.keys()),
        "reader_exemptions_source": ("yaml+py-fallback" if GOVERNANCE_EXEMPTION_YAML.exists() else "py-fallback-only"),
    }


def main() -> int:
    strict = "--strict" in sys.argv
    result = writer_id_coverage(strict=strict)
    if "--json" in sys.argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result["summary"]
        mode_tag = " (STRICT)" if s.get("strict_mode") else ""
        print(f"[writer_id_coverage]{mode_tag} status={result['status']}")
        print(
            f"  files_scanned={s['files_scanned']}  "
            f"readers={s['total_readers']}  setdefaults={s['total_setdefaults']}  "
            f"inprocess_assigns={s['total_inprocess_assigns']}  "
            f"subprocess_writes={s['total_subprocess_writes']}"
        )
        print(
            f"  warnings: orphan_readers={s['orphan_readers_count']}  "
            f"no_restore={s['inprocess_assign_without_restore_count']}  "
            f"literal_drift={s['literal_drift_count']}"
            + (f"  strict_info={s['strict_info_count']}" if s.get("strict_mode") else "")
        )

        if result.get("orphan_readers"):
            print("\nOrphan readers（读 SIQQIS_WRITER_ID 但不 setdefault，且无豁免登记）：")
            for o in result["orphan_readers"]:
                print(f"  {o['path']}:{o['reader_lines']}  hint: {o['hint'][:80]}")
        if result.get("inprocess_assign_without_restore"):
            print("\n同进程赋值缺 finally 恢复：")
            for a in result["inprocess_assign_without_restore"]:
                print(
                    f"  {a['path']}:L{a.get('line')}  in {a.get('in_function','<module>')}  " f"reason: {a['reason']}"
                )
        if result.get("literal_drift"):
            print("\nwriter_id 字面量命名漂移：")
            for d in result["literal_drift"]:
                print(f"  {d['path']}:L{d['line']}  {d['reason']}")
        if result.get("strict_info"):
            print("\n[strict] override 未在 try.body 子树内（info · 不改 status）：")
            for x in result["strict_info"]:
                print(f"  {x['path']}:L{x.get('line')}  in {x.get('in_function','<module>')}")

        if result["status"] == "pass":
            print("\n所有读取点都有 setdefault 守护 或豁免登记；零漂移。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
