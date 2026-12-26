"""
元治理引擎 — M1七域快检 + M2治理自治理

M1: 七域快检集成到return hook（轻量级，<200ms）
    每次return时自动检查七域关键指标，不需要LLM。

M2: 治理自治理
    governance_policy.json本身的版本追踪、变更审计。

用法:
  python scripts/governance/meta_governance.py --quick-check     # M1 七域快检
  python scripts/governance/meta_governance.py --self-governance  # M2 治理自治理
  python scripts/governance/meta_governance.py --full             # 全量
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def quick_seven_domain_check() -> dict:
    """M1: 七域快检（<200ms，纯文件读取，无LLM）。

    设计为嵌入return hook使用。
    返回七域健康信号 + 是否需要深度治理。
    """
    t0 = time.time()
    signals = {}
    needs_attention = []

    # 1. 日志域：检查moe_log大小
    moe_log = BASE_DIR / "data" / "moe_execution_log.jsonl"
    if moe_log.exists():
        size_mb = moe_log.stat().st_size / (1024 * 1024)
        signals["logs"] = "OK" if size_mb < 50 else "OVERSIZED"
        if size_mb >= 50:
            needs_attention.append("logs:oversized")

    # 2. 文档域：检查doc_index存在和新鲜度
    doc_idx = BASE_DIR / "data" / "doc_index.json"
    if doc_idx.exists():
        age_h = (time.time() - doc_idx.stat().st_mtime) / 3600
        signals["docs"] = "OK" if age_h < 24 else "STALE"
        if age_h >= 24:
            needs_attention.append("docs:stale_index")
    else:
        signals["docs"] = "MISSING"
        needs_attention.append("docs:no_index")

    # 3. 程序域：检查code_index
    code_idx = BASE_DIR / "data" / "code_index.json"
    if code_idx.exists():
        age_h = (time.time() - code_idx.stat().st_mtime) / 3600
        signals["code"] = "OK" if age_h < 24 else "STALE"
    else:
        signals["code"] = "MISSING"

    # 4. 配置域：governance_policy可读性
    gp = BASE_DIR / "config" / "governance_policy.json"
    if gp.exists():
        try:
            json.loads(gp.read_text(encoding="utf-8"))
            signals["config"] = "OK"
        except json.JSONDecodeError:
            signals["config"] = "CORRUPT"
            needs_attention.append("config:corrupt_policy")
    else:
        signals["config"] = "MISSING"

    # 5. 测试域：检查test目录非空
    tests_dir = BASE_DIR / "tests"
    if tests_dir.exists():
        test_count = len(list(tests_dir.rglob("test_*.py")))
        signals["test"] = "OK" if test_count > 0 else "EMPTY"
    else:
        signals["test"] = "MISSING"

    # 6. 数据域：knowledge_graph新鲜度
    kg = BASE_DIR / "data" / "knowledge_graph.json"
    if kg.exists():
        age_h = (time.time() - kg.stat().st_mtime) / 3600
        signals["data"] = "OK" if age_h < 48 else "STALE"
        if age_h >= 48:
            needs_attention.append("data:stale_kg")
    else:
        signals["data"] = "MISSING"

    # 7. DNA域：dna_registry存在
    dna = BASE_DIR / "data" / "dna_registry.json"
    if dna.exists():
        try:
            reg = json.loads(dna.read_text(encoding="utf-8"))
            signals["dna"] = "OK" if reg.get("core_documents") else "EMPTY"
        except json.JSONDecodeError:
            signals["dna"] = "CORRUPT"
    else:
        signals["dna"] = "MISSING"

    elapsed_ms = int((time.time() - t0) * 1000)
    ok_count = sum(1 for v in signals.values() if v == "OK")

    return {
        "signals": signals,
        "ok_count": ok_count,
        "total": len(signals),
        "needs_attention": needs_attention,
        "health": f"{ok_count}/{len(signals)}",
        "elapsed_ms": elapsed_ms,
    }


def self_governance() -> dict:
    """M2: 治理自治理——governance_policy.json变更审计。"""
    gp_path = BASE_DIR / "config" / "governance_policy.json"
    result = {"governance_policy": {}, "dna_registry": {}}

    if gp_path.exists():
        content = gp_path.read_text(encoding="utf-8")
        content_hash = hashlib.md5(content.encode()).hexdigest()[:12]
        try:
            data = json.loads(content)
            result["governance_policy"] = {
                "version": data.get("version", "?"),
                "updated": data.get("updated", "?"),
                "content_hash": content_hash,
                "sections": len(data),
                "size_bytes": len(content),
            }
        except json.JSONDecodeError:
            result["governance_policy"] = {"error": "parse_failed"}
    else:
        result["governance_policy"] = {"error": "not_found"}

    dna_path = BASE_DIR / "data" / "dna_registry.json"
    if dna_path.exists():
        content = dna_path.read_text(encoding="utf-8")
        content_hash = hashlib.md5(content.encode()).hexdigest()[:12]
        try:
            data = json.loads(content)
            result["dna_registry"] = {
                "version": data.get("dna_version", "?"),
                "updated": data.get("updated", "?"),
                "content_hash": content_hash,
                "core_docs": len(data.get("core_documents", [])),
                "rules": len(data.get("dependency_rules", [])),
            }
        except json.JSONDecodeError:
            result["dna_registry"] = {"error": "parse_failed"}

    retention_path = BASE_DIR / "config" / "governance_policy.json"
    if retention_path.exists():
        try:
            pol = json.loads(retention_path.read_text(encoding="utf-8"))
            retention = pol.get("data_retention", {})
            result["retention_policy"] = retention
        except (json.JSONDecodeError, OSError):
            pass

    return result


def full_meta_governance() -> dict:
    """全量元治理。"""
    return {
        "quick_check": quick_seven_domain_check(),
        "self_governance": self_governance(),
    }


def main():
    parser = argparse.ArgumentParser(description="Meta Governance Engine (M1-M2)")
    parser.add_argument("--quick-check", action="store_true")
    parser.add_argument("--self-governance", action="store_true")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()

    if args.quick_check:
        result = quick_seven_domain_check()
    elif args.self_governance:
        result = self_governance()
    elif args.full:
        result = full_meta_governance()
    else:
        result = quick_seven_domain_check()

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
