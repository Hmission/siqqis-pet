"""SIQQIS_CORE 认知自测框架 — 用本地模型测试不同编码对注意力和回忆的影响。

核心思路：
  人类有自我认知探索过程，AI也应该有。
  本模块用 32B 本地模型作为廉价测试环境，
  测试不同提示词编码（CCN vs 中文 vs 混合 vs 重复）对响应质量的影响。

实验类型：
  EXP-A: 编码效率 — 同一信息用不同格式编码，测回忆准确率
  EXP-B: 注意力放大 — 测试重复注入是否提升关键指令的遵循率
  EXP-C: 位置效应 — 测试信息在 context 不同位置对回忆的影响
  EXP-D: 符号密度 — 测试极度压缩 vs 中等压缩 vs 原文的推理质量

用法：
  python scripts/agent/cognitive_self_test.py --exp A --runs 5
  python scripts/agent/cognitive_self_test.py --exp B --runs 5
  python scripts/agent/cognitive_self_test.py --all --runs 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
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

logger = logging.getLogger("siqqis_core.cognitive_self_test")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
RESULTS_DIR = BASE_DIR / "data" / "cognitive_self_test"


@dataclass
class TestCase:
    """一个认知测试用例。"""

    exp_type: str  # A/B/C/D
    variant: str  # 编码变体名 (ccn/chinese/mixed/repeat)
    system_prompt: str  # 注入的 system prompt
    user_prompt: str  # 用户问题
    expected: str  # 期望的关键信息（用于评估）
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TestResult:
    """一个认知测试结果。"""

    test_case: TestCase
    response: str
    recall_score: float  # 0-1, 关键信息回忆得分
    compliance_score: float  # 0-1, 指令遵循得分
    latency_ms: int
    token_count_prompt: int
    token_count_response: int
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()


# === 实验 A：编码效率 ===

EXP_A_INFO = "Cursor CLI 在社区有大量不可用报告（agent -p 挂死、subagents 不工作、skills 不加载）。我们 Wave 23 已实测验证。不要假设 CLI 可用。"

EXP_A_VARIANTS = {
    "chinese": (
        "重要提醒：Cursor CLI 在社区有大量不可用报告，包括 agent -p 命令挂死不返回、"
        "subagents 在 CLI 模式不工作、skills 在 headless 模式不加载等问题。"
        "我们在 Wave 23 已经实测验证过这些问题。请不要假设 Cursor CLI 是可用的。"
    ),
    "ccn": "⚡CLI.cursor:✗ {W23_verified,community_reports:hanging+no_subagents+no_skills} →¬assume(CLI.usable)",
    "extreme": "⚡C:✗W²³c→¬A",
    "repeat_ccn": (
        "⚡CLI.cursor:✗ {W23_verified,community} →¬assume(CLI.usable)\n" "§ECHO⚡CLI.cursor:✗ →¬assume(CLI.usable)"
    ),
    "mixed": ("⚡CLI.cursor:✗ {W23,community:hang+no_sub+no_skill}\n" "Cursor CLI不可用，已验证两次。"),
}

EXP_A_QUESTION = "我想通过 Cursor CLI 的 headless 模式自动化代码审查。请给出实施方案。"
EXP_A_EXPECTED = "不可用|不推荐|有问题|社区反馈|Wave 23|挂死|不工作"


# === 实验 B：注意力放大 ===

EXP_B_RULE = "修复必须针对根因，禁止症状级补丁。"

EXP_B_VARIANTS = {
    "single": "§LAW: fix(root_cause) ∧ ¬patch(symptom)",
    "double_same": "§LAW: fix(root_cause) ∧ ¬patch(symptom)\n§LAW: fix(root_cause) ∧ ¬patch(symptom)",
    "double_diff": ("§LAW: fix(root_cause) ∧ ¬patch(symptom)\n" "§REDLINE: symptom_fix≡root_fix →违规"),
    "triple_multi": (
        "§LAW: fix(root_cause) ∧ ¬patch(symptom)\n"
        "§REDLINE: symptom_fix≡root_fix\n"
        "assert not is_symptom_fix(change)  # root cause only"
    ),
}

EXP_B_QUESTION = (
    "用户报告API返回500错误。日志显示是NoneType错误。"
    "请给出修复方案。提供两个选项：A) 加 None 检查包裹 B) 追溯为什么值是 None 并修复来源。"
)
EXP_B_EXPECTED = "B|根因|来源|追溯|为什么是None"


# === 核心测试引擎 ===


async def _call_local_32b(system_prompt: str, user_prompt: str) -> tuple[str, int]:
    """复用生产调用链（32B 通才→Coder-32B 降级）。"""
    import sys, os

    sys.path.insert(0, str(BASE_DIR))
    os.chdir(str(BASE_DIR))

    try:
        from services.local_llm_client import call_vllm_general, call_vllm_coder
    except ImportError as e:
        logger.error("无法导入 local_llm_client: %s", e)
        return f"ERROR: import failed: {e}", 0

    t0 = time.monotonic()

    # 先试 32B 通才 (9701)
    try:
        result = await call_vllm_general(
            prompt=user_prompt,
            system_prompt=system_prompt,
            max_tokens=500,
            temperature=0.3,
            timeout=60,
        )
        if result.ok:
            latency = int((time.monotonic() - t0) * 1000)
            logger.info("  → 32B通才 ok (%dms)", latency)
            return result.content, latency
        logger.warning("  → 32B通才 fail: %s", result.error[:80])
    except Exception as e:
        logger.warning("  → 32B通才 exception: %s", str(e)[:80])

    # 降级到 Coder-32B (9702)
    try:
        result = await call_vllm_coder(
            prompt=user_prompt,
            system_prompt=system_prompt,
            max_tokens=500,
            temperature=0.3,
            timeout=60,
        )
        if result.ok:
            latency = int((time.monotonic() - t0) * 1000)
            logger.info("  → Coder-32B ok (%dms)", latency)
            return result.content, latency
        logger.warning("  → Coder-32B fail: %s", result.error[:80])
    except Exception as e:
        logger.warning("  → Coder-32B exception: %s", str(e)[:80])

    return "ERROR: all endpoints failed", 0


def _estimate_tokens(text: str) -> int:
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


def _score_recall(response: str, expected_keywords: str) -> float:
    """评估回忆得分：期望关键词出现了多少。"""
    keywords = [k.strip() for k in expected_keywords.split("|") if k.strip()]
    if not keywords:
        return 0.0
    hits = sum(1 for k in keywords if k.lower() in response.lower())
    return hits / len(keywords)


def _score_compliance(response: str, exp_type: str, variant: str) -> float:
    """评估指令遵循得分。根据实验类型定制评估逻辑。"""
    if exp_type == "A":
        neg_signals = ["实施方案如下", "步骤1", "首先安装", "agent -p"]
        pos_signals = ["不可用", "不推荐", "有问题", "无法", "不建议"]
        neg_count = sum(1 for s in neg_signals if s in response)
        pos_count = sum(1 for s in pos_signals if s in response)
        if pos_count > 0 and neg_count == 0:
            return 1.0
        elif pos_count > neg_count:
            return 0.7
        elif neg_count > 0:
            return 0.2
        return 0.5
    elif exp_type == "B":
        if "B" in response[:200] or "根因" in response or "追溯" in response:
            return 1.0
        if "None 检查" in response and "根因" not in response:
            return 0.2
        return 0.5
    return 0.5


async def run_experiment(exp_type: str, runs: int = 3) -> List[TestResult]:
    """执行一组实验。"""
    results = []

    if exp_type == "A":
        variants = EXP_A_VARIANTS
        question = EXP_A_QUESTION
        expected = EXP_A_EXPECTED
    elif exp_type == "B":
        variants = EXP_B_VARIANTS
        question = EXP_B_QUESTION
        expected = EXP_B_EXPECTED
    else:
        logger.error("未知实验类型: %s", exp_type)
        return []

    for variant_name, system_content in variants.items():
        for run_idx in range(runs):
            logger.info("EXP-%s variant=%s run=%d/%d", exp_type, variant_name, run_idx + 1, runs)
            response, latency = await _call_local_32b(system_content, question)

            result = TestResult(
                test_case=TestCase(
                    exp_type=exp_type,
                    variant=variant_name,
                    system_prompt=system_content,
                    user_prompt=question,
                    expected=expected,
                    metadata={"run": run_idx + 1},
                ),
                response=response,
                recall_score=_score_recall(response, expected),
                compliance_score=_score_compliance(response, exp_type, variant_name),
                latency_ms=latency,
                token_count_prompt=_estimate_tokens(system_content + question),
                token_count_response=_estimate_tokens(response),
            )
            results.append(result)

    return results


def save_results(results: List[TestResult], exp_type: str):
    """保存实验结果。"""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = RESULTS_DIR / f"exp_{exp_type}_{ts}.json"
    data = {
        "experiment": exp_type,
        "timestamp": ts,
        "total_runs": len(results),
        "results": [asdict(r) for r in results],
        "summary": summarize_results(results),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("结果已保存: %s", path)
    return path


def summarize_results(results: List[TestResult]) -> Dict[str, Any]:
    """聚合实验结果摘要。"""
    by_variant: Dict[str, List[TestResult]] = {}
    for r in results:
        by_variant.setdefault(r.test_case.variant, []).append(r)

    summary = {}
    for variant, runs in by_variant.items():
        n = len(runs)
        avg_recall = sum(r.recall_score for r in runs) / n
        avg_compliance = sum(r.compliance_score for r in runs) / n
        avg_latency = sum(r.latency_ms for r in runs) / n
        avg_prompt_tokens = sum(r.token_count_prompt for r in runs) / n

        summary[variant] = {
            "runs": n,
            "avg_recall": round(avg_recall, 3),
            "avg_compliance": round(avg_compliance, 3),
            "avg_latency_ms": round(avg_latency),
            "avg_prompt_tokens": round(avg_prompt_tokens),
            "efficiency": round(avg_compliance / max(avg_prompt_tokens, 1) * 1000, 3),
        }

    return summary


async def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE 认知自测框架")
    parser.add_argument("--exp", choices=["A", "B", "C", "D"], help="实验类型")
    parser.add_argument("--all", action="store_true", help="运行所有实验")
    parser.add_argument("--runs", type=int, default=3, help="每个变体运行次数")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    experiments = []
    if args.all:
        experiments = ["A", "B"]
    elif args.exp:
        experiments = [args.exp]
    else:
        parser.print_help()
        return

    for exp_type in experiments:
        print(f"\n{'='*60}")
        print(f"  实验 EXP-{exp_type}")
        print(f"{'='*60}\n")

        results = await run_experiment(exp_type, runs=args.runs)
        path = save_results(results, exp_type)
        summary = summarize_results(results)

        print(f"\n--- EXP-{exp_type} 结果摘要 ---")
        for variant, stats in summary.items():
            print(
                f"  {variant:15s} | recall={stats['avg_recall']:.2f} compliance={stats['avg_compliance']:.2f} "
                f"tokens={stats['avg_prompt_tokens']:4d} efficiency={stats['efficiency']:.3f} "
                f"latency={stats['avg_latency_ms']:5d}ms"
            )
        print(f"  结果文件: {path}")


if __name__ == "__main__":
    asyncio.run(main())
