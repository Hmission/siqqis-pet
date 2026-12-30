#!/usr/bin/env python3
"""
rag_index_refresh.py — RAG 索引增量刷新脚本

用途：
  在文档变更后（post-commit）增量更新 RAG 向量索引，
  无需每次提交后手动重建全量索引。

用法：
  python scripts/search/kg_wenpu/rag_index_refresh.py
  python scripts/search/kg_wenpu/rag_index_refresh.py --force   # 全量重建

环境变量逃生口：
  SIQQIS_SKIP_RAG_REFRESH=1  跳过刷新
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="RAG 索引增量刷新")
    parser.add_argument("--force", action="store_true", help="全量重建而非增量更新")
    args = parser.parse_args()

    if os.environ.get("SIQQIS_SKIP_RAG_REFRESH") == "1":
        logger.info("[rag-refresh] SKIP_RAG_REFRESH=1, skipping")
        return 0

    # 动态 import（避免模块加载影响 git hook 速度）
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
        from scripts.search.kg_wenpu.rag_service import build_index, stats
    except ImportError as e:
        logger.warning("[rag-refresh] Import failed: %s, skipping", e)
        return 0

    t0 = time.time()

    try:
        if args.force:
            logger.info("[rag-refresh] Full rebuild...")
            result = build_index(force=True, show_progress=False)
        else:
            logger.info("[rag-refresh] Incremental update...")
            result = build_index(incremental=True, show_progress=False)

        elapsed = time.time() - t0
        status = result.get("status", result.get("total_blocks", "?"))
        logger.info("[rag-refresh] Done: %s (%.1fs)", status, elapsed)
        return 0

    except Exception as e:
        logger.warning("[rag-refresh] Failed: %s (non-blocking)", e)
        return 0


if __name__ == "__main__":
    sys.exit(main())
