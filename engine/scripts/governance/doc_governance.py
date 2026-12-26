"""
文档域治理引擎 — G1-G7一体化

G1: 文档元数据检查（基于doc_index.json）
G2: 分类治理（unknown类型识别）
G3: 关联关系检查（relates字段完整性）
G4: 按类型质量检查（D-FORMAT合规、frontmatter完整性）
G5: D-FORMAT修复扫描
G6: 过时检测+归档建议
G7: 文档治理仪表盘

用法:
  python scripts/governance/doc_governance.py --check           # 全量检查
  python scripts/governance/doc_governance.py --dashboard       # 仪表盘
  python scripts/governance/doc_governance.py --fix-dformat     # 扫描D-FORMAT缺失
  python scripts/governance/doc_governance.py --stale-detect    # 过时文档检测
"""

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DOC_INDEX_PATH = BASE_DIR / "data" / "doc_index.json"

REQUIRED_FM_FIELDS = {"doc_id", "module", "type", "status"}
RECOMMENDED_FM_FIELDS = {"version", "keywords", "relates"}

DOC_TYPE_RULES = {
    "planning": {"must_have": ["status"], "recommended": ["version", "relates"]},
    "design": {"must_have": ["status", "version"], "recommended": ["relates"]},
    "spec": {"must_have": ["status", "version"], "recommended": ["relates"]},
    "summary": {"must_have": ["status"], "recommended": []},
    "howto": {"must_have": ["status"], "recommended": []},
    "fix": {"must_have": ["status"], "recommended": ["relates"]},
    "rule": {"must_have": ["status"], "recommended": []},
    "analysis": {"must_have": ["status"], "recommended": ["relates"]},
    "operations": {"must_have": ["status"], "recommended": []},
    "guide": {"must_have": ["status"], "recommended": []},
    "reference": {"must_have": ["status", "version"], "recommended": ["relates"]},
    "evaluation": {"must_have": ["status"], "recommended": ["relates"]},
    "execution_plan": {"must_have": ["status", "version"], "recommended": ["relates"]},
}


