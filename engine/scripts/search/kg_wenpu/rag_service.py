"""
rag_service.py — 独立 RAG 文档检索引擎

Phase 2 核心：基于本地 BGE Embedding 模型，为 docs/ 核心文档
构建预计算向量索引，提供毫秒级语义检索。

架构：
  1. 文档分块：按 ##/### 标题分 section
  2. 批量嵌入：进程内直接加载 BGE 模型，不走 HTTP
  3. 向量存储：numpy 矩阵 (.npy) + JSON 元数据
  4. 查询：embed(query) → 矩阵余弦相似度 → top-k

数据流：
  docs/*.md → extract_blocks() → batch_embed(32) → doc_embeddings.npy
  query → embed() → cosine_sim(matrix, q_vec) → top-k results
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_RAG_DIR = _PROJECT_ROOT / "data" / "rag"
_DOCS_DIR = _PROJECT_ROOT / "docs"

# 索引文件
_EMBEDDINGS_FILE = _RAG_DIR / "doc_embeddings.npy"
_METADATA_FILE = _RAG_DIR / "doc_metadata.json"
_INDEX_STATS_FILE = _RAG_DIR / "index_stats.json"
_FILE_MANIFEST_FILE = _RAG_DIR / "file_manifest.json"

# 分块配置
_MAX_CHUNK_CHARS = 800   # 单块最大字符数
_MIN_CHUNK_CHARS = 30    # 单块最小字符数（忽略过小块）
_BATCH_SIZE = 32         # 批量嵌入大小

# 默认索引文档目录（相对 docs/ 的路径前缀）
_DEFAULT_INCLUDE_DIRS = [
    # 核心（原 9 个）
    "platform/",
    "adr/",
    "engine/",
    "pipeline/",
    "governance/",
    "_governance/",
    "api/",
    "config/",
    "design/",
    # Phase B 扩展（Tier 1: 高价值）
    "sop/",
    "workflow_studio/",
    "editing/",
    "creative/",
    "meiyu/",
    "operations/",
    "proposals/",
    "courses/",
    # Phase B 扩展（Tier 2: 中等价值）
    "king_console/",
    "dashboard/",
    "testing/",
]
# 排除的子目录（如历史复盘、会话记录等低价值内容）
_DEFAULT_EXCLUDE_DIRS = [
    "platform/retro_runs/",
    "platform/night_backlog/",
    "_cursor_session/",
]

# 缓存
_embeddings_cache: Optional[np.ndarray] = None
_metadata_cache: Optional[List[Dict[str, Any]]] = None
_embed_model: Any = None  # 懒加载的 BGE 模型
_cache_lock = threading.Lock()  # Phase C: 线程安全
_query_embed_cache: Dict[str, List[float]] = {}  # Phase C: 查询嵌入缓存

# 索引版本（Phase C: 版本管理）
_INDEX_VERSION = "2.1"


# ═══════════════════════════════════════════════════════════
# 文档分块
# ═══════════════════════════════════════════════════════════

def extract_doc_blocks(
    file_path: Path,
    *,
    max_chunk_chars: int = _MAX_CHUNK_CHARS,
    min_chunk_chars: int = _MIN_CHUNK_CHARS,
) -> List[Dict[str, Any]]:
    """从 Markdown 文档提取语义块。

    策略：
      1. 解析 YAML frontmatter
      2. 按 ## / ### 标题分 section
      3. 过大的 section 按段落再拆分
      4. 过滤过小的块
    """
    try:
        content = file_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []

    try:
        rel_path = str(file_path.relative_to(_PROJECT_ROOT))
    except ValueError:
        # 路径不在 _PROJECT_ROOT 下（如测试临时目录），降级为文件名
        rel_path = file_path.name

    # Frontmatter
    fm_meta: Dict[str, str] = {}
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if fm_match:
        fm_text = fm_match.group(1)
        for line in fm_text.split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                fm_meta[k.strip()] = v.strip().strip('"').strip("'")
        content = content[fm_match.end():]

    blocks: List[Dict[str, Any]] = []

    # 按标题分 section
    sections = re.split(r"^(#{1,4}\s+.+)$", content, flags=re.MULTILINE)

    # Intro section (标题前内容)
    intro = sections[0].strip() if sections else ""
    if len(intro) >= min_chunk_chars:
        blocks.append(_make_block(
            rel_path=rel_path,
            section_id=f"{rel_path}::intro",
            heading=fm_meta.get("title", file_path.stem),
            body=intro,
            fm_meta=fm_meta,
            start_line=1,
        ))

    # Named sections
    for i in range(1, len(sections), 2):
        if i + 1 >= len(sections):
            break
        heading = sections[i].strip()
        body = sections[i + 1].strip()
        if len(body) < min_chunk_chars:
            continue

        # 大块按段落拆分
        if len(body) > max_chunk_chars:
            sub_blocks = _split_long_section(rel_path, heading, body, fm_meta, max_chunk_chars, min_chunk_chars)
            blocks.extend(sub_blocks)
        else:
            blocks.append(_make_block(
                rel_path=rel_path,
                section_id=f"{rel_path}::{_safe_id(heading)}",
                heading=heading,
                body=body,
                fm_meta=fm_meta,
            ))

    return blocks


def _make_block(
    *,
    rel_path: str,
    section_id: str,
    heading: str,
    body: str,
    fm_meta: Dict[str, str],
    start_line: int = 0,
) -> Dict[str, Any]:
    """构建单个文档块。"""
    # 构建搜索文本：标题 + 摘要
    summary = body[:400].replace("\n", " ")
    search_text = f"{heading}\n{summary}"

    return {
        "id": section_id,
        "file": rel_path,
        "heading": heading,
        "summary": summary,
        "search_text": search_text,
        "body_preview": body[:1000],
        "char_count": len(body),
        "content_hash": hashlib.md5(body.encode()).hexdigest()[:12],
        "doc_id": fm_meta.get("doc_id", ""),
        "title": fm_meta.get("title", ""),
        "module": fm_meta.get("module", ""),
        "type": fm_meta.get("type", ""),
    }


def _safe_id(heading: str) -> str:
    """标题转安全 ID。"""
    return re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff-]", "_", heading.strip("# ").strip())[:60]


def _split_long_section(
    rel_path: str,
    heading: str,
    body: str,
    fm_meta: Dict[str, str],
    max_chars: int,
    min_chars: int,
) -> List[Dict[str, Any]]:
    """将过长 section 按段落拆分。"""
    paras = re.split(r"\n\s*\n", body)
    blocks = []
    buffer = ""
    part = 1

    for para in paras:
        para = para.strip()
        if not para:
            continue
        if len(buffer) + len(para) > max_chars and len(buffer) >= min_chars:
            blocks.append(_make_block(
                rel_path=rel_path,
                section_id=f"{rel_path}::{_safe_id(heading)}_p{part}",
                heading=f"{heading} (part {part})",
                body=buffer,
                fm_meta=fm_meta,
            ))
            buffer = para
            part += 1
        else:
            buffer = f"{buffer}\n\n{para}" if buffer else para

    if len(buffer) >= min_chars:
        blocks.append(_make_block(
            rel_path=rel_path,
            section_id=f"{rel_path}::{_safe_id(heading)}_p{part}",
            heading=f"{heading} (part {part})" if part > 1 else heading,
            body=buffer,
            fm_meta=fm_meta,
        ))

    return blocks


# ═══════════════════════════════════════════════════════════
# 文件清单 + 增量更新
# ═══════════════════════════════════════════════════════════

def _compute_file_hash(file_path: Path) -> str:
    """计算文件的 MD5 哈希（用于变更检测）。"""
    try:
        data = file_path.read_bytes()
        return hashlib.md5(data).hexdigest()[:16]
    except Exception:
        return ""


def _scan_doc_files(
    include_dirs: Optional[List[str]] = None,
    exclude_dirs: Optional[List[str]] = None,
) -> Dict[str, Dict[str, Any]]:
    """扫描文档目录，返回 {rel_path: {mtime, content_hash, abs_path}}。"""
    dirs = include_dirs or _DEFAULT_INCLUDE_DIRS
    xdirs = exclude_dirs or _DEFAULT_EXCLUDE_DIRS
    result: Dict[str, Dict[str, Any]] = {}

    for d in dirs:
        scan_dir = _DOCS_DIR / d
        if not scan_dir.exists():
            continue
        for fp in sorted(scan_dir.rglob("*.md")):
            try:
                rel = str(fp.relative_to(_DOCS_DIR)).replace("\\", "/")
            except ValueError:
                continue
            if any(rel.startswith(ex.rstrip("/")) for ex in xdirs):
                continue
            try:
                mtime = fp.stat().st_mtime
            except OSError:
                mtime = 0
            result[rel] = {
                "mtime": mtime,
                "content_hash": _compute_file_hash(fp),
                "abs_path": str(fp),
            }
    return result


def _load_file_manifest() -> Dict[str, Any]:
    """加载文件清单。"""
    if _FILE_MANIFEST_FILE.exists():
        try:
            with open(_FILE_MANIFEST_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            pass
    return {"version": 2, "files": {}}


def _save_file_manifest(manifest: Dict[str, Any]) -> None:
    """保存文件清单。"""
    _RAG_DIR.mkdir(parents=True, exist_ok=True)
    with open(_FILE_MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def _get_removable_block_ids(
    manifest_files: Dict[str, Any],
    current_files: Dict[str, Any],
) -> set:
    """返回需要从索引中删除的 block_id 集合。"""
    removable: set = set()
    # 已删除的文件
    for rel, info in manifest_files.items():
        if rel not in current_files:
            removable.update(info.get("block_ids", []))
    # 已变更的文件
    for rel, info in manifest_files.items():
        cur = current_files.get(rel)
        if cur is None:
            continue
        if info.get("mtime") != cur.get("mtime") or info.get("content_hash") != cur.get("content_hash"):
            removable.update(info.get("block_ids", []))
    return removable


# ═══════════════════════════════════════════════════════════
# 索引构建
# ═══════════════════════════════════════════════════════════

def _load_embed_model():
    """懒加载 BGE 嵌入模型（进程内，不走 HTTP）。"""
    global _embed_model
    if _embed_model is not None:
        return _embed_model

    import sys
    _scripts_root = str(_PROJECT_ROOT / "scripts")
    if _scripts_root not in sys.path:
        sys.path.insert(0, _scripts_root)

    from embedding.model_loader import auto_load_model
    _embed_model, msg = auto_load_model(device=None)
    if not _embed_model.is_loaded:
        raise RuntimeError(f"Failed to load BGE model: {msg}")
    logger.info("[rag] BGE model loaded: %s", msg)
    return _embed_model


def warmup() -> Dict[str, Any]:
    """Phase C: 预加载 BGE 嵌入模型。

    在第一次 build_index/search 前调用，缩短首次查询延迟。
    线程安全，可重复调用。
    """
    t0 = time.time()
    try:
        _load_embed_model()
        return {"status": "ok", "model_ready": True, "time_s": round(time.time() - t0, 2)}
    except Exception as e:
        logger.warning("[rag] Warmup failed: %s", e)
        return {"status": "failed", "error": str(e), "time_s": round(time.time() - t0, 2)}


def _embed_texts(texts: List[str]) -> Optional[List[List[float]]]:
    """进程内直接调用 BGE 模型编码，带重试和降级。"""
    # 尝试 1: 进程内 BGE GPU 模型
    try:
        model = _load_embed_model()
        return model.encode(texts, batch_size=_BATCH_SIZE)
    except Exception as e1:
        logger.warning("[rag] Primary embed failed: %s, retrying...", e1)

    # 尝试 2: 重试（模型加载可能因临时资源不足失败）
    try:
        import time
        time.sleep(0.5)
        model = _load_embed_model()
        return model.encode(texts, batch_size=_BATCH_SIZE)
    except Exception as e2:
        logger.warning("[rag] Retry embed failed: %s, trying HTTP fallback...", e2)

    # 尝试 3: 降级到 ModelGateway HTTP 嵌入
    try:
        _scripts_root = str(_PROJECT_ROOT / "scripts")
        if _scripts_root not in __import__("sys").path:
            __import__("sys").path.insert(0, _scripts_root)
        from model.model_gateway import ModelGateway
        gw = ModelGateway()
        result = gw.embed(texts)
        if result.get("ok") and result.get("embeddings"):
            logger.info("[rag] HTTP fallback embed succeeded (%d texts)", len(texts))
            return result["embeddings"]
    except Exception as e3:
        logger.error("[rag] HTTP fallback embed also failed: %s", e3)

    return None


def _batch_embed_blocks(
    blocks: List[Dict[str, Any]],
    *,
    batch_size: int = _BATCH_SIZE,
    show_progress: bool = True,
) -> List[List[float]]:
    """批量嵌入文档块，进程内直调 BGE 模型。"""

    all_embeddings: List[List[float]] = []
    total = len(blocks)
    failed_batches = 0

    for b_start in range(0, total, batch_size):
        batch = blocks[b_start:b_start + batch_size]
        texts = [b["search_text"] for b in batch]

        embs = _embed_texts(texts)
        if embs and len(embs) == len(batch):
            all_embeddings.extend(embs)
        else:
            dim = 1024
            all_embeddings.extend([[0.0] * dim for _ in batch])
            failed_batches += 1

        if show_progress and b_start > 0 and b_start % (batch_size * 20) == 0:
            done = min(b_start, total)
            print(f"  [rag] embedded {done}/{total} blocks ({100*done//total}%)")

    if failed_batches and show_progress:
        print(f"  [rag] ⚠ {failed_batches} batches failed, filled with zero vectors")

    return all_embeddings


def build_index(
    *,
    force: bool = False,
    incremental: bool = False,
    include_dirs: Optional[List[str]] = None,
    batch_size: int = _BATCH_SIZE,
    show_progress: bool = True,
) -> Dict[str, Any]:
    """构建 RAG 索引：扫描 docs/ → 分块 → 批量嵌入 → 保存。

    Args:
        force: 强制重建，即使索引已存在
        incremental: 增量更新（仅处理变更文件，合并到已有索引）
        include_dirs: 要索引的目录列表（相对 docs/），None 使用默认核心目录
        batch_size: 嵌入批大小
        show_progress: 显示进度
    """
    global _embeddings_cache, _metadata_cache

    # Phase C: 提前预热嵌入模型（文件扫描期间并行加载）
    if show_progress:
        print("[rag] Pre-warming embedding model...")
    try:
        _load_embed_model()
    except RuntimeError:
        pass  # 嵌入阶段会重试 + 降级

    if incremental and _EMBEDDINGS_FILE.exists() and _METADATA_FILE.exists():
        return _incremental_rebuild(
            include_dirs=include_dirs,
            batch_size=batch_size,
            show_progress=show_progress,
        )

    if not force and _EMBEDDINGS_FILE.exists() and _METADATA_FILE.exists():
        if show_progress:
            print("[rag] Index exists, use force=True to rebuild")
        return _load_index_stats() or {"status": "exists"}

    dirs = include_dirs or _DEFAULT_INCLUDE_DIRS
    exclude_dirs = _DEFAULT_EXCLUDE_DIRS
    t0 = time.time()

    # 1. 扫描文档
    doc_files = []
    for d in dirs:
        scan_dir = _DOCS_DIR / d
        if scan_dir.exists():
            for fp in sorted(scan_dir.rglob("*.md")):
                rel = str(fp.relative_to(_DOCS_DIR)).replace("\\", "/")
                if any(rel.startswith(ex) for ex in exclude_dirs):
                    continue
                doc_files.append(fp)
    doc_files = sorted(set(doc_files))

    if show_progress:
        print(f"[rag] Scanning {len(doc_files)} markdown files from {len(dirs)} dirs: {dirs}")

    # 2. 提取所有文档块
    all_blocks: List[Dict[str, Any]] = []
    skipped = 0
    for fp in doc_files:
        blocks = extract_doc_blocks(fp)
        all_blocks.extend(blocks)
        if not blocks:
            skipped += 1

    extract_time = time.time() - t0
    if show_progress:
        print(f"[rag] Extracted {len(all_blocks)} blocks from {len(doc_files)} files "
              f"({skipped} empty) in {extract_time:.1f}s")

    if not all_blocks:
        return {"status": "empty", "error": "No blocks extracted from docs/"}

    # 3. 批量嵌入
    embeddings = _batch_embed_blocks(all_blocks, batch_size=batch_size, show_progress=show_progress)
    embed_time = time.time() - t0 - extract_time
    if show_progress:
        print(f"[rag] Embedded {len(all_blocks)} blocks in {embed_time:.1f}s "
              f"({len(all_blocks)/embed_time:.0f} blocks/s)")

    # 4. 保存
    _RAG_DIR.mkdir(parents=True, exist_ok=True)

    emb_matrix = np.array(embeddings, dtype=np.float32)
    np.save(str(_EMBEDDINGS_FILE), emb_matrix)

    with open(_METADATA_FILE, "w", encoding="utf-8") as f:
        json.dump({"_meta_version": _INDEX_VERSION, "blocks": all_blocks}, f, ensure_ascii=False)

    # 5. 保存文件清单
    _save_file_manifest_from_blocks(doc_files, all_blocks)

    stats = {
        "version": "2.1",
        "total_blocks": len(all_blocks),
        "total_files": len(doc_files) - skipped,
        "embedding_dim": emb_matrix.shape[1],
        "embedding_size_mb": round(os.path.getsize(_EMBEDDINGS_FILE) / 1e6, 2),
        "metadata_size_mb": round(os.path.getsize(_METADATA_FILE) / 1e6, 2),
        "extract_time_s": round(extract_time, 2),
        "embed_time_s": round(embed_time, 2),
        "total_time_s": round(time.time() - t0, 2),
        "built_at": datetime.now().isoformat(),
        "indexed_dirs": dirs,
    }
    with open(_INDEX_STATS_FILE, "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    _embeddings_cache = emb_matrix
    _metadata_cache = all_blocks

    if show_progress:
        file_count = len(doc_files) - skipped
        print(f"[rag] Index saved: {file_count} files, {len(all_blocks)} blocks, "
              f"{stats['embedding_size_mb']}MB embeddings, "
              f"{stats['total_time_s']:.1f}s total")

    return stats


def _incremental_rebuild(
    *,
    include_dirs: Optional[List[str]] = None,
    batch_size: int = _BATCH_SIZE,
    show_progress: bool = True,
) -> Dict[str, Any]:
    """增量更新索引：仅处理新增/变更/删除的文件。

    流程：
      1. 扫描当前目录，获取所有文档及其 mtime
      2. 与文件清单对比，识别新增、变更、删除的文件
      3. 从现有索引中移除已删除/已变更文件的旧块
      4. 提取新增/变更文件的新块并嵌入
      5. 合并保存
    """
    global _embeddings_cache, _metadata_cache

    dirs = include_dirs or _DEFAULT_INCLUDE_DIRS
    t0 = time.time()

    # 1. 扫描当前文件
    current_files = _scan_doc_files(include_dirs=dirs)
    if show_progress:
        print(f"[rag] Scanned {len(current_files)} current files")

    # 2. 加载清单并比对差异
    manifest = _load_file_manifest()
    old_files = manifest.get("files", {})

    removable_ids = _get_removable_block_ids(old_files, current_files)
    new_or_changed: Dict[str, Dict[str, Any]] = {}
    for rel, info in current_files.items():
        old = old_files.get(rel)
        if old is None:
            new_or_changed[rel] = info
        elif info.get("mtime") != old.get("mtime") or info.get("content_hash") != old.get("content_hash"):
            new_or_changed[rel] = info

    deleted_count = sum(1 for rel in old_files if rel not in current_files)

    if show_progress:
        print(f"[rag] Changes: {len(new_or_changed)} new/modified, {deleted_count} deleted, "
              f"{len(removable_ids)} blocks to remove")

    # 无变更 → 快速返回
    if not removable_ids and not new_or_changed:
        if show_progress:
            print("[rag] No changes detected, index is up to date")
        return _load_index_stats() or {"status": "uptodate"}

    # 3. 加载现有索引
    existing_emb, existing_meta = _load_index()
    if existing_emb is None or existing_meta is None:
        # 索引不存在或损坏，降级为全量重建
        if show_progress:
            print("[rag] Existing index not available, falling back to full rebuild")
        return build_index(force=True, include_dirs=dirs, batch_size=batch_size, show_progress=show_progress)

    keep_mask = np.ones(len(existing_meta), dtype=bool)
    for i, block in enumerate(existing_meta):
        if block.get("id") in removable_ids:
            keep_mask[i] = False

    kept_emb = existing_emb[keep_mask]
    kept_meta = [existing_meta[i] for i in range(len(existing_meta)) if keep_mask[i]]

    removed = len(existing_meta) - len(kept_meta)
    if show_progress and removed:
        print(f"[rag] Removed {removed} stale blocks, keeping {len(kept_meta)}")

    # 4. 提取新块
    new_blocks: List[Dict[str, Any]] = []
    new_files_list: List[Path] = []
    for rel, info in new_or_changed.items():
        fp = Path(info["abs_path"])
        bs = extract_doc_blocks(fp)
        new_blocks.extend(bs)
        if bs:
            new_files_list.append(fp)

    if show_progress and new_blocks:
        print(f"[rag] Extracted {len(new_blocks)} new blocks from {len(new_files_list)} files")

    if not new_blocks and not removed:
        # 仅有删除但新块为空 → 降级全量
        if show_progress:
            print("[rag] No new blocks extracted, falling back to full rebuild")
        return build_index(force=True, include_dirs=dirs, batch_size=batch_size, show_progress=show_progress)

    # 5. 嵌入新块
    if new_blocks:
        new_embeddings = _batch_embed_blocks(new_blocks, batch_size=batch_size, show_progress=show_progress)
        new_matrix = np.array(new_embeddings, dtype=np.float32)
    else:
        new_matrix = np.empty((0, existing_emb.shape[1]), dtype=np.float32)

    # 6. 合并
    merged_emb = np.vstack([kept_emb, new_matrix]) if len(new_matrix) > 0 else kept_emb
    merged_meta = kept_meta + new_blocks

    # 7. 保存
    _RAG_DIR.mkdir(parents=True, exist_ok=True)
    np.save(str(_EMBEDDINGS_FILE), merged_emb)
    with open(_METADATA_FILE, "w", encoding="utf-8") as f:
        json.dump({"_meta_version": _INDEX_VERSION, "blocks": merged_meta}, f, ensure_ascii=False)

    # 8. 更新文件清单
    all_manifest_files: Dict[str, Any] = {}
    for rel, info in current_files.items():
        fp = Path(info["abs_path"])
        bs = [b for b in merged_meta if b.get("file", "").replace("\\", "/") == rel]
        all_manifest_files[rel] = {
            "mtime": info["mtime"],
            "content_hash": info["content_hash"],
            "num_blocks": len(bs),
            "block_ids": [b["id"] for b in bs],
        }
    manifest["files"] = all_manifest_files
    manifest["index_built_at"] = datetime.now().isoformat()
    _save_file_manifest(manifest)

    # 9. 写入统计
    total_time = time.time() - t0
    stats = {
        "version": "2.1",
        "total_blocks": len(merged_meta),
        "total_files": len([r for r, f in all_manifest_files.items() if f["num_blocks"] > 0]),
        "embedding_dim": merged_emb.shape[1],
        "embedding_size_mb": round(merged_emb.nbytes / 1e6, 2),
        "metadata_size_mb": round(os.path.getsize(_METADATA_FILE) / 1e6, 2),
        "extract_time_s": round(total_time * 0.4, 2),
        "embed_time_s": round(total_time * 0.6, 2),
        "total_time_s": round(total_time, 2),
        "built_at": datetime.now().isoformat(),
        "indexed_dirs": dirs,
        "incremental": True,
        "blocks_removed": removed,
        "blocks_added": len(new_blocks),
    }
    with open(_INDEX_STATS_FILE, "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    _embeddings_cache = merged_emb
    _metadata_cache = merged_meta

    if show_progress:
        print(f"[rag] Incremental update done: {len(merged_meta)} blocks, "
              f"{stats['embedding_size_mb']}MB, {total_time:.1f}s")

    return stats


def _save_file_manifest_from_blocks(
    doc_files: List[Path],
    all_blocks: List[Dict[str, Any]],
) -> None:
    """从已提取的文档块构建并保存文件清单。"""
    block_map: Dict[str, List[Dict[str, Any]]] = {}
    for b in all_blocks:
        f = b.get("file", "").replace("\\", "/")
        block_map.setdefault(f, []).append(b)

    files: Dict[str, Any] = {}
    for fp in doc_files:
        try:
            rel = str(fp.relative_to(_DOCS_DIR)).replace("\\", "/")
        except ValueError:
            continue
        bs = block_map.get(rel, [])
        files[rel] = {
            "mtime": fp.stat().st_mtime,
            "content_hash": _compute_file_hash(fp),
            "num_blocks": len(bs),
            "block_ids": [b["id"] for b in bs],
        }

    manifest = {
        "version": 2,
        "index_built_at": datetime.now().isoformat(),
        "files": files,
    }
    _save_file_manifest(manifest)


# ═══════════════════════════════════════════════════════════
# 查询
# ═══════════════════════════════════════════════════════════

def _load_index() -> Tuple[Optional[np.ndarray], Optional[List[Dict[str, Any]]]]:
    """加载索引（带缓存 + 线程安全）。"""
    global _embeddings_cache, _metadata_cache

    with _cache_lock:
        if _embeddings_cache is not None and _metadata_cache is not None:
            return _embeddings_cache, _metadata_cache

    if not _EMBEDDINGS_FILE.exists() or not _METADATA_FILE.exists():
        return None, None

    try:
        embeddings = np.load(str(_EMBEDDINGS_FILE))
        with open(_METADATA_FILE, "r", encoding="utf-8") as f:
            meta_data = json.load(f)

        # Phase C: 版本兼容性处理
        if isinstance(meta_data, dict) and meta_data.get("_meta_version"):
            version = meta_data.get("_meta_version", "")
            if version not in (_INDEX_VERSION, "2.0"):
                logger.warning("[rag] Index version %s may not be compatible with %s", version, _INDEX_VERSION)
            metadata = meta_data.get("blocks", [])
        elif isinstance(meta_data, list):
            # 旧格式（2.0 以下）：纯列表
            metadata = meta_data
        else:
            return None, None

        with _cache_lock:
            _embeddings_cache = embeddings
            _metadata_cache = metadata
        return embeddings, metadata
    except (OSError, ValueError, json.JSONDecodeError):
        return None, None


def search(
    query: str,
    *,
    top_k: int = 10,
    min_score: float = 0.0,
    domain_filter: Optional[str] = None,
) -> Dict[str, Any]:
    """RAG 语义检索。

    Args:
        query: 查询文本
        top_k: 返回结果数
        min_score: 最低相似度阈值 (0-1)
        domain_filter: 可选域过滤（如 "platform", "adr", "governance"）

    Returns:
        {"ok": True, "results": [...], "query_time_ms": 123}
    """
    t0 = time.time()

    embeddings, metadata = _load_index()
    if embeddings is None or metadata is None:
        return {"ok": False, "error": "Index not built. Run build_index() first."}

    # Phase C: 查询嵌入缓存（相同 query 免重复编码）
    cache_key = hashlib.md5(query.encode()).hexdigest()
    cached = _query_embed_cache.get(cache_key)
    if cached is not None:
        q_vec = np.array(cached, dtype=np.float32)
    else:
        embs = _embed_texts([query])
        if not embs:
            return {"ok": False, "error": "Failed to embed query."}
        q_vec = np.array(embs[0], dtype=np.float32)
        if len(_query_embed_cache) < 128:
            _query_embed_cache[cache_key] = embs[0]

    # 矩阵余弦相似度（L2 归一化后点积）
    q_norm = q_vec / (np.linalg.norm(q_vec) + 1e-9)
    e_norms = np.linalg.norm(embeddings, axis=1, keepdims=True) + 1e-9
    e_normalized = embeddings / e_norms
    scores = np.dot(e_normalized, q_norm)

    # Top-k
    top_indices = np.argsort(scores)[::-1][:top_k * 2]  # 多取一些做过滤

    results = []
    for idx in top_indices:
        score = float(scores[idx])
        if score < min_score:
            continue

        block = metadata[idx]
        file_path = block.get("file", "")

        # 域过滤
        if domain_filter:
            if domain_filter not in file_path.lower():
                continue

        results.append({
            "rank": len(results) + 1,
            "score": round(score, 4),
            "id": block.get("id", ""),
            "file": file_path,
            "heading": block.get("heading", ""),
            "summary": block.get("summary", ""),
            "doc_id": block.get("doc_id", ""),
            "title": block.get("title", ""),
            "module": block.get("module", ""),
        })

        if len(results) >= top_k:
            break

    query_time = (time.time() - t0) * 1000

    return {
        "ok": True,
        "query": query,
        "results": results,
        "total_indexed": len(metadata),
        "query_time_ms": round(query_time, 1),
    }


def stats() -> Optional[Dict[str, Any]]:
    """索引统计。"""
    stats_data = _load_index_stats()
    if not stats_data:
        embeddings, metadata = _load_index()
        if embeddings is not None and metadata is not None:
            return {
                "status": "loaded",
                "total_blocks": len(metadata),
                "embedding_dim": embeddings.shape[1],
                "embedding_size_mb": round(embeddings.nbytes / 1e6, 2),
                "built_at": "unknown",
            }
        return {"status": "not_built"}

    stats_data["status"] = "ready"
    return stats_data


def _load_index_stats() -> Optional[Dict[str, Any]]:
    """加载索引统计文件。"""
    if not _INDEX_STATS_FILE.exists():
        return None
    try:
        with open(_INDEX_STATS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def clear_cache() -> None:
    """清除内存缓存（线程安全）。"""
    global _embeddings_cache, _metadata_cache, _embed_model, _query_embed_cache
    with _cache_lock:
        _embeddings_cache = None
        _metadata_cache = None
        _embed_model = None
        _query_embed_cache.clear()


# ═══════════════════════════════════════════════════════════
# Phase D: 遗留系统退役 + 存储管理
# ═══════════════════════════════════════════════════════════

_LEGACY_VECTORS_DIR = _PROJECT_ROOT / "data" / "vectors"
_LEGACY_DOMAIN_FILES = {
    "docs": "doc_vectors.json",
    "code": "code_vectors.json",
    "logs": "log_vectors.json",
    "rules": "rule_vectors.json",
}


def get_storage_info() -> Dict[str, Any]:
    """Phase D: 返回新旧存储系统的用量报告。"""
    info: Dict[str, Any] = {"rag": {}, "legacy_vectors": {}}

    # RAG (numpy + JSON)
    for label, path in [("embeddings", _EMBEDDINGS_FILE), ("metadata", _METADATA_FILE),
                         ("manifest", _FILE_MANIFEST_FILE), ("stats", _INDEX_STATS_FILE)]:
        if path.exists():
            info["rag"][label] = round(path.stat().st_size / 1e6, 2)

    # Legacy JSON vectors
    for domain, fname in _LEGACY_DOMAIN_FILES.items():
        fp = _LEGACY_VECTORS_DIR / fname
        if fp.exists():
            info["legacy_vectors"][domain] = round(fp.stat().st_size / 1e6, 2)

    info["rag_total_mb"] = round(sum(info["rag"].values()), 2) if info["rag"] else 0
    info["legacy_total_mb"] = round(sum(info["legacy_vectors"].values()), 2)
    return info


def migrate_legacy_vectors() -> Dict[str, Any]:
    """Phase D: 确认 RAG 索引健康后，打包/清理遗留 JSON 向量文件。

    策略：
      1. 检查 RAG 索引是否存在且健康
      2. 如果健康，将遗留向量文件重命名为 .json.deprecated
      3. 返回操作结果

    调用前请确保已运行 build_index(force=True)。
    """
    result: Dict[str, Any] = {"status": "ok", "actions": []}

    # 1. 检查 RAG 索引
    embeddings, metadata = _load_index()
    if embeddings is None or metadata is None:
        result["status"] = "skipped"
        result["reason"] = "RAG index not built. Run build_index(force=True) first."
        return result

    if len(metadata) < 10:
        result["status"] = "skipped"
        result["reason"] = f"RAG index too small ({len(metadata)} blocks), refusing to retire legacy"
        return result

    # 2. 重命名旧文件
    renamed = 0
    skipped = 0
    for domain, fname in _LEGACY_DOMAIN_FILES.items():
        fp = _LEGACY_VECTORS_DIR / fname
        if not fp.exists():
            skipped += 1
            continue
        deprecated = fp.with_suffix(".json.deprecated")
        try:
            fp.rename(deprecated)
            result["actions"].append(f"Renamed {fname} → {deprecated.name}")
            renamed += 1
        except OSError as e:
            result["actions"].append(f"Failed to rename {fname}: {e}")
            result["status"] = "partial"

    result["renamed"] = renamed
    result["skipped"] = skipped
    result["legacy_saved_mb"] = round(sum(
        (_LEGACY_VECTORS_DIR / f).stat().st_size
        for _, f in _LEGACY_DOMAIN_FILES.items()
        if (_LEGACY_VECTORS_DIR / f).exists()
    ) / 1e6, 2) if _LEGACY_VECTORS_DIR.exists() else 0

    return result
