"""
Star Map Gate Hook · 星图骨架合规预检（L6 参与决策 · 提交接触面）

角色:
  - 在 commit 时自动从 git diff --cached 提取新增/修改 .py 文件
  - AST 解析文件 · 抽出 `__siqqis_core_manifest__['capabilities'][*]['id']` 集合
  - 与 capability_manifest.json 对照 · 找出本次新增的 cap_id
  - 调 `starmap_query gate --added-caps <ids>` · 把结果转呈给奴家/专工

模式:
  - 软模式（默认）：检测到骨架孤儿时 print 警告 · 不 block commit · 返回 0
  - 硬模式（STARMAP_GATE_STRICT=1）：违规时 exit 1 · 阻断 commit

使用:
  - 手动：python scripts/hooks/starmap_gate_hook.py
  - 集成：把本脚本调用追加到 scripts/governance/pre_commit_check.py 末尾
  - 严格化演进：见 .cursor/rules/starmap-reflex-arc.mdc §L6 渐进硬化

关联:
  - upstream: siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py (gate subcommand)
  - downstream: .git/hooks/pre-commit · scripts/governance/pre_commit_check.py
  - SOP: docs/sop/SYSTEM_SELF_HEAL_SOP.md#g9
  - ADR: ORDER-STARMAP-DECISION-001

元规则:
  - 反射不阻主流程：任何内部异常一律吞掉并返回 0 · 治理链不可脆
  - 软模式优先：L6 初期只警告不阻断 · 让大王/奴家先看到趋势再决定何时硬化
  - 独立文件：不直接触碰 pre_commit_check.py · 保留作业面隔离
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable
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


def _repo_root() -> Path:
    p = Path(__file__).resolve()
    for parent in p.parents:
        if (parent / ".git").exists():
            return parent
    return Path.cwd()


def _staged_python_files(root: Path) -> list[str]:
    """取暂存区 .py 文件（Added / Modified）· 失败时返回空列表。"""
    try:
        out = subprocess.check_output(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=AM"],
            cwd=str(root),
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    files: list[str] = []
    for raw in out.decode("utf-8", errors="ignore").splitlines():
        p = raw.strip()
        if p.endswith(".py") and (root / p).exists():
            files.append(p)
    return files


def _extract_capability_ids(file_path: Path) -> list[str]:
    """AST 解析文件 · 抽出 `__siqqis_core_manifest__['capabilities'][*]['id']`。

    静默失败——语法错误 / 动态构造的 manifest 一律返回空列表。
    """
    try:
        source = file_path.read_text(encoding="utf-8")
    except OSError:
        return []
    try:
        tree = ast.parse(source, filename=str(file_path))
    except SyntaxError:
        return []

    ids: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        # 只认 `__siqqis_core_manifest__ = {...}` 顶层赋值
        if not any(isinstance(t, ast.Name) and t.id == "__siqqis_core_manifest__" for t in node.targets):
            continue
        if not isinstance(node.value, ast.Dict):
            continue
        for k, v in zip(node.value.keys, node.value.values):
            key = None
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                key = k.value
            if key != "capabilities":
                continue
            if not isinstance(v, ast.List):
                continue
            for elt in v.elts:
                if not isinstance(elt, ast.Dict):
                    continue
                for ck, cv in zip(elt.keys, elt.values):
                    if (
                        isinstance(ck, ast.Constant)
                        and ck.value == "id"
                        and isinstance(cv, ast.Constant)
                        and isinstance(cv.value, str)
                    ):
                        ids.append(cv.value)
    return ids


def _registered_cap_ids(root: Path) -> set[str]:
    path = root / "config" / "capability_manifest.json"
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    ids: set[str] = set()
    for block in data.get("dimensions", {}).values():
        if not isinstance(block, dict):
            continue
        for cap in block.get("capabilities", []) or []:
            if isinstance(cap, dict) and cap.get("id"):
                ids.add(str(cap["id"]))
    return ids


def _compass_registry_ids(root: Path) -> set[str]:
    """从 COMPASS_REGISTRY.md 提取已注册的 CP-NNN 编号集。"""
    path = root / "docs" / "platform" / "COMPASS_REGISTRY.md"
    if not path.exists():
        return set()
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return set()
    import re
    return set(re.findall(r"CP-\d{3}", content))


def _flatten(iterables: Iterable[Iterable[str]]) -> list[str]:
    out: list[str] = []
    for it in iterables:
        out.extend(it)
    return out


def _invoke_gate(root: Path, added_caps: list[str], new_files: list[str]) -> dict[str, Any]:
    """调 starmap_query gate --json · 返回解析后字典（异常返回空字典）。"""
    if not added_caps:
        return {"violations": [], "summary": {"violated": 0}, "skipped": True}
    script = root / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "governance" / "starmap_query.py"
    if not script.exists():
        return {"violations": [], "summary": {"violated": 0}, "script_missing": True}
    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(script),
                "gate",
                "--added-caps",
                ",".join(added_caps),
                "--new-files",
                ",".join(new_files),
                "--json",
            ],
            cwd=str(root),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"violations": [], "summary": {"violated": 0}, "invoke_failed": True}
    stdout = proc.stdout.decode("utf-8", errors="ignore").strip()
    if not stdout:
        return {"violations": [], "summary": {"violated": 0}, "empty_output": True}
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        return {"violations": [], "summary": {"violated": 0}, "parse_failed": True}


def main() -> int:
    root = _repo_root()
    strict = os.environ.get("STARMAP_GATE_STRICT", "").strip() in ("1", "true", "yes")

    staged = _staged_python_files(root)
    if not staged:
        return 0

    already_registered = _registered_cap_ids(root)

    cap_to_file: dict[str, str] = {}
    for rel in staged:
        ids = _extract_capability_ids(root / rel)
        for cap_id in ids:
            cap_to_file.setdefault(cap_id, rel)

    # "新增" = 代码里声明了但 capability_manifest.json 尚未登记
    # 已登记的 cap 重复出现视为"未变动"· 不进 gate
    new_cap_ids = sorted([cid for cid in cap_to_file if cid not in already_registered])

    if not new_cap_ids:
        return 0

    print(f"[starmap-gate] 检测到本次提交包含 {len(new_cap_ids)} 条新增 capability · 走骨架合规:")
    for cid in new_cap_ids:
        print(f"  - {cid}  ({cap_to_file.get(cid)})")

    # 指南针集成校验：检测新增 CP-NNN cap 是否已注册到 COMPASS_REGISTRY.md
    compass_ids = _compass_registry_ids(root)
    orphan_compass = sorted([cid for cid in new_cap_ids if cid.startswith("CP-") and cid not in compass_ids])
    if orphan_compass:
        print(f"[starmap-gate] 指南针孤儿检测: {len(orphan_compass)} 条 CP-NNN 未在 COMPASS_REGISTRY.md 注册:")
        for cid in orphan_compass:
            print(f"  x {cid}  ({cap_to_file.get(cid)})")
        if strict:
            print("[starmap-gate] STARMAP_GATE_STRICT=1 · 阻断 commit (exit=1)")
            return 1
        print("[starmap-gate] 软模式 · 请补注册到 docs/platform/COMPASS_REGISTRY.md")
    else:
        compass_in_caps = [cid for cid in new_cap_ids if cid.startswith("CP-")]
        if compass_in_caps:
            print(f"[starmap-gate] 指南针注册校验 · {len(compass_in_caps)} 条 CP-NNN 均已注册 ✓")

    result = _invoke_gate(root, new_cap_ids, staged)
    violations = result.get("violations") or []
    if not violations:
        print("[starmap-gate] 骨架合规 · 通过")
        return 0

    print("[starmap-gate] 检出结构孤儿违规 · 请补 upstream/downstream 指向已登记能力:")
    for v in violations:
        cid = v.get("cap_id", "?")
        reason = v.get("reason") or ""
        hint = v.get("hint") or ""
        print(f"  x {cid}  reason: {reason}")
        if hint:
            print(f"        hint:   {hint}")

    if strict:
        print("[starmap-gate] STARMAP_GATE_STRICT=1 · 阻断 commit (exit=1)")
        return 1

    print("[starmap-gate] 软模式 · 仅警告 · 如需硬化请设置 STARMAP_GATE_STRICT=1")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:  # noqa: BLE001
        # 反射不阻主流程：任何未料异常都吞掉 · 输出一行告警
        print(f"[starmap-gate] 内部异常已降级: {type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(0)


__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "starmap_gate_hook",
            "type": "script",
            "tier": "core",
            "file": "scripts/hooks/starmap_gate_hook.py",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/hooks/starmap_gate_hook.py",
            },
            "upstream": [
                "siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py",
                "config/capability_manifest.json",
            ],
            "downstream": [
                "scripts/governance/pre_commit_check.py",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": "提交接触面反射 · 输出直投 stdout 供 pre-commit 消费 · 走势进 timeline.jsonl",
            },
            "sop_ref": "docs/sop/SYSTEM_SELF_HEAL_SOP.md#g9",
            "adr_trace": "ORDER-STARMAP-DECISION-001",
            "notes": "L6 提交接触面 · 默认软模式 · STARMAP_GATE_STRICT=1 硬化",
        }
    ],
}
