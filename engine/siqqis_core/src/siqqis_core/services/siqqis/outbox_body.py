"""大王收件箱读侧 — api.king_outbox（OneTakeMVP）的母仓对等投影。

写侧早已在线：daemon._write_king_outbox_message 等 10+ 调用点落 outbox_pending/，
daemon governance 09:00/18:00 定时把 outbox_buffer 汇总进 outbox_to_user.json。
本 body 只做：pending 合并(drain) + 列表/已读(ack/ack-all/ack-batch) + SSE 实时推送。

刻意不搬的线（母仓去重，防双写方）：
- maybe_send_scheduled_digest / 缓冲 digest —— daemon/governance.py::_flush_outbox_digest_if_due 已承担；
- sync_session_reminders_to_outbox / push_startup_brief —— 业务仓短记忆简报线，母仓形态无消费方。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from utils.atomic_json_write import atomic_write_json
from utils.file_mutex import FileMutexTimeout, file_mutex
from utils.storage_roots import get_king_evolution_root

logger = logging.getLogger(__name__)

outbox_router = APIRouter(tags=["king-outbox"])

_DATA_ROOT = get_king_evolution_root()
OUTBOX_FILE = _DATA_ROOT / "outbox_to_user.json"
OUTBOX_PENDING_DIR = _DATA_ROOT / "outbox_pending"
OUTBOX_BUFFER_FILE = _DATA_ROOT / "outbox_buffer.json"

_lock = threading.Lock()
_sse_queues: List[asyncio.Queue] = []

# 能力自登记（ADR-0407）：6 条王信箱路由此前零登记（历史棘轮曾记作"king outbox 5 无主权留账"）。
__siqqis_core_manifest__ = {
    "dimension": "execution",
    "domain": "siqqis",
    "capabilities": [
        {
            "id": "siqqis_king_outbox",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/outbox_body.py",
            "type": "service",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "siqqis_core/src/siqqis_core/services/siqqis/outbox_body.py",
            },
            "upstream": [
                "get_king_evolution_root()/outbox_pending",
                "get_king_evolution_root()/outbox_to_user.json",
                "get_king_evolution_root()/outbox_buffer.json",
            ],
            "downstream": [
                "/api/siqqis/outbox",
                "/api/siqqis/outbox/{item_id}/ack",
                "/api/siqqis/outbox/ack-all",
                "/api/siqqis/outbox/ack-batch",
                "/api/siqqis/outbox/restore-batch",
                "/api/siqqis/outbox/stream",
            ],
            "related_routes": [
                "/api/siqqis/outbox",
                "/api/siqqis/outbox/{item_id}/ack",
                "/api/siqqis/outbox/ack-all",
                "/api/siqqis/outbox/ack-batch",
                "/api/siqqis/outbox/restore-batch",
                "/api/siqqis/outbox/stream",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": "/api/siqqis/outbox",
                "rationale_if_none": None,
            },
            "adr_trace": ["ADR-0407"],
            "notes": "王收件箱母仓读侧：pending 合并(drain) + 列表/已读(ack/ack-all/ack-batch/restore) + SSE 推送；"
                     "写侧已由 daemon 承担，本模块刻意不搬 digest/简报双写线。",
        }
    ],
}
_sse_queues_lock = asyncio.Lock()

# 真源与缓冲各一把跨进程锁文件（不同文件 → 不同锁，互不阻塞）
_OUTBOX_LOCK_FILE = OUTBOX_FILE.with_name(OUTBOX_FILE.name + ".lock")
_BUFFER_LOCK_FILE = OUTBOX_BUFFER_FILE.with_name(OUTBOX_BUFFER_FILE.name + ".lock")
_buffer_lock = threading.Lock()
# 写前备份目录：真源是全量覆盖写，写坏就没有参照，必须留最近几份
_BACKUP_DIR = OUTBOX_FILE.parent / "outbox_backups"
_BACKUP_KEEP = 12
_LOCK_TIMEOUT_SEC = 15.0
_TRIAGE_RECEIPTS_KEY = "_inbox_triage_receipts"
_TRIAGE_RECEIPTS_MAX = 2000


class OutboxReadError(RuntimeError):
    """收件箱真源读不出可信内容 —— 与「本来就是空箱」严格区分。

    为什么必须有这个类型（本窗沙箱实测）：旧写法把解析失败返回成
    `{"items": [], "next_id": 1}`，与空箱同形；于是下一次 add_item 拿空壳
    append 一条再整体覆盖 → 23 条来信在一次**返回成功、不留 warning** 的写入中消失。
    """


class OutboxBusy(RuntimeError):
    """跨进程锁竞争超时 → 本次不写。调用方须保留源件待重试，不得当作已投递。"""


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@contextmanager
def _outbox_mutex(timeout: float = _LOCK_TIMEOUT_SEC, path: Optional[Path] = None) -> Iterator[None]:
    """把一次完整 read-modify-write 关进同一临界区（进程内 + 跨进程）。

    旧实现把锁分别加在 _load 与 _save 上、各取各的 → RMW 并不原子：
    A 读到 23 条 → B 也读到 23 条 → A 写 24 → B 写 24（A 那条被无声吞掉）。
    纪律：本函数**只允许最外层公开函数调用**，内层私有函数不得再取，
    否则 list_outbox → drain_pending_dir → add_item 这条链会自锁死
    （threading.Lock 不可重入）。
    """
    target = Path(path) if path is not None else OUTBOX_FILE
    lock_path = target.with_name(target.name + ".lock")
    with _lock:
        try:
            with file_mutex(lock_path, timeout=timeout):
                yield
        except FileMutexTimeout as exc:
            raise OutboxBusy(
                f"outbox 跨进程锁 {timeout}s 未取到 → 本次不写，源件须保留待重试"
            ) from exc


def _read_outbox_locked(path: Optional[Path] = None) -> Dict[str, Any]:
    """读真源。文件不存在 = 真空箱；读到但解析失败/结构非法 = 抛错，绝不返回空壳。

    调用方必须已持 _outbox_mutex()。
    """
    target = Path(path) if path is not None else OUTBOX_FILE
    if not target.exists():
        return {"items": [], "next_id": 1}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OutboxReadError(
            f"outbox 真源不可读（{type(exc).__name__}: {str(exc)[:140]}）"
            f" → 拒绝以空箱覆盖 {target.name}；请人工修文件或归档备份，勿自动重建"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        shape = list(data)[:6] if isinstance(data, dict) else type(data).__name__
        raise OutboxReadError(
            f"outbox 真源结构非法（缺 items 列表，实际 keys={shape}）→ 同样拒绝覆盖写"
        )
    return data


def _backup_outbox_file(path: Optional[Path] = None) -> None:
    """写前留一份带时间戳的真源副本，只保最近 _BACKUP_KEEP 份。"""
    target = Path(path) if path is not None else OUTBOX_FILE
    if not target.exists():
        return
    backup_dir = target.parent / _BACKUP_DIR.name
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        (backup_dir / f"{target.stem}.{stamp}{target.suffix}").write_bytes(target.read_bytes())
        stale = sorted(backup_dir.glob(f"{target.stem}.*{target.suffix}"))[:-_BACKUP_KEEP]
        for old in stale:
            old.unlink(missing_ok=True)
    except OSError as exc:
        # 备份失败**必须阻断写入**：无备份的全量覆盖正是 P6 的成因，
        # 这里若继续写，等于用「可能丢全部」换「少一条告警」。
        raise OutboxReadError(f"outbox 写前备份失败 → 拒绝覆盖真源：{exc}") from exc


def _save_locked(data: Dict[str, Any], path: Optional[Path] = None) -> bool:
    """原子写 + 写前备份。调用方必须已持 _outbox_mutex()。

    strategy="tmp_replace" 是刻意的：它走 os.replace 原子替换，
    **不像旧写法那样先 unlink 目标再改名**（那个窗口正是本窗实测到的
    「不干净重启 → 文件全 NUL」的成因之一）。
    """
    target = Path(path) if path is not None else OUTBOX_FILE
    try:
        _backup_outbox_file(target)
    except OutboxReadError as exc:
        logger.error("%s", exc)
        return False
    try:
        meta = atomic_write_json(
            target,
            data,
            mutex_lock_path=None,   # 本函数调用方已持锁（见 atomic_write_bytes 文档）
            strategy="tmp_replace",
        )
    except Exception as exc:
        logger.error("outbox save failed: %s", exc)
        return False
    if not meta.get("written"):
        logger.error("outbox save 未落盘（meta=%s）→ 返回失败，源件不得被删", meta)
        return False
    return True


def _load() -> Dict[str, Any]:
    """兼容旧调用名的薄壳：仅加锁读，不做任何降级。"""
    with _outbox_mutex():
        return _read_outbox_locked()


def _save(data: Dict[str, Any]) -> bool:
    with _outbox_mutex():
        return _save_locked(data)


@contextmanager
def _buffer_mutex(timeout: float = _LOCK_TIMEOUT_SEC) -> Iterator[None]:
    """缓冲文件自己的临界区（与真源分锁，避免互相阻塞）。同样只由最外层调用。"""
    with _buffer_lock:
        try:
            with file_mutex(_BUFFER_LOCK_FILE, timeout=timeout):
                yield
        except FileMutexTimeout as exc:
            raise OutboxBusy(f"outbox buffer 锁 {timeout}s 未取到 → 本次不写") from exc


def _read_buffer_locked() -> Dict[str, Any]:
    """读缓冲：不存在=空缓冲；不可解析=抛错，**绝不返回空壳覆盖整批缓冲件**。"""
    if not OUTBOX_BUFFER_FILE.exists():
        return {"items": []}
    try:
        data = json.loads(OUTBOX_BUFFER_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OutboxReadError(
            f"outbox 缓冲不可读（{type(exc).__name__}: {str(exc)[:140]}）"
            f" → 拒绝以空缓冲覆盖 {OUTBOX_BUFFER_FILE.name}"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise OutboxReadError("outbox 缓冲结构非法（缺 items 列表）→ 拒绝覆盖写")
    return data


def _enqueue_buffer_item(
    source: str,
    title: str,
    body: str,
    action_url: Optional[str] = None,
    priority: str = "important",
    severity: str = "important",
) -> Optional[str]:
    item_id = str(uuid.uuid4())[:8]
    item = {
        "id": item_id,
        "source": source,
        "title": title,
        "body": body,
        "severity": severity,
        "created_at": _now_utc(),
        "action_url": action_url or "",
        "priority": priority if priority in ("urgent", "important", "normal") else "important",
    }
    try:
        with _buffer_mutex():
            # 读与写必须在同一临界区：旧实现先读后放锁再取锁写，
            # 两个 drain 并发时后写者会把前者的缓冲件整批吞掉。
            data = _read_buffer_locked()
            data.setdefault("items", []).append(item)
            meta = atomic_write_json(
                OUTBOX_BUFFER_FILE, data,
                mutex_lock_path=None,      # 本函数已持 buffer 锁
                strategy="tmp_replace",
            )
    except (OutboxReadError, OutboxBusy) as exc:
        logger.error("outbox buffer 未写入（件须留在 pending 重试）：%s", exc)
        return None
    except Exception as exc:
        logger.error("outbox buffer save failed: %s", exc)
        return None
    if not meta.get("written"):
        logger.error("outbox buffer 未落盘（meta=%s）→ 返回失败", meta)
        return None
    return item_id


def _notify_sse(item_id: str, priority: str, severity: str) -> None:
    msg = json.dumps({"event": "new", "id": item_id, "priority": priority, "severity": severity})
    for q in list(_sse_queues):
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:
            pass


def _coerce_created_at(raw: Any) -> str:
    """pending 里带了真实发生时间就必须透传。

    ADR-0377 D17：旧写法无条件写 `_now_utc()`，丢掉件里的 `created_at` →
    「事件发生 34h 后才补投」与「刚刚发生」在收件箱里长成一样，时序谎话。
    不合法的时间不猜，按投递时刻记并出声。
    """
    if not isinstance(raw, str) or not raw.strip():
        return _now_utc()
    text = raw.strip()
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        logger.warning("outbox created_at 不是合法 ISO 时间，改按投递时刻记：%r", text[:40])
        return _now_utc()
    return text


def add_item(
    source: str,
    title: str,
    body: str,
    action_url: Optional[str] = None,
    priority: str = "important",
    severity: str = "important",
    created_at: Optional[str] = None,
    dedup_key: Optional[str] = None,
) -> Optional[str]:
    """写入一条收件箱消息并 SSE 推送（daemon/UI 共用的程序化入口）。

    `created_at` 仅在从 pending 补投时传（透传事件真实时间）；不传则按当前时刻。
    `dedup_key` ：同键旧件让位给新件（ADR-0379）。这个语义在 agent_inbox 侧早就有，
    但 drain 这一路不查 → 同一个告警每刷一次就多一条永久未读，直到把收件箱淹没。
    """
    item_id = str(uuid.uuid4())[:8]
    prio = priority if priority in ("urgent", "important", "normal") else "important"
    item = {
        "id": item_id,
        "source": source,
        "title": title,
        "body": body,
        "severity": severity,
        "created_at": _coerce_created_at(created_at),
        "read_at": None,
        "action_url": action_url or "",
        "priority": prio,
    }
    if dedup_key:
        item["dedup_key"] = dedup_key

    # 读→改→写全程一次锁；失败一律返回 None（沿用本函数既有的 Optional 契约，
    # 不给调用方新增异常面），但失败原因必进 error 日志，不静默。
    try:
        with _outbox_mutex():
            data = _read_outbox_locked()
            items = data.setdefault("items", [])
            if dedup_key:
                data["items"] = items = [x for x in items if x.get("dedup_key") != dedup_key]
            items.append(item)
            data["next_id"] = int(data.get("next_id", 1)) + 1
            if not _save_locked(data):
                return None
    except (OutboxReadError, OutboxBusy) as exc:
        logger.error("outbox add_item 放弃写入（真源不可信）：%s", exc)
        return None
    _notify_sse(item_id, prio, severity)
    return item_id


def drain_pending_dir() -> int:
    """把 outbox_pending/*.json 合并进收件箱：immediate → 直接入箱，否则入缓冲等 daemon digest。

    返回处理条数。daemon 各告警线只写 pending 文件，这里是最快的合并点。
    """
    if not OUTBOX_PENDING_DIR.exists():
        return 0
    moved = 0
    for f in list(OUTBOX_PENDING_DIR.glob("*.json")):
        landed = False
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            if raw.get("immediate"):
                landed = add_item(
                    source=raw.get("source", "unknown"),
                    title=raw.get("title", ""),
                    body=raw.get("body", ""),
                    action_url=raw.get("action_url"),
                    priority=raw.get("priority", "important"),
                    severity=raw.get("severity", "important"),
                    # 事件真实时间从 pending 透传（ADR-0377 D17）
                    created_at=raw.get("created_at"),
                    # 告警自带 dedup_key 就沿用：同一告警反复刷只占收件箱一格（ADR-0379）
                    dedup_key=raw.get("dedup_key"),
                ) is not None
            else:
                landed = _enqueue_buffer_item(
                    source=raw.get("source", "unknown"),
                    title=raw.get("title", ""),
                    body=raw.get("body", ""),
                    action_url=raw.get("action_url"),
                    priority=raw.get("priority", "important"),
                    severity=raw.get("severity", "important"),
                ) is not None
            if landed:
                moved += 1
        except Exception as e:
            logger.warning("outbox pending file %s: %s", f.name, e)
        if landed:
            try:
                f.unlink()
            except OSError as e:
                logger.error("outbox pending %s 已入箱但删源失败：%s", f.name, e)
        else:
            # 旧实现在这里无条件 unlink → 写失败（返回 None 不抛异常）的件会被
            # 「处理过」当成「处理成功」，件既没进收件箱，源文件也没了 = 永久蒸发。
            # 改为移到 rejected/ 留痕：坏件不重复刷屏，但也绝不静默消失。
            _quarantine_pending(f)
    return moved


def _quarantine_pending(f) -> None:
    """未落地的 pending 件移入 rejected/ 留痕（不删、不无限重试）。"""
    try:
        dst_dir = OUTBOX_PENDING_DIR / "rejected"
        dst_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dst = dst_dir / f"{stamp}_{f.name}"
        f.replace(dst)
        logger.error("outbox pending %s 未落地，已移入 %s 留痕待人工判读", f.name, dst)
    except OSError as e:
        logger.error("outbox pending %s 未落地且隔离失败：%s", f.name, e)


def list_outbox(unread_only: bool = False) -> List[Dict[str, Any]]:
    # drain 自己取锁，必须在取锁**之前**调用（threading.Lock 不可重入）
    drain_pending_dir()
    items = _load().get("items", [])
    if unread_only:
        items = [x for x in items if x.get("read_at") is None]
    return items


def ack(item_id: str) -> bool:
    with _outbox_mutex():
        data = _read_outbox_locked()
        for x in data.get("items", []):
            if x.get("id") == item_id:
                x["read_at"] = _now_utc()
                return _save_locked(data)
        return False


def ack_all() -> int:
    with _outbox_mutex():
        data = _read_outbox_locked()
        now = _now_utc()
        count = 0
        for x in data.get("items", []):
            if x.get("read_at") is None:
                x["read_at"] = now
                count += 1
        if count:
            _save_locked(data)
        return count


def ack_batch(item_ids: List[str]) -> int:
    with _outbox_mutex():
        data = _read_outbox_locked()
        now = _now_utc()
        id_set = set(item_ids)
        count = 0
        for x in data.get("items", []):
            if x.get("id") in id_set and x.get("read_at") is None:
                x["read_at"] = now
                count += 1
        if count:
            _save_locked(data)
        return count


def _triage_policy():
    from scripts.agent import inbox_triage_policy

    return inbox_triage_policy


def _config_for_triage() -> Dict[str, Any]:
    return _triage_policy().load_config()


def _read_outbox_for_triage_locked() -> Dict[str, Any]:
    root = OUTBOX_FILE.parent
    if not root.exists():
        raise OutboxReadError(f"canonical_root_missing:{root}")
    return _read_outbox_locked()


def _triage_lock_timeout(config: Dict[str, Any]) -> float:
    try:
        return max(0.05, float(config.get("outbox_lock_timeout_ms", 100)) / 1000.0)
    except (TypeError, ValueError):
        return 0.1


def _trim_triage_receipts(data: Dict[str, Any]) -> None:
    receipts = data.get(_TRIAGE_RECEIPTS_KEY)
    if not isinstance(receipts, list):
        return
    if len(receipts) > _TRIAGE_RECEIPTS_MAX:
        data[_TRIAGE_RECEIPTS_KEY] = receipts[-_TRIAGE_RECEIPTS_MAX:]


def _triage_view_items(
    items: List[Dict[str, Any]], view: str, policy, config: Dict[str, Any]
) -> List[Dict[str, Any]]:
    if view == "all":
        return list(items)
    if view not in ("inbox", "archived"):
        raise ValueError(f"invalid_view:{view}")
    selected: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict) or item.get("read_at") is not None:
            continue
        archived = policy.effective_archive(item, config)
        if view == "inbox" and not archived:
            selected.append(item)
        elif view == "archived" and archived:
            selected.append(item)
    return selected


def outbox_view(view: str = "inbox") -> Dict[str, Any]:
    """Read-only outbox projection: inbox | archived | all, with three counts."""
    policy = _triage_policy()
    config = policy.load_config()
    try:
        with _outbox_mutex(timeout=_triage_lock_timeout(config)):
            data = _read_outbox_for_triage_locked()
    except (OutboxReadError, OutboxBusy) as exc:
        return {
            "ok": False,
            "error": str(exc),
            "view": view,
            "items": [],
            "counts": None,
            "source": str(OUTBOX_FILE),
        }
    items = data.get("items", [])
    try:
        selected = _triage_view_items(items, view, policy, config)
    except ValueError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "view": view,
            "items": [],
            "counts": None,
            "source": str(OUTBOX_FILE),
        }
    return {
        "ok": True,
        "view": view,
        "items": selected,
        "counts": policy.summarize_counts(items, config),
        "source": str(OUTBOX_FILE),
        "policy_version": policy.policy_version(config),
        "config_enabled": bool(config.get("enabled")),
        "config_error": config.get("config_error", ""),
    }


def snapshot_for_triage(limit: int = 20, cursor: str = "") -> Dict[str, Any]:
    """Read-only candidate snapshot. Does not call list_outbox or drain_pending_dir."""
    policy = _triage_policy()
    config = policy.load_config()
    try:
        with _outbox_mutex(timeout=_triage_lock_timeout(config)):
            data = _read_outbox_for_triage_locked()
    except (OutboxReadError, OutboxBusy) as exc:
        return {
            "ok": False,
            "error": str(exc),
            "items": [],
            "counts": None,
            "source": str(OUTBOX_FILE),
        }
    items = data.get("items", [])
    start = 0
    if cursor:
        for idx, item in enumerate(items):
            if isinstance(item, dict) and str(item.get("id") or "") == cursor:
                start = idx + 1
                break
    candidates: List[Dict[str, Any]] = []
    cap = max(1, min(int(limit), 200))
    for item in items[start:]:
        if policy.is_candidate(item, config):
            candidate = dict(item)
            candidate["_content_hash"] = policy.content_hash(item)
            candidates.append(candidate)
            if len(candidates) >= cap:
                break
    return {
        "ok": True,
        "mailbox_id": "king_outbox",
        "source": str(OUTBOX_FILE),
        "cursor": str(candidates[-1].get("id") or "") if candidates else "",
        "items": candidates,
        "counts": policy.summarize_counts(items, config),
        "policy_version": policy.policy_version(config),
        "config_enabled": bool(config.get("enabled")),
        "config_error": config.get("config_error", ""),
    }


def archive_triage_batch(
    candidates: List[Dict[str, Any]], execution_permit: Dict[str, Any]
) -> Dict[str, Any]:
    """Commit deterministic archive metadata under one outbox lock.

    LLM output is never accepted here: the candidate must match an enabled
    deterministic rule and the current policy version.
    """
    policy = _triage_policy()
    config = policy.load_config()
    empty = {"archived": [], "skipped": [], "failed": [], "counts": None}
    if not isinstance(candidates, list) or not candidates:
        return {"ok": True, "reason": "no_candidates", **empty}
    if not isinstance(execution_permit, dict):
        return {"ok": False, "error": "execution_permit_missing", **empty}
    if not config.get("enabled") or config.get("mode") != "enforce":
        return {"ok": False, "error": "triage_not_enabled_in_enforce_mode", **empty}
    if execution_permit.get("mode") != "enforce":
        return {"ok": False, "error": "permit_mode_not_enforce", **empty}
    current_policy = policy.policy_version(config)
    if str(execution_permit.get("policy_version") or "") != current_policy:
        return {"ok": False, "error": "stale_policy_version", **empty}
    batch_id = str(execution_permit.get("batch_id") or "").strip() or uuid.uuid4().hex[:12]
    archived: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []
    try:
        with _outbox_mutex(timeout=_triage_lock_timeout(config)):
            data = _read_outbox_for_triage_locked()
            items = data.get("items", [])
            by_id: Dict[str, Dict[str, Any]] = {}
            duplicates: set[str] = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("id") or "")
                if not mid:
                    continue
                if mid in by_id:
                    duplicates.add(mid)
                else:
                    by_id[mid] = item
            receipts = data.get(_TRIAGE_RECEIPTS_KEY)
            if not isinstance(receipts, list):
                receipts = []
                data[_TRIAGE_RECEIPTS_KEY] = receipts
            seen_actions = {
                str(row.get("action_id") or "")
                for row in receipts
                if isinstance(row, dict)
            }
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    failed.append({"id": "", "reason": "candidate_not_object"})
                    continue
                mid = str(candidate.get("id") or "")
                if not mid:
                    failed.append({"id": "", "reason": "missing_id"})
                    continue
                if mid in duplicates:
                    failed.append({"id": mid, "reason": "duplicate_id"})
                    continue
                item = by_id.get(mid)
                if item is None:
                    failed.append({"id": mid, "reason": "not_found"})
                    continue
                action_id = str(candidate.get("action_id") or "").strip() or uuid.uuid4().hex
                if action_id in seen_actions:
                    skipped.append({"id": mid, "reason": "duplicate_action"})
                    continue
                if item.get("read_at") is not None:
                    skipped.append({"id": mid, "reason": "already_read"})
                    continue
                if str(candidate.get("content_hash") or "") != policy.content_hash(item):
                    skipped.append({"id": mid, "reason": "stale_content_hash"})
                    continue
                if policy.effective_archive(item, config):
                    skipped.append({"id": mid, "reason": "already_archived"})
                    continue
                if policy.hard_keep(item, config)["keep"]:
                    skipped.append({"id": mid, "reason": "hard_keep"})
                    continue
                rule = policy.match_archive_rule(item, config)
                if not rule:
                    skipped.append({"id": mid, "reason": "no_archive_rule"})
                    continue
                rule_id = str(candidate.get("rule_id") or rule.get("rule_id") or "")
                if str(rule.get("rule_id") or "") != rule_id:
                    skipped.append({"id": mid, "reason": "rule_mismatch"})
                    continue
                now = _now_utc()
                item["triage"] = {
                    "state": "archived",
                    "action_id": action_id,
                    "batch_id": batch_id,
                    "content_hash": policy.content_hash(item),
                    "policy_version": current_policy,
                    "rule_id": rule_id,
                    "archived_at": now,
                    "restored_at": "",
                    "restore_pin": False,
                    "reason_code": str(candidate.get("reason_code") or rule.get("reason_code") or "deterministic_rule"),
                }
                receipts.append(
                    {
                        "action_id": action_id,
                        "batch_id": batch_id,
                        "id": mid,
                        "content_hash": item["triage"]["content_hash"],
                        "action": "archived",
                        "rule_id": rule_id,
                        "policy_version": current_policy,
                        "ts": now,
                    }
                )
                seen_actions.add(action_id)
                archived.append({"id": mid, "action_id": action_id, "rule_id": rule_id})
            if archived:
                _trim_triage_receipts(data)
                if not _save_locked(data):
                    return {"ok": False, "error": "save_failed", **empty}
            counts = policy.summarize_counts(data.get("items", []), config)
    except (OutboxReadError, OutboxBusy) as exc:
        return {"ok": False, "error": str(exc), **empty}
    return {
        "ok": True,
        "batch_id": batch_id,
        "archived": archived,
        "skipped": skipped,
        "failed": failed,
        "counts": counts,
    }


def restore_triage_batch(batch_id: str = "", action_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Restore triage metadata only; read_at/body/current user edits stay untouched."""
    policy = _triage_policy()
    config = policy.load_config()
    action_set = {str(x) for x in (action_ids or []) if str(x)}
    empty = {"restored": [], "counts": None}
    if not batch_id and not action_set:
        return {"ok": False, "error": "batch_id_or_action_ids_required", **empty}
    try:
        with _outbox_mutex(timeout=_triage_lock_timeout(config)):
            data = _read_outbox_for_triage_locked()
            items = data.get("items", [])
            receipts = data.get(_TRIAGE_RECEIPTS_KEY)
            if not isinstance(receipts, list):
                receipts = []
                data[_TRIAGE_RECEIPTS_KEY] = receipts
            restored: List[str] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                triage = item.get("triage")
                if not isinstance(triage, dict):
                    continue
                matches = bool(batch_id) and str(triage.get("batch_id") or "") == batch_id
                matches = matches or str(triage.get("action_id") or "") in action_set
                if not matches or triage.get("state") == "restored":
                    continue
                now = _now_utc()
                triage["state"] = "restored"
                triage["restored_at"] = now
                triage["restore_pin"] = True
                receipts.append(
                    {
                        "action_id": str(triage.get("action_id") or ""),
                        "batch_id": str(triage.get("batch_id") or ""),
                        "id": str(item.get("id") or ""),
                        "content_hash": policy.content_hash(item),
                        "action": "restored",
                        "rule_id": str(triage.get("rule_id") or ""),
                        "policy_version": str(triage.get("policy_version") or ""),
                        "ts": now,
                    }
                )
                restored.append(str(item.get("id") or ""))
            if restored:
                _trim_triage_receipts(data)
                if not _save_locked(data):
                    return {"ok": False, "error": "save_failed", **empty}
            counts = policy.summarize_counts(data.get("items", []), config)
    except (OutboxReadError, OutboxBusy) as exc:
        return {"ok": False, "error": str(exc), **empty}
    return {"ok": True, "restored": restored, "counts": counts}


def triage_receipts(limit: int = 500) -> Dict[str, Any]:
    """Read-only same-file receipts for startup reconciliation."""
    policy = _triage_policy()
    config = policy.load_config()
    try:
        with _outbox_mutex(timeout=_triage_lock_timeout(config)):
            data = _read_outbox_for_triage_locked()
    except (OutboxReadError, OutboxBusy) as exc:
        return {"ok": False, "error": str(exc), "receipts": []}
    receipts = data.get(_TRIAGE_RECEIPTS_KEY)
    if not isinstance(receipts, list):
        receipts = []
    cap = max(1, min(int(limit), 5000))
    return {"ok": True, "receipts": receipts[-cap:], "source": str(OUTBOX_FILE)}


def _is_local(request: Any) -> bool:
    client = getattr(request, "client", None)
    if client is None:
        return False
    host = getattr(client, "host", None) or ""
    return host in ("127.0.0.1", "::1")


@outbox_router.get("/api/siqqis/outbox")
def king_outbox_list(
    request: Request,
    unread_only: bool = Query(False, alias="unread_only"),
    view: str = Query("", alias="view"),
):  # PERF-ASYNC-03
    if not _is_local(request):
        return JSONResponse(content={"items": []}, status_code=200)
    if view:
        data = outbox_view(view)
        return JSONResponse(content=data, status_code=200 if data.get("ok") else 503)
    return {"items": list_outbox(unread_only=unread_only), "source": str(OUTBOX_FILE)}


@outbox_router.post("/api/siqqis/outbox/{item_id}/ack")
def king_outbox_ack(request: Request, item_id: str):  # PERF-ASYNC-03
    if not _is_local(request):
        raise HTTPException(status_code=403, detail="仅本机可操作")
    return {"ok": ack(item_id)}


@outbox_router.post("/api/siqqis/outbox/ack-all")
def king_outbox_ack_all(request: Request):  # PERF-ASYNC-03
    if not _is_local(request):
        raise HTTPException(status_code=403, detail="仅本机可操作")
    return {"ok": True, "count": ack_all()}


@outbox_router.post("/api/siqqis/outbox/ack-batch")
async def king_outbox_ack_batch_api(request: Request):
    if not _is_local(request):
        raise HTTPException(status_code=403, detail="仅本机可操作")
    body = await request.json()
    return {"ok": True, "count": ack_batch(body.get("ids", []))}


@outbox_router.post("/api/siqqis/outbox/restore-batch")
async def king_outbox_restore_batch_api(request: Request):
    if not _is_local(request):
        raise HTTPException(status_code=403, detail="仅本机可操作")
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be object")
    result = restore_triage_batch(
        batch_id=str(body.get("batch_id") or ""),
        action_ids=list(body.get("action_ids") or []),
    )
    return JSONResponse(content=result, status_code=200 if result.get("ok") else 400)


@outbox_router.get("/api/siqqis/outbox/stream")
async def king_outbox_stream(request: Request):
    if not _is_local(request):
        raise HTTPException(status_code=403, detail="仅本机可连接")

    async def event_stream():
        queue: asyncio.Queue = asyncio.Queue()
        async with _sse_queues_lock:
            _sse_queues.append(queue)
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=20)
                    yield f"data: {item}\n\n"
                except asyncio.TimeoutError:
                    yield 'data: {"event":"ping"}\n\n'
        finally:
            async with _sse_queues_lock:
                try:
                    _sse_queues.remove(queue)
                except ValueError:
                    pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
