"""Guardian → outbox 告警管道 — EXP-034 L2-1/L2-4 (2026-06-19)

在每个 tick 完成后扫描 record 中的退化信号，将符合条件的告警写入
outbox_pending/（单通道），由读侧 drain_pending_dir → add_item 合并进
data/king_evolution/outbox_to_user.json 并触发 SSE 推送。

触发条件:
  - remote_heartbeat 连续 5+ 次失败
  - daemon heartbeat 超时 >120s
  - service_health 任何服务 down
  - config anchor 漂移 (guardian vs cerebellum)
  - log_alerts block 级别

去重策略: ①同 source + title 的告警 30 分钟内不重复写入；②告警携带稳定 dedup_key，
由收件箱侧做同键让位（ADR-0379）——同一类告警反复出现只占一格。

告警分级 (L2-4):
  severity  | 含义               | priority  | 前端渲染
  ──────────┼────────────────────┼───────────┼──────────
  critical  | 核心服务不可用      | urgent    | 红色闪烁
  important | 降级/异常,需关注    | important | 橙色
  normal    | 信息通知           | normal    | 蓝色
"""

from __future__ import annotations

import enum
import json
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.guardian._guardian_common import _ROOT, _now_iso


class SeverityLevel(str, enum.Enum):
    """告警严重等级 (L2-4)."""
    CRITICAL = "critical"
    IMPORTANT = "important"
    NORMAL = "normal"

from scripts.guardian._guardian_common import _ROOT, _now_iso

# ── 统一路径: 与读侧 outbox_body 用**同一个解析器** ──
# ADR-0377 W8-K 血证：旧写法用 `get_data_root() / "king_evolution"` 拼路径，实测在母仓当前
# 部署形态下算出 <母仓>\data\king_evolution\outbox_pending（冷根），而消费侧
# siqqis_core.services.siqqis.outbox_body 读的是 get_king_evolution_root() →
# _hot_data/data/king_evolution/outbox_pending。两者 SAME=False：Guardian 写的每一条
# immediate 告警都落在没人读的地方（实测 2 条 critical/important 滞留 34h+ 未送达）。
# daemon 与 kernel_judge 早就用 get_king_evolution_root()，只有本文件走偏。
from utils.env_bootstrap import bootstrap as _bootstrap

_bootstrap(verbose=False)
from utils.storage_roots import get_king_evolution_root

logger = logging.getLogger(__name__)

_KING_ROOT = get_king_evolution_root()
_OUTBOX_FILE = _KING_ROOT / "outbox_to_user.json"
_PENDING_DIR = _KING_ROOT / "outbox_pending"
# W1(2026-11-25)：单出口。冷根 `data/king_evolution` 是 legacy 快照面（非 seed、非权威），
# 不再作为读兜底或第二写目标；pending 只写热根，drain_pending_dir 只消费这里。
_WRITE_TARGETS = [_PENDING_DIR]
_BACKUP_ONLY_DIRS = []
_DEDUP_WINDOW_S = 1800  # 30 分钟去重窗口

# 连续失败阈值
_REMOTE_HB_FAIL_THRESHOLD = 5


