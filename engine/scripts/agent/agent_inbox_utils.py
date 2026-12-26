"""
AI 收件箱读写工具模块。

守护进程和自动化脚本通过此模块给 AI 智能体发消息。
AI 对话启动时读 pending/ 目录获取待处理任务。

目录结构：
  data/agent_inbox/
  ├── pending/          # 待 AI 处理
  ├── acked/            # 已处理（保留 7 天）
  └── system_state.json # 结构化记忆（系统现状快照）
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent
logger = logging.getLogger(__name__)
INBOX_DIR = BASE_DIR / "data" / "agent_inbox"
PENDING_DIR = INBOX_DIR / "pending"
ACKED_DIR = INBOX_DIR / "acked"
SYSTEM_STATE_FILE = INBOX_DIR / "system_state.json"


def _dedupe_paths(paths: List[Path]) -> List[Path]:
    seen = set()
    unique: List[Path] = []
    for path in paths:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path.absolute())
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _inbox_roots() -> List[Path]:
    roots = [INBOX_DIR]
    try:
        from utils.env_bootstrap import bootstrap

        bootstrap(verbose=False)
        from utils.storage_roots import get_agent_inbox_root

        roots.append(get_agent_inbox_root())
    except Exception:
        pass
    return _dedupe_paths(roots)


def _pending_dirs() -> List[Path]:
    return [root / "pending" for root in _inbox_roots()]


def _acked_dir_for_pending_file(filepath: Path) -> Path:
    if filepath.parent.name == "pending":
        return filepath.parent.parent / "acked"
    return ACKED_DIR


# ── EXP-GOV-010：SSOT 读侧容灾 helper ─────────────────────────
# 分裂历史：
#   • writer 硬编码 BASE_DIR/data（本地）；
#   • daemon/settings_siqqis/agent_router_state 等 reader 经 get_data_root()（.env 下指向 NAS）；
#   • daemon 进程启动时若 env 未 set，get_data_root() 又回落到本地，路径解析再分叉一次。
# 直接 import-time 挑一边都会漏单——改"读到最新那份"作为读侧 SSOT 入口，
# 避免任何一端陈旧时 dashboard/cognitive_map 误报健康。
def resolve_newest_system_state_path() -> "Path":
    """返回当前（本地 vs NAS）中 mtime 最新的 system_state.json 路径。

    - 若两端都不存在，返回本地权威路径（即 SYSTEM_STATE_FILE）；
    - 若仅一端存在，返回存在的那个；
    - 若两端都存在，返回 mtime 较新的那个。
    """
    candidates = [SYSTEM_STATE_FILE]
    try:
        from utils.storage_roots import get_agent_inbox_root

        nas_path = get_agent_inbox_root() / "system_state.json"
        if nas_path != SYSTEM_STATE_FILE:
            candidates.append(nas_path)
    except Exception:
        pass
    existing = [p for p in candidates if p.exists()]
    if not existing:
        return SYSTEM_STATE_FILE
    if len(existing) == 1:
        return existing[0]
    return max(existing, key=lambda p: p.stat().st_mtime)


def read_system_state_newest() -> Dict[str, Any]:
    """读方 SSOT：读取本地/NAS 中最新的 system_state。"""
    p = resolve_newest_system_state_path()
    if not p.exists():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


# 从策略卡读取限制
POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"


def _load_policy() -> Dict[str, Any]:
    """加载治理策略卡。"""
    if not POLICY_FILE.exists():
        return {}
    try:
        with open(POLICY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _get_inbox_limits() -> tuple:
    """获取收件箱限制：(最大待处理数, 最大 body 字符数)。"""
    policy = _load_policy()
    rules = policy.get("rules", {})
    inbox_rule = rules.get("agent_inbox_max_pending", {})
    max_pending = inbox_rule.get("value", 20)
    max_body = inbox_rule.get("max_body_chars", 200)
    return max_pending, max_body


def ensure_dirs():
    """确保收件箱目录存在。"""
    for root in _inbox_roots():
        (root / "pending").mkdir(parents=True, exist_ok=True)
        (root / "acked").mkdir(parents=True, exist_ok=True)


def write_message(
    source: str,
    title: str,
    body: str,
    priority: str = "normal",
    action_required: str = "",
    expires_hours: int = 24,
    dedup_key: Optional[str] = None,
    summary: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Optional[Path]:
    """
    往 AI 收件箱写入一条消息。

    Args:
        source: 消息来源（governance_check / health_ping / memory_warn 等）
        title: 标题（< 50 字）
        body: 正文（超过 max_body_chars 会截断）
        summary: 可选一行摘要（UI 优先展示）
        payload: 可选结构化对象（写入 JSON，不参与字符截断）
        priority: normal / important
        action_required: AI 需要做什么
        expires_hours: 过期时间（小时）
        dedup_key: 去重键。同一 dedup_key 的消息 pending 里只保留最新一条。

    Returns:
        写入的文件路径，或 None（去重/超限时）。
    """
    ensure_dirs()
    max_pending, max_body = _get_inbox_limits()

    # 去重：同一 dedup_key 的旧消息删除
    if dedup_key:
        for f in PENDING_DIR.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    msg = json.load(fh)
                if msg.get("dedup_key") == dedup_key:
                    f.unlink()
            except (json.JSONDecodeError, OSError):
                pass

    # 超限检查：pending 超过上限时，合并最旧的消息
    pending_files = sorted(PENDING_DIR.glob("*.json"))
    if len(pending_files) >= max_pending:
        # 删除最旧的一条
        try:
            pending_files[0].unlink()
        except OSError:
            pass

    # body 截断
    if len(body) > max_body:
        body = body[: max_body - 3] + "..."

    now = datetime.now(timezone.utc)
    msg: Dict[str, Any] = {
        "id": str(uuid.uuid4())[:8],
        "source": source,
        "priority": priority,
        "title": title[:80],
        "body": body,
        "action_required": action_required[:200] if action_required else "",
        "created_at": now.isoformat().replace("+00:00", "Z"),
        "expires_at": (now + timedelta(hours=expires_hours)).isoformat().replace("+00:00", "Z"),
    }
    if dedup_key:
        msg["dedup_key"] = dedup_key
    if summary:
        msg["summary"] = summary[:300]
    if payload is not None:
        msg["payload"] = payload

    fname = f"{now.strftime('%Y%m%d_%H%M%S')}_{source}_{msg['id']}.json"

    # 纯通知（无需动作）→ 直接归档，不进 pending 弹窗
    _action = (action_required or "").strip().lower()
    is_silent = _action in ("", "none")
    if is_silent:
        target_dir = ACKED_DIR
        msg["acked_at"] = msg["created_at"]
        msg["ack_reason"] = "auto_archived_notification"
        db_status = "acked"
    else:
        target_dir = PENDING_DIR
        db_status = "pending"

    filepath = target_dir / fname
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(msg, f, ensure_ascii=False, indent=2)

    # 双写 PostgreSQL (gov.inbox)
    try:
        from utils.env_bootstrap import bootstrap as _bs

        _bs()
        from database.storage_bridge import _get_conn, _is_db

        if _is_db():
            _c = _get_conn()
            try:
                _c.execute(
                    "INSERT INTO gov.inbox (id, source, priority, title, body, action_required, status, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                    (
                        fname,
                        source,
                        priority,
                        msg["title"],
                        msg["body"],
                        msg.get("action_required", ""),
                        db_status,
                        msg.get("expires_at"),
                    ),
                )
                _c.commit()
            finally:
                _c.close()
    except Exception:
        pass

    # ── 桥接 King Outbox v2：打通 daemon/governance → 全局导航栏收件箱 ──
    # 【单出口（W1 · 2026-11-25）】大王收件箱只有一个权威落点：
    #   `utils.storage_roots.get_king_evolution_root() / "outbox_to_user.json"`
    #   （热根 `_hot_data/data/king_evolution/`；读侧 outbox_body 与 count_king_inbox_unread 同源）。
    # 这里曾同时写 `get_data_root() / "king_evolution" / "outbox_to_user.json"` 当"双写容错"，
    # 结果正好相反：两个落点各自累积、各自被不同读侧看见 —— 热根 3015 条 / 129 未读、
    # 冷根 209 条 / 26 未读，同一条告警两本账，清理时只清一处就以为清完了。
    # 冷根 `data/king_evolution/` 不是 outbox 的 seed：2026-11-25 W1 实测仍有 209 条真实告警 /
    # 26 未读，是旧双写留下的 legacy 快照面（非权威、内容未核验），禁自动合并、禁按 seed 删除。
    # 其他 seed 文件（heartbeat/organization_layer）见 ensure_siqqis_core_bundle_data_seeds.py。
    def _ko_direct_write(src: str, ttl: str, bdy: str, pri: str, dedup: str = "") -> None:
        """直接写入 King Outbox JSON（唯一落点 = 热根），绕过模块级路径缓存。

        `dedup` 不是锦上添花，而是本函数原先缺的一块语义（ADR-0379 噪声总闸）：
        agent_inbox 侧同一 dedup_key 只留最新一条，但桥到收件箱这一路不查 dedup，
        于是“只保留最新”在奴家的信箱里成立、在大王的信箱里失效。
        实测后果：`governance_check_latest` 一个键堆了 407 条同一句话的 gov 74/100。
        """
        import uuid as _uuid

        # Step 1: bootstrap 确保 NAS 环境变量就绪（其余读者仍按各自根解析）
        try:
            from utils.env_bootstrap import bootstrap as _ko_bs
            _ko_bs(verbose=False)
        except Exception:
            pass

        # Step 2: 权威落点 = 热根。P3 拆桥(2026-09-05) 把硬编 BASE_DIR/"data"/"king_evolution"
        # 换成 get_king_evolution_root()；W1(2026-11-25) 再删掉 get_data_root()/king_evolution
        # 这个第二落点 —— 收件箱写路径不再解析 NAS 冷根，也不再有"双写容错"。
        from utils.storage_roots import get_king_evolution_root as _gk
        _outbox_path = _gk() / "outbox_to_user.json"

        _now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        _item_id = str(_uuid.uuid4())[:8]
        _item = {
            "id": _item_id,
            "source": src,
            "title": ttl,
            "body": bdy,
            "created_at": _now_iso,
            "read_at": None,
            "action_url": "",
            "priority": pri if pri in ("important", "normal") else "important",
        }
        if dedup:
            _item["dedup_key"] = dedup
        # W1 单一写路径（ADR-0424）：outbox_to_user.json 的唯一原子写口收敛到
        # `outbox_body._save_locked`（同锁/写前备份/atomic_write tmp_replace）。此前本函数
        # 自带一份 mkstemp+os.replace 写实现，与 outbox_body 各写各的（备份/字段语义漂移）。
        from siqqis_core.services.siqqis import outbox_body as _ob

        try:
            with _ob._outbox_mutex(timeout=15.0, path=_outbox_path):
                _data = _ob._read_outbox_locked(path=_outbox_path)
                _items = _data.setdefault("items", [])
                if dedup:
                    # 同键旧件让位给新件（ADR-0379 噪声总闸）
                    _data["items"] = _items = [x for x in _items if x.get("dedup_key") != dedup]
                _items.append(_item)
                _data["next_id"] = _data.get("next_id", 1) + 1
                _data["count"] = len(_items)
                _data["updated_at"] = _now_iso
                if not _ob._save_locked(_data, path=_outbox_path):
                    raise RuntimeError("outbox_body._save_locked returned False (备份/落盘失败)")
        except Exception as _ko_exc:  # noqa: BLE001 - 出口必须出声，不再 pass
            # 故意不 raise：write_message 有 100+ 调用点，且多数正处于「出问题才告警」的路径上，
            # 在这里抛错会让调用方因怕炸而包 try → 反而把告警吃掉。收口形态 = error 级出声
            # （可被 check_error_logs / log_alerts 看见）+ 维持 Optional[Path] 返回契约不变。
            logger.error(
                "[king-outbox] 告警未送达大王信箱（落点 %s）：%s: %s",
                _outbox_path,
                type(_ko_exc).__name__,
                str(_ko_exc)[:120],
            )

    # 【噪声总闸（ADR-0379）】纯通知不桥给大王：上面已经判过一次“无需动作 → 直接归档”，
    # 但桥接行无条件执行，等于同一个问题在这一个函数里判完又被自己推翻。
    # 血证：git_governance 每轮治理都发一条「✅ 完成」（action_required=none），
    # 24h 内 394 条、累计 884 条占收件箱未读 53%，而它们不要求任何人做任何事。
    # 要提醒就必须出声（带 action_required），失败件仍带「失败」→ review，不受本条影响。
    if is_silent:
        msg["king_outbox_skipped"] = "notification_only"
    else:
        _ko_direct_write(source, msg["title"], msg["body"], priority, dedup=dedup_key or "")

    return filepath


def read_pending() -> List[Dict[str, Any]]:
    """读取所有待处理消息，按时间排序。同时清理过期消息。"""
    ensure_dirs()
    now = datetime.now(timezone.utc)
    messages = []
    seen_files = set()

    for pending_dir in _pending_dirs():
        if not pending_dir.exists():
            continue
        for f in sorted(pending_dir.glob("*.json")):
            if f.name in seen_files:
                continue
            seen_files.add(f.name)
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    msg = json.load(fh)
                action_required = str(msg.get("action_required") or "").strip().lower()
                if action_required in ("", "none"):
                    _move_to_acked(f, msg, reason="auto_archived_notification")
                    continue
                # 检查过期
                expires = msg.get("expires_at", "")
                if expires:
                    try:
                        exp_dt = datetime.fromisoformat(expires.replace("Z", "+00:00"))
                        if exp_dt < now:
                            # 过期 → 移到同根 acked
                            _move_to_acked(f, msg, reason="expired")
                            continue
                    except (ValueError, TypeError):
                        pass
                msg["_file"] = f.name
                messages.append(msg)
            except (json.JSONDecodeError, OSError):
                pass

    return messages


def _trigger_files() -> List[Path]:
    files: List[Path] = []
    seen = set()
    for root in _inbox_roots():
        if not root.exists():
            continue
        for f in root.glob("*_trigger.json"):
            if f.name in seen:
                continue
            seen.add(f.name)
            files.append(f)
    return files


def count_trigger_pending() -> int:
    """旧式 `data/agent_inbox/*_trigger.json` 中 status=pending 的条数（与 gate 感知一致）。"""
    n = 0
    for f in _trigger_files():
        try:
            with open(f, "r", encoding="utf-8") as fh:
                msg = json.load(fh)
            if msg.get("status") == "pending":
                n += 1
        except (json.JSONDecodeError, OSError):
            continue
    return n


def count_king_inbox_unread() -> Optional[int]:
    """大王收件箱（outbox_to_user.json）的未读条数 —— 与专工小信箱（pending/）是两个面。

    血证（2026-09-08 收件箱体检）：gate 上写的「收件箱 9 条」只统计 agent_inbox/pending，
    而大王真正看的收件箱已经积到 1665 条未读——同一个词指两个东西，观测面就把最严重的
    积压说成了没事。本函数把另一个面接进感知，让两个面各自计数、各自开口。

    读不到/解析不了返回 None（= 未知），不返回 0 —— 拿 0 假装「没积压」是最坏的一种错。
    """
    try:
        from utils.storage_roots import get_king_evolution_root

        f = get_king_evolution_root() / "outbox_to_user.json"
        if not f.exists():
            return 0
        data = json.loads(f.read_text(encoding="utf-8"))
        return sum(1 for x in (data.get("items") or []) if not x.get("read_at"))
    except Exception:
        return None


def count_inbox_pending_total() -> int:
    """pending/ 有效件数（含过期清理）+ 旧式 trigger pending。供 system_state、稳态检查与 gate 对齐。"""
    return len(read_pending()) + count_trigger_pending()


def _resolve_king_outbox_by_dedup_key(dedup_key: str) -> int:
    """把大王收件箱里同 dedup_key 的未读告警标为已读（只改 read_at，不删正文/历史）。

    resolve_by_dedup_key 原先只 unlink 专工 pending 文件；桥到大王收件箱的那份副本
    照旧未读 → 早已恢复的 patrol 告警长期挂在大王未读里（2026-12-23 实测 15 条）。
    """
    if not dedup_key:
        return 0
    try:
        from utils.storage_roots import get_king_evolution_root
        from siqqis_core.services.siqqis import outbox_body as _ob

        _outbox_path = get_king_evolution_root() / "outbox_to_user.json"
        if not _outbox_path.exists():
            return 0
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        # 单一写路径（ADR-0424）：消警读改写也走 outbox_body 的同一把锁 + canonical 落盘
        # （写前备份/atomic_write tmp_replace），不再自带 mkstemp+os.replace 第二份写逻辑。
        with _ob._outbox_mutex(timeout=15.0, path=_outbox_path):
            _data = _ob._read_outbox_locked(path=_outbox_path)
            items = _data.get("items") or []
            cleared = 0
            for x in items:
                if x.get("dedup_key") == dedup_key and not x.get("read_at"):
                    x["read_at"] = now_iso
                    cleared += 1
            if not cleared:
                return 0
            _data["updated_at"] = now_iso
            if not _ob._save_locked(_data, path=_outbox_path):
                raise RuntimeError("outbox_body._save_locked returned False (备份/落盘失败)")
            return cleared
    except Exception as exc:  # noqa: BLE001 - 消警失败不得反噬告警主链，但必须出声
        logger.error(
            "[king-outbox] 消警同步失败（%s）：%s: %s",
            dedup_key,
            type(exc).__name__,
            str(exc)[:120],
        )
        return 0


def resolve_by_dedup_key(dedup_key: str) -> int:
    """当告警条件已消除时，按 dedup_key 自动解除 pending 中的对应告警。返回已解除的数量。"""
    resolved = 0
    for pending_dir in _pending_dirs():
        if not pending_dir.exists():
            continue
        for f in pending_dir.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    msg = json.load(fh)
                if msg.get("dedup_key") == dedup_key:
                    f.unlink()
                    resolved += 1
            except (json.JSONDecodeError, OSError):
                pass
    _resolve_king_outbox_by_dedup_key(dedup_key)
    return resolved


def _resolve_pending_file(filename: str) -> Path:
    for pending_dir in _pending_dirs():
        candidate = pending_dir / filename
        if candidate.exists():
            return candidate
    return PENDING_DIR / filename


def ack_message(filename: str, reason: str = "processed") -> bool:
    """标记消息为已处理，移到 acked/。"""
    filepath = _resolve_pending_file(filename)
    if not filepath.exists():
        return False
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            msg = json.load(f)
        return _move_to_acked(filepath, msg, reason=reason)
    except (json.JSONDecodeError, OSError):
        return False


def _move_to_acked(filepath: Path, msg: Dict, reason: str = "processed") -> bool:
    """将消息从 pending 移到同根 acked。"""
    ensure_dirs()
    acked_now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    msg["acked_at"] = acked_now
    msg["ack_reason"] = reason
    dest_dir = _acked_dir_for_pending_file(filepath)
    dest = dest_dir / filepath.name
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(msg, f, ensure_ascii=False, indent=2)
        filepath.unlink()
    except OSError:
        return False

    # 同步 PG
    try:
        from utils.env_bootstrap import bootstrap as _bs

        _bs()
        from database.storage_bridge import _get_conn, _is_db

        if _is_db():
            _c = _get_conn()
            try:
                _c.execute(
                    "UPDATE gov.inbox SET status = 'acked', acked_at = %s WHERE id = %s",
                    (acked_now, filepath.name),
                )
                _c.commit()
            finally:
                _c.close()
    except Exception:
        pass
    return True


def auto_ack_stale(days: int = 7) -> int:
    """把创建超过 N 天仍未处理的 pending 件走**唯一销账出口**归档，返回归档条数。

    2026-09-09 ADR-0380 W1：这段逻辑原本长在 `daemon/governance.py:_auto_ack_expired_inbox`，
    自己 `write_text + unlink` 而绕过 `_move_to_acked`，后果有三：
      - acked 副本里没有 `ack_reason`，事后无法区分「人工处理／过期／自动销账」；
      - 不同步 PG（`gov.inbox` 里永远留着 status=pending 的幽灵行）；
      - 只扫一个根，另一根上的件永远销不掉。
    迁到本模块后统一走 `_move_to_acked`（写 ack_reason/acked_at + 同步 PG），
    并扫 `_pending_dirs()` 全根、按文件名去重。
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    moved = 0
    seen = set()
    for pending_dir in _pending_dirs():
        if not pending_dir.exists():
            continue
        for f in sorted(pending_dir.glob("*.json")):
            if f.name in seen:
                continue
            seen.add(f.name)
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    msg = json.load(fh)
            except (json.JSONDecodeError, OSError):
                continue
            ts_str = str(msg.get("created_at") or msg.get("ts") or "")
            if not ts_str:
                continue
            try:
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            except ValueError:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts < cutoff and _move_to_acked(f, msg, reason=f"auto_ack_stale_{days}d"):
                moved += 1
    return moved


