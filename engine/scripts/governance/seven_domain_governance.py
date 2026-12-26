"""
七域统一治理引擎 — 配置域(R)/测试域(T)/数据域(D)/DNA域(N) + 汇总

整合所有域的治理检查到一个入口。
各域独立脚本：log_governance.py, doc_governance.py, code_governance.py
本脚本覆盖：配置域、测试域、数据域、DNA域、以及七域汇总仪表盘。

用法:
  python scripts/governance/seven_domain_governance.py --dashboard           # 七域汇总
  python scripts/governance/seven_domain_governance.py --domain config       # 配置域治理
  python scripts/governance/seven_domain_governance.py --domain test         # 测试域治理
  python scripts/governance/seven_domain_governance.py --domain data         # 数据域治理
  python scripts/governance/seven_domain_governance.py --domain dna          # DNA域治理
  python scripts/governance/seven_domain_governance.py --full                # 全域检查
"""

import argparse
import json
import subprocess
import sys

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
import time
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


# ─── R: 配置域治理 ──────────────────────────────────────


def check_config_domain() -> dict:
    """R1-R3: 配置/规则域治理。"""
    results = {"rules": {}, "skills": {}, "model_configs": {}, "governance_policy": {}}

    rules_dir = BASE_DIR / ".cursor" / "rules"
    if rules_dir.exists():
        mdc_files = list(rules_dir.glob("*.mdc"))
        results["rules"] = {
            "count": len(mdc_files),
            "always_apply": [],
            "no_description": [],
        }
        for f in mdc_files:
            content = f.read_text(encoding="utf-8", errors="replace")
            if "alwaysApply: true" in content:
                results["rules"]["always_apply"].append(f.name)
            if "description:" not in content[:500]:
                results["rules"]["no_description"].append(f.name)

    skills_dir = BASE_DIR / ".cursor" / "skills"
    if skills_dir.exists():
        skill_dirs = [d for d in skills_dir.iterdir() if d.is_dir() and (d / "SKILL.md").exists()]
        results["skills"] = {
            "count": len(skill_dirs),
            "agents": [d.name for d in skill_dirs],
        }
        retired = [d.name for d in skill_dirs if "RETIRED" in d.name.upper()]
        if retired:
            results["skills"]["retired"] = retired

    gp_path = BASE_DIR / "config" / "governance_policy.json"
    if gp_path.exists():
        try:
            gp = json.loads(gp_path.read_text(encoding="utf-8"))
            results["governance_policy"] = {
                "version": gp.get("version", "?"),
                "updated": gp.get("updated", "?"),
                "sections": list(gp.keys())[:10],
            }
        except json.JSONDecodeError:
            results["governance_policy"] = {"error": "parse_failed"}

    conflict_script = BASE_DIR / "scripts" / "rule_conflict_detector.py"
    if conflict_script.exists():
        try:
            r = subprocess.run(
                [sys.executable, str(conflict_script), "--json"],
                capture_output=True,
                text=True,
                cwd=str(BASE_DIR),
                timeout=15,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            )
            if r.returncode == 0:
                results["conflict_scan"] = json.loads(r.stdout)
        except Exception:
            pass

    return results


# ─── T: 测试域治理 ──────────────────────────────────────


def check_test_domain() -> dict:
    """T1-T2: 测试域治理。"""
    tests_dir = BASE_DIR / "tests"
    if not tests_dir.exists():
        return {"error": "tests/ directory not found"}

    test_files = list(tests_dir.rglob("test_*.py"))
    test_files += list(tests_dir.rglob("*_test.py"))

    by_module = Counter()
    for f in test_files:
        rel = f.relative_to(tests_dir)
        module = rel.parts[0] if len(rel.parts) > 1 else "root"
        by_module[module] += 1

    now = time.time()
    stale_tests = []
    for f in test_files:
        age_days = (now - f.stat().st_mtime) / 86400
        if age_days > 14:
            stale_tests.append(
                {
                    "file": str(f.relative_to(BASE_DIR)),
                    "age_days": round(age_days, 1),
                }
            )

    code_index_path = BASE_DIR / "data" / "code_index.json"
    coverage_gaps = []
    if code_index_path.exists():
        code_index = json.loads(code_index_path.read_text(encoding="utf-8"))
        test_modules = set(by_module.keys())
        code_modules = set(code_index.keys())
        untested = code_modules - test_modules - {"tests", "scripts", "king_console"}
        coverage_gaps = list(untested)

    return {
        "total_test_files": len(test_files),
        "by_module": dict(by_module.most_common()),
        "stale_tests": stale_tests[:20],
        "stale_count": len(stale_tests),
        "untested_modules": coverage_gaps,
    }