def _read_outbox_state() -> dict[str, Any]:
    """读 outbox 的**完整状态**（含 next_id / count / updated_at），不是只取 items。

    ADR-0380 W4：旧版 `return data["items"]` 把其余字段全丢了，于是下一次整写就永久
    抹掉它们 —— 消费侧 outbox_body 写 4 键、本文件写 1 键，两根顶层键集合已经不同。

    更要紧的是失败分级：旧版 `except Exception: continue` 把「文件在但读不动」和
    「文件不存在」压成同一个返回值，下一步整写就把真源清空 —— 与 P6 完全同形。
    现在：权威热根不存在 = 真空箱（可以建）；存在但读不动/结构非法 = 抛错，**拒写**。
    W1：不再回退冷根 legacy；冷根读不动不得覆盖权威真源。
    """
    if not _OUTBOX_FILE.exists():
        return {"items": []}
    try:
        data = json.loads(_OUTBOX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            f"outbox 真源可读性受损 → 拒绝以空箱覆盖（人工修文件或归档，勿自动重建）：{_OUTBOX_FILE}: "
            f"{type(exc).__name__}: {str(exc)[:120]}"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        shape = list(data)[:6] if isinstance(data, dict) else type(data).__name__
        raise RuntimeError(
            f"outbox 真源结构非法 → 拒绝以空箱覆盖（人工修文件或归档，勿自动重建）：{_OUTBOX_FILE}: "
            f"缺 items 列表，keys={shape}"
        )
    return data


# 2026-09-19 W1 单通道收编：原 _write_outbox（直写 outbox + 冷备份）已删除——
# 告警只落 outbox_pending，收件箱唯一写者是 outbox_body.add_item
# （含 dedup_key 让位 + SSE 推送）。血证：直写与 drain 双通道各自读-改-写
# 同一产物 → 同一条心跳告警必落两份（成对重复）。


def _norm_title(title: str) -> str:
    """归一化 title 中的数字（分钟数/计数等），让「同题不同数」的告警也能判重。

    血证（2026-09-26 → 09-29）：'King Daemon 心跳超时 {age_min} 分钟' 的 age_min
    每轮不同 → 精确比对永不命中 → 3 天积 2670 条同题告警，把收件箱和前端打爆。
    """
    return re.sub(r"\d+(?:\.\d+)?", "#", title or "")


def _is_duplicate(items: list[dict[str, Any]], source: str, title: str) -> bool:
    """检查最近 _DEDUP_WINDOW_S 内是否有同 source + 同题（数字归一化）的告警。"""
    now = datetime.now(timezone.utc)
    norm = _norm_title(title)
    for item in reversed(items):
        if item.get("source") != source:
            continue
        if _norm_title(item.get("title", "")) != norm:
            continue
        ts_str = item.get("created_at", "")
        if not ts_str:
            continue
        try:
            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if (now - dt).total_seconds() < _DEDUP_WINDOW_S:
                return True
        except Exception:
            pass
    return False


def _make_alert_id() -> str:
    """生成 8 位 hex alert id。"""
    return secrets.token_hex(4)


def _build_alert(
    source: str,
    title: str,
    body: str,
    priority: str = "important",
    severity: SeverityLevel = SeverityLevel.IMPORTANT,
    action_url: str = "",
    dedup_key: str | None = None,
) -> dict[str, Any]:
    alert = {
        "id": _make_alert_id(),
        "source": source,
        "title": title,
        "body": body,
        "severity": severity.value,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "read_at": None,
        "action_url": action_url,
        "priority": priority,
    }
    if dedup_key:
        alert["dedup_key"] = dedup_key
    return alert


def _check_remote_heartbeat_consecutive(
    record: dict[str, Any],
) -> int:
    """返回 remote_heartbeat 最近连续失败次数。通过读取最近的 tick 记录判断。"""
    from scripts.guardian._guardian_common import TICK_DIR

    rh_step = record.get("steps", {}).get("remote_heartbeat") or {}
    if not isinstance(rh_step, dict):
        return 0

    # 当前 tick 是 skip 或 success → 重置为 0
    if rh_step.get("skip") or rh_step.get("ok"):
        return 0

    # 当前 tick 失败 → 回溯最近 tick 文件统计连续失败
    consecutive = 1
    tick_files = sorted(TICK_DIR.glob("tick_*.json"), reverse=True)
    for tf in tick_files[1:]:  # 跳过当前 tick（已在 record 中）
        try:
            prev = json.loads(tf.read_text(encoding="utf-8"))
            prev_rh = prev.get("steps", {}).get("remote_heartbeat") or {}
            if prev_rh.get("skip") or prev_rh.get("ok"):
                break
            if not prev_rh.get("ok"):
                consecutive += 1
            else:
                break
        except Exception:
            break
    return consecutive


def _check_config_anchor(record: dict[str, Any]) -> dict[str, Any] | None:
    """检查 remote_heartbeat 返回结果中的 anchor_check 是否存在漂移。"""
    rh_step = record.get("steps", {}).get("remote_heartbeat") or {}
    if rh_step.get("skip"):
        return None
    anchor = rh_step.get("anchor_check")
    if isinstance(anchor, dict) and not anchor.get("consistent", True):
        return anchor
    return None


def _write_pending_files(alerts: list[dict[str, Any]]) -> None:
    """写 pending JSON 文件供读侧 drain_pending_dir() 消费。

    W1(2026-11-25)：写目标只有一个热根 `_PENDING_DIR`；冷根 legacy pending 不再写。
    ADR-0377 W8-K 旧双写与冷备份已退场；写失败仍逐条记录，不再静默。

    格式与 outbox_body.drain_pending_dir 兼容：
    - 带 immediate: true → drain 时调用 add_item() 直接入箱 + 触发 SSE
    - 文件名使用 alert id 避免冲突
    """
    for target_dir in _WRITE_TARGETS:
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            logger.warning("outbox 目录建不出来 %s: %s", target_dir, exc)
    for alert in alerts:
        pending_payload = {
            "id": alert["id"],
            "source": alert["source"],
            "title": alert["title"],
            "body": alert["body"],
            "severity": alert.get("severity", "important"),
            "created_at": alert["created_at"],
            "action_url": alert.get("action_url", ""),
            "priority": alert.get("priority", "important"),
            "immediate": True,  # EXP-034 L2-2: 立即投递不走缓冲池
        }
        # 2026-09-29 断链修：dedup_key 此前只在 alert dict 里、没写进 pending 文件，
        # drain 侧 add_item(dedup_key=raw.get(...)) 恒为 None → 收件箱同键让位失效。
        # 血证：guardian_daemon_hb_timeout 2670 条积压（同题永不覆盖）。
        if alert.get("dedup_key"):
            pending_payload["dedup_key"] = alert["dedup_key"]
        fname = f"guardian_{alert['id']}.json"
        payload_text = json.dumps(pending_payload, ensure_ascii=False)
        landed: list[Path] = []
        for target_dir in _WRITE_TARGETS:
            try:
                (target_dir / fname).write_text(payload_text, encoding="utf-8")
                landed.append(target_dir)
            except OSError as exc:
                # 告警本身丢了就什么都观测不到 → 必须出声并指名写到哪失败了
                logger.warning("outbox 告警落箱失败 %s/%s: %s", target_dir, fname, exc)
        if _PENDING_DIR not in landed:
            logger.warning(
                "outbox 告警 %s 未落在被消费的主路径 %s（实际落在 %s）→ 硅炁不会推送",
                fname, _PENDING_DIR, [str(p) for p in landed] or "无处",
            )


def step_outbox_alert(ctx: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    """扫描本 tick 的 record，向 outbox 写入符合条件的告警。

    在 run_one_tick 末尾调用，确保 record 完整。
    """
    result: dict[str, Any] = {"alerts_posted": 0, "alerts": []}

    cfg = ctx.get("cfg") or {}
    outbox_cfg = cfg.get("outbox_alert") or {}
    if not outbox_cfg.get("enabled", True):
        result["skip"] = True
        result["reason"] = "disabled"
        return result

    _outbox_state = _read_outbox_state()
    items = _outbox_state["items"]
    alerts_to_add: list[dict[str, Any]] = []

    # ── 1. remote_heartbeat 连续失败 ───────────────────────────────────────
    rh_consecutive = _check_remote_heartbeat_consecutive(record)
    if rh_consecutive >= _REMOTE_HB_FAIL_THRESHOLD:
        rh_step = record.get("steps", {}).get("remote_heartbeat") or {}
        cfg_id = rh_step.get("config_id", "?")
        reason = rh_step.get("reason", "unknown")
        title = f"远端心跳连续失败 {rh_consecutive} 次"
        if not _is_duplicate(items + alerts_to_add, "guardian_heartbeat", title):
            body = (
                f"Guardian remote_heartbeat 已连续失败 **{rh_consecutive}** 次。\n\n"
                f"- config_id: `{cfg_id}`\n"
                f"- 最近失败原因: `{reason}`\n"
                f"- 影响: 远端模型健康检测失效，可能无法及时发现 API 配置中心异常\n\n"
                f"建议检查 API 配置中心中 `{cfg_id}` 的凭证和端点是否有效。"
            )
            alerts_to_add.append(
                _build_alert("guardian_heartbeat", title, body, priority="urgent",
                             severity=SeverityLevel.CRITICAL, dedup_key="guardian_remote_hb_fail")
            )

    # ── 2. daemon 守护进程超时 ─────────────────────────────────────────────
    dg = record.get("steps", {}).get("daemon_guard") or {}
    hb_age = dg.get("hb_age_s")
    if hb_age is not None and hb_age > 120 and dg.get("verdict") != "healthy":
        age_min = round(hb_age / 60, 1)
        title = f"King Daemon 心跳超时 {age_min} 分钟"
        if not _is_duplicate(items + alerts_to_add, "guardian_daemon", title):
            verdict = dg.get("verdict", "unknown")
            revive_info = ""
            if dg.get("action") == "revive":
                revive = dg.get("revive") or {}
                if revive.get("started"):
                    revive_info = f"\n- 已自动拉起: pid={revive.get('pid')}, mode={revive.get('mode')}"
                else:
                    revive_info = f"\n- 自动拉起失败: {revive.get('error', 'unknown')}"
            # 2026-09-29 补盲：端口僵尸清场失败此前完全不进告警文本——
            # 服务形态占用（权限杀不动）会让『拉起→端口被占自杀』循环静默数天。
            zombie_info = ""
            if dg.get("port_zombie"):
                _zk = dg.get("port_zombie_killed")
                if _zk is True:
                    zombie_info = f"\n- 端口 8099 僵尸: 已清场（{dg.get('port_zombie_detail', '')}）"
                elif _zk is False:
                    zombie_info = (
                        f"\n- 端口 8099 僵尸: **清场失败**"
                        f"（{dg.get('port_zombie_kill_error', 'unknown')} · "
                        f"port_pid={dg.get('port_8099_pid', '?')}）"
                        f" — 多为系统服务形态占用，需管理员处置，否则每轮拉起都会 1s 内自杀"
                    )
                else:
                    zombie_info = f"\n- 端口 8099 僵尸: {dg.get('port_zombie_detail', '')}"
            body = (
                f"King Agent Daemon 心跳文件距今 **{age_min}** 分钟未更新。\n\n"
                f"- 最后心跳 PID: `{dg.get('hb_pid', '?')}`\n"
                f"- 心跳状态: `{dg.get('hb_status', '?')}`\n"
                f"- PID 存活: {dg.get('pid_alive', '?')}\n"
                f"- 主循环龄: {dg.get('loop_age_s', 'n/a')}s（心跳线程解耦后 >300 视为主循环被长任务占用）\n"
                f"- 判定: `{verdict}`"
                f"{zombie_info}"
                f"{revive_info}\n\n"
                f"影响: 大王控制台通知管道中断，进化建议、治理事件无法推送。"
            )
            priority = "urgent" if hb_age > 600 else "important"
            severity = SeverityLevel.CRITICAL if hb_age > 600 else SeverityLevel.IMPORTANT
            alerts_to_add.append(
                _build_alert("guardian_daemon", title, body, priority=priority,
                             severity=severity, dedup_key="guardian_daemon_hb_timeout")
            )

    # ── 3. service_health 服务 down ────────────────────────────────────────
    sh = record.get("steps", {}).get("service_health") or {}
    down_services = sh.get("down", []) or []
    if down_services:
        names = ", ".join(down_services)
        title = f"服务健康检查失败: {names}"
        if not _is_duplicate(items + alerts_to_add, "guardian_service", title):
            body_lines = ["以下服务健康检查未通过:", ""]
            # 尝试拿详细信息
            details = sh.get("details", {}) or {}
            for svc in down_services:
                sd = details.get(svc, {})
                body_lines.append(
                    f"- `{svc}`: "
                    f"status={sd.get('status', '?')}, "
                    f"error={sd.get('error', 'none')}"
                )
            body_lines += [
                "",
                f"全部服务: total={sh.get('total', '?')}, up={sh.get('up', '?')}, down={sh.get('down_count', len(down_services))}",
            ]
            alerts_to_add.append(
                _build_alert("guardian_service", title, "\n".join(body_lines), priority="important",
                             severity=SeverityLevel.CRITICAL, dedup_key="guardian_service_down")
            )

    # ── 4. config anchor 漂移 ──────────────────────────────────────────────
    anchor = _check_config_anchor(record)
    if anchor:
        title = "配置锚点漂移: guardian vs cerebellum"
        if not _is_duplicate(items + alerts_to_add, "guardian_config", title):
            body = (
                f"Guardian 远端保活 config_id 与 cerebellum 不一致:\n\n"
                f"- guardian.yaml: `{anchor.get('guardian_config_id', '?')}`\n"
                f"- sub_brain.py CEREBELLUM_CONFIG_ID: `{anchor.get('cerebellum_config_id', '?')}`\n"
                f"- 警告: {anchor.get('warning', '配置不一致')}\n\n"
                f"影响: 远端心跳可能指向已废弃的模型端点，故障检测失效。"
            )
            alerts_to_add.append(
                _build_alert("guardian_config", title, body, priority="important",
                             severity=SeverityLevel.CRITICAL, dedup_key="guardian_config_anchor")
            )

    # ── 5. ignore_probe 严重告警 ───────────────────────────────────────────
    ip = record.get("steps", {}).get("ignorance_probe") or {}
    alerts_from_ip = ip.get("alerts") or []
    if alerts_from_ip:
        for alert in alerts_from_ip:
            title = alert.get("title", "无知探针告警")
            if not _is_duplicate(items + alerts_to_add, "guardian_probe", title):
                probe_priority = alert.get("priority", "important")
                # 映射 priority 到 severity
                probe_severity = (
                    SeverityLevel.CRITICAL if probe_priority == "urgent"
                    else SeverityLevel.IMPORTANT if probe_priority == "important"
                    else SeverityLevel.NORMAL
                )
                alerts_to_add.append(
                    _build_alert(
                        "guardian_probe",
                        title,
                        alert.get("body", ""),
                        priority=probe_priority,
                        severity=probe_severity,
                        dedup_key=(alert.get("dedup_key") or f"guardian_probe:{title}"),
                    )
                )

    # ── 写入（单通道铁律 · 2026-09-19 W1）──────────────────────────────────
    # 告警只落 pending 一条链：收件箱唯一写者 = outbox_body.add_item（drain 入口），
    # dedup_key 让位（ADR-0379）与 SSE 推送都在那一侧。旧版此处还直写 outbox，
    # 与 drain 各自读-改-写同一产物 → 同一条告警必落两份（成对重复血证）。
    if alerts_to_add:
        _write_pending_files(alerts_to_add)
        result["alerts_posted"] = len(alerts_to_add)
        result["alerts"] = [
            {"id": a["id"], "title": a["title"], "priority": a["priority"]}
            for a in alerts_to_add
        ]

    return result