def cleanup_acked(retention_days: int = 7):
    """清理过期的已处理消息。"""
    ensure_dirs()
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    for root in _inbox_roots():
        acked_dir = root / "acked"
        if not acked_dir.exists():
            continue
        for f in acked_dir.glob("*.json"):
            try:
                with open(f, "r", encoding="utf-8") as fh:
                    msg = json.load(fh)
                acked_at = msg.get("acked_at", "")
                if acked_at:
                    acked_dt = datetime.fromisoformat(acked_at.replace("Z", "+00:00"))
                    if acked_dt < cutoff:
                        f.unlink()
            except (json.JSONDecodeError, OSError, ValueError):
                pass


def _derive_pending_count() -> Optional[int]:
    try:
        return count_inbox_pending_total()
    except Exception:
        return None


def write_system_state(state: Dict[str, Any]):
    """写入结构化记忆（系统现状快照）。

    守护进程写治理字段，AI 写管理字段。两者互不覆盖：
    - 治理字段（daemon 写）: governance_score, files_over_limit, uncommitted_changes 等
    - AI 管理字段: today_summary, recent_decisions, active_tasks, twin_status, last_ai_update

    TASK-EP R3.storage-roots.audit · W1 新增：dual-write 到本地 + UNC 两根。
    这修掉"daemon 写本地 / API 读 UNC 看不到 daemon 心跳"的分叉根因，
    遵循 ide/rules/data-root-consistency.mdc L1 规则。
    """
    ensure_dirs()
    # 保留已有的 AI 管理字段（防止 daemon 覆盖 AI 写入的摘要）
    AI_MANAGED_KEYS = {"today_summary", "recent_decisions", "active_tasks", "twin_status", "last_ai_update"}
    # 治理全检写盘时不应抹掉守护进程辅助字段（健康检查报告不含这些键）
    DAEMON_AUX_KEYS = {
        "last_daemon_refresh",
        "dispatch_review_longrun",
    }
    # post-commit hook 写入的新鲜度戳字段
    # SSOT: scripts/governance/post_commit_refresh_uncommitted.py
    # 为什么在这里保留：hook 是独立写入者（MR-05 地图-真实对齐，事件驱动刷新），
    # 但 daemon 治理全检通过本函数整体 write 时，报告 dict 不含这些 key，
    # 若不白名单保留就会被抹掉——后果是刚 commit 完字段就消失，
    # 下游 cognitive_map --brief 读到 -1 / stale，前端仪表盘变灰。
    HOOK_AUX_KEYS = {
        "last_uncommitted_refresh_at",
        "last_uncommitted_refresh_trigger",
    }
    # 2026-09-06 评分体检（ADR-0376）治理分单一真源：权威分数/黄灯统计只能由
    # full 全检写入；quick 快检（return hook 每轮都跑）写不到这些键，此处白名单
    # 保留上次 full 的值——否则 gate brief / task_planner 治理门 / drift-lock
    # 会随着“谁最后跑”在 66/71 之间抖动（旧双源病灶）。
    GOVERNANCE_AUTHORITATIVE_KEYS = {
        "governance_score",
        "last_governance_check",
        "check_mode",
        "yellow_blocking_count",
        "yellow_observational_count",
        "yellow_strategy",
    }
    existing = read_system_state_newest()
    for key in AI_MANAGED_KEYS:
        if key in existing and key not in state:
            state[key] = existing[key]
    for key in DAEMON_AUX_KEYS:
        if key in existing and key not in state:
            state[key] = existing[key]
    for key in HOOK_AUX_KEYS:
        if key in existing and key not in state:
            state[key] = existing[key]
    for key in GOVERNANCE_AUTHORITATIVE_KEYS:
        if key in existing and key not in state:
            state[key] = existing[key]
    pending_count = _derive_pending_count()
    if pending_count is not None:
        state["pending_count"] = pending_count
    elif "pending_count" not in state and "pending_count" in existing:
        state["pending_count"] = existing["pending_count"]
    state["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    payload = json.dumps(state, ensure_ascii=False, indent=2)
    # 双根双写：本地永远写，UNC 根若解析得到且不同于本地则同步写
    _dual_write_system_state(payload)


def _dual_write_system_state(payload: str) -> list:
    """落盘 system_state.json 到 本地 + UNC 双根。

    - 本地根: SYSTEM_STATE_FILE (BASE_DIR / data / agent_inbox / system_state.json)
    - UNC 根: utils.storage_roots.get_agent_inbox_root() / system_state.json
    - 若 UNC 不可达（网络/权限），静默跳过，不影响本地落盘
    - 返回实际写入成功的路径列表
    """
    written = []
    for root in _inbox_roots():
        try:
            target = root / "system_state.json"
            if any(target.resolve() == Path(w).resolve() for w in written):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                f.write(payload)
            written.append(str(target))
        except OSError:
            pass
    return written


def read_system_state() -> Dict[str, Any]:
    """读取结构化记忆（兼容历史入口，实际走最新双根）。"""
    return read_system_state_newest()


# ─────────────────────────────────────────────────────────
# CLI 入口（MCP inbox_list / inbox_ack 调用）
# ─────────────────────────────────────────────────────────
def _cli_main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="AI 收件箱读写工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="列出全部消息")
    sub.add_parser("list-pending", help="仅列出待处理消息")
    ack_p = sub.add_parser("ack", help="确认单条消息")
    ack_p.add_argument("message_id", help="消息 ID 或文件名")
    sub.add_parser("ack-all", help="确认全部待处理消息")
    args = parser.parse_args()

    if args.command == "list":
        msgs = read_pending() + _list_acked()
        print(json.dumps(msgs, ensure_ascii=False, indent=2))
    elif args.command == "list-pending":
        msgs = read_pending()
        print(json.dumps(msgs, ensure_ascii=False, indent=2))
    elif args.command == "ack":
        ok = ack_message(args.message_id)
        print(json.dumps({"ok": ok, "message_id": args.message_id}, ensure_ascii=False))
    elif args.command == "ack-all":
        msgs = read_pending()
        count = 0
        for m in msgs:
            fname = m.get("_file", "")
            if fname and ack_message(fname):
                count += 1
        print(json.dumps({"ok": True, "acked_count": count}, ensure_ascii=False))


def _list_acked() -> List[Dict[str, Any]]:
    """列出已确认消息（最近 50 条）。"""
    ensure_dirs()
    files = sorted(ACKED_DIR.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:50]
    out = []
    for f in files:
        try:
            msg = json.loads(f.read_text(encoding="utf-8"))
            msg["_file"] = f.name
            msg["_status"] = "acked"
            out.append(msg)
        except (json.JSONDecodeError, OSError):
            pass
    return out


if __name__ == "__main__":
    _cli_main()