def load_doc_index() -> list:
    """读 doc_index 真源；不可用就抛错，**不再**返回 []。

    实测病灶（tmp/w4_reprobe_q2.py 情形 C）：旧版索引缺失时返回 [] →
    `check_all_docs()` 得 `total=0` 且六类 issues 全空 → 整项文档治理拿到一个
    看起来一切正常的 **vacuous pass**。`[]` 与"索引里真的没有任何文档"同形，
    分不清就不能拿来当证据。
    """
    if not DOC_INDEX_PATH.exists():
        raise RuntimeError(
            f"doc_index 真源不存在: {DOC_INDEX_PATH} → 先跑 build_all_indexes.py --only doc；"
            "在它修好之前，doc_governance 的一切计数与 health 判定都不可信"
        )
    data = json.loads(DOC_INDEX_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        # 事实核对：现网 doc_index.json 顶层是 list（实测 1799 条）。
        # StorageBridge.load_doc_index 的注解写的是 Dict[str, Any] —— 注解与事实不符，
        # 这里按**事实**校验，不按注解（否则会把真形状判成非法）。
        raise RuntimeError(
            f"doc_index 形状非法：期望 list，实得 {type(data).__name__} → 真源已损坏，勿自动重建"
        )
    if not data:
        raise RuntimeError(
            f"doc_index 真源为空数组（{DOC_INDEX_PATH}）→ 与缺失同类，"
            "返回 [] 会让检查 vacuous pass，故一律抛错"
        )
    return data


def check_all_docs() -> dict:
    """G1-G4: 全量文档检查。"""
    docs = load_doc_index()
    results = {
        "total": len(docs),
        "by_module": Counter(),
        "by_type": Counter(),
        "by_status": Counter(),
        "issues": {
            "missing_dformat": [],
            "unknown_type": [],
            "missing_required_fields": [],
            "missing_relates": [],
            "superseded_active": [],
            "stale": [],
        },
    }

    now = time.time()

    for doc in docs:
        module = doc.get("module", "unknown")
        doc_type = doc.get("type", "unknown")
        status = doc.get("status", "unknown")
        path = doc.get("path", "")

        results["by_module"][module] += 1
        results["by_type"][doc_type] += 1
        results["by_status"][status] += 1

        if not doc.get("has_dformat", False):
            full_path = BASE_DIR / path
            if full_path.exists():
                content = full_path.read_text(encoding="utf-8", errors="replace")[:200]
                has_dformat = "D-FORMAT" in content
            else:
                has_dformat = False
            if not has_dformat:
                results["issues"]["missing_dformat"].append(path)

        if doc_type == "unknown":
            results["issues"]["unknown_type"].append(path)

        missing = REQUIRED_FM_FIELDS - set(doc.keys())
        if missing:
            results["issues"]["missing_required_fields"].append(
                {
                    "path": path,
                    "missing": list(missing),
                }
            )

        if not doc.get("relates") and doc_type in ("planning", "design", "spec", "execution_plan"):
            results["issues"]["missing_relates"].append(path)

        if status == "active" and doc_type == "planning":
            full_path = BASE_DIR / path
            if full_path.exists():
                age_days = (now - full_path.stat().st_mtime) / 86400
                if age_days > 30:
                    results["issues"]["stale"].append(
                        {
                            "path": path,
                            "age_days": round(age_days, 1),
                        }
                    )

    results["by_module"] = dict(results["by_module"].most_common())
    results["by_type"] = dict(results["by_type"].most_common())
    results["by_status"] = dict(results["by_status"].most_common())

    for k, v in results["issues"].items():
        results["issues"][k] = v[:30]

    return results


def dformat_scan() -> dict:
    """G5: 扫描D-FORMAT缺失的文档。"""
    docs = load_doc_index()
    non_compliant = []

    for doc in docs:
        path = doc.get("path", "")
        full_path = BASE_DIR / path
        if not full_path.exists():
            continue

        content = full_path.read_text(encoding="utf-8", errors="replace")[:500]
        has_dformat = "D-FORMAT" in content
        has_frontmatter = content.strip().startswith("---")

        if not has_dformat or not has_frontmatter:
            non_compliant.append(
                {
                    "path": path,
                    "has_dformat": has_dformat,
                    "has_frontmatter": has_frontmatter,
                    "module": doc.get("module", "?"),
                    "type": doc.get("type", "?"),
                }
            )

    return {
        "total_scanned": len(docs),
        "non_compliant": len(non_compliant),
        "compliance_rate": round((len(docs) - len(non_compliant)) / max(len(docs), 1) * 100, 1),
        "files": non_compliant[:50],
    }


def stale_detect() -> dict:
    """G6: 过时文档检测。"""
    docs = load_doc_index()
    now = time.time()
    stale = []

    for doc in docs:
        if doc.get("status") != "active":
            continue
        path = doc.get("path", "")
        full_path = BASE_DIR / path
        if not full_path.exists():
            stale.append({"path": path, "reason": "file_missing"})
            continue

        age_days = (now - full_path.stat().st_mtime) / 86400
        doc_type = doc.get("type", "unknown")

        thresholds = {
            "planning": 30,
            "design": 60,
            "spec": 90,
            "summary": 120,
            "howto": 180,
            "fix": 60,
            "operations": 90,
            "guide": 120,
        }
        threshold = thresholds.get(doc_type, 90)

        if age_days > threshold:
            stale.append(
                {
                    "path": path,
                    "type": doc_type,
                    "age_days": round(age_days, 1),
                    "threshold_days": threshold,
                    "reason": "stale",
                }
            )

    return {
        "total_active": sum(1 for d in docs if d.get("status") == "active"),
        "stale_count": len(stale),
        "stale_docs": stale[:30],
    }


def dashboard() -> dict:
    """G7: 文档治理仪表盘。"""
    check = check_all_docs()
    dformat = dformat_scan()
    stale = stale_detect()

    total = check["total"]
    issues = check["issues"]

    return {
        "total_docs": total,
        "dformat_compliance": f"{dformat['compliance_rate']}%",
        "unknown_type_count": len(issues["unknown_type"]),
        "missing_relates_count": len(issues["missing_relates"]),
        "stale_docs": stale["stale_count"],
        "by_module_top5": dict(list(check["by_module"].items())[:5]),
        "by_type_top5": dict(list(check["by_type"].items())[:5]),
        "by_status": check["by_status"],
        "health": "OK" if dformat["compliance_rate"] > 80 and stale["stale_count"] < 10 else "NEEDS_ATTENTION",
    }


def main():
    parser = argparse.ArgumentParser(description="Document Governance Engine")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--fix-dformat", action="store_true")
    parser.add_argument("--stale-detect", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        if args.dashboard:
            result = dashboard()
        elif args.check:
            result = check_all_docs()
        elif args.fix_dformat:
            result = dformat_scan()
        elif args.stale_detect:
            result = stale_detect()
        else:
            result = dashboard()
    except RuntimeError as exc:
        # 真源不可用：出**显式 error 状态 + 非零退出码**。仍打 JSON（这是 JSON 工具，
        # traceback 会污染契约），但绝不给一个 total=0 的形状让调用方读成"通过"。
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False, indent=2))
        sys.exit(1)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
