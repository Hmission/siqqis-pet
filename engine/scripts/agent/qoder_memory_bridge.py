"""9D → Qoder 记忆桥接清单（ADR-0227）。

Qoder 原生 owns 宿主记忆索引；本模块只从 9D 记忆包生成同步清单证据，
不写宿主 `.md` / `MEMORY.md`，也不代替原生组件执行宿主写入。

使用方式：
  from scripts.agent.qoder_memory_bridge import sync_from_memory_package
  manifest = sync_from_memory_package(pkg, trace_id)
  status = read_sync_manifest()
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("siqqis_core.qoder_memory_bridge")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
IDE_HOSTS_PATH = BASE_DIR / "config" / "ide_hosts.json"
sys.path.insert(0, str(BASE_DIR))

from scripts.agent.nine_d_memory_store import AuthoritativeStateError  # noqa: E402

# C11 修复（2026-09-19）：get_data_root 前先 bootstrap，防 env 未注入时静默回退本地路径
from utils.env_bootstrap import bootstrap as _env_bootstrap  # noqa: E402
from utils.file_mutex import file_mutex  # noqa: E402

_env_bootstrap(verbose=False)

try:
    from utils.storage_roots import get_data_root
    from utils.storage_roots import get_king_evolution_root as _get_ker

    DATA_DIR = get_data_root()
    # 2026-09-28 修复：lineage 真身=热根（ADR-0380）：本文件曾硬拼 DATA_DIR（冷根）
    # 写入 memory_sync，致迁移后仍有新条目落冷根（9-18/9-22 两条为证）。改走 king_evolution 根。
    _KING_EVO_DIR = _get_ker()
except Exception:
    DATA_DIR = BASE_DIR / "data"
    _KING_EVO_DIR = BASE_DIR / "data" / "king_evolution"

# ADR-0400 D1：状态目录与快照目录分家。快照目录由记忆总线按 TTL 无差别清理，
# 持久状态放在那里会被当过期快照删掉（实测索引文件已灭、32 条投影断头）。
SYNC_DIR = DATA_DIR / "memory_bus_state"
SYNC_FILE = SYNC_DIR / "qoder_sync.json"
INDEX_FILE = SYNC_DIR / "qoder_memory_index.json"
# 快照仍归记忆总线目录（只读消费）。W1 分家后不得再在状态目录里找快照。
SNAPSHOT_DIR = DATA_DIR / "memory_bus_snapshots"

# 9D 维度 → Qoder category 映射
_DIMENSION_CATEGORY_MAP = {
    "D4": "common_pitfalls_experience",
    "D5": "expert_experience",
    "D7": "project_introduction",
    "D8": "important_decision_experience",
}

# 单条记忆内容上限（字符数），超过则摘要
_MAX_CONTENT_CHARS = 1500


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


def _safe_read_json(path: Path) -> Optional[dict | list]:
    try:
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.debug("读取 %s 失败: %s", path, e)
        return None


_MISSING = object()


def _read_authoritative_json(path: Path, state_name: str) -> Any:
    """读取权威桥接状态；缺失可初始化，损坏必须显式失败。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _MISSING
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AuthoritativeStateError(
            f"Qoder bridge authoritative {state_name} is unreadable or corrupt: {path}: {exc}"
        ) from exc


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _load_memory_index() -> dict:
    """读取 Qoder 记忆索引（9D stable_id → Qoder memory_id 映射）。"""
    idx = _read_authoritative_json(INDEX_FILE, "memory index")
    if idx is _MISSING:
        return {"entries": {}, "updated_at": None}
    if not isinstance(idx, dict) or not isinstance(idx.get("entries"), dict):
        raise AuthoritativeStateError(
            f"Qoder bridge authoritative memory index has an invalid structure: {INDEX_FILE}"
        )
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in idx["entries"].items()):
        raise AuthoritativeStateError(
            f"Qoder bridge authoritative memory index has invalid entries: {INDEX_FILE}"
        )
    return idx