# ─── D: 数据域治理 ──────────────────────────────────────


def check_data_domain() -> dict:
    """D1-D2: 数据资产新鲜度+一致性。"""
    data_dir = BASE_DIR / "data"
    assets = {}
    now = time.time()

    key_files = [
        "knowledge_graph.json",
        "doc_index.json",
        "code_index.json",
        "block_index.json",
        "chain_map.json",
        "log_index.json",
        "code_dependency_graph.json",
        "cip_state.json",
    ]

    for fname in key_files:
        fpath = data_dir / fname
        if fpath.exists():
            age_hours = (now - fpath.stat().st_mtime) / 3600
            size_kb = fpath.stat().st_size / 1024
            assets[fname] = {
                "exists": True,
                "age_hours": round(age_hours, 1),
                "size_kb": round(size_kb, 1),
                "fresh": age_hours < 24,
            }
        else:
            assets[fname] = {"exists": False}

    vectors_dir = data_dir / "vectors"
    vector_files = list(vectors_dir.glob("*.json")) if vectors_dir.exists() else []
    for vf in vector_files:
        age_hours = (now - vf.stat().st_mtime) / 3600
        assets[f"vectors/{vf.name}"] = {
            "exists": True,
            "age_hours": round(age_hours, 1),
            "size_kb": round(vf.stat().st_size / 1024, 1),
            "fresh": age_hours < 48,
        }

    stale_count = sum(1 for v in assets.values() if v.get("exists") and not v.get("fresh", True))

    return {
        "total_assets": len(assets),
        "stale_count": stale_count,
        "assets": assets,
    }


# ─── N: DNA域治理 ──────────────────────────────────────


def check_dna_domain() -> dict:
    """N1-N2: DNA注册表一致性。"""
    dna_script = BASE_DIR / "scripts" / "dna_consistency_check.py"
    if not dna_script.exists():
        return {"error": "dna_consistency_check.py not found"}

    try:
        r = subprocess.run(
            [sys.executable, str(dna_script), "--json"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=15,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            return json.loads(r.stdout)
        return {"error": f"exit code {r.returncode}"}
    except Exception as e:
        return {"error": str(e)}


# ─── 七域汇总仪表盘 ────────────────────────────────────


def seven_domain_dashboard() -> dict:
    """七域统一仪表盘：调用各域引擎汇总。"""
    dashboard = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"), "domains": {}}

    # 1. 日志域
    try:
        r = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "log_governance.py"), "--dashboard"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=30,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            dashboard["domains"]["logs"] = json.loads(r.stdout)
    except Exception:
        dashboard["domains"]["logs"] = {"error": "check_failed"}

    # 2. 文档域
    try:
        r = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "doc_governance.py"), "--dashboard"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=30,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            dashboard["domains"]["docs"] = json.loads(r.stdout)
    except Exception:
        dashboard["domains"]["docs"] = {"error": "check_failed"}

    # 3. 程序域
    try:
        r = subprocess.run(
            [sys.executable, str(BASE_DIR / "scripts" / "code_governance.py"), "--dashboard"],
            capture_output=True,
            text=True,
            cwd=str(BASE_DIR),
            timeout=30,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            dashboard["domains"]["code"] = json.loads(r.stdout)
    except Exception:
        dashboard["domains"]["code"] = {"error": "check_failed"}

    # 4. 配置域
    dashboard["domains"]["config"] = check_config_domain()

    # 5. 测试域
    dashboard["domains"]["test"] = check_test_domain()

    # 6. 数据域
    dashboard["domains"]["data"] = check_data_domain()

    # 7. DNA域
    dashboard["domains"]["dna"] = check_dna_domain()

    domain_health = {}
    for name, data in dashboard["domains"].items():
        if isinstance(data, dict):
            health = data.get("health", "unknown")
            if health == "unknown":
                if data.get("error"):
                    health = "ERROR"
                else:
                    health = "OK"
            domain_health[name] = health

    dashboard["health_summary"] = domain_health
    ok_count = sum(1 for h in domain_health.values() if h == "OK")
    dashboard["overall"] = f"{ok_count}/{len(domain_health)} domains healthy"

    return dashboard


def main():
    parser = argparse.ArgumentParser(description="Seven Domain Governance Engine")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--domain", choices=["config", "test", "data", "dna"])
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()

    if args.domain == "config":
        result = check_config_domain()
    elif args.domain == "test":
        result = check_test_domain()
    elif args.domain == "data":
        result = check_data_domain()
    elif args.domain == "dna":
        result = check_dna_domain()
    elif args.full or args.dashboard:
        result = seven_domain_dashboard()
    else:
        result = seven_domain_dashboard()

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
