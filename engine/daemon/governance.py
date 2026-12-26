"""复盘 + 治理 + 收件箱模块。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, time, timezone
from typing import Dict

from . import (
    BASE_DIR,
    DATA_DIR,
    GOVERNANCE_POLICY_FILE,
    KING_DIR,
    OUTBOX_BUFFER_FILE,
    OUTBOX_DIGEST_STATE_FILE,
    OUTBOX_FILE,
    OUTBOX_NOTIFIED_MARKER,
    OUTBOX_PENDING_DIR,
    PATCHES_DIR,
    RETROSPECTIVE_STATE_FILE,
    ROUTING_LOG_FILE,
    TASK_QUEUE_DIR,
    logger,
)

# ── 自动化复盘阈值 (RETRO-1) ──
_RETRO_INTERVAL_DAYS = 3
_RETRO_UNCOMMITTED_THRESHOLD = 80
_RETRO_SCORE_THRESHOLD = 60
_RETRO_AGENT_OVERLOAD_PCT = 40
_RETRO_NO_COMMIT_HOURS = 48
_RETRO_ROUTE_BURST = 200
_OUTBOX_DIGEST_SLOTS = (time(9, 0), time(18, 0))

# ── 观测面写方周期产数（2026-09-05 观测面验尸轮·大王照准）──
# 天体仪七星/北极星/天眼/女妖体征等面板的数据产线脚本；母仓形态此前全靠手动点亮，
# 接入 daemon 后低频自跑（king_agent_daemon 每 240 cycles=2h 调用，quiet hours 不跑）。
# 2026-09-19 修复+加产物落盘验收：self_desc 曾因漏带 --json 哑跑 14 天致快照冻结；
# rc=0 不足以证明"产数"，每轮校验产物 mtime 是否推进，未推进记 stale 告警。
_OBS_WRITERS = (
    # (名称, 脚本, 额外参数, 产物相对路径)
    ("maturity_711", "scripts/governance/calc_711_maturity.py", ["--json"], "data/governance/711_maturity_scores.json"),
    ("self_desc_coverage", "scripts/governance/check_self_description_coverage.py", ["--json"], "data/governance/self_description_coverage.json"),
    ("specialist_perf", "scripts/agent/specialist_performance.py", ["--json"], "data/governance/specialist_performance.json"),
    ("nv_yao_vitals", "scripts/agent/nv_yao_vitals_aggregator.py", [], "data/governance/nv_yao_vitals_snapshot.json"),
    ("pseudo_stability", "scripts/governance/pseudo_stability_probe.py", [], "data/governance/pseudo_stability_report.json"),
    ("evolution_loop", "scripts/agent/evolution_main_loop.py", ["--json"], "data/governance/evolution_loop_health.json"),
)
_OBS_WRITER_THREAD_RUNNING = False


def _refresh_observability_writers() -> None:
    """后台线程串行跑观测写方；单脚本失败只记日志不连坐其余（各自独立产线）。

    2026-09-21 根治：重入 flag 曾置位后永不复位（无 finally）→ 首个 daemon 生命周期跑完
    首轮后所有后续轮次（cycle 480/720…）静默 return，实测供数率仅设计值 1/12（十天日志）。
    现改为 try/finally 严格配对；"跳过"路径必须留痕——守卫不许砌在墙里。
    """
    global _OBS_WRITER_THREAD_RUNNING
    if _OBS_WRITER_THREAD_RUNNING:
        logger.info("[OBS-WRITER] 上一轮仍在运行，本轮跳过（防重入·留痕）")
        return
    import threading

    _OBS_WRITER_THREAD_RUNNING = True

    def _run_all() -> None:
        global _OBS_WRITER_THREAD_RUNNING
        try:
            import os

            env = dict(
                os.environ,
                PYTHONIOENCODING="utf-8",
                PYTHONPATH=os.pathsep.join([str(BASE_DIR), str(BASE_DIR / "siqqis_core" / "src")]),
            )
            ok, failed, stale = [], [], []
            for name, script, extra, artifact in _OBS_WRITERS:
                artifact_path = BASE_DIR / artifact
                mtime_before = artifact_path.stat().st_mtime if artifact_path.exists() else 0.0
                try:
                    r = subprocess.run(
                        [sys.executable, str(BASE_DIR / script), *extra],
                        cwd=str(BASE_DIR),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=420,
                        env=env,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if r.returncode == 0:
                        ok.append(name)
                        if not (artifact_path.exists() and artifact_path.stat().st_mtime > mtime_before):
                            stale.append(name)
                    else:
                        failed.append(name)
                        logger.warning("[OBS-WRITER] %s rc=%s err=%s", name, r.returncode, (r.stderr or "").strip()[-200:])
                except Exception as e:
                    failed.append(name)
                    logger.warning("[OBS-WRITER] %s 异常: %s", name, e)
            if stale:
                logger.warning("[OBS-WRITER] rc=0 但产物未推进（疑似哑跑，查调度参数/写盘契约）: %s", stale)
            logger.info("[OBS-WRITER] 周期产数完成 ok=%s failed=%s stale=%s", ok, failed or "-", stale or "-")
        finally:
            _OBS_WRITER_THREAD_RUNNING = False

    threading.Thread(target=_run_all, name="obs-writers", daemon=True).start()


def _maybe_notify_pending_patches() -> None:
    """若有待确认 Patch，向 outbox_pending 写一条（主服务 list 时合并）；避免重复写。"""
    try:
        patches = list(PATCHES_DIR.glob("*"))
        patches = [p for p in patches if p.is_file() and p.suffix.lower() in (".json", ".patch", "")]
        if patches:
            if not OUTBOX_NOTIFIED_MARKER.exists():
                OUTBOX_PENDING_DIR.mkdir(parents=True, exist_ok=True)
                payload = {
                    "source": "king_daemon",
                    "title": "有进化 Patch 待您确认",
                    "body": f"当前有 {len(patches)} 个 Patch 待确认。请到治理中心大王 Tab 或控制台 http://localhost:8099 查看。",
                    "action_url": "/governance",
                    "priority": "important",
                }
                fname = f"{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_patches.json"
                with open(OUTBOX_PENDING_DIR / fname, "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=2)
                OUTBOX_NOTIFIED_MARKER.write_text("", encoding="utf-8")
        else:
            if OUTBOX_NOTIFIED_MARKER.exists():
                try:
                    OUTBOX_NOTIFIED_MARKER.unlink()
                except OSError:
                    pass
    except Exception as e:
        logger.debug("notify_pending_patches: %s", e)


def _flush_outbox_digest_if_due() -> None:
    """
    每日 09:00/18:00（本机时区）把 outbox_buffer 汇总成一条「奴家有话说」写入 outbox。
    幂等控制：同一时段只发送一次。
    """
    now_local = datetime.now().astimezone()
    now_time = now_local.time()
    date_s = now_local.strftime("%Y-%m-%d")
    if now_time >= _OUTBOX_DIGEST_SLOTS[1]:
        slot_key = f"{date_s}@18:00"
    elif now_time >= _OUTBOX_DIGEST_SLOTS[0]:
        slot_key = f"{date_s}@09:00"
    else:
        return

    try:
        state = {"last_slot_key": "", "updated_at": ""}
        if OUTBOX_DIGEST_STATE_FILE.exists():
            state = json.loads(OUTBOX_DIGEST_STATE_FILE.read_text(encoding="utf-8"))
        if state.get("last_slot_key") == slot_key:
            return

        if not OUTBOX_BUFFER_FILE.exists():
            state["last_slot_key"] = slot_key
            state["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            OUTBOX_DIGEST_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            return
        buf = json.loads(OUTBOX_BUFFER_FILE.read_text(encoding="utf-8"))
        items = list(buf.get("items") or [])
        if not items:
            state["last_slot_key"] = slot_key
            state["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            OUTBOX_DIGEST_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            return

        # 确保 sys.path 有项目根（daemon 上下文可能没有）
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from utils.outbox_digest_builder import build_digest_body as _shared_build

        body = _shared_build(items, slot_key)

        from siqqis_core.services.siqqis import outbox_body as _ob

        item_id = str(uuid.uuid4())[:8]
        now_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        # 小播报是例行摘要：发新报时把旧报标已读（只改 read_at，不删历史）。
        # 原先只追加不收敛 → 每班一条永久未读，2026-12-23 实测积压 48 条。
        # 读改写走 outbox_body canonical 写口（同一把 outbox 锁 + 写前备份 + 原子 tmp_replace）。
        with _ob._outbox_mutex(timeout=15.0, path=OUTBOX_FILE):
            outbox = _ob._read_outbox_locked(path=OUTBOX_FILE)
            items = outbox.setdefault("items", [])
            for old in items:
                if old.get("source") == "digest_scheduler" and not old.get("read_at"):
                    old["read_at"] = now_utc
            items.append(
                {
                    "id": item_id,
                    "source": "digest_scheduler",
                    "title": "奴家有话说",
                    "body": body,
                    "created_at": now_utc,
                    "read_at": None,
                    "action_url": "",
                    "priority": "normal",
                }
            )
            outbox["next_id"] = int(outbox.get("next_id", 1)) + 1
            outbox["count"] = len(items)
            outbox["updated_at"] = now_utc
            if not _ob._save_locked(outbox, path=OUTBOX_FILE):
                raise RuntimeError("outbox_body._save_locked returned False (备份/落盘失败)")

        OUTBOX_BUFFER_FILE.write_text(json.dumps({"items": []}, ensure_ascii=False, indent=2), encoding="utf-8")
        state["last_slot_key"] = slot_key
        state["updated_at"] = now_utc
        OUTBOX_DIGEST_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.debug("flush_outbox_digest_if_due: %s", e)


def _auto_ack_expired_inbox() -> None:
    """B4a: 自动ack 7天以上的收件箱消息（机械操作，不需LLM）。

    ADR-0380 W1：销账逻辑已收进 `agent_inbox_utils.auto_ack_stale()`（存储真源），
    本函数只保留「被 daemon 调度」的职责。旧实现自拼 king_evolution 根下的
    `agent_inbox/pending`（exists=False）+ `if not exists(): return`，
    于是这道 7 天自动销账**自上线起一次也没执行过**，且全程不报错。
    失败等级由 debug 提为 warning：静默失败等于这条链从未存在。
    """
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.agent_inbox_utils import auto_ack_stale

        count = auto_ack_stale(days=7)
        if count > 0:
            logger.info("B4a: 自动ack了 %d 条过期收件箱消息", count)
    except Exception as e:
        logger.warning("auto_ack_inbox: %s", e)


def _auto_clean_stale_logs() -> None:
    """B4b: 自动清理30天以上的链路日志（机械操作）。"""
    try:
        chain_dir = DATA_DIR / "chain_logs"
        if not chain_dir.exists():
            return
        import time
        cutoff_ts = time.time() - 30 * 86400
        removed = 0
        for f in chain_dir.glob("*.jsonl"):
            if f.stat().st_mtime < cutoff_ts:
                f.unlink()
                removed += 1
        if removed > 0:
            logger.info("B4b: 清理了 %d 个过期链路日志", removed)
    except Exception as e:
        logger.debug("auto_clean_logs: %s", e)


def _auto_log_governance_full() -> None:
    """B4c: 周期执行确定性日志治理（轮转/清理/去重），给小脑摘要与蒸馏链供料。"""
    try:
        cmd = [
            sys.executable,
            str(BASE_DIR / "scripts" / "governance" / "log_governance.py"),
            "--full",
            "--json",
        ]
        proc = subprocess.run(
            cmd,
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            logger.warning("B4c: log_governance --full failed rc=%s stderr=%s", proc.returncode, proc.stderr[-500:])
            return
        try:
            payload = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            logger.warning("B4c: log_governance --full returned non-json stdout=%s", (proc.stdout or "")[-500:])
            return
        rotated = ((payload.get("rotate") or {}).get("count") or 0)
        cleaned = ((payload.get("clean") or {}).get("count") or 0)
        oversized = len(((payload.get("check") or {}).get("oversized") or []))
        if rotated or cleaned or oversized:
            logger.info(
                "B4c: log_governance --full done rotated=%s cleaned=%s pre_oversized=%s",
                rotated,
                cleaned,
                oversized,
            )
    except subprocess.TimeoutExpired:
        logger.warning("B4c: log_governance --full timeout")
    except Exception as e:
        logger.debug("auto_log_governance_full: %s", e)


def _auto_refresh_system_state() -> None:
    """B4c: 刷新系统状态摘要（机械聚合，不需LLM）。"""
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.agent_inbox_utils import (
            count_inbox_pending_total,
            read_system_state,
            write_system_state,
        )

        state = read_system_state()
        if not state:
            return
        state["pending_count"] = count_inbox_pending_total()
        state["last_daemon_refresh"] = datetime.now(timezone.utc).isoformat()
        # 走 write_system_state 而非裸 write_text：它会保留 AI 管理字段并双写本地/NAS 两根
        write_system_state(state)
    except Exception as e:
        logger.warning("refresh_system_state: %s", e)


def _read_retro_state() -> dict:
    """读取复盘状态（2026-09-26 双根修复：热根+data 根+local 根取最新 mtime）。

    血证：写方 retro-done 落 [data 根+local 根]，而此前本函数只读 KING_DIR（热根）
    一份 → 写读永不相见，"定期复盘提醒"检查1 恒判"从未复盘"无限重报。
    写侧已补热根（立即生效）；本处多根取最新为防御加固（daemon 重启后装载）。
    """
    candidates = [RETROSPECTIVE_STATE_FILE]
    try:
        from utils.storage_roots import get_data_root, get_local_data_root

        candidates.append(get_data_root() / "king_evolution" / "retrospective_state.json")
        candidates.append(get_local_data_root() / "king_evolution" / "retrospective_state.json")
    except Exception:
        pass
    dedup: list = []
    seen: set = set()
    for p in candidates:
        key = str(p)
        if key not in seen:
            seen.add(key)
            dedup.append(p)
    existing = [p for p in dedup if p.exists()]
    if not existing:
        return {}
    newest = max(existing, key=lambda p: p.stat().st_mtime)
    try:
        return json.loads(newest.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _write_retro_state(state: dict) -> None:
    """写入复盘状态。"""
    RETROSPECTIVE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = RETROSPECTIVE_STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(RETROSPECTIVE_STATE_FILE)


def _check_retrospective_due() -> None:
    """检查是否需要触发自动化复盘。

    触发条件（任一满足即触发）：
    1. 距上次复盘 >= N天（定期节拍，默认3天）
    2. 未提交文件 > 阈值（事件触发）
    3. 治理分数 < 阈值（事件触发）
    4. 非治理专工占比 > 阈值（负载失衡）
    5. 无git提交 > 阈值小时（停滞预警）
    6. 自上次复盘路由量 > 阈值（工作量激增）
    """
    import subprocess
    try:
        retro_state = _read_retro_state()
        last_retro = retro_state.get("last_retrospective")
        last_retro_routes = retro_state.get("routes_at_last_retro", 0)

        # D3: 优先 app_settings.retrospective，回退 retrospective_config.json
        user_cfg: dict = {}
        app_settings_path = BASE_DIR / "config" / "app_settings.json"
        if app_settings_path.exists():
            try:
                app_cfg = json.loads(app_settings_path.read_text(encoding="utf-8"))
                user_cfg = app_cfg.get("retrospective", {})
            except (json.JSONDecodeError, OSError):
                pass
        if not user_cfg:
            config_file = KING_DIR / "retrospective_config.json"
            if config_file.exists():
                try:
                    user_cfg = json.loads(config_file.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    pass

        if user_cfg.get("enabled") is False:
            return

        interval_days = user_cfg.get("interval_days", _RETRO_INTERVAL_DAYS)
        uncommitted_threshold = user_cfg.get("uncommitted_threshold", _RETRO_UNCOMMITTED_THRESHOLD)
        score_threshold = user_cfg.get("score_threshold", _RETRO_SCORE_THRESHOLD)
        overload_pct = user_cfg.get("agent_overload_pct", _RETRO_AGENT_OVERLOAD_PCT)
        no_commit_hours = user_cfg.get("no_commit_hours", _RETRO_NO_COMMIT_HOURS)
        route_burst = user_cfg.get("route_burst", _RETRO_ROUTE_BURST)

        now_str = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        triggers: list[dict] = []

        # ── 检查1：定期节拍 ──
        if last_retro:
            try:
                last_dt = datetime.fromisoformat(last_retro.replace("Z", "+00:00"))
                elapsed_days = (datetime.now(timezone.utc) - last_dt).total_seconds() / 86400
                if elapsed_days >= interval_days:
                    triggers.append({
                        "type": "scheduled",
                        "priority": "normal",
                        "detail": f"距上次复盘已{elapsed_days:.1f}天（阈值{interval_days}天）",
                    })
            except (ValueError, TypeError):
                triggers.append({"type": "scheduled", "priority": "normal", "detail": "首次复盘"})
        else:
            triggers.append({"type": "first_run", "priority": "normal", "detail": "尚未进行过自动化复盘"})

        # ── 检查2：未提交文件数 ──
        try:
            result = subprocess.run(
                ["git", "status", "--porcelain"],
                capture_output=True, text=True, cwd=str(BASE_DIR), timeout=10, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            uncommitted = len([l for l in result.stdout.splitlines() if l.strip()])
            if uncommitted > uncommitted_threshold:
                triggers.append({
                    "type": "uncommitted_files",
                    "priority": "urgent",
                    "detail": f"未提交文件{uncommitted}个（阈值{uncommitted_threshold}）",
                })
        except Exception:
            uncommitted = 0

        # ── 检查3：治理分数 ──
        try:
            from scripts.agent.agent_inbox_utils import read_system_state

            score = read_system_state().get("governance_score", 100)
            if score < score_threshold:
                triggers.append({
                    "type": "low_governance_score",
                    "priority": "urgent",
                    "detail": f"治理分数{score}（阈值{score_threshold}）",
                })
        except Exception:
            pass

        # ── 检查4：专工负载失衡 ──
        try:
            if ROUTING_LOG_FILE.exists():
                lines = ROUTING_LOG_FILE.read_text(encoding="utf-8").splitlines()
                returns = [json.loads(l) for l in lines[-500:] if '"return"' in l]
                from collections import Counter
                agent_counts = Counter(r.get("agent") for r in returns if r.get("event") == "return")
                total = sum(agent_counts.values())
                if total > 0:
                    for agent_id, count in agent_counts.items():
                        pct = count / total * 100
                        if agent_id != "lao-gui" and pct > overload_pct:
                            triggers.append({
                                "type": "agent_overload",
                                "priority": "warning",
                                "detail": f"{agent_id}占比{pct:.1f}%（阈值{overload_pct}%）",
                            })
        except Exception:
            pass

        # ── 检查5：无提交停滞 ──
        try:
            result = subprocess.run(
                ["git", "log", "-1", "--format=%aI"],
                capture_output=True, text=True, cwd=str(BASE_DIR), timeout=10, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.stdout.strip():
                last_commit_dt = datetime.fromisoformat(result.stdout.strip())
                hours_since = (datetime.now(timezone.utc) - last_commit_dt.astimezone(timezone.utc)).total_seconds() / 3600
                if hours_since > no_commit_hours:
                    triggers.append({
                        "type": "commit_stagnation",
                        "priority": "warning",
                        "detail": f"已{hours_since:.0f}小时无提交（阈值{no_commit_hours}h）",
                    })
        except Exception:
            pass

        # ── 检查6：路由量激增 ──
        try:
            if ROUTING_LOG_FILE.exists():
                current_routes = len(ROUTING_LOG_FILE.read_text(encoding="utf-8").splitlines())
                delta = current_routes - last_retro_routes
                if delta > route_burst:
                    triggers.append({
                        "type": "route_burst",
                        "priority": "info",
                        "detail": f"自上次复盘已新增{delta}条路由（阈值{route_burst}）",
                    })
        except Exception:
            pass

        # ── 判定：是否触发 ──
        if not triggers:
            return

        # 已有未处理的复盘提醒就不重复投递 —— 按 source 判，不按文件名模式猜
        from scripts.agent.agent_inbox_utils import read_pending

        if any(m.get("source") == "retrospective_scheduler" for m in read_pending()):
            return

        priority_order = {"urgent": 0, "warning": 1, "normal": 2, "info": 3}
        max_priority = min(triggers, key=lambda t: priority_order.get(t["priority"], 9))["priority"]

        trigger_lines = "\n".join(f"  - [{t['priority']}] {t['detail']}" for t in triggers)
        body = f"自动化复盘触发（{len(triggers)}个条件满足）：\n{trigger_lines}"

        from scripts.agent.agent_inbox_utils import write_message
        write_message(
            source="retrospective_scheduler",
            title=f"定期复盘提醒 — {len(triggers)}个触发条件",
            body=body,
            priority="important" if max_priority == "urgent" else "normal",
            action_required="请大王说「战后复盘」触发自动化复盘流程",
            dedup_key="retrospective_due",
        )
        logger.info("复盘提醒已写入收件箱（%d个触发条件，最高级别: %s）", len(triggers), max_priority)

    except Exception as e:
        logger.debug("retrospective check: %s", e)


def _load_governance_interval() -> int:
    """从策略卡读取治理轮询间隔（分钟），返回对应的 30s cycle 数。"""
    try:
        if GOVERNANCE_POLICY_FILE.exists():
            with open(GOVERNANCE_POLICY_FILE, "r", encoding="utf-8") as f:
                policy = json.load(f)
            minutes = policy.get("rules", {}).get(
                "governance_check_interval_minutes", {}
            ).get("value", 60)
            return max(1, minutes * 2)
    except (json.JSONDecodeError, OSError):
        pass
    return 120


def _run_governance_check() -> None:
    """执行治理健康检查，更新 system_state，按需写收件箱。"""
    from .config import load_king_config
    from .llm import _has_llm_available, _call_llm, _b4_track_failure, _b4_reset_failure
    from .health import _write_king_outbox_message

    try:
        sys.path.insert(0, str(BASE_DIR))
        from scripts.governance.governance_health_check import (
            run_check, build_system_state, append_metrics,
        )
        from scripts.agent.agent_inbox_utils import write_system_state, write_message

        # 第九班 §14.1：同进程 import 路径也显式覆盖 writer_id —— 防 daemon 根级 default
        # 漏设时本调用回退到 manual_unknown_entry。run_check 内部会读 os.getenv。
        import os as _os_gov
        _prev_wid = _os_gov.environ.get("SIQQIS_WRITER_ID")
        _os_gov.environ["SIQQIS_WRITER_ID"] = "daemon_governance_runcheck"
        try:
            report = run_check(mode="full")
        finally:
            if _prev_wid is None:
                _os_gov.environ.pop("SIQQIS_WRITER_ID", None)
            else:
                _os_gov.environ["SIQQIS_WRITER_ID"] = _prev_wid
        state = build_system_state(report)
        write_system_state(state)
        append_metrics(report)

        # 2026-09-06 评分体检（ADR-0376 单一真源收尾）：删掉此处对
        # `data/governance/latest_check.json` 的第二次裸写。
        # 旧写法有三个问题：① run_check("full") 内部已经持互斥锁+回读校验写过同一文件，
        # 这里是纯冗余的第二个写口；② 它不走 file_mutex/trace → 取证时在
        # `logs/governance/latest_check_writers.jsonl` 里“查无此人”，违反可追溯铁律；
        # ③ 守护进程长期不重启时本行会用**旧码算出的分**覆写新码的权威面（实测：新码 full=77
        # 被旧码 daemon 进程内 full=71 顶掉）。 Siqqis git_governance 节点需要的“与
        # system_state 同源新鲜数据”已由 run_check 的写入保证，无需再写一次。

        score = report.get("governance_score", 0)
        failed = report.get("failed", 0)
        logger.info("治理检查完成: 评分 %d/100, 通过 %d/%d",
                     score, report.get("passed", 0), report.get("total_checks", 0))

        if failed > 0:
            summary_parts = []
            failed_names = []
            for check in report.get("checks", []):
                if check.get("status") == "fail":
                    name = check.get("check", "")
                    failed_names.append(name)
                    if name == "file_lines":
                        n = len(check.get("violations", []))
                        summary_parts.append(f"{n} files over line limit")
                    elif name == "session_memory":
                        n = len(check.get("violations", []))
                        summary_parts.append(f"{n} session files need compression")
                    elif name == "uncommitted_changes":
                        summary_parts.append(f"{check.get('count', 0)} uncommitted files")
                    elif name == "doc_registration":
                        summary_parts.append(f"{check.get('total_unregistered', 0)} unregistered docs")
                    elif name == "index_staleness":
                        n = len(check.get("stale_files", []))
                        summary_parts.append(f"{n} stale INDEX files")
                    elif name == "test_server_health":
                        summary_parts.append(f"test server unhealthy ({check.get('url', '?')})")
                    elif name == "dformat_coverage":
                        summary_parts.append(f"D-FORMAT coverage {check.get('coverage_pct', 0)}%")
                    elif name == "console_log_hygiene":
                        summary_parts.append(f"logging ratio {check.get('logging_ratio_pct', 0)}%")
                    elif name == "log_health":
                        n = len(check.get("violations", []))
                        summary_parts.append(f"{n} log health violations")
                    elif name == "db_health":
                        summary_parts.append(check.get("message", "db unhealthy")[:80])
                    elif name == "manifest_711":
                        n = len(check.get("missing_modules", []))
                        summary_parts.append(f"{n} modules missing 711 manifest")
                    elif name == "711_maturity_score":
                        summary_parts.append(f"711 maturity {check.get('average_pct', 0)}%")
                    elif name == "decoupling_metrics":
                        summary_parts.append(f"decoupling score {check.get('overall_score', 0)}")
                    elif name == "chain_completeness":
                        summary_parts.append(f"chain coverage {check.get('coverage_pct', 0)}%")
                    elif name == "pipeline_monitor_health":
                        summary_parts.append(f"pipeline monitor unhealthy")
                    elif name == "chain_continuity":
                        n = len(check.get("breaks", []))
                        summary_parts.append(f"{n} chain hash breaks")
                    elif name == "pitfall_coverage":
                        n = len(check.get("empty_modules", []))
                        summary_parts.append(f"{n} modules without pitfalls")
                    elif name == "feedback_system":
                        summary_parts.append(f"feedback system: {check.get('detail', 'unhealthy')[:60]}")
                    elif name == "rule_versions":
                        summary_parts.append(f"rule version coverage {check.get('coverage_pct', 0)}%")
                    elif name == "rule_conflicts":
                        summary_parts.append(f"rule conflicts: {check.get('critical', 0)} critical")
                    # 2026-09-07 母/业务仓分域：node_doc_coverage / pin_registry 已从 52 项全检中移除
                    # （属业务仓 OneTake VACE 智能体面监测），本处失败摘要分支同步删除。
                    elif name == "memory_bus_health":
                        n = len(check.get("issues", []))
                        summary_parts.append(f"{n} memory bus issues")
                    elif name == "nine_chain_scores":
                        weak = check.get("weak_chains", [])
                        summary_parts.append(f"nine-chain alert: {', '.join(c.get('chain','?') for c in weak[:3])}")
                    elif name == "cross_chain_bridge":
                        weak = check.get("weak_bridges", [])
                        summary_parts.append(f"bridge alert: {', '.join(b.get('bridge','?') for b in weak[:3])}")
                    else:
                        summary_parts.append(f"{name} failed")

            body = "; ".join(summary_parts)

            write_message(
                source="governance_check",
                title=f"gov {score}/100, failed: {', '.join(failed_names[:5])}",
                body=body,
                priority="normal" if score >= 50 else "important",
                action_required="run governance fixes",
                dedup_key="governance_check_latest",
            )

            if score < 50:
                _write_king_outbox_message(
                    title=f"governance score {score}/100",
                    body=body,
                    priority="important",
                )

        else:
            # 2026-12-22 波次7：治理检查通过即自动解除旧告警（旧实现只发不销）
            try:
                from scripts.agent.agent_inbox_utils import resolve_by_dedup_key
                if resolve_by_dedup_key("governance_check_latest"):
                    logger.info("治理检查通过 → 自动解除旧告警")
            except Exception:
                pass

        if score < 60:
            try:
                cfg = load_king_config()
                if _has_llm_available(cfg):
                    auto_task = {
                        "task_id": str(uuid.uuid4()),
                        "task_type": "evolution_suggest",
                        "payload": {"trigger": "auto_governance_low_score", "score": score},
                        "submitted_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                        "source": "auto_governance",
                    }
                    fname = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{auto_task['task_id'][:8]}.json"
                    with open(TASK_QUEUE_DIR / fname, "w", encoding="utf-8") as f:
                        json.dump(auto_task, f, ensure_ascii=False, indent=2)
                    logger.info("治理评分 %d < 60，自动提交进化建议任务", score)
            except Exception as e2:
                logger.debug("auto evolution task: %s", e2)

        # ── 内核研判层 ──
        try:
            from scripts.agent.kernel_judge import run_judgment_cycle
            cfg = load_king_config()
            llm_fn = None
            if _has_llm_available(cfg):
                def llm_fn(prompt, system_prompt="", override_config_id="", max_tokens_override=None, **kw):
                    return _call_llm(prompt, system_prompt, cfg,
                                     override_config_id=override_config_id,
                                     max_tokens_override=max_tokens_override)
            judgment = run_judgment_cycle(llm_caller=llm_fn)
            logger.info("内核研判: %s — %s",
                        judgment.get("triage", {}).get("verdict", "?"),
                        judgment.get("triage", {}).get("reason", ""))
        except Exception as ej:
            logger.debug("kernel judgment: %s", ej)

        # ── 心智健康评分层（embodied + mental + compliance_tension） ──
        # 契约：scripts/agent/embodied_mental_health_evaluator.py
        # 节流：routine 15 分钟 · deep 60 分钟 · 仅在节流间隔到后调 LLM
        try:
            from scripts.agent.embodied_mental_health_evaluator import (
                run_routine as _mind_routine,
                run_deep_review as _mind_deep,
                _last_row_age_sec as _mind_age,
            )
            routine_age = _mind_age("routine")
            if routine_age is None or routine_age >= 900:
                row = _mind_routine(window_min=30, max_snippets=20)
                logger.info("心智评分(routine): embodied=%s mental=%s compliance=%s by=%s",
                            row.get("embodied_health", {}).get("score"),
                            row.get("mental_health", {}).get("score"),
                            row.get("compliance_tension", {}).get("score"),
                            row.get("evaluated_by"))
            deep_age = _mind_age("deep_review")
            if deep_age is None or deep_age >= 3600:
                drow = _mind_deep(window_min=60, max_snippets=30)
                logger.info("心智评分(deep): risk=%s advice=%s by=%s",
                            (drow.get("top_risk") or "")[:40],
                            (drow.get("top_advice") or "")[:60],
                            drow.get("evaluated_by"))
        except Exception as emh:
            logger.debug("mind health scoring: %s", emh)

        # ── 体征阈值告警层（ECG/EEG/ultrasound） ──
        # 将原本装饰性的 vitals 升格为告警源
        # 写入 log_alerts.jsonl → system_state.log_alerts → 前端 B 超面板可见
        try:
            from scripts.governance.vitals_alert_checker import run_check as _vitals_alert_check
            _va = _vitals_alert_check()
            if _va.get("alerts_written", 0):
                logger.info("vitals alert: 写入 %s 条告警", _va["alerts_written"])
        except Exception as _ve:
            logger.debug("vitals alert check: %s", _ve)

    except Exception as e:
        logger.error("governance check failed: %s", e)
        _b4_track_failure("governance_check")
        return
    _b4_reset_failure("governance_check")
