"""星图作用域定界 CLI (ADR-0232 Wave A1).

在代码文件读取前完成作用域限定，减少不相关内容进入上下文。
定界结果写入 session state，供 scope-filename-guard.py hook 读取（星图定界已并入该守卫；
原 `starmap-scope-guard.py` 为 5 行占位桩，已于 2026-09-09 删除 · ADR-0383 C11）。

用法:
  python scripts/agent/starmap_query.py subgraph <domain> [--cache-session <sid>] [--depth 1]
  python scripts/agent/starmap_query.py cap-impact <task_domain>
  python scripts/agent/starmap_query.py --check             # 检查当前 session 定界状态
  python scripts/agent/starmap_query.py --clear [--sid <sid>]  # 清除定界缓存

Session state: data/session_runtime/{sid}/starmap_scope.json
  { "starmap_scope_bounded": true, "modules": [...], "domain": "...", "updated_at": ... }
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# C11 修复（2026-09-19）：get_data_root 前先 bootstrap，防 env 未注入时静默回退本地路径
from utils.env_bootstrap import bootstrap as _env_bootstrap  # noqa: E402

_env_bootstrap(verbose=False)

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

try:
    from utils.storage_roots import get_data_root

    DATA_DIR = get_data_root()
except Exception:
    DATA_DIR = BASE_DIR / "data"


def _session_id() -> str:
    return os.environ.get("DWS_SESSION", "unknown")


def _scope_path(sid: str) -> Path:
    runtime_dir = DATA_DIR / "session_runtime" / sid
    runtime_dir.mkdir(parents=True, exist_ok=True)
    return runtime_dir / "starmap_scope.json"


def _read_scope(sid: str) -> dict:
    sp = _scope_path(sid)
    try:
        if sp.exists():
            return json.loads(sp.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {"starmap_scope_bounded": False, "modules": [], "domain": "", "updated_at": 0}


def _write_scope(sid: str, data: dict) -> None:
    data["updated_at"] = time.time()
    sp = _scope_path(sid)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _query_kg_modules(domain: str, depth: int = 1) -> list[str]:
    """通过 KG CLI 查询与 domain 相关的模块列表。

    降级链: kg_query.py --node → 空列表（无 KG 时不阻塞）
    """
    modules: list[str] = []
    try:
        result = subprocess.run(
            [
                sys.executable,
                str(BASE_DIR / "scripts" / "search" / "kg_query.py"),
                "--node", domain,
            ],
            capture_output=True, text=True, timeout=15,
            cwd=str(BASE_DIR), creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            if isinstance(data, dict):
                related = data.get("related_modules") or data.get("modules") or []
                modules = [str(m) for m in related if m]
    except Exception:
        pass

    # Fallback: 如果 KG 查询失败，使用文档索引搜索
    if not modules:
        modules = _fallback_doc_search(domain)

    return modules[:10]  # 最多返回 10 个模块


def _fallback_doc_search(domain: str) -> list[str]:
    """降级方案：扫描 docs/ 和 scripts/ 目录名匹配。"""
    modules: list[str] = []
    keywords = domain.lower().replace("-", " ").replace("_", " ").split()

    for search_dir in [BASE_DIR / "docs", BASE_DIR / "scripts"]:
        if not search_dir.exists():
            continue
        try:
            for item in sorted(search_dir.iterdir()):
                name = item.name.lower()
                for kw in keywords:
                    if kw in name and name not in modules:
                        modules.append(item.name)
                        break
        except Exception:
            pass

    return modules[:10]


def cmd_subgraph(domain: str, depth: int = 1, cache_session: str | None = None, trim: bool = False) -> dict:
    """执行星图子图查询，确定相关模块列表。trim=True 时对大文件触发 AST 裁剪。"""
    modules = _query_kg_modules(domain, depth)
    sid = cache_session or _session_id()

    scope_data = {
        "starmap_scope_bounded": True,
        "domain": domain,
        "depth": depth,
        "modules": modules,
        "module_count": len(modules),
        "bounded_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_scope(sid, scope_data)

    result = {
        "ok": True,
        "action": "subgraph",
        "domain": domain,
        "depth": depth,
        "session_id": sid,
        "modules": modules,
        "module_count": len(modules),
    }

    # ── Wave B3: 定界后触发 AST 安全裁剪 ──
    if trim and modules:
        trim_result = _trim_large_files_in_modules(modules)
        result["ast_trim"] = trim_result

    return result


# ── Wave B3: AST 裁剪联动 ──
_LARGE_FILE_THRESHOLD = 300  # 行数阈值，超过则触发 AST 裁剪


def _trim_large_files_in_modules(modules: list[str]) -> dict:
    """对定界模块中的大文件触发 AST 安全裁剪。

    遍历模块名对应的 scripts/ 目录，对 >300 行的 .py 文件调用 ast_safe_trim。
    """
    trimmed: list[dict] = []
    errors: list[str] = []

    try:
        from scripts.session.context_preprocessor import ContextPreprocessor

        preprocessor = ContextPreprocessor()
    except Exception as e:
        return {"trimmed": [], "errors": [f"ContextPreprocessor 加载失败: {e}"]}

    for mod_name in modules:
        # 匹配 scripts/<mod_name> 或 scripts/**/<mod_name> 路径
        candidates: list[Path] = []
        mod_path = BASE_DIR / "scripts" / mod_name
        if mod_path.is_dir():
            candidates.extend(sorted(mod_path.rglob("*.py")))
        elif mod_path.with_suffix(".py").is_file():
            candidates.append(mod_path.with_suffix(".py"))
        else:
            # 模糊匹配 scripts/ 下的子目录
            for p in (BASE_DIR / "scripts").rglob(f"*{mod_name}*"):
                if p.is_file() and p.suffix == ".py" and p not in candidates:
                    candidates.append(p)

        for py_file in candidates[:5]:  # 每个模块最多 5 个文件
            try:
                line_count = len(py_file.read_text(encoding="utf-8").splitlines())
                if line_count <= _LARGE_FILE_THRESHOLD:
                    continue
                trim_result = preprocessor.ast_safe_trim(str(py_file), max_lines=200)
                trimmed.append({
                    "file": str(py_file.relative_to(BASE_DIR)),
                    "original_lines": line_count,
                    "trimmed_lines": trim_result.get("trimmed_lines", 0),
                    "source": trim_result.get("source", "ast_safe_trim"),
                })
            except Exception as e:
                errors.append(f"{py_file.name}: {e}")

    return {
        "trimmed": trimmed,
        "trimmed_count": len(trimmed),
        "errors": errors[:5],
    }


def cmd_check(sid: str | None = None) -> dict:
    """检查当前 session 的星图定界状态。"""
    sid = sid or _session_id()
    scope = _read_scope(sid)
    return {
        "ok": True,
        "session_id": sid,
        "starmap_scope_bounded": scope.get("starmap_scope_bounded", False),
        "modules": scope.get("modules", []),
        "domain": scope.get("domain", ""),
        "updated_at": scope.get("updated_at", 0),
    }


def cmd_clear(sid: str | None = None) -> dict:
    """清除 session 的星图定界缓存。"""
    sid = sid or _session_id()
    _write_scope(sid, {"starmap_scope_bounded": False, "modules": [], "domain": "", "updated_at": time.time()})
    return {"ok": True, "action": "clear", "session_id": sid}


def main() -> int:
    # 2026-08-10 修正: --check/--clear 兼容分支必须在 parse_args() 之前,
    # 否则 argparse 遇到未知参数直接 SystemExit(2), 原分支永远不可达
    # (scope-filename-guard.py CP-011 错误提示曾引用 --check 导致命令必失败)。
    if "--check" in sys.argv or "-c" in sys.argv:
        result = cmd_check()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    if "--clear" in sys.argv:
        sid = None
        for i, arg in enumerate(sys.argv):
            if arg == "--sid" and i + 1 < len(sys.argv):
                sid = sys.argv[i + 1]
                break
        result = cmd_clear(sid=sid)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1

    parser = argparse.ArgumentParser(description="星图作用域定界 CLI")
    subparsers = parser.add_subparsers(dest="command")

    # subgraph: 查询子图
    p_sub = subparsers.add_parser("subgraph", help="查询域相关模块列表")
    p_sub.add_argument("domain", type=str, help="作用域名称（如 api, agent, memory_bus）")
    p_sub.add_argument("--depth", type=int, default=1, help="查询深度（默认 1）")
    p_sub.add_argument("--cache-session", type=str, default=None, help="写入缓存的目标 session ID")
    p_sub.add_argument("--trim", action="store_true", help="定界后对大文件（>300行）触发 AST 安全裁剪")

    # cap-impact: 能力影响分析
    p_ci = subparsers.add_parser("cap-impact", help="分析任务域的能力影响面")
    p_ci.add_argument("task_domain", type=str, help="任务域名")

    args = parser.parse_args()

    if args.command == "subgraph":
        result = cmd_subgraph(args.domain, depth=args.depth, cache_session=args.cache_session, trim=args.trim)
    elif args.command == "cap-impact":
        result = cmd_subgraph(args.task_domain, depth=2, cache_session=_session_id())
    else:
        # 默认：当前 session 定界状态
        result = cmd_check()

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
