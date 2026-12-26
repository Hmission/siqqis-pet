#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
治理度量自动采集脚本。

从短记忆（docs/_cursor_session/）中提取度量数据，
汇总输出到 output/governance_metrics_YYYYMM.json。

用法：
    python scripts/governance/collect_governance_metrics.py              # 汇总当月
    python scripts/governance/collect_governance_metrics.py --month 2026-02  # 指定月份

被 run_governance_pipeline.py --full 自动调用。
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SESSION_DIR = ROOT / "docs" / "_cursor_session"
OUTPUT_DIR = ROOT / "output"


def _parse_session_files(month: str) -> dict:
    """从短记忆文件中提取度量数据"""
    debug_rounds = []
    rule_exec_rates = []
    identity_deviations = []
    session_count = 0

    if not SESSION_DIR.exists():
        return {"error": "session dir not found"}

    for f in sorted(SESSION_DIR.iterdir()):
        if not f.name.endswith(".md") or f.name == "README.md":
            continue
        # 文件名格式 YYYY-MM-DD.md
        if not f.name.startswith(month):
            continue

        session_count += 1
        try:
            content = f.read_text(encoding="utf-8")
        except Exception:
            continue

        # 提取 debug 轮数
        for m in re.finditer(r"debug\s*轮数[：:]\s*(\d+)", content):
            debug_rounds.append(int(m.group(1)))

        # 提取规则执行率
        for m in re.finditer(r"规则执行率[：:].*?(\d+(?:\.\d+)?)\s*%", content):
            rule_exec_rates.append(float(m.group(1)))

        # 提取 AI 身份偏离
        for m in re.finditer(r"AI\s*身份偏离次数[：:]\s*(\d+)", content):
            identity_deviations.append(int(m.group(1)))

    return {
        "month": month,
        "session_count": session_count,
        "debug": {
            "total_rounds": debug_rounds,
            "avg": round(sum(debug_rounds) / len(debug_rounds), 1) if debug_rounds else None,
            "max": max(debug_rounds) if debug_rounds else None,
        },
        "rule_execution": {
            "rates": rule_exec_rates,
            "avg_pct": round(sum(rule_exec_rates) / len(rule_exec_rates), 1) if rule_exec_rates else None,
        },
        "identity_deviations": {
            "total": sum(identity_deviations) if identity_deviations else 0,
        },
    }


def _count_tests() -> dict:
    """统计测试数量和文件数"""
    tests_dir = ROOT / "tests"
    if not tests_dir.exists():
        return {"files": 0, "test_functions": 0}

    test_files = list(tests_dir.rglob("test_*.py"))
    test_count = 0
    for tf in test_files:
        try:
            content = tf.read_text(encoding="utf-8")
            test_count += len(re.findall(r"def test_", content))
        except Exception:
            pass
    return {
        "files": len(test_files),
        "test_functions": test_count,
    }


def _count_code_lines() -> dict:
    """统计关键模块的代码行数"""
    modules = ["services", "agents", "api", "api_gateway", "pipeline"]
    stats = {}
    for mod in modules:
        mod_dir = ROOT / mod
        if not mod_dir.exists():
            continue
        total_lines = 0
        file_count = 0
        max_file = ("", 0)
        for pyf in mod_dir.rglob("*.py"):
            try:
                lines = len(pyf.read_text(encoding="utf-8").splitlines())
                total_lines += lines
                file_count += 1
                if lines > max_file[1]:
                    max_file = (str(pyf.relative_to(ROOT)), lines)
            except Exception:
                pass
        stats[mod] = {
            "files": file_count,
            "total_lines": total_lines,
            "max_file": max_file[0],
            "max_file_lines": max_file[1],
        }
    return stats


def collect(month: str) -> dict:
    """汇总所有度量"""
    metrics = {
        "collected_at": datetime.now().isoformat(),
        "month": month,
        "session_metrics": _parse_session_files(month),
        "test_stats": _count_tests(),
        "code_stats": _count_code_lines(),
    }
    return metrics


def main():
    parser = argparse.ArgumentParser(description="Collect governance metrics")
    parser.add_argument(
        "--month", type=str, default=datetime.now().strftime("%Y-%m"), help="Month to collect (YYYY-MM)"
    )
    args = parser.parse_args()

    metrics = collect(args.month)

    # 输出到控制台
    print(json.dumps(metrics, ensure_ascii=False, indent=2))

    # 保存到文件
    OUTPUT_DIR.mkdir(exist_ok=True)
    out_file = OUTPUT_DIR / f"governance_metrics_{args.month.replace('-', '')}.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)
    print(f"\nMetrics saved to: {out_file.relative_to(ROOT)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
