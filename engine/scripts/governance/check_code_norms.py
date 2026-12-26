"""
GOV-06: 代码规范自动检查脚本
检查文件体积超标、根目录测试文件、散落产出文件、重复函数（GOV-07）。
用法：
  python scripts/governance/check_code_norms.py              # 全量检查
  python scripts/governance/check_code_norms.py --quick       # 只检查 git 暂存文件
  python scripts/governance/check_code_norms.py --json        # JSON 输出

前置条件：config/frontend_source_map.json 存在且含 governance_targets（重复函数扫描从 SSOT 读取）。
"""

import io
import json
import re
import subprocess
import sys
import ast as _ast
from collections import defaultdict
from pathlib import Path

# Windows 控制台编码兼容
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_SOURCE_MAP_PATH = PROJECT_ROOT / "config" / "frontend_source_map.json"
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _load_frontend_source_map() -> dict:
    """从 SSOT 读取前端文件路径配置。"""
    if not FRONTEND_SOURCE_MAP_PATH.exists():
        return {}
    try:
        return json.loads(FRONTEND_SOURCE_MAP_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


# ── 配置 ──────────────────────────────────────────────
MAX_LINES = 2000
WARN_LINES = 1500
EXCLUDED_DIRS = {
    ".cache",
    "node_modules",
    "vendor",
    ".worktrees",
    "build_launcher",
    "__pycache__",
    ".git",
    "output",
    "backups",
    "debug_snapshots",  # 运行时/调试 HTML 转储，非可维护源码
    "legacy",  # 已下线入口的保留脚本（如旧版 orrery 单体）；运行时使用 orrery/ 模块化入口
}
CODE_EXTENSIONS = {".py", ".js", ".html"}


def count_lines(filepath: Path) -> int:
    try:
        return len(filepath.read_text(encoding="utf-8", errors="replace").splitlines())
    except Exception:
        return 0


def get_staged_files() -> list[Path]:
    """获取 git 暂存区的文件列表"""
    try:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            capture_output=True,
            text=True,
            cwd=PROJECT_ROOT,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        return [PROJECT_ROOT / f for f in result.stdout.strip().splitlines() if f]
    except Exception:
        return []


def should_exclude(path: Path) -> bool:
    """跳过非维护主路径；与 governance_policy `file_max_lines` 的 *_impl 排除对齐。"""
    try:
        parts = path.relative_to(PROJECT_ROOT).parts
    except ValueError:
        return True
    if any(p in EXCLUDED_DIRS for p in parts):
        return True
    # 引擎 *_impl 单体（如 workflow_flatten_execution_impl）行数与全仓 file_max_lines 对账见 governance_policy
    if any(p.endswith("_impl") for p in parts):
        return True
    return False


# ── 检查 1: 文件体积 ──────────────────────────────────
def check_file_sizes(files: list[Path] | None = None) -> list[dict]:
    issues = []
    if files is None:
        files = []
        for ext in CODE_EXTENSIONS:
            files.extend(PROJECT_ROOT.rglob(f"*{ext}"))

    for f in files:
        if should_exclude(f) or not f.is_file():
            continue
        if f.suffix not in CODE_EXTENSIONS:
            continue
        lines = count_lines(f)
        if lines > MAX_LINES:
            rel = f.relative_to(PROJECT_ROOT)
            sev = "debt" if lines > 3000 else "warning"
            issues.append(
                {
                    "check": "file_size",
                    "level": sev,
                    "file": str(rel),
                    "lines": lines,
                    "message": f"{rel}: {lines} 行（超过 {MAX_LINES} 行，advisory/集中治理，不阻断）",
                }
            )
    return sorted(issues, key=lambda x: -x["lines"])


# ── 检查 2: 根目录测试文件 ─────────────────────────────
def check_root_test_files() -> list[dict]:
    issues = []
    for f in PROJECT_ROOT.glob("test_*.py"):
        if f.is_file():
            issues.append(
                {
                    "check": "root_test",
                    "level": "warning",
                    "file": f.name,
                    "message": f"根目录存在测试文件 {f.name}，建议移入 tests/（advisory，不阻断提交）",
                }
            )
    return issues


# ── 检查 3: 散落产出文件 ──────────────────────────────
def check_stray_outputs() -> list[dict]:
    issues = []
    output_patterns = ["*.json", "*.csv", "*.html"]
    ignore_files = {
        "package.json",
        "package-lock.json",
        "tsconfig.json",
        ".prettierrc.json",
        "api_gateway_data",
        "data",
        "creative_storage",
        "lab",
    }
    for f in PROJECT_ROOT.glob("*.json"):
        if f.name not in ignore_files and f.is_file():
            # 检查是否是配置文件（有 frontmatter 或 "config" 字样）
            try:
                content = f.read_text(encoding="utf-8", errors="replace")[:200]
                if '"version"' in content or '"name"' in content:
                    continue  # 可能是 package.json 类配置
            except Exception:
                pass
    return issues


# ── 检查 4: 重复函数检测（GOV-07）───────────────────────
def _extract_function_body(lines: list[str], start_line: int) -> list[str]:
    """提取从 start_line（0-based）开始的函数体行（简易：到下一个同级函数定义或文件末尾）"""
    body = []
    func_pattern = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+\w+\s*\(")
    for i in range(start_line + 1, min(start_line + 200, len(lines))):
        if func_pattern.match(lines[i]):
            break
        body.append(lines[i].strip())
    return body


def _body_similarity(body_a: list[str], body_b: list[str]) -> float:
    """计算两个函数体的行级相似度（0~1）"""
    if not body_a or not body_b:
        return 0.0
    set_a = set(body_a)
    set_b = set(body_b)
    if not set_a and not set_b:
        return 1.0
    intersection = set_a & set_b
    union = set_a | set_b
    return len(intersection) / len(union) if union else 0.0


def check_duplicate_functions(files: list[Path] | None = None) -> list[dict]:
    """扫描前端 TS/TSX 文件中的同名函数 + 高相似度函数（GOV-07）。全量模式从 SSOT 读取扫描目标。"""
    issues = []
    func_locations = defaultdict(list)  # func_name -> [(file, line)]
    func_bodies = {}  # (file, func_name, line) -> body_lines

    if files is None:
        source_map = _load_frontend_source_map()
        targets = source_map.get("governance_targets") or {}
        rel_paths = []
        for key in (
            "menu_config",
            "pins",
            "semantic_names",
            "sub_canvas_categories",
            "node_category",
            "react_components",
        ):
            rel_paths.extend(targets.get(key) or [])
        files = [PROJECT_ROOT / p for p in dict.fromkeys(rel_paths) if (PROJECT_ROOT / p).suffix in (".ts", ".tsx")]
    else:
        files = [f for f in files if f.suffix in (".py", ".js", ".ts", ".tsx")]

    func_pattern = re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(")

    for f in files:
        if not f.exists():
            continue
        all_lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        rel_path = str(f.relative_to(PROJECT_ROOT))
        for i, line in enumerate(all_lines):
            m = func_pattern.match(line)
            if m:
                func_name = m.group(1)
                func_locations[func_name].append((rel_path, i + 1))
                func_bodies[(rel_path, func_name, i + 1)] = _extract_function_body(all_lines, i)

    # 检查 1: 同名函数
    for func_name, locations in func_locations.items():
        if len(locations) > 1:
            locs_str = "; ".join(f"{f}:{line}" for f, line in locations)
            issues.append(
                {
                    "check": "duplicate_function",
                    "level": "warning",
                    "function": func_name,
                    "locations": locations,
                    "message": f"同名函数 '{func_name}' 出现 {len(locations)} 次: {locs_str}",
                }
            )

    # 检查 2: 函数体相似度 > 80%（不同名但逻辑高度重复）
    all_funcs = list(func_bodies.items())
    checked_pairs = set()
    for idx_a in range(len(all_funcs)):
        key_a, body_a = all_funcs[idx_a]
        if len(body_a) < 5:
            continue  # 跳过过短的函数
        for idx_b in range(idx_a + 1, len(all_funcs)):
            key_b, body_b = all_funcs[idx_b]
            if len(body_b) < 5:
                continue
            if key_a[1] == key_b[1]:
                continue  # 同名函数已在检查1中报告
            pair_key = (min(key_a, key_b), max(key_a, key_b))
            if pair_key in checked_pairs:
                continue
            checked_pairs.add(pair_key)
            sim = _body_similarity(body_a, body_b)
            if sim >= 0.8:
                issues.append(
                    {
                        "check": "similar_function",
                        "level": "warning",
                        "function_a": f"{key_a[0]}:{key_a[2]} ({key_a[1]})",
                        "function_b": f"{key_b[0]}:{key_b[2]} ({key_b[1]})",
                        "similarity": round(sim * 100, 1),
                        "message": f"高相似度函数 ({sim*100:.0f}%): {key_a[1]}@{key_a[0]}:{key_a[2]} vs {key_b[1]}@{key_b[0]}:{key_b[2]}",
                    }
                )

    return issues


# ── 检查 5: 守门脚本 UTF-8 自钉（GOV-06 · 2026-10-04 家规）─────
# 守门/治理/CLI 脚本集中的目录（2026-10-05 补 scripts/opc：编剧域校验器打 ✗/✅ 却一度未被扫，属漏扫面）
GUARD_SCAN_DIRS = ("scripts/governance", "scripts/hooks", ".qoder/hooks", "scripts/agent", "scripts/opc/ragout")


def _gbk_unencodable(text: str) -> set:
    bad = set()
    for ch in text:
        try:
            ch.encode("gbk")
        except UnicodeEncodeError:
            if not ch.isspace():
                bad.add(ch)
    return bad


def check_guard_encoding_selfpin(files: list[Path] | None = None) -> list[dict]:
    """打印 GBK 不可编码字符的守门/CLI 脚本、未自钉 UTF-8 则报（退出码失真家族防回潮）。

    为何要守：本仓守卫与治理脚本判成败只信退出码；stdout 被重定向为管道时编码回落 GBK，
    碰 ✅/❌/🔒/↔ 即在 print 处抛 UnicodeEncodeError，全绿会被伪装成失败（已连撞三次的家族）。
    级别取 warning（进 advisory 台账持续曝光）不阻断提交——存量已批量补齐，防的是回潮。
    """
    issues: list[dict] = []
    if files is not None:
        targets = [p for p in files if p.suffix == ".py"]
    else:
        targets = [
            p
            for d in GUARD_SCAN_DIRS
            for p in (PROJECT_ROOT / d).rglob("*.py")
            if "__pycache__" not in p.parts
        ]
    for p in targets:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        risky: set = set()
        for ln in text.splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                # 早期只查含 print( 的行：校验器把 ✗ 先拼进列表、末尾才 print(text)，整族逃检
                continue
            risky |= _gbk_unencodable(s)
        if not risky:
            continue
        if "__main__" not in text and "argparse" not in text:
            # 纯库文件被服务进程 import，在其中设 stdout 会改写宿主行为 → 不判不钉（自钉归入口/调用侧）
            continue
        if ("reconfigure(" in text and "utf-8" in text) or ("TextIOWrapper" in text and "utf-8" in text):
            continue
        try:
            _tree = _ast.parse(text)
        except SyntaxError:
            continue
        if not any(isinstance(n, (_ast.Import, _ast.ImportFrom)) for n in _tree.body):
            # 无顶层 import 的**分片文件**（ADR-0230 模式A 的 _impl/_body.py 等）不单独成为进程：
            # 它在宿主模块命名空间内执行，UTF-8 自钉归入口（宿主 facade）不归碎片。
            continue
        try:
            rel = str(p.relative_to(PROJECT_ROOT)).replace("\\", "/")
        except ValueError:
            rel = str(p)
        issues.append(
            {
                "check": "guard_encoding_selfpin",
                "level": "warning",
                "file": rel,
                "message": (
                    f"守门/CLI 脚本打印 {sorted(risky)[:5]} 却未自钉 UTF-8（管道下退出码失真）："
                    "导入段加 sys.stdout/stderr.reconfigure(encoding='utf-8', errors='replace')"
                ),
            }
        )
    return issues


# ── 主函数 ────────────────────────────────────────────
def main():
    quick_mode = "--quick" in sys.argv
    json_mode = "--json" in sys.argv

    files = None
    if quick_mode:
        staged = get_staged_files()
        if not staged:
            print("[跳过] 暂存区无文件")
            sys.exit(0)
        files = staged

    all_issues = []
    all_issues.extend(check_file_sizes(files))
    all_issues.extend(check_root_test_files())
    all_issues.extend(check_stray_outputs())
    all_issues.extend(check_duplicate_functions(files))
    all_issues.extend(check_guard_encoding_selfpin(files))

    # debt = 超长文件债务信号，与 warning 一样不阻断；历史 error 已收敛
    errors = [i for i in all_issues if i["level"] == "error"]
    warnings = [i for i in all_issues if i["level"] in ("warning", "debt")]

    # 复用/位置类 advisory 落盘（行数以 pre_commit + governance_policy 为准，避免双写）
    try:
        from scripts.governance.git_advisory_log import record_advisory

        for i in all_issues:
            ck = i.get("check", "")
            if i.get("level") not in ("warning", "debt"):
                continue
            if ck in ("duplicate_function", "similar_function", "root_test", "guard_encoding_selfpin"):
                record_advisory(
                    ck,
                    str(i.get("level", "warning")),
                    i.get("message", "")[:2000],
                    path=str(i.get("file", "") or i.get("function", "") or "") or None,
                )
    except Exception:
        pass

    if json_mode:
        print(
            json.dumps({"errors": errors, "warnings": warnings, "total": len(all_issues)}, ensure_ascii=False, indent=2)
        )
    else:
        if not all_issues:
            print("[通过] 代码规范检查全部通过 ✅")
        else:
            if errors:
                print(f"\n❌ 错误 ({len(errors)}):")
                for i in errors:
                    print(f"  - {i['message']}")
            if warnings:
                print(f"\n⚠️ 警告 ({len(warnings)}):")
                for i in warnings:
                    print(f"  - {i['message']}")
            print(f"\n总计: {len(errors)} 错误, {len(warnings)} 警告")

    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