def _save_memory_index(idx: dict) -> None:
    idx["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    _atomic_write_json(INDEX_FILE, idx)


def _build_stable_id(dimension: str, entry: dict, fallback_idx: int = 0) -> str:
    """为 9D 条目生成稳定标识符。"""
    if dimension == "D4":
        pid = entry.get("id") or entry.get("pitfall_id") or f"pitfall_{fallback_idx}"
        return f"d4:{pid}"
    if dimension == "D5":
        cid = entry.get("stable_id") or entry.get("agent") or f"chain_{fallback_idx}"
        return f"d5:{cid}"
    if dimension == "D7":
        ts = entry.get("ts", "")[:19]
        return f"d7:{ts}:{fallback_idx}"
    if dimension == "D8":
        eid = entry.get("id") or f"ev_{fallback_idx}"
        return f"d8:{eid}"
    return f"{dimension}:idx_{fallback_idx}"


def _extract_d4_pitfalls(pkg: dict) -> list[dict]:
    """从全量包提取 D4 伤疤记忆。"""
    d4 = pkg.get("D4_scars", {})
    if not isinstance(d4, dict):
        return []
    pitfalls = d4.get("pitfalls", [])
    if not isinstance(pitfalls, list):
        return []
    result = []
    for i, p in enumerate(pitfalls[:5]):
        if not isinstance(p, dict):
            continue
        content = json.dumps(p, ensure_ascii=False)
        if len(content) > _MAX_CONTENT_CHARS:
            content = content[:_MAX_CONTENT_CHARS] + "…"
        result.append({
            "_dimension": "D4",
            "stable_id": _build_stable_id("D4", p, i),
            "title": str(p.get("title", f"pitfall_{i}"))[:80],
            "content": content,
            "category": "common_pitfalls_experience",
            "usage_scenario": str(p.get("usage_scenario", ""))[:200],
            "keywords": ",".join(str(k) for k in (p.get("keywords") or [])[:5]) if p.get("keywords") else "",
        })
    return result


def _extract_d5_chain(pkg: dict) -> list[dict]:
    """从全量包提取 D5 链路上文（已裁决后）。"""
    d5 = pkg.get("D5_prior_work", {})
    if not isinstance(d5, dict):
        return []
    chain = d5.get("chain", [])
    if not isinstance(chain, list):
        return []
    result = []
    for i, c in enumerate(chain):
        if not isinstance(c, dict):
            continue
        conclusion = c.get("conclusion", "")
        summary = c.get("summary", "")
        if not conclusion and not summary:
            continue
        content = conclusion or summary
        if len(content) > _MAX_CONTENT_CHARS:
            content = content[:_MAX_CONTENT_CHARS] + "…"
        result.append({
            "_dimension": "D5",
            "stable_id": _build_stable_id("D5", c, i),
            "title": f"[D5] {c.get('agent','?')}: {(summary or conclusion)[:60]}",
            "content": content,
            "category": "expert_experience",
            "usage_scenario": str(c.get("phase", ""))[:120] if c.get("phase") else "",
            "keywords": ",".join(
                str(k) for k in (c.get("agent", ""), c.get("status", ""), c.get("phase", "")) if k
            ),
        })
    return result


def _extract_d7_anchors(pkg: dict) -> list[dict]:
    """从全量包提取 D7 大王锚定。"""
    d7 = pkg.get("D7_king_anchors", {})
    if not isinstance(d7, dict):
        return []
    anchors = d7.get("anchors", [])
    if not isinstance(anchors, list):
        return []
    result = []
    for i, a in enumerate(anchors[:5]):
        if not isinstance(a, dict):
            continue
        content = a.get("content", "")
        if isinstance(content, str) and len(content) > _MAX_CONTENT_CHARS:
            content = content[:_MAX_CONTENT_CHARS] + "…"
        result.append({
            "_dimension": "D7",
            "stable_id": _build_stable_id("D7", a, i),
            "title": f"[大王锚定] {a.get('category','general')}: {str(content)[:60]}",
            "content": str(content),
            "category": "project_introduction",
            "usage_scenario": str(a.get("category", ""))[:100],
            "keywords": f"锚定,{a.get('category','')}",
        })
    return result


def _extract_d8_evolution(pkg: dict) -> list[dict]:
    """从全量包提取 D8 演化谱系。"""
    d8 = pkg.get("D8_evolution", {})
    if not isinstance(d8, dict):
        return []
    mg_recent = d8.get("memory_graph_recent", [])
    if not isinstance(mg_recent, list):
        mg_recent = []
    result = []
    for i, e in enumerate(mg_recent[:3]):
        if not isinstance(e, dict):
            continue
        title = e.get("title", "") or f"Decision_{i}"
        kind = e.get("kind", "Decision")
        content = f"[{kind}] {title}"
        result.append({
            "_dimension": "D8",
            "stable_id": _build_stable_id("D8", e, i),
            "title": f"[演化] {title}"[:80],
            "content": content[:_MAX_CONTENT_CHARS],
            "category": "important_decision_experience",
            "usage_scenario": "",
            "keywords": f"演化,{kind},{title[:30]}",
        })
    return result


def _superseded_ids(item: dict) -> list[str]:
    """读 item.supersedes。落盘可能是 list，也可能是 JSON 字符串。"""
    raw = item.get("supersedes")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return []
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(x) for x in raw if x]


