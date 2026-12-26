#!/usr/bin/env python3
"""concept_extractor.py — LLM层 concept/bug 抽取（GAP-C iter-014）

handoff_v2 GAP-C: "LLM 层 concept/bug 抽取 · index/by-concept by-bug 目录现为空"
    需要新 distiller 阶段或独立 LLM pass

实现（零LLM token版）:
    不调LLM，从文档/代码中通过规则抽取concept标签和bug记录
    - concept: 从 docs/**/*.md 文件名/标题/关键词中提取领域概念
    - bug: 从 docs/debug/*.md 和 docs/review/*.md 中提取已知bug记录

    产出:
    - data/knowledge_graph/index/by-concept/*.json
    - data/knowledge_graph/index/by-bug/*.json

使用:
    python scripts/agent/concept_extractor.py               # 运行一次抽取
    python scripts/agent/concept_extractor.py --rebuild     # 全量重建
    python scripts/agent/concept_extractor.py --report      # 报告统计
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INDEX_DIR = ROOT / "data" / "knowledge_graph" / "index"
CONCEPT_DIR = INDEX_DIR / "by-concept"
BUG_DIR = INDEX_DIR / "by-bug"
CONCEPT_DIR.mkdir(parents=True, exist_ok=True)
BUG_DIR.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── 主题词映射表 ───────────────────────────────────────────────────────────

# 从文件名关键词 → concept标签
CONCEPT_KEYWORDS = {
    "agent": "agent系统",
    "canvas": "画布/Canvas",
    "pipeline": "流水线/Pipeline",
    "workflow": "工作流",
    "engine": "执行引擎",
    "governance": "治理/Governance",
    "debug": "调试/Debug",
    "review": "审核/Review",
    "session": "会话管理",
    "memory": "记忆/Memory",
    "auth": "认证/Auth",
    "api": "API",
    "daemon": "守护进程",
    "gate": "门禁/Gate",
    "route": "路由/Route",
    "perception": "感知/Perception",
    "pulse": "脉搏",
    "subconscious": "潜意识",
    "biomimetic": "仿生学",
    "night": "夜间治理",
    "deploy": "部署",
    "index": "索引",
    "checkpoint": "检查点",
    "closure": "闭环",
    "carryover": "续接",
    "snapshot": "快照",
    "distill": "蒸馏",
    "sovereignty": "主权",
    "persona": "人格",
    "meta-rule": "元规则",
    "spot_check": "质检",
    "paused": "暂停态",
    "resume": "恢复",
    "sop": "SOP标准作业",
    "adr": "架构决策记录",
    "party": "党支部",
    "king": "大王",
    "love": "爱/Love",
    "dopamine": "多巴胺",
    "emotion": "情绪",
    "gut": "肠脑轴",
    "appetite": "资源消耗",
    "dream": "做梦/REM",
    "circadian": "昼夜节律",
    "growth": "成长/Evolution",
    "iteration": "迭代/Iter",
    "sentry": "哨兵",
    "cleanup": "清理",
    "smoke": "冒烟测试",
    "worker": "Worker",
    "queue": "队列",
    "partition": "分区",
    "cache": "缓存",
    "startup": "启动",
    "inbox": "收件箱",
    "manifest": "清单/Manifest",
    "starmap": "星图/Starmap",
    "projection": "投影",
    "lineage": "谱系",
    "offspring": "繁衍/胶囊",
    "firewall": "防火墙/防壁",
    "vote": "投票",
}


def extract_concepts_from_docs() -> list[dict]:
    """从 docs/ 目录抽取 concept 索引。

    扫描 docs/**/*.md，从文件名和首个#标题中抽取概念标签。
    """
    concepts = {}
    docs_root = ROOT / "docs"

    for md_file in docs_root.rglob("*.md"):
        rel_path = md_file.relative_to(docs_root)
        filename = md_file.name.lower()

        # 从文件名提取关键词
        matched_tags = set()
        for kw, tag in CONCEPT_KEYWORDS.items():
            if kw in filename.replace("-", " ").replace("_", " "):
                matched_tags.add(tag)

        # 从第一个#标题中提取补充标签
        try:
            first_lines = []
            for line in md_file.read_text(encoding="utf-8", errors="ignore").split("\n")[:15]:
                first_lines.append(line)
                if line.startswith("# "):
                    title = line[2:].strip().lower()
                    for kw, tag in CONCEPT_KEYWORDS.items():
                        if kw in title:
                            matched_tags.add(tag)
                    break
        except Exception:
            pass

        if not matched_tags:
            # 用目录名作回落
            parent_tag = CONCEPT_KEYWORDS.get(
                md_file.parent.name.lower().replace("_", " "),
                None,
            )
            if parent_tag:
                matched_tags.add(parent_tag)
            else:
                matched_tags.add(f"领域:{md_file.parent.name}")

        for tag in matched_tags:
            if tag not in concepts:
                concepts[tag] = {"files": [], "count": 0}
            concepts[tag]["files"].append(str(rel_path))
            concepts[tag]["count"] += 1

    return [
        {
            "concept": tag,
            "doc_count": info["count"],
            "docs": info["files"][:10],  # 最多存10个路径引用
            "total_docs": len(info["files"]),
        }
        for tag, info in sorted(concepts.items(), key=lambda x: -x[1]["count"])
    ]


def extract_bugs_from_docs() -> list[dict]:
    """从 docs/debug/ 和 docs/review/ 中抽取已知 bug 记录。

    匹配模式:
    - ## Bug / ### Bug / - [Bug] / ##修复 / FIX
    - 文件名的关键词: fix / bug / debug
    """
    bugs = []
    source_dirs = [
        ROOT / "docs" / "debug",
        ROOT / "docs" / "review",
        ROOT / "docs" / "platform",
    ]

    for src_dir in source_dirs:
        if not src_dir.exists():
            continue
        for md_file in src_dir.rglob("*.md"):
            rel_path = md_file.relative_to(ROOT / "docs")
            try:
                content = md_file.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue

            # 查找bug/fix标题行
            bug_sections = []
            for i, line in enumerate(content.split("\n")):
                line_stripped = line.strip()
                if re.search(
                    r"(bug|fix|fix:|修复|修:|BUG|FIXED|known.?issue|已知问题|regression)",
                    line_stripped,
                    re.IGNORECASE,
                ):
                    # 尝试捕获下面几行作为描述
                    context_lines = content.split("\n")[i : i + 5]
                    desc = " ".join(l.strip() for l in context_lines if l.strip() and not l.strip().startswith("---"))[
                        :200
                    ]
                    bug_sections.append({"line": i + 1, "heading": line_stripped[:120], "context": desc})

            if bug_sections:
                bugs.append(
                    {
                        "source": str(rel_path),
                        "title_hint": md_file.name.replace(".md", "").replace("-", " ").replace("_", " "),
                        "bug_refs": bug_sections[:5],  # 每文件最多5条
                        "bug_count": len(bug_sections),
                    }
                )

    return bugs


def write_concept_index(concepts: list[dict]) -> dict:
    """写入 by-concept 索引文件。"""
    for c in concepts:
        tag_slug = re.sub(r"[^\w]", "_", c["concept"].lower())[:50]
        path = CONCEPT_DIR / f"{tag_slug}.json"
        payload = {
            "concept": c["concept"],
            "indexed_at": _now_iso(),
            "source": "concept_extractor.py",
            "doc_count": c["doc_count"],
            "total_docs": c["total_docs"],
            "docs": c["docs"],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 写concept清单
    manifest = {
        "indexed_at": _now_iso(),
        "total_concepts": len(concepts),
        "concepts": [c["concept"] for c in concepts],
    }
    (CONCEPT_DIR / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def write_bug_index(bugs: list[dict]) -> dict:
    """写入 by-bug 索引文件。"""
    for i, b in enumerate(bugs):
        slug = re.sub(r"[^\w]", "_", b["source"].replace("docs/", ""))[:60]
        path = BUG_DIR / f"{slug}_{i}.json"
        payload = {
            "source": b["source"],
            "indexed_at": _now_iso(),
            "bug_count": b["bug_count"],
            "bug_refs": b["bug_refs"],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 汇总所有bug条目
    all_bugs = []
    for b in bugs:
        for ref in b["bug_refs"]:
            all_bugs.append(
                {
                    "source": b["source"],
                    "heading": ref["heading"],
                    "context": ref["context"][:150],
                }
            )

    manifest = {
        "indexed_at": _now_iso(),
        "total_bug_sources": len(bugs),
        "total_bug_entries": len(all_bugs),
        "bugs": all_bugs[:50],  # 最多存50条
    }
    (BUG_DIR / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Concept/Bug 索引抽取")
    parser.add_argument("--rebuild", action="store_true", help="清空并重建所有索引")
    parser.add_argument("--report", action="store_true", help="仅输出统计报告")
    args = parser.parse_args()

    if args.rebuild:
        # 清空现有索引
        for f in CONCEPT_DIR.glob("*.json"):
            f.unlink()
        for f in BUG_DIR.glob("*.json"):
            f.unlink()

    concepts = extract_concepts_from_docs()
    bugs = extract_bugs_from_docs()

    concept_manifest = write_concept_index(concepts)
    bug_manifest = write_bug_index(bugs)

    if args.report or True:
        print(
            json.dumps(
                {
                    "concepts": concept_manifest,
                    "bugs": {
                        "total_sources": bug_manifest["total_bug_sources"],
                        "total_entries": bug_manifest["total_bug_entries"],
                    },
                    "ts": _now_iso(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )

    # 更新 audit_ledger
    audit_line = json.dumps(
        {
            "schema": "kg_audit_event.v1",
            "timestamp": _now_iso(),
            "operation": "index_populated",
            "source": "concept_extractor.GAP-C",
            "after": {
                "concepts_indexed": len(concepts),
                "bug_sources_indexed": len(bugs),
            },
        }
    )
    with open(ROOT / "data" / "knowledge_graph" / "audit_ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(audit_line + "\n")


if __name__ == "__main__":
    main()
