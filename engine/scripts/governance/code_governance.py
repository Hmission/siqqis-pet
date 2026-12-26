"""
程序域治理引擎 — C1-C6一体化

C1: 代码文件元数据检查（基于code_index.json）
C2: 函数调用图检查（基于code_dependency_graph.json）
C3: 错误热区分析（基于git log频率）
C4: JS/TS代码索引完整性
C5: self_describe/self_verify状态
C6: 程序治理仪表盘

用法:
  python scripts/governance/code_governance.py --check          # 全量检查
  python scripts/governance/code_governance.py --dashboard      # 仪表盘
  python scripts/governance/code_governance.py --hotspots       # 错误热区
  python scripts/governance/code_governance.py --self-describe  # 自描述状态
"""

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
CODE_INDEX_PATH = BASE_DIR / "data" / "code_index.json"
DEP_GRAPH_PATH = BASE_DIR / "data" / "code_dependency_graph.json"


def load_code_index() -> dict:
    if not CODE_INDEX_PATH.exists():
        return {}
    return json.loads(CODE_INDEX_PATH.read_text(encoding="utf-8"))


def check_all_code() -> dict:
    """C1: 全量代码文件检查。"""
    index = load_code_index()
    results = {
        "total_modules": len(index),
        "total_files": 0,
        "by_module": {},
        "by_language": Counter(),
        "issues": {
            "large_files": [],
            "no_dformat": [],
            "missing_files": [],
        },
    }

    for module, files in index.items():
        module_stats = {"files": len(files), "total_lines": 0}
        results["total_files"] += len(files)

        for f in files:
            path = f.get("path", "")
            lines = f.get("lines", 0)
            module_stats["total_lines"] += lines

            ext = path.rsplit(".", 1)[-1] if "." in path else "unknown"
            results["by_language"][ext] += 1

            full_path = BASE_DIR / path
            if not full_path.exists():
                results["issues"]["missing_files"].append(path)
                continue

            if lines > 500:
                results["issues"]["large_files"].append(
                    {
                        "path": path,
                        "lines": lines,
                        "module": module,
                    }
                )

            if not f.get("has_dformat", False):
                results["issues"]["no_dformat"].append(path)

        results["by_module"][module] = module_stats

    results["by_language"] = dict(results["by_language"].most_common())
    results["issues"]["large_files"] = sorted(results["issues"]["large_files"], key=lambda x: x["lines"], reverse=True)[
        :20
    ]
    results["issues"]["no_dformat"] = results["issues"]["no_dformat"][:30]

    return results


def check_dependency_graph() -> dict:
    """C2: 依赖图健康检查。"""
    if not DEP_GRAPH_PATH.exists():
        return {"error": "code_dependency_graph.json not found"}

    graph = json.loads(DEP_GRAPH_PATH.read_text(encoding="utf-8"))
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])

    in_degree = Counter()
    out_degree = Counter()
    for e in edges:
        src = e.get("source", "")
        tgt = e.get("target", "")
        out_degree[src] += 1
        in_degree[tgt] += 1

    high_coupling = [(n, out_degree.get(n, 0) + in_degree.get(n, 0)) for n in [nd.get("id", "") for nd in nodes]]
    high_coupling.sort(key=lambda x: x[1], reverse=True)

    orphan_modules = [
        n.get("id", "")
        for n in nodes
        if in_degree.get(n.get("id", ""), 0) == 0 and out_degree.get(n.get("id", ""), 0) == 0
    ]

    return {
        "modules": len(nodes),
        "dependencies": len(edges),
        "highest_coupling": high_coupling[:5],
        "orphan_modules": orphan_modules,
    }


def find_hotspots() -> dict:
    """C3: 错误热区——最近频繁修改的文件（git log分析）。"""
    try:
        result = subprocess.run(
            ["git", "log", "--oneline", "--name-only", "-50"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=15,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            return {"error": "git log failed"}

        file_counter = Counter()
        for line in result.stdout.strip().split("\n"):
            line = line.strip()
            if not line or " " in line[:10]:
                continue
            if any(line.endswith(ext) for ext in [".py", ".ts", ".tsx", ".js"]):
                file_counter[line] += 1

        hotspots = file_counter.most_common(20)
        return {
            "commits_analyzed": 50,
            "hotspots": [{"file": f, "changes": c} for f, c in hotspots],
        }
    except Exception as e:
        return {"error": str(e)}


def check_self_describe() -> dict:
    """C5: 自描述状态检查。"""
    index = load_code_index()
    stats = {"with_header": 0, "without_header": 0, "by_module": {}}

    for module, files in index.items():
        has = sum(1 for f in files if f.get("has_dformat"))
        total = len(files)
        stats["with_header"] += has
        stats["without_header"] += total - has
        stats["by_module"][module] = {
            "total": total,
            "with_header": has,
            "rate": round(has / max(total, 1) * 100, 1),
        }

    total = stats["with_header"] + stats["without_header"]
    stats["overall_rate"] = round(stats["with_header"] / max(total, 1) * 100, 1)
    return stats


def dashboard() -> dict:
    """C6: 程序治理仪表盘。"""
    check = check_all_code()
    dep = check_dependency_graph()
    self_desc = check_self_describe()

    return {
        "total_files": check["total_files"],
        "total_modules": check["total_modules"],
        "by_language": check["by_language"],
        "large_files_count": len(check["issues"]["large_files"]),
        "missing_files_count": len(check["issues"]["missing_files"]),
        "dependency_modules": dep.get("modules", 0),
        "dependency_edges": dep.get("dependencies", 0),
        "self_describe_rate": f"{self_desc['overall_rate']}%",
        "health": "OK" if self_desc["overall_rate"] > 50 else "NEEDS_ATTENTION",
    }


def check_adr_compliance() -> dict:
    """ADR 合规检查 — 运行所有已注册的 ADR lint 守卫。"""
    results = {}

    # 确保项目根目录在 Python path 中（从子目录直接运行时需要）
    sys.path.insert(0, str(BASE_DIR))

    # ADR-0218: Jinja2Templates(directory=...) SSR 注册模式检测
    try:
        from scripts.governance.check_adr0218_template_pattern import run_adr0218_check
        results["ADR-0218"] = run_adr0218_check()
    except ImportError as e:
        results["ADR-0218"] = {"error": f"Import failed: {e}"}

    return results


def check_data_artifacts() -> dict:
    """ADR-0218 P7-3: data_artifact 孤岛审计。"""
    sys.path.insert(0, str(BASE_DIR))
    try:
        from scripts.governance.check_orphan_data_artifacts import run_data_artifact_check
        return run_data_artifact_check()
    except ImportError as e:
        return {"error": f"Import failed: {e}"}



def main():
    parser = argparse.ArgumentParser(description="Code Governance Engine")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--hotspots", action="store_true")
    parser.add_argument("--self-describe", action="store_true")
    parser.add_argument("--dependency", action="store_true")
    parser.add_argument("--adr-compliance", action="store_true")
    parser.add_argument("--data-audit", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.hotspots:
        result = find_hotspots()
    elif args.self_describe:
        result = check_self_describe()
    elif args.dependency:
        result = check_dependency_graph()
    elif args.adr_compliance:
        result = check_adr_compliance()
    elif args.data_audit:
        result = check_data_artifacts()
    elif args.check:
        result = check_all_code()
    else:
        result = dashboard()

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
