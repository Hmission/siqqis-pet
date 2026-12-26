"""SIQQIS_CORE-711-1: 711 成熟度评分系统。
遍历所有 */manifest.py 的 capabilities_711 声明，按 rubric 计算每个模块的 7 维分数。

用法：
  python scripts/governance/calc_711_maturity.py               # 全量评分
  python scripts/governance/calc_711_maturity.py --agent core   # 单模块评分
  python scripts/governance/calc_711_maturity.py --json         # 写 JSON 报告
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# Windows UTF-8
if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

OUTPUT_FILE = BASE_DIR / "data" / "governance" / "711_maturity_scores.json"
RUBRIC_FILE = BASE_DIR / "config" / "711_maturity_rubric.json"
COVERAGE_JSON = BASE_DIR / "coverage.json"
COVERAGE_REPORT = BASE_DIR / "output" / "coverage_report.json"


def load_rubric() -> dict:
    """加载评分规则。"""
    if RUBRIC_FILE.exists():
        with open(RUBRIC_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    # 回退内置默认
    return {
        "dimensions": {},
        "bonus_dimensions": {},
        "total_max": 41,
        "rating_thresholds": {
            "A": {"min_pct": 80},
            "B": {"min_pct": 60},
            "C": {"min_pct": 40},
            "D": {"min_pct": 20},
            "F": {"min_pct": 0},
        },
    }


def discover_manifests() -> list[Path]:
    """发现所有 */manifest.py 文件。"""
    manifests = []
    for child in sorted(BASE_DIR.iterdir()):
        if child.is_dir() and not child.name.startswith((".", "_", "node_modules")):
            mf = child / "manifest.py"
            if mf.exists():
                manifests.append(mf)
    return manifests


def load_manifest(manifest_path: Path) -> dict | None:
    """动态导入 manifest.py 并返回 MANIFEST dict。"""
    try:
        spec = importlib.util.spec_from_file_location(f"_manifest_{manifest_path.parent.name}", str(manifest_path))
        if not spec or not spec.loader:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return getattr(mod, "MANIFEST", None)
    except Exception as e:
        print(f"  ⚠ 加载失败 {manifest_path}: {e}", file=sys.stderr)
        return None


def _module_coverage_from_raw_coverage(raw: dict) -> dict[str, float]:
    """从 coverage.py 原始 JSON 聚合模块覆盖率（0-1）。"""
    files = raw.get("files", {}) or {}
    module_stats: dict[str, dict[str, int]] = {}
    for filepath, fdata in files.items():
        parts = Path(filepath).parts
        if not parts:
            continue
        module = parts[0]
        stats = module_stats.setdefault(
            module,
            {"covered": 0, "statements": 0},
        )
        summary = fdata.get("summary", {}) or {}
        stats["covered"] += int(summary.get("covered_lines", 0) or 0)
        stats["statements"] += int(summary.get("num_statements", 0) or 0)

    coverage: dict[str, float] = {}
    for module, stats in module_stats.items():
        total = stats["statements"]
        coverage[module] = (stats["covered"] / total) if total > 0 else 0.0
    return coverage


def load_module_coverage() -> dict[str, float]:
    """加载模块覆盖率（0-1），优先读聚合报告，其次读 coverage.json。"""
    if COVERAGE_REPORT.exists():
        try:
            with open(COVERAGE_REPORT, "r", encoding="utf-8") as f:
                report = json.load(f)
            modules = report.get("modules", {}) or {}
            coverage = {}
            for module, stats in modules.items():
                pct = stats.get("coverage_pct")
                if pct is not None:
                    coverage[module] = float(pct) / 100.0
            if coverage:
                return coverage
        except Exception as e:
            print(f"  ⚠ 读取 {COVERAGE_REPORT} 失败: {e}", file=sys.stderr)

    if COVERAGE_JSON.exists():
        try:
            with open(COVERAGE_JSON, "r", encoding="utf-8") as f:
                raw = json.load(f)
            coverage = _module_coverage_from_raw_coverage(raw)
            if coverage:
                return coverage
        except Exception as e:
            print(f"  ⚠ 读取 {COVERAGE_JSON} 失败: {e}", file=sys.stderr)

    return {}


def _check_truth_source_binding(manifest: dict, dim: str) -> bool:
    """检查 manifest 是否为该维度绑定了可验证的真相源（代码路径/测试/端点）。"""
    caps = manifest.get("capabilities_711", {})
    governance = manifest.get("governance", {})
    ai_hints = manifest.get("ai_hints", {})
    core_files = manifest.get("core_files", [])
    truth_sources = manifest.get("truth_sources_711", {})

    if truth_sources and truth_sources.get(dim):
        return True

    if dim == "self_describe":
        return bool(manifest.get("purpose")) and bool(ai_hints) and bool(core_files)
    elif dim == "self_verify":
        return bool(governance.get("test_dir")) and governance.get("test_coverage", 0) > 0
    elif dim == "self_diagnose":
        return bool(governance.get("health_endpoint"))
    elif dim == "self_heal":
        pitfalls = governance.get("known_pitfalls", [])
        return len(pitfalls) > 0
    elif dim == "self_evolve":
        return bool(governance.get("known_pitfalls")) and bool(governance.get("last_audit"))
    elif dim == "self_organize":
        return bool(manifest.get("exports")) and bool(manifest.get("imports"))
    elif dim == "self_program":
        required_keys = {"when_to_modify", "danger_zones", "quick_start"}
        return bool(ai_hints) and required_keys.issubset(ai_hints.keys())
    return False


def _get_d3_change_quality() -> float:
    """读取 thinking_quality.json 中的 D3_change_quality 分数作为 self_program 运行态证据。
    若文件不存在或读取失败，返回 0.6 作为中性默认值（不降档但也不拔高）。
    fix_anchor: PARTY_BUILDING_711_SPEC §9.2 + GOVERNANCE_FIX_SSOT_ROUTING §热点映射表 H9
    """
    try:
        tq_path = BASE_DIR / "data" / "governance" / "thinking_quality.json"
        if not tq_path.exists():
            return 0.6
        data = json.loads(tq_path.read_text(encoding="utf-8"))
        dim_avgs = data.get("dimension_avgs") or {}
        d3 = dim_avgs.get("D3_change_quality")
        if d3 is not None:
            return float(d3)
        # 若 dimension_avgs 缺 D3，尝试从 recent_scores 取最近均值
        recent = data.get("recent_scores") or []
        if recent:
            d3_vals = [s.get("dimensions", {}).get("D3_change_quality") for s in recent[-5:] if isinstance(s, dict)]
            d3_vals = [v for v in d3_vals if v is not None]
            if d3_vals:
                return round(sum(d3_vals) / len(d3_vals), 4)
        return 0.6
    except Exception:
        return 0.6


def score_dimension(
    dim: str, caps: dict, governance: dict, ai_hints: dict, purpose: str, manifest: dict | None = None
) -> int:
    """按维度计算单项分数 (0-5)。

    v2 升级：从「声明即满分」改为「声明 + 真相源绑定」。
    - 5 分：声明 True + 真相源可验证
    - 3 分：声明 True 但缺少真相源绑定
    - 0 分：未声明
    """
    val = caps.get(dim, False)
    if not val:
        return 0

    has_truth_source = _check_truth_source_binding(manifest or {}, dim) if manifest else False

    if dim == "self_describe":
        has_hints = bool(ai_hints)
        has_purpose = bool(purpose)
        core_files = (manifest or {}).get("core_files", [])
        if has_hints and has_purpose and core_files and has_truth_source:
            return 5
        if has_hints and has_purpose:
            return 4
        return 3

    elif dim == "self_verify":
        coverage = governance.get("test_coverage", 0)
        if coverage and coverage > 0.3 and has_truth_source:
            return 5
        if coverage and coverage > 0.1:
            return 4
        return 3

    elif dim == "self_diagnose":
        endpoint = governance.get("health_endpoint", "")
        if endpoint and has_truth_source:
            return 5
        if endpoint:
            return 4
        return 3

    elif dim == "self_heal":
        pitfalls = governance.get("known_pitfalls", [])
        if pitfalls and has_truth_source:
            return 5
        if pitfalls:
            return 4
        return 3

    elif dim == "self_evolve":
        pitfalls = governance.get("known_pitfalls", [])
        last_audit = governance.get("last_audit", "")
        if pitfalls and last_audit and has_truth_source:
            return 5
        if pitfalls:
            return 4
        return 3

    elif dim == "self_organize":
        exports = (manifest or {}).get("exports", [])
        imports = (manifest or {}).get("imports", [])
        if exports and imports and has_truth_source:
            return 5
        if exports or imports:
            return 4
        return 3

    elif dim == "self_program":
        required_keys = {"when_to_modify", "danger_zones", "quick_start"}
        if ai_hints and required_keys.issubset(ai_hints.keys()):
            if all(ai_hints.get(k) for k in required_keys):
                if has_truth_source:
                    # H9 fix: 接入运行态 D3 证据，防止声明5分但实际不足
                    # 读取 thinking_quality.D3_change_quality，按PARTY_BUILDING_711_SPEC §9.2降档
                    d3_score = _get_d3_change_quality()
                    if d3_score >= 0.6:
                        return 5
                    elif d3_score >= 0.4:
                        return 3  # 从5降到3：声明OK但运行态证据不足
                    else:
                        return 2  # D3严重不足
                return 4
        return 3

    return 0


def score_bonus(dim: str, caps: dict) -> int:
    """计算 bonus 维度分数 (0-3)。"""
    return 3 if caps.get(dim, False) else 0


def _score_code_intelligence() -> int:
    """代码智能覆盖度评分 (0-3)。系统级指标，非模块级。

    四个信号：
      1. KG 数据存在（≥10K 节点）
      2. 热点路径缓存存在（data/kg_hotspot_cache.json）
      3. 认知原子蒸馏存在（data/cognitive_distill/atoms.jsonl）
      4. 漏斗记忆规则存在（.cursor/rules/*.mdc 有文件）
    """
    signals = 0

    # 1) KG 数据
    kg_dirs = [
        BASE_DIR / "data" / "kg_data",
        BASE_DIR / "data" / "kg",
    ]
    for kg_dir in kg_dirs:
        if kg_dir.exists():
            json_files = list(kg_dir.glob("*.json"))
            if json_files:
                # 快速检查：任意一个 json 文件包含 nodes 键且有规模
                for jf in json_files[:3]:
                    try:
                        size = jf.stat().st_size
                        if size > 100_000:  # > 100KB 视为有意义
                            signals += 1
                            break
                    except OSError:
                        pass
            break

    # 2) 热点路径缓存
    hotspot_cache = BASE_DIR / "data" / "kg_hotspot_cache.json"
    if hotspot_cache.exists():
        try:
            size = hotspot_cache.stat().st_size
            if size > 100:
                signals += 1
        except OSError:
            pass

    # 3) 认知原子蒸馏
    atoms_jsonl = BASE_DIR / "data" / "cognitive_distill" / "atoms.jsonl"
    if atoms_jsonl.exists():
        try:
            lines = atoms_jsonl.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            if len(lines) >= 1:
                signals += 1
        except OSError:
            pass

    # 4) 漏斗记忆规则
    rules_dir = BASE_DIR / ".cursor" / "rules"
    if rules_dir.exists():
        mdc_files = list(rules_dir.glob("*.mdc"))
        if mdc_files:
            signals += 1

    # 评分映射
    if signals >= 4:
        return 3
    elif signals == 3:
        return 2
    elif signals >= 1:
        return 1
    return 0


def evaluate_module(manifest: dict, module_coverage: dict[str, float] | None = None) -> dict:
    """评估单个模块的 711 成熟度。"""
    module_id = manifest.get("id", "unknown")
    caps = manifest.get("capabilities_711", {})
    governance = dict(manifest.get("governance", {}) or {})
    ai_hints = manifest.get("ai_hints", {})
    purpose = manifest.get("purpose", "")
    coverage_source = "manifest"
    resolved_coverage = governance.get("test_coverage", 0)

    if module_coverage and module_id in module_coverage:
        resolved_coverage = round(float(module_coverage[module_id]), 4)
        governance["test_coverage"] = resolved_coverage
        coverage_source = "coverage_report"

    seven_dims = [
        "self_describe",
        "self_verify",
        "self_diagnose",
        "self_heal",
        "self_evolve",
        "self_organize",
        "self_program",
    ]

    scores = {}
    for dim in seven_dims:
        scores[dim] = score_dimension(dim, caps, governance, ai_hints, purpose, manifest=manifest)

    bonus = {}
    bonus["human_in_loop"] = score_bonus("human_in_loop", caps)
    bonus["party_guidance"] = score_bonus("party_guidance", caps)
    bonus["code_intelligence"] = _score_code_intelligence()

    seven_total = sum(scores.values())
    seven_max = 35  # 7 * 5
    bonus_total = sum(bonus.values())
    bonus_max = 9  # 3 * 3 (human_in_loop + party_guidance + code_intelligence)
    grand_total = seven_total + bonus_total
    grand_max = seven_max + bonus_max  # 44

    pct = round(grand_total / grand_max * 100, 1) if grand_max > 0 else 0

    # 评级
    if pct >= 80:
        rating = "A"
    elif pct >= 60:
        rating = "B"
    elif pct >= 40:
        rating = "C"
    elif pct >= 20:
        rating = "D"
    else:
        rating = "F"

    return {
        "module_id": module_id,
        "purpose": purpose,
        "layer": manifest.get("layer", "unknown"),
        "owner": manifest.get("owner", ""),
        "governance": governance,
        "coverage_source": coverage_source,
        "resolved_test_coverage": resolved_coverage,
        "scores": scores,
        "bonus": bonus,
        "seven_total": seven_total,
        "seven_max": seven_max,
        "bonus_total": bonus_total,
        "grand_total": grand_total,
        "grand_max": grand_max,
        "percentage": pct,
        "rating": rating,
    }


def evaluate_all(filter_agent: str | None = None) -> dict:
    """评估所有模块。"""
    manifests = discover_manifests()
    module_coverage = load_module_coverage()
    results = []

    for mf_path in manifests:
        manifest = load_manifest(mf_path)
        if not manifest:
            continue
        if filter_agent and manifest.get("id") != filter_agent:
            continue
        result = evaluate_module(manifest, module_coverage=module_coverage)
        result["manifest_path"] = str(mf_path.relative_to(BASE_DIR))
        results.append(result)

    # 汇总
    if results:
        avg_pct = round(sum(r["percentage"] for r in results) / len(results), 1)
        total_score = sum(r["grand_total"] for r in results)
        total_max = sum(r["grand_max"] for r in results)
    else:
        avg_pct = 0
        total_score = 0
        total_max = 0

    # 评级分布
    rating_dist = {}
    for r in results:
        rating_dist[r["rating"]] = rating_dist.get(r["rating"], 0) + 1

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "module_count": len(results),
        "average_percentage": avg_pct,
        "total_score": total_score,
        "total_max": total_max,
        "rating_distribution": rating_dist,
        "modules": sorted(results, key=lambda x: -x["percentage"]),
    }


def print_summary_table(report: dict) -> None:
    """打印评分摘要表。"""
    modules = report["modules"]
    if not modules:
        print("未找到任何 manifest.py 模块。")
        return

    dims = [
        "self_describe",
        "self_verify",
        "self_diagnose",
        "self_heal",
        "self_evolve",
        "self_organize",
        "self_program",
    ]
    dim_short = ["描述", "验证", "诊断", "自愈", "进化", "组织", "编程"]

    print(f"\n{'='*94}")
    print(f"  711 成熟度评分报告  |  {report['module_count']} 模块  |  平均 {report['average_percentage']}%")
    print(f"{'='*90}")

    # 表头
    header = f"{'模块':<12} {'层':^6}"
    for ds in dim_short:
        header += f" {ds:^4}"
    header += f" {'人':^3} {'党':^3} {'智':^3} {'总分':>5} {'%':>6} {'级':^3}"
    print(header)
    print("-" * 94)

    for m in modules:
        row = f"{m['module_id']:<12} {m['layer']:^6}"
        for d in dims:
            v = m["scores"].get(d, 0)
            mark = f"{v}" if v > 0 else "·"
            row += f" {mark:^4}"
        row += f" {m['bonus'].get('human_in_loop', 0):^3}"
        row += f" {m['bonus'].get('party_guidance', 0):^3}"
        row += f" {m['bonus'].get('code_intelligence', 0):^3}"
        row += f" {m['grand_total']:>3}/{m['grand_max']}"
        row += f" {m['percentage']:>5.1f}%"
        row += f"  {m['rating']}"
        print(row)

    print("-" * 94)

    # 评级分布
    dist = report.get("rating_distribution", {})
    dist_str = " | ".join(f"{k}:{v}" for k, v in sorted(dist.items()))
    print(f"  评级分布: {dist_str}")
    print(f"  总分: {report['total_score']}/{report['total_max']}  平均: {report['average_percentage']}%")
    print(f"{'='*94}\n")


def sync_report_to_siqqis_core(report: dict) -> None:
    """将 711 成熟度结果同步到 SIQQIS_CORE 数据层，供前端/内核读取。"""
    try:
        from siqqis_core.data_service import siqqis_core_data

        siqqis_core_data.save_711(report)
        print("711 成熟度已同步到 SIQQIS_CORE 数据层。")
    except Exception as e:
        print(f"  ⚠ 同步 SIQQIS_CORE 711 数据失败: {e}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE-711-1: 711 成熟度评分系统")
    parser.add_argument("--agent", default=None, help="仅评估指定模块 ID")
    parser.add_argument("--json", action="store_true", help="输出 JSON 到 data/governance/711_maturity_scores.json")
    args = parser.parse_args()

    report = evaluate_all(filter_agent=args.agent)

    if args.json:
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"评分报告已写入: {OUTPUT_FILE}")
        sync_report_to_siqqis_core(report)

    print_summary_table(report)


if __name__ == "__main__":
    main()