def resolve_memory_sink(host_id: str = "qoder-cn") -> str:
    """ADR-0400 D2 + W14：本宿主由原生 owns 文件，9D 不写盘。"""
    try:
        cfg = json.loads(IDE_HOSTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unknown"
    for host in cfg.get("hosts") or []:
        if host.get("id") != host_id:
            continue
        gap = (host.get("runtime_evidence") or {}).get("memory_tool_gap")
        return "native" if gap else "unknown"
    return "unknown"


def _dedup(items: list) -> list:
    """去重，新者胜。pending 是 dict，deletion_candidates 是 memory_id 字符串。

    ADR-0400 D4：旧实现一律 `it.get(...)`，对字符串候选必抛 AttributeError。
    """
    seen: dict = {}
    for it in items:
        if isinstance(it, dict):
            key = it.get("stable_id") or it.get("title") or repr(it)[:80]
        else:
            key = str(it)
        seen[key] = it
    return list(seen.values())


def _detect_deletions(pending: list[dict]) -> list[str]:
    """检测待废止的旧记忆。返回 Qoder memory_id 列表。

    ADR-0400 D4：**只认显式 supersedes**。
    旧实现把"同维度不同 stable_id"一律判为被取代——一个维度承载的是多条独立记忆，
    不是同一条记忆的多个版本，该判据会删光同维度兄弟条目。
    """
    idx = _load_memory_index()
    entries: dict[str, str] = idx.get("entries", {})
    if not entries:
        return []

    deletions: list[str] = []
    seen_mids: set[str] = set()

    for item in pending:
        sid = item.get("stable_id", "")
        for old_sid in _superseded_ids(item):
            if old_sid == sid:
                continue
            mid = entries.get(old_sid)
            if not mid or mid in seen_mids:
                continue
            deletions.append(mid)
            seen_mids.add(mid)
            logger.debug("_detect_deletions: supersede %s → %s (mid=%s)", old_sid, sid, mid)

    return deletions


def extract_qoder_memories(pkg: dict) -> dict:
    """从 9D 全量包提取需同步到 Qoder 的记忆条目。

    Args:
        pkg: assemble_memory_package(stats_only=False) 的返回值

    Returns:
        {"pending": [...], "deletion_candidates": [...], "stats": {...}}
    """
    pending = []
    pending.extend(_extract_d4_pitfalls(pkg))
    pending.extend(_extract_d5_chain(pkg))
    pending.extend(_extract_d7_anchors(pkg))
    pending.extend(_extract_d8_evolution(pkg))

    deletion_candidates = _detect_deletions(pending)

    total_tokens = sum(_estimate_tokens(item["content"]) for item in pending)
    stats = {
        "total_items": len(pending),
        "d4_count": sum(1 for item in pending if item["_dimension"] == "D4"),
        "d5_count": sum(1 for item in pending if item["_dimension"] == "D5"),
        "d7_count": sum(1 for item in pending if item["_dimension"] == "D7"),
        "d8_count": sum(1 for item in pending if item["_dimension"] == "D8"),
        "total_tokens": total_tokens,
        "deletion_candidates": len(deletion_candidates),
    }

    return {
        "pending": pending,
        "deletion_candidates": deletion_candidates,
        "stats": stats,
    }


def write_sync_manifest(extracted: dict, trace_id: str = "") -> dict:
    """写入待同步清单（合并旧 pending，跨进程锁内读改写）。"""
    manifest_id = f"qsync_{trace_id[:12]}_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}" if trace_id else \
        f"qsync_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

    with file_mutex(SYNC_FILE.with_suffix(SYNC_FILE.suffix + ".lock")):
        old_pending: list = []
        old_del: list = []
        _old = read_sync_manifest()
        if _old and not _old.get("synced"):
            old_pending = list(_old.get("pending") or [])
            old_del = list(_old.get("deletion_candidates") or [])

        merged_pending = _dedup(old_pending + list(extracted["pending"]))
        merged_del = _dedup(old_del + list(extracted["deletion_candidates"]))

        manifest = {
            "manifest_id": manifest_id,
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "trace_id": trace_id or "",
            "synced": False,
            "pending_count": len(merged_pending),
            "deletion_count": len(merged_del),
            "pending": merged_pending,
            "deletion_candidates": merged_del,
            "stats": {
                "total_items": len(merged_pending),
                "total_tokens": (extracted.get("stats") or {}).get("total_tokens", 0),
            },
        }
        _atomic_write_json(SYNC_FILE, manifest)

    logger.info(
        "9D→Qoder sync manifest written: %d pending, %d deletions | %s (+merged %d old)",
        len(merged_pending),
        len(merged_del),
        manifest_id,
        len(old_pending),
    )
    return manifest


def read_sync_manifest() -> Optional[dict]:
    """读取当前待同步清单；结构损坏不得视为无清单。"""
    manifest = _read_authoritative_json(SYNC_FILE, "sync manifest")
    if manifest is _MISSING:
        return None
    if (
        not isinstance(manifest, dict)
        or not isinstance(manifest.get("manifest_id"), str)
        or not isinstance(manifest.get("synced"), bool)
        or not isinstance(manifest.get("pending"), list)
        or any(not isinstance(item, dict) for item in manifest["pending"])
        or not isinstance(manifest.get("deletion_candidates"), list)
        or any(not isinstance(memory_id, str) for memory_id in manifest["deletion_candidates"])
        or not isinstance(manifest.get("stats"), dict)
    ):
        raise AuthoritativeStateError(
            f"Qoder bridge authoritative sync manifest has an invalid structure: {SYNC_FILE}"
        )
    return manifest


def mark_synced(manifest_id: str, confirmed_deletions: list[str] | None = None) -> bool:
    """在跨进程锁内逐项确认同步；删除候选须由调用方显式确认。"""
    with file_mutex(SYNC_FILE.with_suffix(SYNC_FILE.suffix + ".lock")):
        manifest = read_sync_manifest()
        if not manifest or manifest.get("manifest_id") != manifest_id:
            logger.warning("mark_synced: manifest %s 不匹配当前清单", manifest_id)
            return False

        # 先校验索引，再改 store/清单；索引损坏不得留下“假已同步”。
        idx = _load_memory_index()
        previous_idx = dict(idx)
        previous_idx["entries"] = dict(idx.get("entries", {}))
        index_existed = INDEX_FILE.exists()

        confirmed = []
        unconfirmed = []
        for item in manifest.get("pending", []):
            if item.get("stable_id") and item.get("qoder_memory_id"):
                confirmed.append(item)
            else:
                unconfirmed.append(item)

        try:
            from scripts.agent import nine_d_memory_store as _store
            for item in confirmed:
                if not _store.mark_synced_by_stable_id(item["stable_id"], "synced"):
                    logger.warning(
                        "mark_synced: store 未确认 sync_status，保留 pending: %s",
                        item["stable_id"],
                    )
                    return False
        except Exception as ex:  # noqa: BLE001
            logger.warning("mark_synced: 回写 store sync_status 失败，保留 pending: %s", ex)
            return False

        entries = idx.get("entries", {})
        for item in confirmed:
            entries[item["stable_id"]] = item["qoder_memory_id"]

        deletion_candidates = list(manifest.get("deletion_candidates") or [])
        confirmed_deletion_set = set(confirmed_deletions or [])
        remaining_deletions = [
            memory_id for memory_id in deletion_candidates
            if memory_id not in confirmed_deletion_set
        ]
        if unconfirmed or remaining_deletions:
            manifest["synced"] = False
            manifest.pop("synced_at", None)
            manifest["pending"] = unconfirmed
            manifest["pending_count"] = len(unconfirmed)
            manifest["deletion_candidates"] = remaining_deletions
            manifest["deletion_count"] = len(remaining_deletions)
            manifest.setdefault("stats", {})["total_items"] = len(unconfirmed)
            result = False
        else:
            manifest["deletion_candidates"] = []
            manifest["deletion_count"] = 0
            manifest["synced"] = True
            manifest["synced_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            result = True

        index_saved = False
        try:
            _save_memory_index(idx)
            index_saved = True
            _atomic_write_json(SYNC_FILE, manifest)
        except Exception:
            if index_saved:
                try:
                    if index_existed:
                        _atomic_write_json(INDEX_FILE, previous_idx)
                    else:
                        INDEX_FILE.unlink(missing_ok=True)
                except Exception as rollback_exc:  # noqa: BLE001
                    logger.critical(
                        "mark_synced: manifest 写入失败且 index 回滚失败: %s",
                        rollback_exc,
                        exc_info=True,
                    )
            raise
        return result


def sync_from_memory_package(pkg: dict, trace_id: str = "") -> dict:
    """提取待同步证据；原生 owns 宿主文件，本函数不写盘。"""
    extracted = extract_qoder_memories(pkg)
    manifest = write_sync_manifest(extracted, trace_id)

    sink = resolve_memory_sink()
    with file_mutex(SYNC_FILE.with_suffix(SYNC_FILE.suffix + ".lock")):
        current = read_sync_manifest() or manifest
        current["projection"] = {
            "sink": sink,
            "written": 0,
            "reason": "native_owns_host_memory" if sink == "native" else "sink_unknown",
        }
        _atomic_write_json(SYNC_FILE, current)
        return current


def _find_latest_snapshot() -> Optional[Path]:
    """查找记忆总线快照目录下最新的 JSON 快照（只读消费，不写该目录）。"""
    if not SNAPSHOT_DIR.exists():
        return None
    snapshots = []
    for p in SNAPSHOT_DIR.glob("*.json"):
        if p.name in ("qoder_sync.json", "qoder_memory_index.json"):
            continue
        try:
            snapshots.append((p.stat().st_mtime, p))
        except OSError:
            continue
    snapshots.sort(key=lambda x: x[0], reverse=True)
    return snapshots[0][1] if snapshots else None


def sync_from_latest_snapshot(trace_id: str = "") -> dict:
    """从最近快照读取全量包 → 提取 Qoder 记忆 → 写入待同步清单。

    用于 memory_bus.py 的显式同步回调点（dormant · explicit-only，默认关闭，不得写回宿主），
    不依赖内存中的 pkg，从磁盘读取最近快照。

    Args:
        trace_id: 当前 trace ID

    Returns:
        manifest dict，若无快照则返回空 manifest
    """
    snapshot_path = _find_latest_snapshot()
    if not snapshot_path:
        return {
            "manifest_id": f"qsync_nosnap_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "trace_id": trace_id or "",
            "synced": False,
            "pending": [],
            "deletion_candidates": [],
            "stats": {"total_items": 0, "total_tokens": 0, "error": "no_snapshot"},
        }
    pkg = _safe_read_json(snapshot_path)
    if not pkg or not isinstance(pkg, dict):
        return sync_from_memory_package({}, trace_id)
    return sync_from_memory_package(pkg, trace_id)


def get_sync_status() -> dict:
    """获取桥接观测状态；native 无消费方时报告 dormant，损坏仍为 UNKNOWN。"""
    try:
        manifest = read_sync_manifest()
    except AuthoritativeStateError as exc:
        return {
            "status": "UNKNOWN",
            "error": "authoritative_state_corruption",
            "message": str(exc),
        }

    if resolve_memory_sink() == "native":
        status = {
            "status": "dormant",
            "mode": "native",
            "consumer": "none",
            "reason": "no_consumer",
            "manifest_state": "missing",
        }
        if manifest:
            status.update({
                "manifest_id": manifest.get("manifest_id"),
                "pending_count": manifest.get("pending_count", len(manifest.get("pending", []))),
                "stats": manifest.get("stats", {}),
                "manifest_state": "synced" if manifest.get("synced") else "pending",
            })
            if not manifest.get("synced"):
                status["deletion_count"] = manifest.get(
                    "deletion_count", len(manifest.get("deletion_candidates", []))
                )
        else:
            status["message"] = "无待同步清单"
        return status

    if not manifest:
        return {"status": "no_manifest", "message": "无待同步清单"}
    base = {
        "manifest_id": manifest.get("manifest_id"),
        "pending_count": manifest.get("pending_count", len(manifest.get("pending", []))),
        "stats": manifest.get("stats", {}),
    }
    if manifest.get("synced"):
        base["status"] = "synced"
        base["synced_at"] = manifest.get("synced_at")
    else:
        base["status"] = "pending"
        base["deletion_count"] = manifest.get("deletion_count", len(manifest.get("deletion_candidates", [])))
    return base


# ── ADR-0232 Wave C1: 治理写入校验 ──

_REJECTION_LOG = DATA_DIR / "governance" / "memory_rejections.jsonl"

# ── Wave D: D4 话题词提取停用词 ──
_TOPIC_STOPWORDS = frozenset({
    "的", "与", "或", "和", "及", "对", "在", "为", "从", "用",
    "不", "要", "是", "了", "到", "把", "被", "让", "给", "使",
    "会", "就", "也", "还", "都", "只", "很", "更", "最", "但",
    "可以", "需要", "必须", "应该", "能够", "可能", "已经", "这个",
    "那个", "一个", "一些", "所有", "任何", "每个", "整个", "其他",
    "进行", "使用", "通过", "基于", "针对", "关于", "考虑", "避免",
    "不要", "不能", "不可", "禁止", "务必", "注意", "确保", "保证",
})


def _extract_topic_words(title: str) -> list[str]:
    """从 pitfall 标题提取话题关键词（去除停用词和禁止词）。

    Wave D 精准化: 用于 D4 冲突检测的 AND 逻辑——
    只有话题关键词也出现在 pkg 内容中才判定为真正冲突。
    """
    # CJK 字符按单字切分，ASCII 按词切分（W11：单源复用共享分词器）
    from scripts.agent._cjk_tokens import cjk_topic_words

    return cjk_topic_words(title, _TOPIC_STOPWORDS)


def governance_validate(pkg: dict, agent_id: str = "", session_id: str = "") -> dict:
    """9D 治理写入前校验：D4 冲突检测 + D5 新鲜度判定 + D1 身份一致。

    Returns:
        { passed: bool, checks: [...], warnings: [...] }
    """
    checks: list[dict] = []
    warnings: list[dict] = []
    passed = True

    # ── D1 身份一致: 写入 agent 是否匹配当前 agent ──
    pkg_agent = str(pkg.get("agent_id", "") or pkg.get("agent", "") or "")
    if pkg_agent and agent_id and pkg_agent != agent_id:
        warnings.append({
            "dimension": "D1",
            "check": "identity_consistency",
            "result": "warn",
            "detail": f"写入 agent({pkg_agent}) ≠ 当前 agent({agent_id})",
        })

    # ── D4 冲突检测: 写入内容是否与已知 pitfalls 矛盾 ──
    # Wave D 精准化: 关键词匹配 + pitfall 标题话题匹配 (AND 逻辑)
    # 只有 pitfall 的禁止关键词 AND 话题关键词同时出现在 pkg 内容中才判定冲突
    pitfalls = _load_pitfalls_for_validation()
    if pitfalls:
        pkg_text = json.dumps(pkg, ensure_ascii=False).lower()
        for pitfall in pitfalls:
            pitfall_title = (pitfall.get("title") or "").lower()
            pitfall_desc = (pitfall.get("description") or pitfall.get("content") or "").lower()
            # 检查 pkg 内容是否出现 pitfall 中描述的错误模式
            conflict_keywords = ["禁止", "不要", "避免", "不能", "不可"]
            for kw in conflict_keywords:
                if kw in pitfall_title or kw in pitfall_desc:
                    if kw in pkg_text:
                        # ── Wave D: AND 逻辑 — 话题关键词也必须在 pkg 中出现 ──
                        topic_words = _extract_topic_words(pitfall_title)
                        if topic_words and not any(tw in pkg_text for tw in topic_words):
                            continue  # 话题不匹配 → 误报，跳过
                        checks.append({
                            "dimension": "D4",
                            "check": "pitfall_conflict",
                            "result": "fail",
                            "detail": f"写入内容与已知 pitfall '{pitfall_title}' 中的 '{kw}' 模式矛盾",
                        })
                        passed = False
                        break

    # ── D5 新鲜度: 是否已有更新信息 ──
    prior_work = pkg.get("D5_prior_work", {})
    if isinstance(prior_work, dict):
        chain = prior_work.get("chain", [])
        if isinstance(chain, list) and len(chain) > 0:
            latest = chain[-1] if isinstance(chain[-1], dict) else {}
            latest_ts = latest.get("ts", "")
            if latest_ts:
                checks.append({
                    "dimension": "D5",
                    "check": "freshness",
                    "result": "pass",
                    "detail": f"prior_work 链最新: {latest_ts[:19]}",
                })

    return {
        "passed": passed,
        "checks": checks,
        "warnings": warnings,
    }


def sync_with_governance(trace_id: str, pkg: dict, agent_id: str = "", session_id: str = "") -> dict:
    """带治理校验的同步：通过 → sync + lineage 记录；失败 → rejection log。

    Returns:
        { ok: bool, action: str, ... }
    """
    if os.environ.get("SIQQIS_SKIP_MEMORY_GOVERNANCE") == "1":
        manifest = sync_from_memory_package(pkg, trace_id)
        return {"ok": True, "action": "sync_skipped_governance", "manifest": manifest}

    validation = governance_validate(pkg, agent_id=agent_id, session_id=session_id)

    if validation["passed"]:
        manifest = sync_from_memory_package(pkg, trace_id)

        # ── D8 lineage 记录写入事件 ──
        _record_lineage_write_event(trace_id, pkg, validation, agent_id, session_id)

        return {
            "ok": True,
            "action": "sync_with_governance",
            "manifest": manifest,
            "validation": validation,
        }
    else:
        # ── 写入 rejection log ──
        rejection = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "trace_id": trace_id,
            "agent_id": agent_id,
            "session_id": session_id,
            "reason": "governance_validation_failed",
            "validation": validation,
            "pkg_summary": str(pkg.get("brief", ""))[:200] if pkg.get("brief") else "",
        }
        _REJECTION_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(_REJECTION_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rejection, ensure_ascii=False) + "\n")

        return {
            "ok": False,
            "action": "rejected_by_governance",
            "rejection_log": str(_REJECTION_LOG),
            "validation": validation,
        }


def _load_pitfalls_for_validation() -> list[dict]:
    """加载 D4 pitfalls 用于治理校验。"""
    pitfalls: list[dict] = []
    try:
        p_path = DATA_DIR / "governance" / "pitfall_hints.jsonl"
        if p_path.exists():
            for line in p_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        pitfalls.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except Exception:
        pass
    return pitfalls


def _record_lineage_write_event(trace_id: str, pkg: dict, validation: dict,
                                 agent_id: str = "", session_id: str = "") -> None:
    """D8 lineage 记录: 在 memory bridge 写入成功后追加演化事件（经 canonical writer）。"""
    try:
        from scripts.agent.evolution_lineage import _append as _lineage_append

        entry = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "action": "memory_sync",
            "trace_id": trace_id,
            "agent_id": agent_id,
            "session_id": session_id,
            "checks_passed": len(validation.get("checks", [])),
            "warnings": len(validation.get("warnings", [])),
        }
        _lineage_append(entry)
    except Exception:
        pass
